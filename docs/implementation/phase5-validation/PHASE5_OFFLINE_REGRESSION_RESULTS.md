# Tradeva Phase 5B — Offline Post-Phase-4 Regression Validation

Every command below was run from `d:\TredevAstro\ai-core` using `.venv/Scripts/python.exe`, with
`UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/`PINECONE_API_KEY`/`AI_USAGE_DATABASE_URL` blanked
for each process. **`pytest tests/` was never run; `tests/test_integration.py` was not read, imported,
or run.** Every file named below was individually inspected (imports, fixtures, decorators) before
being run, per the brief's mandatory test-safety rule.

## Group 1 — Chart Validator

**Command:**
```
pytest tests/test_correction_framing.py tests/test_factual_integrity.py tests/test_chart_reasoning.py \
  tests/test_concise_rewrite.py tests/test_quality_gate.py tests/test_quality_first.py tests/test_five_roles.py -q
```
**Result: all passed, zero failures** — unchanged from Phase 4 (same 381 tests: 21 correction-framing
+ 360 pre-existing). Re-run again after Phase 5D's `topic_memory.py`/benchmark changes (which touch no
file in this group): still all passed.

## Group 2 — Authentication

**Command:**
```
pytest tests/test_auth_production_guard.py tests/test_auth.py tests/test_app_startup.py \
  tests/test_conversation_continuity.py -q
```
**Result: all passed, zero failures** — 75 tests (11 new + 64 pre-existing), same as Phase 4.
`tests/test_conversation_continuity.py` now carries 47 tests (45 Phase-2 + 2 new Phase-5B tests,
`test_c5`/`test_c6`) — all passing, including the 2 new ones.

## Group 3 — Phase 1 Compatibility

**Command:** `pytest tests/test_direct_answer_relevance.py tests/test_classifier_and_prompt.py tests/test_questions.py -q`
**Result: all passed, zero failures** (29 + 18 + 1 = 48 tests).

## Group 4 — Phase 2 Compatibility

**Command:** `python -m benchmarks.phase2_conversation_cases`
**Result (before Phase 5D's fix):** 80 total, 79 passed, 1 failed (`TSW2-004`) — unchanged from Phase 2.
**Result (after Phase 5D's fix, see `PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md`):** 80 total, **80
passed**, 0 failed.

## Group 5 — Consolidated Benchmark

**Command:** `python -m benchmarks.phase3_consolidated_eval`
**Result (before Phase 5D):** 150 total, 149 passed, 1 failed (`CHF3-020`, the pre-existing Phase-3-era
stale expectation — unchanged, not touched).
**Result (after Phase 5D):** 150 total, **149 passed**, 1 failed (`CHF3-020` only — `TSW2-004`, which
was the OTHER historical failure, now passes because it is part of the merged Phase 2 case set).

No benchmark expectation was edited to inflate a score: `CHF3-020`'s case in
`benchmarks/phase3_consolidated_eval.py` is untouched, exactly as Phase 4 left it, for the same
documented reason. `TSW2-004`'s and `AMB2-008`'s cases in `benchmarks/phase2_conversation_cases.py`
WERE edited — this is disclosed and justified in full in
`PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md`, because (unlike `CHF3-020`) both cases' own original text
explicitly stated they were expected to fail "until that gap is closed," i.e. their own authors
anticipated and intended this exact update once fixed.

## Acceptance Criteria (brief §5B)

- All executed, approved offline regression groups: **100% pass** — confirmed (Groups 1–3, and Group 4
  after the Phase 5D fix).
- No new chart-factuality regression — confirmed (Group 1 unchanged).
- No new authentication regression — confirmed (Group 2 unchanged).
- No weakening of existing safety guards — confirmed; see the full combined-suite run in
  `PHASE5_COMBINED_REGRESSION_REPORT.md`, which includes the safety-regression suite explicitly.
- All exclusions explicitly listed — none beyond the standing, brief-mandated exclusion of
  `tests/test_integration.py`.
- No external API call — confirmed; no network-capable fixture or decorator was present in any file
  run this phase (each was individually inspected first).

See `PHASE5_PHASE4_COMPARISON.md` for the explicit before/after diff and
`PHASE5_COMBINED_REGRESSION_REPORT.md` for the final, full-suite figures after every Phase 5 change.
