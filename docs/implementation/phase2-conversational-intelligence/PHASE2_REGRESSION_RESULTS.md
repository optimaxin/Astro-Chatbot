# Tradeva Phase 2 — Regression Results

All commands below were run from `d:\TredevAstro\ai-core` using the project's `.venv/Scripts/python.exe`,
with `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `PINECONE_API_KEY`, and
`AI_USAGE_DATABASE_URL` blanked for each command's process only (no `.env` edit). **`pytest tests/`
(the whole directory in one command) was never run this phase** — the exact practice Phase 1's
regression results disclosed as unsafe. Every file below was individually named, and its imports/
fixtures were read before it was run (per Stage 13's procedure) — see §3.

## 1. New Phase 2 Tests

**Command:** `pytest tests/test_conversation_continuity.py -v`
**Result:** 45 collected. First run: 43 passed, 2 failed (`test_a5_current_dasha_then_aur_iska_effect`,
`test_c2_multiple_recent_topics_without_a_person_pronoun_still_resolves`) — both were corrected (one
genuine code gap in `topic_memory._life_areas` for `general_astrology`-only questions, fixed; one
flawed test assumption about which Hinglish pronouns count as person-referring, fixed). **Final run:
45 passed, 0 failed, 0 skipped.** Fake clients/doubles only (`tests/llm_fakes.py`,
`tests/test_chatbot_mvp.py::FakeRedis`); confirmed before running that every import is a pure function
or an existing, already-vetted test double.

## 2. New Phase 2 Benchmark

**Command:** `python -m benchmarks.phase2_conversation_cases`
**Result (actually executed, not merely present as fixtures):** **80 cases, 79 passed, 1 failed.**
Full category breakdown and the one documented failure (`TSW2-004`) are in
`PHASE2_BENCHMARK_RESULTS.md`. No LLM call anywhere in the runner — every category dispatches to a
pure deterministic function (`topic_memory.resolve_reference`, `repeat_guard.repeats_recent`,
`builder.identity_name_note`, `auth.scoped_session`, or a static Phase-1-compatibility assertion).

## 3. Pre-Flight Safety Checks Performed Before Running Anything

Each file below was opened and its imports/fixtures read before being run. None constructs a real
LLM client, makes a network call, or writes to a real database/Redis/Pinecone:
`tests/test_conversation_continuity.py` (new, written to use only `tests/llm_fakes.py`/`FakeRedis`/
pure functions), `tests/test_direct_answer_relevance.py`, `tests/test_quality_first.py`,
`tests/test_five_roles.py`, `tests/test_primary_prompt.py`, `tests/test_screenshot_regressions.py`,
`tests/test_quality_gate.py`, `tests/test_factual_integrity.py`, `tests/test_hinglish_style.py`,
`tests/test_chart_reasoning.py`, `tests/test_evaluation.py`, `tests/test_conciseness.py`,
`tests/test_concise_rewrite.py`, `tests/test_identity.py`, `tests/test_multi_bubble.py`,
`tests/test_classifier_and_prompt.py`, `tests/test_closing.py`, `tests/test_emergency_layer.py`,
`tests/test_minimize.py`, `tests/test_model_roles.py`, `tests/test_offtopic.py`,
`tests/test_pipeline_quality.py`, `tests/test_questions.py`, `tests/test_auth.py`,
`tests/test_safety.py`, `tests/test_safety_gate.py`, `tests/test_safety_regression.py`,
`tests/test_chatbot_mvp.py`, `tests/test_app_startup.py`. **`tests/test_integration.py` was
explicitly excluded** — Phase 1 found it makes real NVIDIA/OpenRouter calls in this environment
(`@needs_openrouter` does not skip here, and the active provider is NVIDIA) — it was not read, imported,
or run at any point in Phase 2.

## 4. Combined Regression Run (every file above, named individually)

**Command:**
```
pytest tests/test_direct_answer_relevance.py tests/test_conversation_continuity.py \
  tests/test_quality_first.py tests/test_five_roles.py tests/test_primary_prompt.py \
  tests/test_screenshot_regressions.py tests/test_quality_gate.py tests/test_factual_integrity.py \
  tests/test_hinglish_style.py tests/test_chart_reasoning.py tests/test_evaluation.py \
  tests/test_conciseness.py tests/test_concise_rewrite.py tests/test_identity.py \
  tests/test_multi_bubble.py tests/test_classifier_and_prompt.py tests/test_closing.py \
  tests/test_emergency_layer.py tests/test_minimize.py tests/test_model_roles.py \
  tests/test_offtopic.py tests/test_pipeline_quality.py tests/test_questions.py tests/test_auth.py \
  tests/test_safety.py tests/test_safety_gate.py tests/test_safety_regression.py \
  tests/test_chatbot_mvp.py tests/test_app_startup.py -q
