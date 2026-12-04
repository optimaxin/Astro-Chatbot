# Tradeva Phase 5 — Baseline Metrics (before any Phase 5 code change)

All figures below are real, executed command results captured at the start of Phase 5, before
`app/nodes/topic_memory.py` or any other application file was touched. They establish the "before"
numbers that `PHASE5_PHASE4_COMPARISON.md` and `PHASE5_COMBINED_REGRESSION_REPORT.md` diff against.

## 1. Phase 2 Benchmark (before Phase 5B)

**Command:** `python -m benchmarks.phase2_conversation_cases`
**Result (re-executed, unchanged from Phase 2/3/4):** 80 total, 79 passed, 1 failed (`TSW2-004`).
`AMB2-008` passes but is annotated as a known limitation (see `PHASE2_BENCHMARK_RESULTS.md`).

## 2. Phase 3 Consolidated Benchmark (before Phase 5B)

**Command:** `python -m benchmarks.phase3_consolidated_eval`
**Result (re-executed, unchanged from Phase 4):** 150 total, 149 passed, 1 failed (`CHF3-020`, the
Phase-3-era stale expectation explained in `PHASE4_CHART_VALIDATOR_IMPLEMENTATION.md` — not a Phase 4
regression). Both `TSW2-004` and `AMB2-008` enter this total via the merged Phase 2 category map,
consistent with item 1.

## 3. Approved Offline Test Suite (before Phase 5B/C/D)

**Command:** the exact 29-file list from `PHASE4_REGRESSION_RESULTS.md` §D.
**Result (re-executed):** 2,241 tests collected, all passing. Identical to the count Phase 4 reported
at its own completion — confirms zero drift since Phase 4 ended.

## 4. What These Numbers Mean for Phase 5

- Chart-validator and authentication-guard protections are unchanged and intact (items 1–3 above).
- `TSW2-004` and `AMB2-008` are the two specific, pre-existing gaps Phase 5D targets.
- No session-isolation numeric baseline exists yet because no SES5-series test existed before Phase 5
  — `PHASE5_SESSION_ISOLATION_TEST_RESULTS.md` is this phase's first measurement of that area, not a
  before/after comparison.

See `PHASE5_PHASE4_COMPARISON.md` for the after-Phase-5B figures (identical, since Phase 5B made no
code change) and `PHASE5_COMBINED_REGRESSION_REPORT.md` for the final, post-Phase-5D figures.
