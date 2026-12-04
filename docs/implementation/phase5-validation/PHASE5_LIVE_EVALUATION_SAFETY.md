# Tradeva Phase 5F — Live Evaluation Safety Checklist (PREPARATION ONLY — NOT EXECUTED)

This checklist must be satisfied, and explicitly signed off by the user, BEFORE any live-model
evaluation run described in `PHASE5_LIVE_EVALUATION_PLAN.md` is executed. None of it has been done yet.

## Pre-Execution Checklist

- [ ] Explicit, separate approval obtained for THIS specific run (not inferred from Phase 5's own
      approval to investigate/fix/document).
- [ ] `UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/`PINECONE_API_KEY`/`AI_USAGE_DATABASE_URL`
      confirmed blank or pointed at a disposable test resource — never production (per the standing
      `feedback_ai_core_test_env` practice).
  - [ ] API keys for NVIDIA/Anthropic/OpenRouter confirmed present ONLY in the environment, never
      pasted into a script, a prompt, or a committed file.
- [ ] A cost estimate (number of paired cases × turns × model pricing) produced and reviewed before
      the run, not after.
- [ ] `HUMANIZER_PROVIDER` confirmed to still be the default (NVIDIA), not Anthropic, unless the user
      has separately and explicitly authorized activating the Anthropic path for this run specifically.
- [ ] The run writes output only to a new, clearly-named directory under `docs/` or a scratch location
      — never overwrites an existing phase's report.
- [ ] No git commit, push, or branch change occurs as part of the run.
- [ ] The rater-facing CSV (`PHASE5_HUMAN_EVALUATION_TEMPLATE.csv`) is filled from the run's REAL
      output only — no score is ever invented or estimated to fill a gap.

## During Execution

- [ ] Each live call's request/response is logged locally (for audit) but never includes a user's real
      PII — fixture-only data (Chart-Pisces/Chart-Virgo, synthetic questions) is used throughout, per
      every prior phase's own constraint.
- [ ] If any call errors or the provider returns an unexpected shape, the run halts rather than
      substituting a fabricated response.

## After Execution

- [ ] Real pass/fail/score counts are reported with exact denominators — never rounded up, never
      described as "mostly passing" without the number.
- [ ] Any case where the Phase 5 candidate scores WORSE than the Phase 4 baseline on any metric is
      reported, not omitted.
- [ ] This document and `PHASE5_LIVE_EVALUATION_PLAN.md` are updated to show the run occurred, with a
      timestamp and the exact command used, replacing "NOT EXECUTED" with the real status.

## Binding Statement

As of this document's writing, **no item above has been checked, and no live-model call has been
made.** `PHASE5_FINAL_REPORT.md` states this plainly: live-model evaluation was NOT executed, and
human evaluation was NOT executed, consistent with the brief's own expected answer to both questions.