```
**Exact collected count** (`--collect-only -q`, summed per file): **2,209 tests.**
**Result: all passed. Zero `F`/`E` markers in the dot-stream output; no "short test summary info"
section (which pytest only prints when there is a failure).** Network access: none (no client in any
of these files reaches a real endpoint). Database/Redis/Pinecone access: none (the `_no_*` autouse
fixtures in `conftest.py` plus the explicit environment blanking above guarantee this).

This single combined run covers, by file, every category Stage 13 asks for: new relevance/directness
tests and new genericness/filler tests (Phase 1, re-confirmed), new Phase 2 continuity/identity/
repetition/session tests, the existing Quality Checker/factual-integrity/rewrite-guard/Hinglish tests,
and the existing safety-gated/smalltalk/off-topic skip-path tests.

## 5. Phase 1 Regression Results (re-confirmed, not re-implemented)

Included in §4's combined run: `tests/test_direct_answer_relevance.py` (29/29), `tests/test_quality_first.py`,
`tests/test_five_roles.py`, `tests/test_primary_prompt.py` (its one pinned-version assertion updated
for the Phase 2 prompt bump, documented in `PHASE2_IMPLEMENTATION_REPORT.md` §5) — all passing. Also
re-confirmed via 7 explicit unit checks (`tests/test_conversation_continuity.py` H1–H7) and 10
benchmark cases (`P1C2-001..010`) that every specific Phase 1 safeguard (the `directness` check, the
non-blocking `relevance` cap, the honest-limitation prompt sentence, filler-phrase detection, the
directness correction addendum, QC skip-intents, `rewrite_guard.NEVER_ADDED`) is intact.

## 6. Known Failures

**`TSW2-004`** (benchmark): a message naming no recognised topic at all (e.g. "How was my education
indicated?") is incorrectly backfilled by `topic_memory` to a recent unrelated topic instead of being
correctly deferred. Confirmed, reproducible, not silently hidden — reported as a failing case in
`PHASE2_BENCHMARK_RESULTS.md` and explained in `PHASE2_LIMITATIONS.md`. This is the only known failure
across all Phase 2 work (2,209 pytest tests passing + 80 benchmark cases, 79 passing).

## 7. Tests Not Run, and Why

- `tests/test_integration.py` — requires live NVIDIA/OpenRouter/Redis access in this environment;
  excluded per the Phase 1 incident and this phase's explicit "do not run `pytest tests/`" instruction.
  Not read, not imported, not executed.
- Any test gated by `@needs_pinecone` (inside the files run above) — Pinecone is confirmed not
  configured in this environment (`settings.pinecone.configured == False`); these correctly self-skip
  via the existing `skipif` marker and were not forced to run.
- A live or human-rated evaluation of `topic_memory.resolve_reference`'s real-world accuracy against
  actual varied user phrasing — out of scope (no external LLM call authorized this phase); recorded as
  a requirement for future live/human evaluation in `PHASE2_LIMITATIONS.md`.
