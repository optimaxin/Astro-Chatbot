# Tradeva Phase 4 — Regression Results

All commands run from `d:\TredevAstro\ai-core` using `.venv/Scripts/python.exe`, with
`UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/`PINECONE_API_KEY`/`AI_USAGE_DATABASE_URL` blanked
for each command's process only. **`pytest tests/` was never run.** `tests/test_integration.py` was
not read, imported, or run. Every file below was individually named and its imports/fixtures/
decorators were inspected before running, per the brief's explicit Phase 4C procedure.

## A. Chart Validator Tests

**Command:**
```
pytest tests/test_correction_framing.py tests/test_factual_integrity.py tests/test_chart_reasoning.py \
  tests/test_concise_rewrite.py tests/test_quality_gate.py tests/test_quality_first.py tests/test_five_roles.py -q
```
**Result: all passed, zero failures** (collected: 21 + existing files, confirmed via dot-stream with
no `F`/`E` markers and no "short test summary info" section).

| File | New/Existing | Tests |
|---|---|---:|
| `tests/test_correction_framing.py` | New (Phase 4A) | 21 |
| `tests/test_factual_integrity.py` | Existing | 70 |
| `tests/test_chart_reasoning.py` | Existing | 46 |
| `tests/test_concise_rewrite.py` | Existing | 70 |
| `tests/test_quality_gate.py` | Existing | 35 |
| `tests/test_quality_first.py` | Existing | 64 |
| `tests/test_five_roles.py` | Existing | 75 |

## B. Authentication Tests

**Command:**
```
pytest tests/test_auth_production_guard.py tests/test_auth.py tests/test_app_startup.py \
  tests/test_conversation_continuity.py -q
```
**Result: all passed, zero failures.**

| File | New/Existing | Tests |
|---|---|---:|
| `tests/test_auth_production_guard.py` | New (Phase 4B) | 11 |
| `tests/test_auth.py` | Existing | 17 |
| `tests/test_app_startup.py` | Existing | 2 |
| `tests/test_conversation_continuity.py` | Existing (session-isolation subset: `test_f1`–`test_f7`) | 45 |

## C. Phase 3 Benchmark

**Command:** `python -m benchmarks.phase3_consolidated_eval`

**Result: 150 cases executed, 148 passed, 2 failed.**

| Case | Status | Explanation |
|---|---|---|
| `TSW2-004` | Failed — **unchanged, as required** | Carried forward exactly as Phase 3 left it; not touched |
| `AMB2-008` | **Passed — unchanged, as required** | Still an annotated-but-passing limitation, exactly as Phase 3 left it (not a numeric failure; see `PHASE3_FAILURE_ANALYSIS.md`) |
| `CHF3-020` | **Newly failed this phase — NOT a regression** | See explanation below |

**Explicit explanation for `CHF3-020`'s new benchmark status**: the Phase 3 benchmark's case for
`CHF3-020` was written with `expect_contra=True` — i.e., it expected the (buggy) PRE-fix behaviour,
as a snapshot of the bug. The Phase 4A fix makes the validator correctly report NO contradiction for
that input, which is the OPPOSITE of the Phase 3 case's expectation, so it now shows as a benchmark
"failure." **This is the fix working, not a regression.** Per the brief's explicit instruction, the
Phase 3 benchmark file was **not modified** to reflect this — "do not change benchmark expectations
simply to improve the score." The authoritative, genuine regression evidence for the CHF3-020 fix is
`tests/test_correction_framing.py` (21/21 passing, item A above), which directly and explicitly tests
the corrected behaviour, including the exact original CHF3-020 input.

**No other benchmark case changed status.** 147 of the 150 cases are unaffected either way.

## D. Full Approved Offline Regression Suite

**Command** (the exact file list from `PHASE3_OFFLINE_RESULTS.md` §2, plus this phase's 2 new files):
```
pytest tests/test_correction_framing.py tests/test_auth_production_guard.py \
  tests/test_direct_answer_relevance.py tests/test_conversation_continuity.py \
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
**Exact collected count** (`--collect-only -q`, summed per file): **2,241 tests** (2,209 from Phase 3
+ 21 new correction-framing + 11 new auth-guard tests). **Result: all passed. Zero `F`/`E` markers;
no "short test summary info" section.** Exit code 0.

## Summary Table

| Test group | Passed | Failed | Skipped | Status |
|---|---:|---:|---:|---|
| Chart validator | 21 + 360 existing = 381 | 0 | 0 | ✅ |
| Authentication | 11 + 64 existing = 75 | 0 | 0 | ✅ |
| Startup/configuration | 2 (within `test_app_startup.py`, counted above) | 0 | 0 | ✅ |
| Phase 3 benchmark | 148 | 2 (both expected/explained, not regressions) | 0 | ✅ (explained) |
| Full approved offline suite | 2,241 | 0 | 0 | ✅ |

## E. No Fabricated Results

Every number above comes from an actual executed `pytest`/`python -m benchmarks...` command this
session, with exact commands reproduced verbatim. No test was marked NOT RUN this phase — every file
identified as relevant was successfully inspected and executed.
