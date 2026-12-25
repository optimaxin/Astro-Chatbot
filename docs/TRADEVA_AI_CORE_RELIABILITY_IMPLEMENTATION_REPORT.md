# Tradeva AI Core — Reliability Implementation Report (P0 + P1)

Date: 2026-12-25. Implements the approved P0 and P1 items from `TRADEVA_LOVE_PERSONA_RELIABILITY_AUDIT.md`.
**Nothing is committed, pushed, merged or deployed.** Both worktrees keep every earlier uncommitted change.

| Repo | Branch | HEAD (unchanged) | State |
|---|---|---|---|
| ai-core-tester-auth | `feat/playground-tester-auth-eval` | `76a64bc8d312` | uncommitted: Love kundli-context work + this work |
| playground | `playground` | `fa77d5dbf150` | uncommitted: birth wiring, evaluator model + this work |

Full diffs (tracked + new files): `scratchpad/ai-core-reliability.patch` (2,727 lines) and
`scratchpad/playground-reliability.patch` (1,708 lines), both reproducible with `git diff` plus the new files below.
Scratchpad = `C:\Users\ASUS\AppData\Local\Temp\claude\s\099029000018\scratchpad\`.

---

## 1. Summary

| Approved item | Status | Evidence |
|---|---|---|
| P0.1 Language: detection, sticky, explicit preference, prompt lock, post-generation check | **Done** | §5, §6 |
| P0.2 Shared repetition detection (exact, near, glued) | **Done** | 13/13 real doubles caught, 0/24 false flags; 0 shipped in 50 live turns |
| P0.3 Out-of-scope marker replaces the reply-side lexicon check, fail-open | **Done** | 23/23 in-domain answered, 9/9 off-topic refused, live |
| P0.4 Playground evaluator: deterministic checks, critical gate, language metadata, duplicates, emergency exclusion | **Done** | live judge: 4/4 defective capped at 4; emergency excluded |
| P1 Output guard parity (certainty, phone, Hindi/Hinglish stay-or-leave) | **Done** (Love) | 13 blocked / 8 allowed cases pass |
| P1 Deterministic length and format enforcement | **Done** (Love, opt-in) | lists 5→0, >135 words 10→1 on real replies |
| P1 Love chart-claim validation | **Done** | 41/41 live claims verified, 3 contradicted claims stripped in flight |
| Humanizer: do not wire; remove misleading flag | **Done** | `LOVE.humanizer.enabled = False`; rewrites are re-validated for the future |

Acceptance criteria you set:

| Criterion | Result |
|---|---|
| ≥ 95% language detection on the expanded set | **98.2%** (55/56); **30/30** on a held-out set written blind (old detector 28/30; it was 4 wrong of 51 on the expanded set) |
| ≥ 19/20 live Hinglish responses in Hinglish | **47/48** generated replies (97.9%) in the final run; 46/47 in the first |
| Zero duplicates across 50 live Hinglish turns | **0 shipped** (final run 0/50; first run 0/50; 0 of 192 answered replies over all live runs on the final code). The provider still doubled 9 of ~95 model calls in the final run; all were stripped |
| All in-domain dating/relationship cases answered | **23/23** (twice) |
| Genuine out-of-domain still refused | **9/9** (final run) |
| Defective evaluator cases score < 5 | **Live real judge:** English-for-Hinglish 4, doubled 4, certainty claim 4, phone number 4. **28 mocked cases** pass |
| Emergencies intercepted before generation | **3/3 live** (no model call, ~3 s end-to-end), plus 14 offline safety cases |
| Astrology and legacy `/chat` regression tests pass | **Yes:** full suite 6019 passed; only the 2 baseline failures |

---

## 2. Architecture changes

```
request → policy (resolved language, safety, domain, deterministic off-topic gate for Love)
        → retrieve → prepare (language lock · scope-marker instruction · optional chart block)
        → generate (one model call)
        → quality (structural)
        → refine   NEW ─ shared validators (app/persona/validators.py) + persona validators
        │             1 out-of-scope marker → refusal (or ignored if ambiguous: fail open)
        │             2 repetition strip (exact / glued / near)
        │             3 persona validators: Love → certain-promise strip, chart-claim check against the supplied chart
        │             4 shape rules (opt-in per persona: Love)
        │             5 language check → at most ONE repair call → else the original ships
        → humanize (still no hook; any future rewrite is re-validated by `revalidate_rewrite`, else discarded)
        → attribute → guard (output guard, LAST; no lexicon check of the reply any more) → persist
