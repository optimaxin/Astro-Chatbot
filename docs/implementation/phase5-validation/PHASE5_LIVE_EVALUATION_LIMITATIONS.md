# Tradeva Phase 5F — Live Evaluation Limitations

## STATUS: EXECUTED — limitations below cover both the plan and the real run's own findings

## 0. Post-Execution Limitations (from the real run, 2026-12-04)

- **Single pass per version, no repeated-run variance estimate.** Each of the 95 cases ran exactly
  once per version. Latency and fallback-rate numbers in `PHASE5_PHASE4_VS_PHASE5_COMPARISON.md` are
  therefore NOT attributed to the code change (explicitly stated there) — a single sample cannot
  separate code effect from ordinary serving variance. The deterministic metrics (factuality,
  language, repetition) do not have this limitation, since they are code-level checks on fixed text,
  not samples of a distribution.
- **95 distinct cases, not the originally planned 150.** `PHASE5_LIVE_BENCHMARK_SELECTION.md` planned
  150 (with category-overlap counting); the executed runner (`scripts/phase5_live_eval_runner.py`)
  implements a curated 95-case subset of that plan — every one of the 95 is still real, pre-authored
  text (no invented question), but the full 150-case breadth was not all transcribed into the runner
  given this session's scope. This is disclosed here rather than silently reporting 95 as if it were
  150.
- **Only the two directly-targeted deterministic metrics (chart factuality, language preservation,
  repetition) were scored automatically; directness/naturalness/conciseness were not** — correctly
  deferred to human evaluation (still PENDING, `PHASE5_HUMAN_EVALUATION_RESULTS.md`), not approximated
  by an LLM judge, per the brief's explicit instruction not to treat an automated evaluator as ground
  truth for subjective quality.
- **`REPLV-*` repetition conversations are constructed** (an existing question, then a generic
  re-explain request, then the same question again) rather than drawn verbatim from a pre-authored
  fixture — flagged in `PHASE5_LIVE_BENCHMARK_SELECTION.md` already, re-confirmed here now that real
  results exist from them (`REPLV-008` flagged identically in both versions — a pre-existing
  repeat-guard behaviour, not something this phase changed).
- **The Phase 4 baseline was reconstructed, not checked out from git history.** `app/nodes/
  topic_memory.py` has never been committed (it is untracked in every phase, see `PHASE5_REPOSITORY_
  PRESERVATION.md`), so there is no git ref to `git show` the Phase 4 state from. The baseline content
  used for the Phase 4 pass was manually reconstructed from this session's own edit history (the exact
  3-change diff documented in `PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md`) and verified correct BEFORE
  the live run by re-running the Phase 2 offline benchmark against it (confirmed 78/80 — the 2 expected
  pre-fix failures) and verified RESTORED correctly AFTER the live run (byte-identical diff against the
  saved Phase 5 copy, plus the Phase 2 benchmark returning to 80/80 and `tests/test_phase5_topic_
  continuity.py`/`test_conversation_continuity.py` both passing again).

## 1. Preparation-Stage Limitations (known before execution, still accurate)

1. **`quality_checker_mode=shadow` (the current default, unchanged for this evaluation) means the
   Quality-Checker-triggered correction/rewrite path is only sampled (~10%), not exercised on every
   turn.** A live run under this plan will therefore under-observe that specific path relative to a
   hypothetical `live`-mode run — by design, since changing it would violate "do not change provider
   configuration to make evaluation easier." The deterministic chart-claim validator itself (Phase 4A's
   actual fix) is unaffected by this and is exercised on every turn regardless.
2. **Model nondeterminism was not measured** — superseded by §0's first item: each case ran once per
   version, with no repeated-run variance estimate performed.
3. **The executed "topic switching" cases are exactly `TSW2-001..010`** — the 5 additionally-planned
   constructed pairs from `PHASE5_LIVE_BENCHMARK_SELECTION.md` were not included in the final 95-case
   runner (see §0's second item on the 95-vs-150 scope reduction).
4. **This evaluation measures Phase 4 vs Phase 5's code difference only** (`topic_memory.py` and its
   2 benchmark-case updates). It does NOT re-evaluate Phase 1/2/3's own changes against a PRE-Phase-1
   baseline — that comparison was Phase 1–3's own responsibility and is not repeated here.
5. **No dollar cost figure is meaningful for this run** (`PHASE5_LIVE_EVALUATION_BUDGET.md` §4) because
   the project's own pricing table records $0.00 for every NVIDIA model in use (free/beta tier) — the
   real constraint is call count and rate limits, not spend, and this plan's "budget" should be read as
   a call/token/time ceiling, not a cost ceiling.
6. **Anthropic was confirmed disabled for both runs** — `scripts/phase5_live_eval_runner.py` asserts
   `settings.flags.humanizer_provider != "anthropic"` at the start of `run()` and logs the resolved
   value; both runs' stderr logs confirm `humanizer_provider=nvidia`. No Anthropic call occurred.
