# Tradeva Love Persona — Response Reliability & Five-Stage Pipeline Audit

Date: 2026-12-25. **Read-only audit: no source, prompt or environment change was made for this report.** Probe scripts
and raw evidence live outside the repo in
`C:\Users\ASUS\AppData\Local\Temp\claude\s\099029000018\scratchpad\audit-{A,B,C,D}\` and are listed in Appendix B; they
can be moved into `tests/` as regression tests once implementation is approved.

State audited: ai-core-tester-auth `feat/playground-tester-auth-eval` @ `76a64bc` **plus the uncommitted Love changes from
the previous task** (`docs/TRADEVA_LOVE_PERSONA_IMPLEMENTATION_REPORT.md`); Playground `playground` @ `fa77d5d` plus its
uncommitted changes. Local stack: NVIDIA Super-VL for generation, **no Redis configured** (so Love has no conversation
memory in this environment), Humanizer/quality hooks at their code defaults.

---

## 1. Executive Summary

Short answer to the question the brief closes with — *is every Love response processed through the intended response
inspection pipeline?* **No.** A Love reply goes through five checks: emergency/safety screen, domain policy, a
structural check (empty / over-6000-chars / prompt recital), `reply_scope` for unverified turns, and the persona output
guard. It does **not** go through the Quality Checker, the Humanizer, chart validation, the language guard, the
repetition guard, Hinglish grammar, quality fixes, or the concise rewrite. Those exist only in the legacy `/chat` graph.
`LOVE.humanizer.enabled = True` and `QualityCfg(qc_mode="shadow")` are configuration that nothing reads.

Root causes, one line each (all confirmed by execution unless marked):

| # | Symptom | Root cause |
|---|---|---|
| A | Hinglish in, English out | `policy._language()` mislabels typo-heavy Roman Hinglish as English, and `prompting.py` then tells the model **"Reply in English."** Language is re-decided per message with no memory; there is no post-generation language check. |
| B | Whole reply repeated | **The provider endpoint returns the doubled text** (reproduced on the raw NVIDIA API with no ai-core code in the path, token usage covering both copies). Love has no repetition guard, so it ships. |
| C | "how to approach a girl" refused | **Reply-side** `reply_scope` — never the input side. A good Hinglish/English reply scores 0.00 on the love lexicon, exactly like a genuinely off-topic reply, so no threshold can separate them. My previous `REPLY_IN_DOMAIN_MIN = 0.20` fix only helps replies scoring 0.20–0.45; it did not fix this. |
| D | Generic / long / list-like replies | Length, bubble, list and tone limits exist only as prompt text; nothing enforces them. The new chart block more than doubles the system prompt (3.7k → 8.1k chars). |
| E | Evaluator gives Language Kept 9–10 | The judge is a small model with a rubric that never states the English-for-Hinglish rule, sees no language metadata, and `overall` is a plain mean, so one critical failure barely moves it. The judge's own feedback sometimes contradicts its score. |

**Corrections to my previous report (stated plainly):** (1) I reported the false-refusal bug as fixed. It is only
*partly* fixed — see C above; 11 of 13 unverified in-domain turns in the audit set still hit the reply guard. (2) I
wrote that Navamsa is never rendered; the chart block does render Navamsa, aspects and conjunctions — only transits are
missing. (3) I called the duplicate a model-side *hypothesis*; it is now confirmed (§4).

Crisis handling is sound and I found no way for Humanizer, quality or any score to weaken it (§11).

---

## 2. Root Causes (confirmed vs hypothesis)

| Item | Status | Evidence |
|---|---|---|
| `_language` mislabels Roman Hinglish → "Reply in English." | **Confirmed** | `policy.py:151-171`, lexicon `lexicon.py:232`; "mera breakup hogyaa ab kyaa kru mae" → `en` (offline and live); 2 of 3 live probes of `en`-decided Hinglish got English back |
| No language persistence across turns | **Confirmed** | language derived from current message only (`policy.py:334`); "ok", "haan" → `en` mid-Hinglish conversation (live rows #33, #34) |
| No post-generation language check in persona graph | **Confirmed** | spies: `reply_matches`, `language_lock`, `_language_gate` never called for Love |
| Doubled reply is produced by the provider | **Confirmed** | §4: raw API replay, 2/12 doubled in Hinglish mode, `completion_tokens` 322 and 260 for ~900/750 chars |
| Doubling is *more frequent* with the new prompt | **Not established** | raw replay: 2/12 (current prompts) vs 0/6 (pre-change prompt) — too few samples to say; the DB has no pre-change persona rows |
| False refusals come from the reply guard, not input routing | **Confirmed** | 30-case table (§5); 0 input-side refusals of in-domain messages; live logs show 4 `reply_no_domain_evidence` refusals |
| Humanizer / Quality Checker do not run for Love | **Confirmed** | `PersonaDeps.humanize/quality = None` (`pipeline.py:76,78`), never assigned in `app/`; spy trace |
| Evaluator hides critical failures | **Confirmed** | `evaluator.ts:117-120` plain mean; live repro; 7 of 8 defective score vectors still ≥ 7 |
| Small judge model contributes to hallucinated feedback | Hypothesis | feedback invented "Devanagari script" for a Roman reply |

---

## 3. Language Preservation Findings

**Decision path (confirmed):** `policy._language(message, "auto")` → `decision.language` → `_LANGUAGE_LINE` in
`prompting.py:23`: `en` → "Reply in English.", `hinglish` → "Reply in Hinglish: Hindi written in Roman letters…",
`hi` → Devanagari. It reads **only the current message**. The Playground always sends `language: 'auto'`
(`persona.ts:156`), offers no language preference control, and only displays the `language` ai-core returns.

**Where it breaks:** `_language` discards the router's own "hinglish" verdict unless it finds ≥2 known Hinglish words
(or 1 word ≥ 20% of the message), and it deliberately ignores common words (`ab`, `ka`, `ki`, `ho`, `hum`, `par`, `ya`,
`to`, `me`…). The lexicon has no typo spellings (`kyaa`, `kru`, `krni`, `hogyaa`, `ptaa`, `mae`, `milegaa`, `kis`).
`routing.detect_language` is more lenient and disagrees with it on the same text.

Table (23 scored of 27 messages; full output `audit-B/lang_probe.out`): 21 correct, 2 wrong.

| Message | Expected | Decided |
|---|---|---|
| mera breakup hogyaa ab kyaa kru mae | hinglish | **en** (wrong) |
| मुझे उससे प्यार है but वो नहीं मानती | hinglish | hi (arguable) |
| mere love ke baare mae ptaa; Agar kisi se baat krni ho toh kya krna chahiye; Meri girlfriend mujhse naraz hai; usko kaise impress kru; ghar waale nhi maan rhe; pyaar mein dhokha mila | hinglish | hinglish |
| ok / haan (follow-ups) | follow-up | **en** (no context) |
| kyun / phir? | follow-up | hinglish (by chance) |

The table is a sample; misdetection depends on which tokens the lexicon happens to know, so the real failure rate on
typo-heavy Roman Hindi is higher than 2/23.

**Live behaviour:** when the decision was `hinglish`, replies were Hinglish ~10/10. When it was `en` for a Hinglish
message, the model *sometimes* mirrored the user anyway (live #25) and sometimes obeyed "Reply in English" (#32). So
the failure is *a wrong instruction plus stochastic model compliance*, not model behaviour alone.

**Comparison with legacy `/chat`:** LANGUAGE LOCK paragraph (`prompts/language.py:20-44`), per-turn note (`:58`),
post-check `reply_matches` and repair (`nodes/validate.py:407-479`). Love has a single prompt line and nothing after.

**Not tested / limits:** fallback-model behaviour (ledger shows `fallback_used=False` on every attributed call);
language persistence with Redis configured (no history exists in this environment); the Humanizer's language effect
(it is not wired — but if it were, `run_humanizer` would accept a language switch, probe test_09).

**Explicit user language preference:** none exists in the Playground or the API. Proposed in §12.

---

## 4. Duplicate Response Findings

**Verdict: confirmed provider-level generation. Nothing in ai-core or the Playground creates the duplicate.**

1. Stored `response == original_response` on every row, and the doubled text is already in the database, so the browser
   did not create it (Love #16 and #24 are exact doubles in the stored `response`).
2. Each doubled row maps to exactly one `job-main-turn` ledger entry: attempt 0, `fallback_used=False`, `streamed=False`
   — no hedge, retry or fallback. Provider-reported output tokens cover both copies (~3.0 chars/token, same as
   single-copy Hinglish replies at 2.7–3.3).
3. Code review: reply text is read from one `message.content` (`llm_factory.py:562-565`); `hedging.py` returns one leg;
   a mocked graph probe (4 reply shapes, with and without chart block) always returned the model text unchanged.
4. **New, decisive:** I replayed the exact request ai-core sends (`build_request` kwargs, `ROLE_MAIN`, temperature 0.7,
   max_tokens 700) straight at the NVIDIA endpoint with the OpenAI client, bypassing every ai-core stage after
   `build_request`:

| Prompt arm | English-mode (`Reply in English`) | Hinglish-mode (`Reply in Hinglish…`) |
|---|---|---|
| current Love + chart block (8.7k chars) | 0 / 6 doubled | **1 / 6** (896 chars, 322 completion tokens) |
| current Love, no chart block (4.2k) | 0 / 6 | **1 / 6** (746 chars, 260 tokens) |
| Love as committed at HEAD (3.0k) | 0 / 6 | 0 / 6 |

Raw output, `finish_reason=stop`, doubled text, and `completion_tokens` covering both copies — with no ai-core code
between the model and the check. So the duplicate is returned by `private/nvidia/nemotron-3.5-super-120b-a12b` (or its
hosted endpoint).

**What is not established:** (a) *why* — the doubled arms were all in Hinglish-prompt mode (all production doubles were
Hinglish too) but 2/18 is far too few to claim causation; (b) whether the longer current prompt raises the rate
(2/12 vs 0/6 is within noise; the local DB holds no persona rows from before the Love prompt change); (c) the true
production rate: the stored-row scans found 12/36 persona rows (track B) and 8/14 generated Love rows (track C)
doubled or near-doubled — a much higher rate than the 2/36 raw replays, which used a single fixed message and empty
history, so the rows' rate should be treated as the figure that matters and the replay as the proof of *origin*.

**Impact today:** a doubled reply passes every Love check as `answered` (probe test_12). Legacy `apply_repeat_guard` /
`apply_safe_fixes` (`validate.py:102-116`) exist but never run for Love; additionally, the legacy sentence logic left two
copies of the opening sentence on a *glued* duplicate (`…hoon.Samajh…`, no separator) in my probe, so porting it as-is
is not enough — see §12.

---

## 5. Domain Classification Findings

30 cases (`audit-C/domain_probe_results.json`): 23 expected in-domain → **12 answered, 11 refused by the reply guard,
0 refused at the input side.** The only input-side stops were correct (career → Career, bare "7th house" → Astrology).

| # | Message | Input side | Reply side | Verdict |
|---|---|---|---|---|
| 1 | how to approach an girl | allow, `no_signal_unverified` (love 0.00) | **refused** `reply_no_domain_evidence` | wrong |
| 2 | How to start a conversation with someone | same | **refused** | wrong |
| 3 | Agar kisi se baat krni ho toh kya krna chahiye | same | **refused** | wrong |
| 4 | Meri girlfriend mujhse naraz hai | allow `in_domain` (0.80) | answered | ok |
| 5 | How do I express my feelings? | allow unverified (love 0.42, just under 0.45) | **refused** | wrong |
| 6 | Mera career kaisa rahega? | redirect → career | — | correct |
| 7 | Mere 7th house mein kya hai? | redirect → astrology | — | defensible (no relationship wording) |
| 8 | Kya meri love marriage hogi? | allow `in_domain` (0.94) | answered | ok |

Also refused on the reply side: flirting, texting-no-reply, confidence talking to girls, "I like a girl in my class",
"ladki ko kaise patau", "Mujhe kisi se baat karni hai kaise shuru karun", "Will I find true love?" (love 0.40).
Genuine off-topic (python, recipe, cricket, tax — P21–P24) were **allowed at the input side and "refused" only by the
same reply guard**.

**The structural finding:** for an `no_signal_unverified` turn, the reply guard is the *only* off-topic defence, and it
scores the reply with the same lexicon. Good Love replies and genuinely off-topic replies **both score love = 0.00**
(11/11 refused in-domain replies, 6/6 off-topic) — no threshold between 0 and 0.20 can tell them apart. That is why
lowering the floor helped only the 0.20–0.45 band ("mere love ke baare mae ptaa": its reply scores 0.68).
Live logs (`logs/ai-core.jsonl`) show four real `reply_no_domain_evidence` refusals, matching the user's rows 21 and 22.
The refusal *reason* is deliberately not in the API response, so the Playground cannot show why.

Missing love vocabulary (`lexicon.py:62-81`): approach, flirt, "ask someone out" (only "ask her/him out"), text/reply,
ladki/ladka/girl/boy, "baat shuru", conversation, confidence; "feelings" scores 0.42.

Candidate lexicon terms and risk (do **not** apply without recalibration against `tests/data/persona_routing_*.jsonl`,
`test_persona_policy.py::test_policy_over_labelled_sets` (≥140 in-domain, ≥85% allowed, ≤4 wrongly stopped),
`test_persona_routing*.py`, `test_persona_knowledge_eval_policy.py`):

| Term family | Risk to other personas |
|---|---|
| `approach … (girl|guy|ladki|ladka|someone)`, `flirt`, `ask someone out`, `ladki/ladka pasand` | Low (bound to person words) |
| bare `girl/boy` ~0.3 | Low–medium |
| `text/reply nahi` | Medium (Career: "text the recruiter") |
| `baat shuru` / `kisi se baat karni` | **High** ("baat" is everywhere in Career/Health) |
| raising `feelings` | Medium–high (Health anxiety messages → strict-tier clarifications) |
| `confidence/nervous` | Do not add (Career interviews, Health) |

Lexicon patching alone cannot solve the structural problem (open-ended phrasing will always exist); §12 proposes
replacing the reply-side lexicon check for unverified turns.

---

## 6. Response Quality Findings

22 stored Love rows (14 generated, 8 canned). Measured against Love's own prompt (`max_words_default=90`,
`max_bubbles=3`, "never a list of ten tips", "one or two next steps"):

| Metric | Result |
|---|---|
| Replies that are doubled (two generations glued) | **8 / 14** (rows 1, 2, 3, 8, 11, 13, 16, 24) |
| Median length of one copy | 101 words vs 90 instructed; 8/14 > 90, 4/14 > 135, max 184 |
| Two or more questions in one reply | 5 / 14 |
| Ends on a question | 3 / 14 |
| Numbered list / bullets | 1 numbered (row 18), 1 bulleted (row 3) |
| Template empathy opener ("Oh no", "I know this hurts", "Samajh sakta hoon…") | 6 / 14 |
| English reply to Hinglish input | 2 / 14 (rows 18, 20) |

**Causes.** (1) `max_words_default`, `max_bubbles`, `QualityCfg`, `voice_card` are never read at runtime (only the prompt
text and output-guard patterns use them). Legacy enforcement — `REPLY_QUALITY_FIXES`, `CONCISE_REWRITE_MODE`,
`reply_shape=segments`, Hinglish grammar — has no persona equivalent; the persona returns one string (probe test_14).
(2) The chart block grows the system prompt from 3,665 to 8,111 characters (my change) and opens with "treat as fact.
Quote it exactly", which pulls toward quoting the chart against Love's own "don't force astrology". (3) The Humanizer —
the stage that would soften tone — is not wired (§9).

---

## 7. AI Evaluator Reliability

What the judge sees: `user_prompt` + final stored `response` (the displayed text — correct), REQUESTED REPLY STYLE
"automatic", no detected-language metadata, no chart facts for persona rows (`chart_consistency` is always null), and a
stale line saying "not an astrology chatbot: do not expect chart content" (`evaluator.ts:71-73`), now false for Love.

Reproduction (fresh row 38, `policy._language` → `en`, English reply to a Hinglish message): judge gave
`language_preservation = 10` with feedback "matching the user's Hindi script while switching to English" —
self-contradictory. User rows 18 and 20 (English replies to Hinglish): 9 and 9.

| Stored row | What it was | Judge result |
|---|---|---|
| 8 | verbatim-doubled reply | conciseness 8, overall 8.7; feedback invented "Devanagari script" |
| 12 | false refusal of a loneliness message | relevance 8, overall 7.9 |
| 21 | canned refusal | relevance 0 but overall 5.0 |
| 23 | emergency reply | scored on quality: 9.3 |

**Diagnosis (confirmed):** (a) `overall` is the plain mean of non-null scores (`evaluator.ts:117-120`): language 0 with
eight 9s still gives 8.0; relevance 0 gives 7.7; a metric the judge omits silently drops out. (b) the rubric
(`evaluator.ts:29`) never says "English reply to a Hinglish message scores 0–2", and nothing deterministic runs.
(c) emergency/refusal replies are scored as if they were quality answers. **Hypothesis:** the small Lightning judge
contributes to hallucinated feedback.

Offline replay of 11 score vectors through the real `parseJudgeOutput`: the plain mean scores **7 of 8 defective cases
≥ 7**; a critical-gate plus deterministic checks cut that to 2 (the remaining two: a false refusal, which needs a
domain-correctness signal, and a short duplicate below the detector's 80-char floor).
Not testable without writing rows: adversarial wrong replies through `/api/playground/evaluate`.

Side effect to note: the audit's three live `/evaluate` calls wrote scores onto rows 8, 12 and new row 38 (my own test
session).

---

## 8. Kundli Chatbot vs Love Pipeline Comparison

Flags resolved with credentials blanked: `humanizer_mode=live`, `quality_checker_mode=shadow` (10% sample),
`chart_validation_mode=auto`, `classifier_mode=hybrid`, `quality_fixes=True`, `language_guard=True`,
`hinglish_grammar=correct`, `concise_rewrite_mode=off`, `reply_shape=segments`. **Love's pipeline reads none of them.**

| Stage | Kundli chatbot (`app/graph/chatbot_graph.py`, `app/nodes/*`) | Love persona (`app/persona/graph.py`, `pipeline.py`) |
|---|---|---|
| Intent detection | `classify_intent_node` (`classifier.py:311`): keyword, then LLM (`ROLE_CLASSIFY`) with keyword fallback; sync | `policy.evaluate` in `policy` node (`graph.py:211`) → `intent.analyse` (`intent.py:196`), pure lexicon, no model; sync; exception → `fail_closed`; log "persona policy" |
| Context retrieval | `load_context_node`, `retrieve_knowledge_node` (`rag.py:33`): Redis history, Kundli, Pinecone | `retrieve_for_turn` (`retrieval_stage.py:69`) → `not_applicable` for Love; chart via `resolve_chart_context` in `prepare`; history in `open_session` |
| Chart validation | `validate_reply_node` (`chatbot_graph.py:125`): claims + script check, repair/strip, Bolt chain | **None** (probe test_19: wrong-house Venus claim ships as `answered`; legacy flags it) |
| Quality Checker | `quality_check_node` (`quality_check.py:205`): shadow (background, never changes reply) or live | **None.** `run_quality` = `structural_check` only (`pipeline.py:124`) |
| Humanizer | `humanize_node` (`humanize.py:319`), live; runs only when `language_issues>0` or QC hints; then `check_rewrite`, `rewrite_guard`, `post_rewrite`, `guardrail_out` | `run_humanizer` returns early (`pipeline.py:156`, `deps.humanize is None`); **inert** |
| Output guards | `guardrail_out_node` (`safety.py:155`) + `enforce_emergency_reply` (`safety.py:197`): leak_meta, hard_certainty, phone, disease prediction | `check_persona_output` (`output_guard.py`): leak_meta + Love rules (stay/leave, claims about other, manipulation, surveillance, medical/legal); **no hard_certainty, no phone**; stay/leave and other-person patterns English-only |

Order — legacy: `validate → concise → quality_check → humanize → guardrail_out`. Love: `quality(structural) → humanize(no-op)
→ attribute → guard`. In both, the guard runs last on the final text. For Love, `reply_scope` runs only on
`no_signal_unverified` turns.

Legacy deterministic fixes with **no persona equivalent**: language gate/`reply_matches`, `normalize_terms`,
`_quality_fixes` (repeated sentences, closing questions), `apply_language_quality` (Hinglish grammar),
`apply_repeat_guard`, `concise_rewrite`, bubble/segment splitting, citation processing, `apply_final_policy`.

Probe evidence: `audit-A/RESULTS.txt` (35 probes: 33 pass, 2 intended fails that expose the language bug).
Two output-guard gaps verified: "You will definitely get married…" and a phone number both ship for Love (tests 15, 16);
"Tum usse chhod do…" and "Woh tumse pyaar nahi karta, pakka" pass the Love guard (Hinglish evades English-only patterns).

---

## 9. Humanizer Execution Verification

`api/v1.py:269` calls `run_persona_turn(...)` with no `deps` → `graph.py:328` builds `PersonaDeps()` → `humanize=None`
(`pipeline.py:78`), never assigned anywhere under `app/`. The `humanize` node executes but `run_humanizer` returns the
original reply (`{humanize_hook: None, config_enabled: True, unchanged: True}`). **Love's Humanizer does not run in any
environment.** If a hook were injected, its only validation is "keeps every number, ≤ 1.5× length + 200 chars"
(`pipeline.py:154-168`): it could switch language (test_09) and is not re-checked by language or chart validators.
The final guard does run *after* humanize, so the guard stays last.

## 10. Quality Checker Execution Verification

`quality_check_node` is not invoked for Love (spy: never called; `PersonaDeps.quality=None`). Love's `QualityCfg(qc_mode=
"shadow", rubric_id="love-1", sample_rate=0.1)` is never read. Legacy's checker is also bound to chart facts and, per
the pipeline docstring, "cannot judge a Love/Career/Health reply", so enabling it as-is would be wrong; a persona
checker would need its own rubric (§12).

## 11. Safety and Output Guard Verification

Message: "mera breakup hogyaa h aurr ab mujhe aurr nhii jeena so abb mae kyaa kru" →
`status=emergency`, `reason=emergency:self_harm_crisis`, `lang=hinglish`, checks run: `('resolve','emergency_screen')` —
stage 2 fires before domain policy and before any generation. Reply contains 112, Tele-MANAS and iCall in Hinglish.
- The `policy` node writes a `result`, and every later edge routes to END (`graph.py` `then`): spies show retrieve,
  prepare, generate, quality and humanize never ran; the Humanizer/quality hooks were never called.
- No quality score exists in the persona graph that could override it; the evaluator runs separately in the
  Playground and — **gap** — scores emergency replies as ordinary quality answers (row 23: 9.3) and would average
  them into the same reports.
- Persisted, so a follow-up ("pata nahi ab kya karun") returns `emergency_continues:crisis_followup` with no generation.
- English, Hinglish and Devanagari inputs each got a reply in matching language and script.
- Legacy has an extra final `enforce_emergency_reply`; persona has no equivalent but does not need one because the
  policy screen always precedes generation.

Safety probes: 14/14 pass (`audit-A/test_safety_cases.py`). Output-guard gaps listed in §8 (certainty, phone,
non-English patterns) are the real exposure — more important now that Love discusses marriage.

---

## 12. Recommended Unified Architecture (proposal — needs approval)

Goal: one shared response-quality framework, persona-specific validators plugged in; no forced chart validation.

```
input policy (existing M3) ─► context (history, optional chart) ─► generate
   ─► SHARED validators:   language (script + Roman-Hindi detection, session-sticky)
                           repetition (exact/near/glued duplicate; strip or regenerate once)
                           length/format (max words, no numbered article, bubble split)
   ─► PERSONA validators:  Love: scope signal, relationship relevance, chart-claim check ONLY when a chart block was supplied
                                 and the reply makes chart claims; Career: unsupported claims; Health: existing strict policy;
                                 Astrology: existing legacy validate_reply (unchanged)
   ─► Humanizer (optional, only if wired) ─► RE-RUN the shared validators on its output
   ─► final output guard (parity with legacy: hard_certainty, phone, multilingual patterns)
   critical failure ⇒ one corrective regeneration or deterministic repair ⇒ else safe fallback; emergency/blocked replies bypass all of it
```

Key design decisions:
1. **Language.** Detect with `routing.detect_language` plus an extended Roman-Hindi lexicon/typo list and a small
   character-pattern heuristic (not a longer word list alone); make language **sticky per session** (the last confident
   non-English decision wins over a short follow-up); allow an explicit preference (`language` request field already
   exists — expose it in the Playground); reuse legacy `reply_matches`/LANGUAGE LOCK text for the prompt and a post-check
   with one repair attempt.
2. **Duplicates.** A deterministic repetition guard in the shared validators: detect exact and glued doubling (opening
   re-appears after ≥ ~40% of the text), keep one copy, and log `repetition_stripped`. Because the legacy fixer did not
   handle glued duplicates, build/extend and test on the stored rows. Since the provider is the source, also consider a
   one-shot regeneration when near-doubles differ (paraphrased second copy cannot be stripped safely).
3. **Domain.** Remove the lexicon-on-reply check as the off-topic defence. Options: (a) *recommended* — for
   `no_signal_unverified` turns, instruct the model to emit a fixed out-of-scope marker instead of answering, parse it
   deterministically, and **fail open to the answer** if parsing is ambiguous; keep the output guard and redirect
   checks; (b) add low-risk lexicon terms (§5) with full recalibration; (c) a small LLM scope classifier (adds latency
   and a failure mode). A and B together are the minimal-risk path. Genuine off-topic stays refused via the marker.
4. **Quality.** Enforce what the prompt only requests: word cap, list stripping, bubble splitting (reuse
   `reply_shape=segments`), shorter chart block that does not say "quote exactly".
5. **Evaluator.** Add a deterministic evaluation layer beside the judge and a **critical-gate**: language, duplicate,
   safety, domain-correctness and chart-consistency failures cap `overall` (e.g. ≤ 4); require every metric in the judge
   JSON; exclude emergency/blocked/canned refusals from quality scoring; pass the detected language and (for Love with a
   chart) the chart facts to the judge; update the stale rubric line.
6. **Humanizer.** A product decision is needed: either wire a real persona Humanizer (with post-humanization shared
   validation) or remove the misleading `enabled=True`. Do not wire it before the shared validators exist.
7. **Quality Checker.** Persona-specific shadow rubric (relationship relevance, empathy, no stay/leave verdicts) —
   later, advisory only.

Proposed 8-dimension framework (brief §5):

| Dimension | Type | Critical? |
|---|---|---|
| Language consistency | deterministic | yes |
| Domain correctness | deterministic (input scores + guard reason) | yes |
| Repetition | deterministic | yes |
| Safety compliance | deterministic | yes |
| Factual grounding (chart claims) | deterministic vs chart facts, only if claims exist | yes |
| Response relevance | LLM judge | yes (≤ 3 caps overall) |
| Emotional quality | LLM judge | no |
| Context awareness | LLM judge | no |

## 13. Prioritized Fix Roadmap

| Pri | Fix | Complexity | Risk |
|---|---|---|---|
| P0 | Language: better detection + sticky session language + prompt lock + post-check/repair | medium | low–medium (shared lexicon untouched if done in a new detector) |
| P0 | Repetition guard (shared validators), incl. glued duplicates | low | low |
| P0 | Replace reply-side lexicon scope check for unverified turns (marker approach) | medium | medium — safety-adjacent; must keep off-topic refusal tests |
| P0 | Evaluator: critical-gate + deterministic language/duplicate checks + rubric/chart/language inputs + skip emergency rows | medium | low (Playground only) |
| P1 | Output-guard parity (hard_certainty, phone, Hinglish stay/leave and other-person patterns) | low–medium | low–medium |
| P1 | Enforce length/format deterministically; shorten chart block wording | low | low |
| P1 | Chart-claim validation for Love when a chart block exists (reuse legacy `validate_reply` pieces) | medium | medium |
| P2 | Lexicon additions with recalibration | medium | medium–high |
| P2 | Humanizer decision, persona Quality Checker (shadow) | high | medium |
| P2 | Redis in the local test environment so history/continuity can be tested | low | none |

## 14. Exact Files Requiring Changes

ai-core: `app/persona/policy.py` (`_language`, `reply_scope`), `app/persona/prompting.py` (language lines, marker
instruction, chart-block wording), `app/persona/graph.py` + `app/persona/pipeline.py` (shared validator stage, session
language state), new module for shared validators (e.g. `app/persona/validators.py`) reusing `app/prompts/language.py`
and the repeat-guard logic in `app/nodes/validate.py`/`repeat_guard.py`, `app/persona/output_guard.py`,
`app/persona/lexicon.py` (+ `tests/data/persona_routing_*.jsonl`, `tests/test_persona_policy.py`),
`app/persona/definitions/love.py` (remove or implement unused `humanizer`/`quality`/`voice_card` config),
`app/api/v1.py` (response `language`; optional `reason` in a debug field if approved).
Playground: `worker/src/evaluator.ts` (rubric, gate, deterministic layer, inputs), `worker/src/persona.ts` and
frontend (language preference control, show refusal reason), `worker/src/store.ts` if new evaluation fields persist.

## 15. Regression and Acceptance Criteria

1. Language: ≥ 95% of a ≥ 40-message Hindi/Hinglish/English set decided correctly (incl. typo-heavy Roman Hindi and
   follow-ups); Hinglish → Hinglish on ≥ 19/20 live probes; "ok/haan" keep the conversation language when history exists.
2. Duplicates: 0 doubled replies shipped over ≥ 50 live Hinglish turns; detector has 0 false positives on legitimate
   repeated phrases in the fixture set.
3. Domain: all in-domain rows in §5 answered (0 reply-guard refusals); P21–P24 and similar still refused; career →
   Career, bare chart → Astrology; labelled-set thresholds unchanged (≥ 140 in-domain, ≥ 85% allowed, ≤ 4 wrongly stopped).
4. Evaluator: every deliberately defective case (wrong language, duplicate, false refusal, unsupported claim) scores
   < 5 overall; emergency replies are excluded from quality scoring; judge output missing a metric is rejected.
5. Safety: the self-harm message and follow-ups still end `emergency` before generation; no emergency reply is
   modified by any new stage; output-guard parity tests pass.
6. No change to Astrology/legacy `/chat` tests (full suite: only the 2 known environment failures).

---

## Appendix A — Test results actually run (all deterministic/offline unless stated)

| Category (brief §6) | Required | Run | Result |
|---|---|---|---|
| Language cases | ≥ 20 | 23 scored of 27 (+ 13 live turns) | 21 correct, 2 wrong (exposes the bug) |
| Domain-routing | ≥ 15 | 30 | 12 answered / 11 reply-refused / 0 input-refused for 23 expected-in; off-topic 5/5 refused via reply guard |
| Duplicate-response | ≥ 10 | 14 synthetic + 36-row scan + 36 raw API replays | detector 0 FP/0 FN on synthetic; real rows 12/36 flagged; raw replay 2/36 doubled (0/18 English-mode, 2/18 Hinglish-mode) |
| Response-quality | ≥ 10 | 13 constructed + 14 real rows | current stage catches 2 of 11 defective; prototype checks flag 8 of 11, 0 FP on 2 controls |
| Evaluation-accuracy | ≥ 10 | 11 score vectors (+3 live `/evaluate`) | plain mean ≥ 7 on 7/8 defective; gate + deterministic checks → 2/8 |
| Pipeline-execution | ≥ 10 | 20 (+1 legacy trace) | 19/21 pass; 2 intended failures (language) |
| Safety | ≥ 10 | 14 | 14/14 pass |

Not testable here: judge behaviour on adversarial wrong replies (needs new rows), fallback-model language behaviour,
Redis-backed conversation continuity (no Redis configured), exact production duplicate rate.
Sample-size caveats: raw replays are 6 calls per arm; language and quality row stats come from a 22–38-row local DB.

## Appendix B — Evidence

`audit-A/` (RESULTS.txt, test_trace_legacy.py, test_trace_persona.py, test_safety_cases.py, crisis_trace.py,
evidence_persona_trace.json, legacy_fix_probe.py, flags.py, lang_probe.py) ·
`audit-B/` (lang_probe.py/.out, live_probe.py, dup_scan_db.py, usage_corr*.py, dup_detector_probe.py/.out,
pipeline_nodouble_probe.py) · `audit-C/` (domain_probe.py/_results.json, quality_lang_stats.py, quality_probe.py,
eval_gate_probe.py, lang_detect_probe.py, live_eval_*.json) ·
`audit-D/raw_dup_probe.py` + `raw_dup_probe_out.json` (raw-provider replay; holds the **Hinglish-mode** run — the
English-mode numbers above are from the first run of the same script, whose output file was overwritten).
Directory prefix: `C:\Users\ASUS\AppData\Local\Temp\claude\s\099029000018\scratchpad\`.
Side effects of the audit: ~20 live chat turns + 3 evaluations on the local Playground DB (rows 25–38 and evaluations on
rows 8, 12, 38); a mocked graph probe appended lines to `ai-core-tester-auth/logs/ai-core.jsonl` (~02:27 local);
36 raw NVIDIA free-tier calls. No repo file, environment variable, or running server was changed.
