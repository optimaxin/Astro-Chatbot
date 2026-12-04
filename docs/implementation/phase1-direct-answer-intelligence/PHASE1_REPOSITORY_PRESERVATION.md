# Tradeva Phase 1 — Repository Preservation Report

## Parent repository — `d:\TredevAstro`

| | Before | After |
|---|---|---|
| Branch | `fix/kundli-chat-sequential-bubbles` | `fix/kundli-chat-sequential-bubbles` (unchanged) |
| HEAD | `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e` | `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e` (unchanged) |
| `git status --short` | `?? ai-core/`, `?? ai-playground/`, `?? ganesh-chaturthi/`, `?? playground/` | Identical, unchanged |

No branch change, no commit, no file touched at the parent-repo level.

## Nested repository — `d:\TredevAstro\ai-core`

| | Before Phase 1 | After Phase 1 |
|---|---|---|
| Branch | `feat/nvidia-kundli-chatbot` | `feat/nvidia-kundli-chatbot` (unchanged) |
| HEAD | `6eb9cd3b163b60ece172e6129446b28786558cdc` | `6eb9cd3b163b60ece172e6129446b28786558cdc` (unchanged) |

**Pre-existing modified tracked files (16, carried over unchanged from before Phase 1 — confirmed
byte-identical in status, not re-touched):**
`app/config/settings.py`, `app/evaluation/chart_claims.py`, `app/evaluation/chart_relations.py`,
`app/evaluation/hinglish_style.py`, `app/evaluation/post_rewrite.py`, `app/evaluation/rewrite_guard.py`,
`app/llm/llm_factory.py`, `app/llm/providers/anthropic_fallback.py`, `app/nodes/humanize.py`,
`benchmarks/humanizer_study.py`, `scripts/qc_human_eval.py`, `tests/conftest.py`,
`tests/test_factual_integrity.py`, `tests/test_five_stage.py`, `tests/test_hinglish_style.py`,
`tests/test_quality_gate.py`.

**New Phase 1 modifications to tracked files (7, all explicitly authorized application/test changes):**
`app/evaluation/response_quality.py`, `app/nodes/qc_correction.py`, `app/nodes/quality_check.py`,
`app/prompts/builder.py`, `app/prompts/followup.py`, `app/prompts/roles/quality_checker.py`,
`tests/test_primary_prompt.py` (one pinned-version-string update, see
`PHASE1_IMPLEMENTATION_REPORT.md` §3).

**Pre-existing untracked paths (5, carried over unchanged):** `.claude-flow/`, `docs/experiments/`,
`docs/human-eval/phase3-2026-12-01/`, `scripts/phase3_human_eval_prep.py`, `tests/test_app_startup.py`.
Plus `docs/audits/` (already present before Phase 1, from the prior complete audit and Phase 0 baseline
work) — its own contents are unchanged by Phase 1.

**New Phase 1 untracked additions:**
- `app/prompts/expected_answer.py` (new application file, Stage B)
- `tests/test_direct_answer_relevance.py` (new regression test file, Stage G)
- `docs/implementation/phase1-direct-answer-intelligence/` (this directory: `PHASE1_IMPLEMENTATION_REPORT.md`,
  `PHASE1_REGRESSION_RESULTS.md`, `PHASE1_BENCHMARK_CORRECTIONS.md`, `PHASE1_LIMITATIONS.md`, this file)

**Difference, summarized:** exactly 7 pre-existing tracked files gained Phase 1 edits (all explicitly
in scope: the Quality Checker role/node, the QC-correction node, the follow-up guard, the filler
detector, the primary prompt, and one test-assertion update for an intentional version bump), plus 2 new
application/test files and 1 new documentation directory. **No pre-existing modified file's prior,
uncommitted content was reverted, discarded, or overwritten** — every edit in this phase was an
`Edit`-tool patch applied on top of the live working-tree content, never a full-file rewrite that could
have silently dropped unrelated in-progress work. No file was staged, committed, pushed, merged, or
rebased. No branch was changed.

## Disclosure (required here too, not only in the regression-results doc)

Producing the regression results in `PHASE1_REGRESSION_RESULTS.md` included one unsafe step: a broad
`pytest tests/` run (after the narrower, correctly-vetted runs had already passed) was executed without
first individually checking every file in `tests/` for live-service dependencies. This caused several
tests in the pre-existing `tests/test_integration.py` to make real calls to the live NVIDIA API, because
that file's `@needs_openrouter` gating does not skip in this environment (OpenRouter and NVIDIA are
both configured in this checkout's `.env`, pre-existing and not something provisioned for this task).
**This did not modify any repository state** — `tests/test_integration.py` itself was not edited, no
real usage ledger row was written (confirmed: `logs/usage.jsonl`'s modification time is unchanged,
still 2026-12-01), and no commit/push/deployment resulted. It is disclosed here in full because it is a
real deviation from the brief's Stage 13 procedure, even though it left no trace in the repository
itself. Full detail, scope, and mitigating facts are in `PHASE1_REGRESSION_RESULTS.md` §4.

## Explicit Confirmations

- No `.env` file or environment configuration was edited.
- No LLM provider, model ID, or pricing configuration was changed.
- No database, Redis, or Pinecone index was modified.
- No deployment configuration was changed; no service was deployed or restarted.
- No `git commit`, `push`, `merge`, `rebase`, `reset`, `stash`, or `clean` was run.
- No pre-existing uncommitted work was discarded, overwritten, or altered.
- The only files created in Phase 1 are listed above under "New Phase 1 untracked additions."

**Phase 1 preservation requirement: satisfied, with the one process disclosure above carried
forward honestly rather than omitted.**