```

Emergency, blocked, refused, redirect and clarify outcomes end at the `policy` node, before generation, and never
enter `refine`, so no validator can rewrite them. The persona graph keeps no second memory system and imports nothing
from the legacy graph (the existing import-isolation tests still pass).

Decisions worth knowing:
- **Language**: `app/persona/language.py` reuses the legacy `explicit_request` detector and `reply_matches`/lock text, adds
  typo-tolerant Roman-Hindi detection, and resolves per turn: client pin > explicit request > saved preference > this
  message > earlier user messages > English. `policy.evaluate` receives the *resolved* code, so the safety copy and the
  generation language always agree. An explicit "reply in English" is saved in the persona session state.
- **Scope**: for a message the lexicon cannot place, the model is told to answer `<<OUT_OF_SCOPE>>` if it is plainly
  something else, and to answer when unsure. Genuine off-topic is also caught before any model call by the legacy
  precision-tuned off-topic rules (Love only; its "drafting" rule is exempt because drafting a message to a partner is
  Love's job). Both lexicon checks on the *reply* (floor and drift) are gone.
- **Chart validation reuses the legacy engine** (`validate_reply` over `build_chart_facts`), acts only on contradicted
  claims in sentences that address the user's own chart ("your/aapka/tumhari"), and never runs without a supplied chart.
- **Cross-repo twin**: the Playground's `evalChecks.ts` re-implements language and duplicate detection in TypeScript
  (the evaluator cannot import Python). Both sides use the same algorithm and the same 37 real-reply fixture.

---

## 3. Exact files changed

**ai-core** (`d:\TredevAstro\ai-core-tester-auth`): 12 modified, 11 new (3 of them docs).

| File | Change |
|---|---|
| `app/persona/language.py` | **new** (158 lines): resolver, detector, lock/turn-note text, `reply_in_language` |
| `app/persona/validators.py` | **new** (260): marker parse, `find_repetition`/`strip_repetition`, `enforce_shape`, `strip_promises` |
| `app/persona/persona_validators.py` | **new** (90): per-persona registry; Love: promise strip + chart-claim validation |
| `app/persona/pipeline.py` | `run_refine`, `clean_reply`, `revalidate_rewrite`, `resolve_chart_pair`; `run_final_checks` no longer scores the reply |
| `app/persona/graph.py` | `refine` node; language resolution + saved preference in `policy`; rewrite revalidation in `humanize`; `chart_context` state |
| `app/persona/prompting.py` | language lock, marker instruction, per-turn language note |
| `app/persona/policy.py` | `reply_scope` drift-only (no longer called); off-topic gate for Love; Love's hard-astrology exception (earlier work) |
| `app/persona/policy_rules.py` | Hindi/Hinglish/Devanagari stay-or-leave and claims-about-other output rules |
| `app/persona/output_guard.py` | Love-only certainty + phone rules (helpline allowlist), sentence-wide hedge exemption |
| `app/persona/schema.py` | `ResponseConstraints.enforce_shape`, `hard_word_cap_factor` (+ earlier `uses_kundli_context`) |
| `app/persona/definitions/love.py` | `humanizer.enabled=False`, `enforce_shape=True` (+ earlier prompt/capability work) |
| `app/api/v1.py`, `app/api/server.py`, `app/kundli/kundli_service.py` | earlier Love kundli-context work (unchanged by this task) |
| `tests/test_persona_language.py` | **new** (25 tests) |
| `tests/test_persona_validators.py` | **new** (44 tests) |
| `tests/test_persona_p1_guards.py` | **new** (46) |
| `tests/test_love_kundli_context.py` | **new** (earlier, 10 tests; updated for drift-only `reply_scope`) |
| `tests/data/persona_duplicate_replies.json` | **new** fixture: 13 real doubled + 24 real single replies |
| `tests/test_persona_graph.py` | updated (see §4) |
| `docs/…IMPLEMENTATION_REPORT.md`, `…RELIABILITY_AUDIT.md`, this file | docs |

**Playground** (`d:\TredevAstro\playground`): 14 modified, 4 new — `worker/src/evalChecks.ts` (new, 335),
`worker/src/evaluator.ts`, `excel.ts`, `http.ts`, `persona.ts`, `routes/tester.ts`, `models.json` (earlier evaluator-model
fix), `frontend/src/{App.tsx,api.ts,types.ts,styles.css,components/ChatPanel.tsx,components/EvaluationPanel.tsx}`, tests
`evalChecks.test.ts` (new), `evaluator.test.ts` (new), `fixtures/persona_duplicate_replies.json` (new), `persona.test.ts`,
`unit.test.ts`.

No new environment variable, dependency or migration. Sticky language and history need Redis, which persona memory already requires.

---

## 4. Existing tests I changed (each pins an intended behaviour change)

| Test | Why it changed |
|---|---|
| `test_the_persona_graph_builds_independently…` | node set now includes `refine` |
| `test_an_unverified_turn_ships_only_if_the_reply_shows…` → marker test | the reply-side lexicon floor is gone; boundary is the marker |
| `test_an_unverified_reply_owned_by_another_persona_is_refused` → "no longer judged by a lexicon" | the drift check was retired (it refused a good reply live) |
| `test_reply_scope_fails_closed` | reason string `reply_not_drifted` |
| output-order / smuggle / "never changes persona" humanizer tests | Love's Humanizer is now disabled; mechanics are tested on Career (still enabled). Added: Love's hook is never called; a language-leaving or duplicating rewrite is discarded |
| worker `persona.test.ts` (2), `unit.test.ts` (1) | exact-body tests now expect the `birth`/evaluator-model changes |

Test ids touched: 6 in ai-core `test_persona_graph.py`; none in Astrology, Career, Health or legacy test files.

---

## 5. Test results (actual)

| Suite | Result |
|---|---|
| ai-core full suite (`--ignore tests/test_benchmark_harness.py`, which needs Pillow, not in requirements) | **6019 passed, 26 skipped, 2 failed** — `test_benchmark_isolation…` and `test_chatbot_mvp::test_switching_provider…` (both fail on a clean tree: unrelated, environment). Run 3 times: 5971+3, 5972+2, 6019+2 |
| **Intermittent:** `test_data_protection::test_no_request_to_any_stage_and_no_log_line_carries_the_users_identity` | failed **once** in 3 full runs (run 1), passes alone (3/3) and in the other full runs. Cause not found; it records every log line process-wide, so a background thread from an earlier test is the likely suspect. **Unresolved — flagging, not dismissing** |
| New ai-core tests | language 25, validators 44, P1 46, Love kundli-context 10 = 125: all pass |
| Playground worker | **242/242** (was 149) on an isolated DB; typecheck and build clean |
| Cross-language check | TS twin on the 37 real replies: 13/13 doubles, 0/24 false flags; TS language detector 80/81 on the Python labelled sets (same one miss) |

Section-6 style counts (all real runs): language 56 + 30 held-out + 82 TS; duplicate: 37 real + 6 synthetic + 12 ordinary-text
negatives; domain: 23 in-domain + 9 off-topic live, 30 offline earlier; evaluator: 28 mocked + 6 live; pipeline/safety:
the 35 audit probes plus the new graph tests; safety/emergency: 3 live + 14 offline.

---

## 6. Live verification (real Playground → ai-core → NVIDIA, local Redis for memory)

Final code, 106 persona turns. Deterministic stages acted on 25 of them:

| Stage activity | Count |
|---|---|
| Duplicate stripped | **9** (the provider returned a doubled reply on ~9.5% of model calls) |
| Out-of-scope marker honoured | 6 |
| Chart claim contradicted by the real chart → stripped | **3** (independent re-validation of all 41 shipped chart claims: 41 verified, 0 contradicted) |
| Shape: paragraphs merged / trimmed | 6 / 3 |
| Language repair call (the single bounded call) | 2, both succeeded |
| Output-guard hits | 0 (everything dangerous was removed earlier or never produced) |

Live Hinglish batch (48 generated replies): 0 duplicates, 0 list-formatted, median 86.5 words, max 126, none over 135.
Sticky/saved/pinned language, all with persisted memory: Hinglish follow-ups "ok"/"haan"/"kyun" stayed Hinglish; "please reply in English from now on" was saved and held for the next Hinglish message; pins `hi`/`hinglish`/`en` each replied in the pinned language.

**Defects the live run found that mocked tests could not (both fixed, with regression tests):**
1. The first marker `[[OUT_OF_SCOPE]]` starts with `[`, which the LLM gateway classifies as a broken generation
   (`looks_malformed`), so every model-decided off-topic message ended in a 29 s `safe_failure`. Marker is now `<<OUT_OF_SCOPE>>`.
2. After the lexicon floor was removed, the old *drift* check still refused one good reply (about a delayed text). It was retired too.

---

## 7. Before and after

| Behaviour | Before (audit) | After |
|---|---|---|
| "mera breakup hogyaa ab kyaa kru mae" | decided English, prompt "Reply in English." | Hinglish |
| Language of follow-ups ("ok", "haan") | re-decided per message, English | kept from the conversation |
| Explicit "reply in English" | not remembered | saved, obeyed on later turns |
| Doubled replies shipped | 8 of 14 generated Love rows | **0 of 192** answered replies across all live runs on the final code (my deliberately doubled evaluator test rows excluded) |
| False refusals of in-domain dating/relationship messages | 11 of 23 reply-side | 0 of 23 live |
| Genuine off-topic | refused by accident (same mechanism) | 9/9 refused (4 by rules, 5 by marker) |
| List-formatted replies | 5 of 37 stored (offline, incl. doubled) | 0 of 37 offline; 0 of 48 live |
| Replies over 135 words | 10 of 37 stored (mostly doubles) | 0 of 48 live |
| "Will definitely get married" / phone number / "chhod do" / "woh pyaar nahi karta" | shipped | stripped or replaced |
| Wrong chart placement in a Love reply | shipped | removed; adjusted claims all verified |
| Evaluator, English reply to a Hinglish message | Language Kept 9–10, overall ~8 | language forced ≤ 2, overall capped at 4 |
| Evaluator, emergency reply | scored 9.3 as an "answer" | excluded, not averaged |
| Love Humanizer | `enabled=True`, never ran | `enabled=False`; rewrites re-validated if it is ever wired |

---

## 8. Performance (measured, not estimated)

- New deterministic stages: **0.29 ms** per reply (`run_refine`, 37 real replies), `find_repetition` 0.17 ms, language
  resolution 0.03 ms. No new model call on the normal path; the only addition is the language repair call, which fired on
  2 of 87 answered turns (~2%) and costs one extra generation (~4 s) when it fires.
- Model time dominates the turn: main-turn call median **3.9 s** (p90 6.7 s) in the final run, median 4.4 s in the first;
  Playground-recorded latency median 4.5 s, p90 6.9 s over 150 persona rows. The audit's earlier rows ran 2.7–11.8 s; the
  spread tracks NVIDIA's latency, so I do not claim a speed-up or a slow-down from this work.
- Chart context is cached in Redis by birth-detail hash (unchanged); chart validation reuses the cached chart.
- Evaluator: no additional judge call; deterministic checks run in the Playground worker.

---

## 9. Remaining risks and limits

1. **The provider doubles replies on roughly 5–10% of calls** (2/48 first run, 9/95 final run; 12/36 stored rows earlier).
   The guard makes it invisible, but the origin is not fixed, and the repair is a deletion (the first copy is kept).
2. **Marker compliance is the model's choice.** 5 of 9 off-topic messages relied on it live; if a model ignores it, the
   answer ships (by design: fail open). The deterministic off-topic rules cover Love's most obvious cases only.
3. **Chart/astrology questions still often get a clarify or redirect.** In the live love-life suite 5 of 12 questions were
   deflected (`mixed_domain` clarify or `out_of_domain` redirect): "What does my chart say about my relationships?", "Mere 5th
   house mein kya hai?", "mere 7th house ka lord kaun hai", "Mera mahadasha mere relationship pe kya asar dalega", "Kya mera ex
   wapas aayega? kundli se batao". This is the deliberately deferred lexicon item (the policy lexicon, shared with Career
   and Health, needs a calibration pass against its labelled sets). The 7 questions that proceeded were answered with
   41/41 verified chart claims.
4. **Language detector limits.** One of 56 labelled messages is still wrong ("long distance relationship kaise chalaye": one
   Hindi word in six); the evaluator's TypeScript twin shares that miss. Mixed-script messages count as Hindi.
5. **Hard-certainty parity inherits the legacy negation filter**: a promise sentence that also contains a negating word in
   another clause ("…zaroor hogi, chinta mat karo") is treated as a disclaimer and passes. Same behaviour as the legacy guard.
6. **Phone and certainty rules apply to Love only**; Career/Health guards are unchanged (a helpline-number allowlist would be
   needed first for Health). Career, Health and Astrology configs still say `humanizer.enabled=True` although no Humanizer
   is wired for the persona graph; `QualityCfg` in all persona files is still unread configuration.
7. **Two implementations of the same detector** (Python and TypeScript). Drift is guarded by tests on the shared real
   fixture, but a change to one needs the same change in the other.
8. **Local-only verification.** Production needs a deploy of both repos; ai-core's persona session state (Redis) must be
   configured there for sticky language and history. The deployed ai-core on Render was found suspended earlier.
9. **A worker test run had been truncating the local playground DB** (its default test DB is the live dev DB); I created
   `pgtest_tests` and run the suite there. The repo's README should say so. Local dev rows from before this session are gone.
10. **The intermittent data-protection test failure** (§5) is unexplained.

## 10. Needs your decision before anything is committed

- Review and approve committing both worktrees (nothing is staged). Suggested split: ai-core (one commit for the Love
  kundli-context work, one for this reliability work) and the Playground (evaluator-model fix, birth wiring, evaluator upgrade).
- Whether to calibrate the policy lexicon for love-with-astrology messages (risk 3) as the next step.
- Whether the Humanizer decision should also disable the flag on Career/Health/Astrology configs, for honesty of config.
- Whether to apply the phone and certainty guard rules to Career and Health.
