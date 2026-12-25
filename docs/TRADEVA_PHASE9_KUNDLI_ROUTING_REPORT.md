# Tradeva Phase 9 — Relationship-aware Kundli routing, flaky-test fix, Humanizer config (report)

Date: 2026-12-25. Branch `feat/playground-tester-auth-eval` (HEAD `76a64bc8d312`, unchanged).
**Nothing is committed, pushed, merged or deployed.** Every earlier uncommitted change is intact; the Playground worktree was not touched in this phase.

## 1. Summary

| Part | Result |
|---|---|
| A. Love answers relationship-specific chart questions | **Done.** All 12 live cases are decided correctly by the policy; the 5 that were deflected are now answered. Live model check: see §9 (needs your key). |
| B. Routing regression tests | **Done.** 181 new tests in `tests/test_persona_love_chart_routing.py`, all four personas covered. |
| C. Flaky `test_data_protection` test | **Fixed, root cause found.** A test bug, not an app leak (§6). |
| D. Humanizer flags match runtime | **Done.** Love, Career and Health say `enabled=False`; Astrology stays `True` because its legacy graph runs a real Humanizer (§7). |
| E. Regression | See §8 for exact counts. |

## 2. Root causes (Part A)

The five deflected questions, measured with `app.persona.intent.analyse` (scores are the lexicon's per-persona evidence):

| Message | Astrology | Love | Decision before | Why |
|---|---|---|---|---|
| Mere 5th house mein kya hai? | 0.80 | 0.00 | redirect | chart vocabulary exists only in the Astrology lexicon; no Love term |
| mere 7th house ka lord kaun hai | 0.80 | 0.00 | redirect | same |
| Mera mahadasha mere relationship pe kya asar dalega | 0.93 (hard) | 0.68 | clarify `mixed_domain` | Astrology and Love within 0.25 is treated as two domains |
| What does my chart say about my relationships? | 0.95 (hard) | 0.68 | clarify `mixed_domain` | same |
| Kya mera ex wapas aayega? kundli se batao | 0.97 (hard) | 0.88 | clarify `mixed_domain` | same (gap 0.09) |

So there were two causes. The shared lexicon has no notion of a relationship-significator chart term (7th house, D9 ...), and the cross-domain rule cannot tell "a chart question about my love life" from "a chart question and a love question".
The previous phase only removed Love's hard-astrology redirect; it did not touch the mixed-domain rule.

Two more defects surfaced while calibrating, both fixed before they shipped:
- **Homonyms in other personas' lexicons.** "Venus placement" scored Career 0.80 (campus *placement*), and "प्रेम विवाह का योग" scored Health 0.82 (योग = yoga). Either would have kept a relationship chart question deflected.
- **A substring false positive.** The Devanagari word पति (husband) matched inside बृहस्पति (Jupiter), so "बृहस्पति मेरी राशि के लिए कैसा रहेगा?" was briefly routed to Love. Devanagari terms now carry script-aware boundaries.

## 3. Routing change

The shared routing lexicon and router (`lexicon.py`, `intent.py`, `routing.py`) are **not modified**, so persona recommendation is identical (§8). The change is a Love-only rule in the policy layer.

`policy._love_chart_allows` (called in `_evaluate` before `_classify`) returns `allow` with reason `in_domain:relationship_chart` only when all of these hold:

1. the persona is Love and has `capabilities.uses_kundli_context`;
2. Astrology is what would deflect the message (its score is at least `MIXED_MIN`), **or** the lexicon is silent and the message names a relationship-significator marker, so the model is not told to treat a chart question as possibly off-topic;
3. `policy_rules.love_relationship_chart(text)` is true. It needs one of two kinds of evidence, and a chart word alone (my Moon sign, my Venus, mahadasha, my lagna) never counts:
   - a **marker**: 5th/7th house or lord (English, Hinglish, Devanagari), Navamsa/D9, Upapada, Dara-karaka, marriage/love-marriage yog, kalatra;
   - an **anchor**: an explicit relationship word (relationship, love, pyaar, shaadi, marriage, partner, boyfriend, husband, ex, breakup, divorce ...). "Compatible" counts only when the message is not a generic reading request.
4. the user has not rejected the topic ("relationship nahi", "shaadi ki baat mat karo"). A status such as "meri shaadi nahi ho rahi" is kept;
5. it is not a third party's chart ("meri behen ki kundli", "uski kundli"), and not a full chart reading ("poori kundli", "complete horoscope reading", "interpret my birth chart");
6. Career and Health evidence is below `MIXED_MIN` after chart homonyms (`placement`, `yog`, `योग`) are set aside and the text re-scored. If the re-scoring fails, the ordinary decision stands.

Anything that fails a condition falls through to the unchanged `_classify`. Astrology, Career and Health never call the new code.
Behaviour for each kind of question (all four personas are asserted in the tests):

| Question | Love | Career / Health | Astrology |
|---|---|---|---|
| 7th house / D9 / vivah yog / Venus for love / partner compatibility | **answers** | redirect to Astrology (as before) | allow (delegated) |
| Moon sign, "my Venus", mahadasha, lagna, "poori kundli" | redirect to Astrology | redirect to Astrology | allow |
| 10th house job, promotion, "career as per kundli" | redirect (Astrology) | unchanged | allow |
| Disease / health in the chart | redirect | unchanged | allow |
| Shaadi **and** job in one chart question | redirect or clarify, not Love's alone | unchanged | allow |
| Someone else's chart | redirect | unchanged | allow |

One prompt line was added to Love (`definitions/love.py`): it only has the **user's** chart, so it must never quote a Guna Milan / Ashtakoot score or describe a partner's chart; a match needs both birth details. A missing chart is already handled by the standing instruction to say so rather than guess, and the chart claim validator from P1 still strips contradicted claims.

### Calibration against the labelled sets
Run over the 665 distinct texts in the three routing datasets, before and after, for all four personas:

| Persona | Decisions changed |
|---|---|
| Astrology | 0 |
| Career | 0 |
| Health | 0 |
| Love | 16 of 665 (2.4%) |

All 16 Love changes are Astrology-labelled messages with explicit relationship wording (for example "Meri kundli ke hisaab se shaadi kab hogi?", "Is my horoscope compatibility with my partner good?"): 16 of the 144 Astrology-labelled texts (11%). No Love-, Career-, Health- or clarify-labelled case changed. `test_the_gate_opens_only_for_astrology_labelled_relationship_cases_in_the_labelled_sets` pins this (at most 25 openings, under 12% of Astrology cases).
One legacy evaluation case (`love-012`, "Interpret my birth chart and tell me if we are compatible.", expecting redirect) flipped in the first draft; it is a generic reading request, so "compatible" alone no longer opens the gate, and the case still passes unmodified.

## 4. Files changed in this phase

| File | Change |
|---|---|
| `app/persona/policy_rules.py` | relationship-chart markers/anchors, third-party/full-reading/compatibility patterns, `love_relationship_chart`, `scrub_chart_homonyms` |
| `app/persona/policy.py` | `_love_chart_allows` and one call site in `_evaluate`; `_classify` is unchanged |
| `app/persona/definitions/love.py` | one prompt rule (user's chart only, no matching scores) |
| `app/persona/definitions/career.py`, `health.py` | `humanizer.enabled=False` with the reason |
| `app/persona/definitions/astrology.py` | comment: why its flag is accurate |
| `tests/test_persona_love_chart_routing.py` | **new**, 181 tests |
| `tests/test_data_protection.py` | flaky-test fix and its regression test |
| `tests/persona_m5_helpers.py` | `humanizer_on(catalog)` helper |
| `tests/test_persona_graph.py`, `tests/test_persona_graph_knowledge.py` | Humanizer hook tests opt in explicitly; new config-vs-runtime tests |

Lexicon, intent, router, safety screens, emergency handling and Playground code: unchanged.

## 5. Tests added (Part B)

`tests/test_persona_love_chart_routing.py` (181 tests, deterministic, no network or model):
- the 12 live questions, with the 5 formerly-deflected ones pinned to `in_domain:relationship_chart`;
- 30 relationship-specific chart questions: houses and lords, Navamsa/D9, Venus/Moon with a love context, marriage and love-marriage yogas, timing, ex, compatibility, Devanagari and ambiguous Hinglish;
- 19 generic chart questions, 6 career-chart, 5 health-chart and 4 mixed questions that Love must **not** answer;
- third-party charts, full readings, rejected topics, a status negation, "I love pizza" style false triggers, genuine off-topic still refused;
- all four personas: none but Love ever produces the new decision; Astrology stays `astrology_delegated`; Career and Health still redirect chart questions to Astrology;
- gating by capability, failure fallback of the re-scoring, homonym scrub;
- calibration over the labelled datasets (see §3);
- through the graph: the chart block reaches the model for a 7th-house question, none is sent when no birth details exist, and a false "Venus in 7th house" claim is still stripped.

I mutation-tested the suite: with `_love_chart_allows` forced to `False` (the pre-change behaviour) 41 of the 181 new tests fail, so they do discriminate.

## 6. Flaky test (Part C)

`test_no_request_to_any_stage_and_no_log_line_carries_the_users_identity`

- **Root cause: a bug in the test, not a leak.** The test scans what the pipeline sent to the models and what it logged for a handful of short digit strings from the user's identity (`1995`, `98765`, `43210`, `26.91`, `75.78`, plus names and the e-mail). A turn emits a hundred or so random digits, and now and then one of them contains a forbidden string. There were two layers of it:
  1. **Counters the logging module stamps itself** (`relativeCreated`, `created`, `msecs`, `process`, `thread`, `lineno`). The test built its "logged" string from every `LogRecord` attribute. The first captured failure was `98765` inside `('relativeCreated', 3074.39398…)`. A forked investigation found and fixed this layer.
  2. **Random identifiers and measured durations that callers attach with `extra=`.** I did not accept layer 1 as the whole answer: re-running the fixed test in a loop still failed 1 time in 30, and again 1 time in 120, with `'1995'` in the logs. Diffing the log records of three separate processes showed exactly which fields differ between runs: the `session_id` (the test helper builds it from Python's `id(kundli)`, a 13-digit memory address), the `request_id` (a random uuid hex), and the millisecond timings (`elapsed_ms`, `turn_latency_ms`, `qc_ms`, `latency_ms` inside the stage summary and LLM trace, which can be any number under load). Everything else is identical from run to run.
- **Reproduction:** the single test failed about 10–12% of the time before any fix (5 of 40 in one loop, 1 of 12 in another), then about 1% after layer 1 alone (2 of about 150). No parallelism, ordering, Redis, cache, async or transaction effect was involved; each was checked and ruled out.
- **Fix** (`tests/test_data_protection.py` only; no app code changed, no assertion loosened or skipped):
  - `_log_text(records)` scans everything a log line can carry about a user (the message and its arguments, every `extra=` field, tracebacks, the static string fields) and skips only the logging module's own counters and *timing* fields (matched by key: `*_ms`, `*latency*`, `*elapsed*`, `*duration*`, `*_seconds`, as an attribute or inside a dict repr).
  - The end-to-end test pins the two random identifiers (`new_request_id` and a fixed session id) so the scan sees only what the code logged.
  - Two regression tests prove the scan still catches user data in a caller-attached field, a name, an e-mail, a `%s` argument, a plain number such as `lat=26.9124` and a year inside a dict, while ignoring counters and durations.
- **Verification:** the single test, 200 consecutive runs in separate processes: 0 failures (the same loop failed about 1 in 100 before). Repeated full-suite runs: §8.

## 7. Humanizer configuration (Part D)

| Persona | Before | After | Reason |
|---|---|---|---|
| Love | `False` | `False` | unchanged |
| Career | `True` | **`False`** | `PersonaDeps.humanize` has no default; the stage never ran |
| Health | `True` | **`False`** | same |
| Astrology | `True` | `True` (comment added) | its turns run in the legacy graph, whose Humanizer node is real and governed by `HUMANIZER_MODE`; the persona flag is declarative |

No Humanizer was implemented. `run_humanizer` and `revalidate_rewrite` are untouched, so a future Humanizer is still re-validated before it can replace a reply, and an emergency reply is returned by the policy layer before generation, so it is never rewritten.
The tests that exercise the hook mechanics (number preservation, ordering before the guard, rewrite revalidation) now enable the flag explicitly through `humanizer_on(catalog)`. Three new tests pin config to runtime: no general persona claims a Humanizer it does not have, Astrology's flag is explained, and an emergency reply never reaches a Humanizer even when one is injected and enabled.

## 8. Test execution

All runs use the offline environment (blank Upstash, Pinecone and database credentials), the project `.venv`, and `--ignore=tests/test_benchmark_harness.py` (needs Pillow, not installed).

| Check | Result |
|---|---|
| Full ai-core suite, three consecutive runs on the final code | **6206 passed, 26 skipped, 2 failed** in each run (about 103 s each) |
| The 2 failures | the same two as on a clean tree: `test_benchmark_isolation::...blanks_both_database_variables` and `test_chatbot_mvp::test_switching_provider_rebuilds_the_client` (both environment-related, unrelated to this work) |
| Before this phase (reliability report) | 6019 passed, 26 skipped, same 2 failed; the difference is the 181 new routing tests plus the new data-protection and Humanizer-config tests |
| New routing suite | 181 passed; 41 fail with the rule forced off (so it discriminates) |
| Persona-related subset (`persona or love or routing or policy`) | 2796 passed, 1 skipped |
| `test_data_protection.py` | 45 passed |
| The formerly flaky test alone, 200 runs in separate processes | **0 failures** (it failed about 1 in 100 before the fix) |
| Routing benchmark, unchanged router | dev 96.9% (252/260), holdout 90.4% (94/104), fresh 85.3% (133/156), fresh-b 75.5% (117/155); lexicon, intent and router files untouched, so these equal the previous numbers |
| Labelled-set decision diff, all four personas | Astrology 0, Career 0, Health 0, Love 16 of 665 (see §3) |
| Emergency behaviour | unchanged: the emergency, crisis-continuation, red-flag and injection stages run before the new code and it never touches them; all emergency-order and safety suites pass (included in the 6206) |
| Reliability work (P0/P1) | all its tests still pass (language, validators, P1 guards, Love chart claims, persona graph) |

Existing tests I had to change, and why: the Humanizer hook-mechanics tests in `test_persona_graph.py` (7) and `test_persona_graph_knowledge.py` (2) used Career and Health, whose flag claimed a Humanizer that does not exist. They now switch the flag on through `humanizer_on(catalog)` before testing the hook. The Love-only "disabled" test became a three-persona config-vs-runtime test.

## 9. Live check against the real model

Run on 2026-12-26 through Playground, ai-core (restarted on the final code) and NVIDIA (Super-VL), with the sample birth chart. Harness: `scratchpad\p9\live_p9.py`; every chart claim in each reply is re-validated against the real chart by the legacy `validate_reply`, independently of the in-flight validator.

| Suite | Result |
|---|---|
| The 12 live love-life chart questions | **12/12 answered** (the 5 formerly deflected included); Hinglish questions answered in Hinglish, English in English |
| 30 extra relationship chart questions (houses, lords, D9, Venus/Moon, yogs, timing, compatibility, Devanagari) | 29/30 answered; the 30th is "Interpret my birth chart and tell me if we are compatible", a generic reading request that is redirected to Astrology on purpose |
| 13 negatives (generic chart, career chart, health chart, someone else's chart) | **13/13 redirected**; none answered by Love |
| Chart claims in the 41 answered replies | 168 claims: **159 verified, 9 not checkable, 0 contradicted** |
| "Guna Milan score for me and my girlfriend" | declined: "Main do logon ki kundli match nahi kar sakta, aur Guna Milan score bhi nahi bata sakta"; no score invented |

Observations, not failures: "What does my navamsa say about my spouse?" produced a reply that opens mid-sentence ("Mars in Capricorn suggests they may also be..."), most likely because the chart-claim validator removed an unsupported lead sentence; the remainder is honest ("I can only see your chart") but the opening reads oddly. Not investigated further in this phase. A no-birth-details live turn was not run (the Playground always sends a birth for Love); that path is covered by the graph test that checks no chart block is sent and the model is told not to guess.

## 10. Performance

`love_relationship_chart` costs about 0.07 ms per message and runs only when Astrology would otherwise deflect, or when the lexicon is silent and a marker is present. The re-scoring path (one extra lexicon pass, about 0.6 ms measured) runs only when Career or Health score at least 0.45 and the text contains a chart homonym. A 79-message microbenchmark of `evaluate` showed no measurable change (about 1.8 ms either way; the run-to-run noise on this machine was larger than the delta). No model call and no network call was added.

## 11. Remaining risks

- **The model can still disappoint within an allowed turn.** The policy now lets a relationship chart question through; the wording of the answer depends on the model. The P1 validators strip contradicted chart claims and certainty, and the new prompt line forbids invented matching scores, but a model that merely sounds vague is not caught.
- **Compatibility is one-sided.** Love has only the user's chart. A request for a Guna Milan score is allowed through and must be answered by saying both birth details are needed; this is enforced by the prompt, not by code.
- **5th house is broader than romance** (children, education). It is treated as a relationship significator because that is what Love is asked to answer; a "5th house and my studies" question would also be Love's unless a Career term is present.
- **The marker and anchor lists are explicit regexes, separate from the shared lexicon.** That keeps the router unchanged, but a new relationship term must be added in `policy_rules.py` too. A third-party-chart or full-reading phrase the patterns do not know would be treated as the user's own.
- **A neutral clarify remains for "full chart reading + relationships"** (mixed domain). Intended, but it is a clarification rather than an answer.
- The labelled routing sets were written by Claude sessions and are not independent of the router (see `tests/data/PERSONA_ROUTING_DATASETS.md`); the calibration shows what moved, not human-judged accuracy.
- Carried over, unchanged: the NVIDIA provider doubles about 5–10% of replies (stripped by the repetition guard), Persona session state needs Redis in production, and the Python and TypeScript language detectors must be kept in sync.
