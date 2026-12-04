# Tradeva Phase 6 — Integration and Merge Plan (STOP — awaiting approval before any push/merge)

## Current State (exact, verified)

- Isolated local branch `phase6-merge-main`, final commit `8ae2587`, built on top of this phase's own
  `feat/nvidia-kundli-chatbot` commit `ae7d0b7` (already pushed to `upstream` earlier this phase) merged
  with `upstream/main` (`95b51a5`, the post-rollback state).
- **Not pushed anywhere.** `git branch -a` confirms `phase6-merge-main` exists only locally. The
  primary `ai-core` repository's checked-out branch (`feat/nvidia-kundli-chatbot`) is still exactly at
  `ae7d0b7`, untouched by any of this merge work — confirmed.
- 2,270/2,271 offline tests passing (1 environment-only failure, explained), 80/80 Phase 2 benchmark,
  149/150 Phase 3 benchmark (1 pre-existing, explained, unrelated failure), and a 4-case real-NVIDIA-API
  smoke test with zero failures.

## What Merging This Would Actually Do

Fast-forwarding `main` to this branch's tip would: (1) restore every Phase 0–5 improvement plus all of
PR #12's runtime/safety/privacy/test infrastructure the rollback had deleted (see
`PHASE6_RESTORATION_AUDIT.md`), (2) NOT change any model id, provider, or routing (confirmed,
`PHASE6_NVIDIA_CONFIG_AND_VALIDATION.md`), (3) NOT touch Render or any production environment variable,
(4) leave the genuinely-separate Anthropic-Humanizer-comparison R&D track exactly as untouched/
unreviewed as it already was (it was never part of any commit this phase touched).

## Exact Steps to Complete Integration (NOT yet executed — awaiting the user's go-ahead)

1. Push `phase6-merge-main` to `upstream` as a new, clearly-named branch (e.g.
   `release/phase0-5-restore-2026-12-04`) — NOT directly to `main` — so it is reviewable on GitHub
   first, consistent with the brief's own PR-based workflow.
2. Open a pull request from that branch into `main` (or, if the user prefers, directly fast-forward
   `main` locally and push — a decision for the user, not mine to make unilaterally, since the first
   option is reviewable and reversible and the second is not).
3. Confirm, immediately before any push, that `upstream/main` has not moved again since this
   investigation began (re-`git fetch upstream main` and re-check `git rev-parse upstream/main`
   against `95b51a5`).
4. **Never force-push.** If `main` has moved, re-merge (not rebase, not reset) and re-test before
   proceeding.

## What This Phase Does NOT Do (per the brief's strict boundaries, restated)

- Does not push `phase6-merge-main` or any equivalent to `upstream` or `origin`.
- Does not open a pull request.
- Does not fast-forward or merge `main` itself.
- Does not deploy, does not touch Render, does not change any environment variable.
- Does not activate Anthropic, does not change `LLM_PROVIDER`, does not change any model id.

## Recommendation

The restored candidate is **evidence-backed and internally consistent**: every required runtime/
safety/privacy module is present and tested, the two real regressions found during restoration were
root-caused and fixed (not papered over), and a real NVIDIA API smoke test succeeded cleanly. The
original safety-incident investigation found no evidence of a content-safety-guard failure — the
rollback's own documented reason was reliability, and the specific reliability fixes (Bolt rate
limiting, Redis circuit breaker) that were already in flight before the rollback are both restored and
tested here.

**Recommended next step, not yet taken**: push `phase6-merge-main` to a new, separate branch on
`upstream` (not `main`) so the user (or a reviewer) can inspect the actual diff on GitHub before
deciding whether to merge it into `main` directly, run a larger live-evaluation pass first (reusing
`scripts/phase5_live_eval_runner.py`), or stage it elsewhere first. **Awaiting explicit instruction on
which of these to do — none has been done.**
