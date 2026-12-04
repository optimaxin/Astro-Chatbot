# Tradeva Phase 1 — Direct Answer Intelligence — Implementation Report

**Authorization:** Application code changes, relevant regression tests, and approved local offline
tests only. **Production authorization: NOT GRANTED** — nothing in this phase was deployed, committed,
pushed, merged, or run against a live LLM API.

---

## 1. Executive Summary

Phase 1 closes the specific, confirmed gap the complete audit identified: the Quality Checker's
`relevance` check is capped at the non-blocking `POSSIBLE_ISSUE` severity by design, so a chart-accurate
but generic, unrelated, or non-responsive reply could ship to the user unchanged. Rather than loosening
`relevance` itself (an existing test, `tests/test_quality_first.py::test_style_and_logic_checks_can_never_block_a_reply`,
pins its non-blocking behaviour on purpose, for good reason — see §2), Phase 1 adds one new,
narrowly-scoped check, **`directness`**, to the same Quality Checker call the pipeline already makes on
every eligible turn. `directness` can reach the blocking `CONFIRMED_ERROR` severity, but only for a
specific, strict failure mode: the reply gives **neither** the requested information **nor** an honest
explanation of why it is unavailable, substituting unrelated or generic content instead. An honest,
specific limitation is explicitly defined as a correct answer in every piece of this work — the system
is never asked to invent a marriage age, a name, a date, or any other unsupported detail to satisfy a
directness requirement.

**No additional mandatory LLM call was introduced anywhere.** The `directness` check rides inside the
existing Quality Checker call; its correction (when triggered) rides inside the existing, already-built
QC-correction call (`app/nodes/qc_correction.py`), which was already wired to the primary model for
chart-fact corrections. The only addition to what is sent to the model is one extra line of prompt
text (the expected-answer hint) and an extended system-prompt instruction — not a new round trip.

---

## 2. Root Cause Confirmed (Stage A)

Traced end to end, confirmed against the current source (not assumed from prior documentation):

1. **Where relevance is calculated**: `app/prompts/roles/quality_checker.py`'s `QUALITY_SYSTEM_PROMPT`
   asks the Quality Checker model to judge `relevance` ("it answers what the user asked...") as one of
   its (now eleven) checks, as part of the single Quality Checker LLM call (`app/nodes/quality_check.py::evaluate`).
2. **How `POSSIBLE_ISSUE` is interpreted**: `MAX_SEVERITY["relevance"] = "POSSIBLE_ISSUE"` (pre-existing,
   unchanged) means `verify_issues()` caps any `relevance` finding at `POSSIBLE_ISSUE` **before** it is
   even returned to the caller, however confidently the checker model reported it. `quality_check.py::_live()`
   treats `PASS`, `STYLE_ISSUE`, `POSSIBLE_ISSUE`, and `UNSUPPORTED_CLAIM` identically: `"nothing is
   verified wrong, so the reply is not touched"` (code comment, unchanged) — only `CONFIRMED_ERROR`
   reaches `run_correction()`.
3. **Which responses bypass the Quality Checker entirely**: `skip_reason()` (`quality_check.py:69-89`,
   unchanged) — mode off / not configured / generation failed or empty / not model-generated (safe
   fallback, notice, gate) / intent in `{smalltalk, off_topic, clarification, safety_gated}` or a
   simple non-direct question / checker would be grading its own output. In `shadow` mode, only a
   sampled subset is evaluated and the verdict never changes the reply regardless of severity.
4. **How an irrelevant response reaches final delivery**: `generate` → `validate_reply` (checks only
   chart-fact correctness, never genericness) → `concise_rewrite` → `quality_check` (relevance capped
   non-blocking) → `humanize` (wording only, same non-scope) → `guardrail_out`/`evaluate_response`
   (sampled, analytics only, never gates) → delivered as-is.
5. **Does intent classification expose enough to evaluate the answer?** `app/nodes/classifier.py`
   exposes topic-level `intent`/`confidence`/`is_follow_up`/`routing` — not what specific sub-question is
   being asked. `app/prompts/answer_depth.py` (`classify_depth`, `is_direct_question`, `is_fact_lookup`)
   and `app/prompts/builder.py` (`_LIFE_FACT`, `_BEYOND_CHART`) **already provide** finer-grained,
   reusable, deterministic signal about what kind of answer a question calls for, without any new
   classification step.
