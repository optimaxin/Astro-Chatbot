# Tradeva Phase 6 — Post-Merge Regression Results

All commands run in the isolated worktree (`phase6-merge-main`, final commit `8ae2587`), never the
primary tree, never pushed. `UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/`PINECONE_API_KEY`/
`AI_USAGE_DATABASE_URL` blanked. `tests/test_integration.py` not read, imported, or run.

## Combined Approved Offline Suite

**Command:** the same 31-file list used throughout Phase 5/6 (`PHASE6_REGRESSION_RESULTS.md`), plus
`tests/test_chatbot_mvp.py` run separately.

**Result: 2,270 of 2,271 collected tests passed; 1 skipped; 1 failed — both the SAME test
(`test_switching_provider_rebuilds_the_client` / its sibling skip in `test_classifier_and_prompt.py`),
both solely because this isolated worktree has no `.env` file (no `OPENROUTER_API_KEY`), confirmed by
running the identical test in the primary tree (which has real credentials), where it passes.** This
is a worktree-environment artifact, not a regression — restated explicitly, not glossed over.

## Benchmarks

```
python -m benchmarks.phase2_conversation_cases   → {"total": 80, "passed": 80, "failed": 0}
python -m benchmarks.phase3_consolidated_eval    → {"total": 150, "passed": 149, "failed": 1}
```
Identical to every prior phase's result. The one Phase 3 failure is `CHF3-020` — the same pre-existing,
documented, stale expectation (`PHASE4_CHART_VALIDATOR_IMPLEMENTATION.md`), unrelated to this merge.
**150/150 is not claimed.**

## Two Real Regressions Found and Fixed During This Phase (full honesty, not hidden)

1. `tests/test_quality_gate.py::test_conjunction_claims_are_checked_against_the_engine`'s Hindi "युक्त"
   case and `tests/test_factual_integrity.py::test_a_rewrite_that_urges_an_action_is_not_added_certainty`
   (3 parametrized cases) failed on the first fully-restored pass, because the already-committed tests
   depended on two narrow fixes that had never been committed anywhere (only existed as uncommitted
   local edits in the primary tree, in a separate not-yet-reviewed session). Both fixes were applied
   directly and are now covered by their own passing tests — see `PHASE6_RESTORATION_AUDIT.md`'s
   "Two Narrow Fixes" section for the exact diffs and reasoning.
2. `tests/test_primary_prompt.py`'s three "arm_a/arm_b" tests errored (ModuleNotFoundError) when
   `benchmarks/primary_prompt_study.py` and its data fixtures were initially excluded as presumed
   Anthropic-comparison artifacts — they are not (confirmed by content, zero Anthropic references).
   Restored; see `PHASE6_RESTORATION_AUDIT.md`'s Category E correction.

## No Other Regression Found

Every other test in the 31-file suite, and both benchmarks, produced identical results to Phase 5's
own final numbers before this main-rollback situation was discovered.