6. **Can the existing QC model support relevance enforcement without a new LLM call?** Yes — confirmed
   and acted on: the Quality Checker already runs on every eligible turn (when `quality_checker_mode`
   is `live`, the current default) and is already asked to judge relevance-adjacent qualities; the
   missing piece was a severity ceiling and sufficiently precise instructions, not a missing
   capability requiring a new model call.

**Design decision and trade-off, stated explicitly (as the brief invites when the existing architecture
cannot safely be changed in place):** `relevance` itself is left untouched. A new check, `directness`,
was added instead, with its own strict verification and prompt guidance. This is deliberately more
conservative than loosening `relevance`'s cap — it accepts that some genuinely irrelevant replies that
are hard to pin to one quotable sentence may still only be caught at the softer `relevance`/`POSSIBLE_ISSUE`
level, in exchange for a much lower risk of false positives rejecting a good-faith answer. This
trade-off is not independently validated by a live model run in this phase (see §9, Known Limitations).

---

## 3. Files Modified

| File | Change |
|---|---|
| `app/prompts/expected_answer.py` | **New.** Stage B's expected-answer contract — pure functions composed entirely from existing `answer_depth`/`builder` signals. No new LLM call. |
| `app/prompts/roles/quality_checker.py` | Added the `directness` check (`CHECKS`, `MAX_SEVERITY`, `DIRECTNESS_CHECKS`), extended `QUALITY_SYSTEM_PROMPT` with explicit directness guidance (both directions: when to flag, when not to), added `expected_answer_hint` to `quality_messages()` (optional, backward compatible), bumped `QUALITY_PROMPT_VERSION` to `quality-checker-3.1`. |
| `app/nodes/quality_check.py` | `evaluate()` gained an `intent` parameter (threaded from `quality_check_node()`'s existing state) and now builds the expected-answer hint via `app.prompts.expected_answer.hint_line` and passes it into the same, single Quality Checker call. |
| `app/nodes/qc_correction.py` | `issue_lines()` now describes a `directness` issue without phrasing it as a chart contradiction; `correction_messages()` gained a `directness: bool` flag that conditionally appends `DIRECTNESS_CORRECTION_ADDENDUM` to the correction prompt; `run_correction()` computes the flag from the confirmed issues. Bumped `CORRECTION_PROMPT_VERSION` to `qc-correction-2.1`. The underlying correction call, its timeout, its one-attempt bound, and its deterministic post-rewrite validation (`rewrite_guard`/`post_rewrite`, both untouched) are unchanged. |
| `app/evaluation/response_quality.py` | Extended the deterministic `_FILLER` regex to catch the three confirmed-recurring generic phrases ("Balance rakhna zaroori hai", "career aur responsibilities par focus kar...", "Partner ... success ke saath aayega"), per audit finding I-07. Measured, not auto-removed — unchanged philosophy from the rest of the module. |
| `app/prompts/followup.py` | `apply_followup()` now also skips adding the hard-coded fallback follow-up question when the answer itself already contains a detected filler phrase — a generic non-answer must not be made to look "complete" by appending an engaging question. |
| `app/prompts/builder.py` | One additive sentence in `BASE_SYSTEM_PROMPT`'s "WHAT A GOOD ANSWER CONTAINS" section, naming the honest-limitation-over-generic-substitute rule explicitly. Bumped `PROMPT_VERSION` to `kundli-chat-2.7`. |
| `tests/test_primary_prompt.py` | One assertion updated to the new, intentional `PROMPT_VERSION` string (the only existing test that pinned the old value). |
| `tests/test_direct_answer_relevance.py` | **New.** 29 regression tests covering Stages B, C, D and the mandatory Stage G cases/negative controls (§6). |

No other file was modified. No `.env`, configuration, dependency, database, Redis, or Pinecone change
was made. No LLM provider, model ID, or pricing configuration was changed.

---

## 4. Architecture Changes

None to the graph itself. `app/graph/chatbot_graph.py` is unmodified — the node order, edges, and
routing are exactly as the complete audit documented them. The Quality Checker node
(`quality_check_node`) and the correction node's logic (`run_correction`) are exercised through the
same call sites as before; only their internal prompt content and one new, narrowly-scoped check are
new. This was a deliberate scope choice (Phase 1's explicit "targeted improvement, not a chatbot
rebuild" framing) and the smallest change that closes the confirmed gap.

---

## 5. New Relevance/Directness Behaviour

- **`directness`** (new check, `MAX_SEVERITY = CONFIRMED_ERROR`): reported only when the reply gives
  neither the requested information nor an honest, specific explanation of unavailability — it
  substitutes unrelated or generic content instead. Requires a verified quote (the exact generic/
  unrelated sentence), exactly like every other check's verification discipline — a hallucinated quote
  cannot block a reply (`tests/test_direct_answer_relevance.py::test_a_directness_error_quoting_words_not_in_the_reply_is_only_a_possible_issue`).
- **`relevance`** (pre-existing): unchanged. Still capped at `POSSIBLE_ISSUE`, still recorded, never
  blocking. Verified by regression test as an explicit negative control (§6).
- **Expected-answer contract** (`app/prompts/expected_answer.py`): a pure, deterministic classification
  of the question into one of `fact_lookup` / `life_fact` / `beyond_chart` / `direct` / `open`, reused
  entirely from `answer_depth`/`builder`'s existing detectors. Every category explicitly allows an
  honest limitation as a correct answer (`allows_honest_limitation` is always `True`). Folded into the
  Quality Checker's existing call as one line of context (`EXPECTED ANSWER FOR THIS QUESTION: ...`),
  never as a separate classification call.

The five response categories the brief asked Phase 1 to distinguish map onto this as follows:

| Category | Handling |
|---|---|
| A. Relevant, complete answer | `directness` not reported; ships as before |
| B. Relevant answer honestly explaining a limitation | `directness` explicitly instructed NOT to be reported here; ships as before |
| C. Partially relevant, misses the main ask | Depends on whether the checker can quote a specific substituted sentence — if it can, `directness` fires and triggers correction; if the miss is diffuse rather than quotable, it is **not** caught by this Phase (documented limitation, §9) |
| D. Generic or unrelated answer | `directness` fires if a specific generic/unrelated sentence is quotable (the exact pattern from Case A) |
| E. Unsupported claims | Unchanged — handled by the pre-existing, untouched `kundli_accuracy`/`hallucination` checks and the deterministic chart-claim validator |

---

## 6. Quality Checker Changes

See §2 and §3. Concretely: one new check, one new severity-capped entry, one extended system prompt
(with an explicit worked example of a directness `CONFIRMED_ERROR`), and one new optional input line
(the expected-answer hint). The checker's model (`nvidia/nemotron-3-ultra-550b-a55b`, confirmed
unchanged — see §9's model-configuration confirmation), its independence guarantee (it still cannot
grade its own output), its timeout, and its shadow/live mode semantics are all unchanged.

---

## 7. Prompt Changes

- `app/prompts/roles/quality_checker.py::QUALITY_SYSTEM_PROMPT`: see §2/§6.
- `app/prompts/builder.py::BASE_SYSTEM_PROMPT`: one additive sentence (quoted in §3) reinforcing that an
  honest limitation is the correct answer when a specific one isn't supported — the same message the
  Quality Checker's new `directness` guidance states, so the primary model and the checker that reviews
  it are now pointed at the same standard. `answer_depth.py` and `followup.py`'s existing per-turn
  instructions (already quite mature — e.g. `turn_length_note`'s "the direct answer first" instruction
  for direct questions) were read in full during Stage A and were **not** modified: they already encode
  much of what Phase 1 needed and touching them carried more regression risk than value for this scope.
- `app/nodes/qc_correction.py::DIRECTNESS_CORRECTION_ADDENDUM`: a new, conditionally-appended
  instruction block for the correction model, used only when a confirmed `directness` issue is present.

---

## 8. Genericness/Filler Changes (Stage D)

- Searched for the four reported boilerplate phrases: confirmed one (`"Kya aap compatibility ya shaadi
  ki timing bhi jaanna chahenge?"`) is the literal hard-coded fallback in
  `app/prompts/followup.py::_FALLBACK_QUESTIONS["love"]["hinglish"]`, used only by `fallback_followup()`
  when the model did not itself produce a follow-up for a "love"-intent reply, and already gated by
  `is_good_followup()`/`offers_what_was_said()` (rejects it if its topic already overlaps ≥60% with what
  the answer/question/previous turn already covered). This mechanism was **not** found to be unsafely
  rigid on inspection — it already avoids re-offering covered ground. The targeted, lower-risk fix
  applied instead: `apply_followup()` now also refuses to append ANY fallback follow-up (this one
  included) onto a reply that already contains a detected generic-filler phrase, so a bad answer is
  never made to look complete by a bolted-on engaging question (brief Stage D requirement #6).
- The other three phrases were confirmed **not** present anywhere in prompt/template source — they are
  undetected, model-produced generic content that the primary prompt already instructs against. Fixed
  by extending the deterministic `_FILLER` regex in `app/evaluation/response_quality.py` to recognize
  them (measured, not silently removed — same philosophy as the rest of that module, since removing
  text could take real content with it).
- Genericness detection was **not** reduced to "ban this fixed list of phrases" as the sole mechanism —
  the new `directness` Quality Checker check judges content against the question and the
  expected-answer contract, not against a literal phrase blocklist, so a different but equally generic
  substitution the regex doesn't happen to match can still be caught by the model-based check. The
  regex list is a deterministic, low-cost supplementary signal (and a direct, literal answer to "was
  this specific reported phrase fixed"), not the primary enforcement mechanism.

---

## 9. Fail-Safe Behaviour

Unchanged and explicitly re-verified (not merely asserted):
- A `directness` correction attempt that fails every deterministic check (`rewrite_guard.compare_rewrite`
  / `post_rewrite.rewrite_problem`, both untouched) falls back to `strip_confirmed` (remove the quoted
  generic/unrelated sentence, if what remains is still a real answer) and, failing that, to the
  pre-existing localized safe-fallback message — the exact same fallback chain chart-fact corrections
  already used, now exercised by a directness correction in `tests/test_direct_answer_relevance.py`.
- The correction model can only draw on facts **already present** in the Kundli facts block or already
  named in the original reply; `rewrite_guard`'s existing `planet_added`/`dasha_added` checks (unchanged)
  will reject a correction that tries to introduce an unverified new chart fact to "sound more direct" —
  confirmed directly while building the regression tests (an earlier draft test case that cited the
  wrong Mahadasha lord for its fixture was correctly rejected by this exact guard before the test was
  fixed to cite the real one).
- Every new/changed code path degrades to "skip"/"keep original" on any exception, consistent with the
  rest of the pipeline's advisory-role philosophy — no new code here can fail a turn.
- No mandatory LLM call was added (§1). Primary/fallback model IDs, timeouts, retries, and circuit-
  breaker behaviour (`app/llm/reliability.py`, `app/config/settings.py`) are unchanged — re-confirmed by
  reading them again in Stage A rather than trusting the Phase 0 report. Model configuration after
  implementation remains exactly: primary `nvidia/nemotron-3.5-super-vl-120b-a12b`, fallback
  `nvidia/nemotron-3.5-bolt-e4b`, Quality Checker `nvidia/nemotron-3-ultra-550b-a55b`, Humanizer
  `nvidia/nemotron-3.5-lightning-30b-a3b` by default (Anthropic opt-in path unchanged and still disabled
  everywhere).

---

## 10. Known Limitations

See `PHASE1_LIMITATIONS.md` for the full, itemized list. In summary: the `directness` check's actual
precision/recall (does it correctly distinguish category B from category D in practice, at the rate the
brief cares about) has **not** been validated against a live model — this phase is architecture and
guard-rail work, verified with scripted fake-model tests, not a live-traffic or human-rated evaluation.
The expected-answer contract's `describe()` sometimes classifies a request with no "?" and no
recognized question-word (e.g. "Meri gf ka naam btaa.") as `"open"` rather than `"direct"`, because it
reuses `answer_depth.is_direct_question`'s existing heuristic as-is rather than extending it — this
does not block correct behaviour (the `"open"` hint still permits and does not penalize an honest
limitation) but is a known, documented under-classification. Category C (partially relevant, main ask
missed but diffusely rather than quotably) is not reliably caught by this phase's quote-verified
`directness` mechanism — closing that would need either a looser quote requirement (raising false-
positive risk) or a different mechanism, and was judged out of this phase's bounded scope.
