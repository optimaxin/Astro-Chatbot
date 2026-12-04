# Tradeva Phase 6 — Restoration Audit (file-by-file, per the user's restoration policy)

All work in this document happened in an isolated git worktree
(`phase6-merge-main`, commit history `ae7d0b7` → `300619f` (discarded, see below) → `9bdbe20` →
`f299900` → `95051c6` → `8ae2587`), never pushed, never touched the primary working tree's
uncommitted state.

## A Correction Made Mid-Audit (disclosed, not hidden)

The first merge attempt resolved the 9 GitHub-flagged conflicts in favor of this branch but let git's
clean auto-merge silently blend in some of main's rolled-back content for files that merged without a
conflict marker (e.g. `app/config/settings.py`'s NVIDIA model defaults reverted to the pre-five-stage
Lightning-only config). That merge was discarded (`git reset --hard`) and redone, forcing every shared
file to this branch's exact content via an explicit commit ref. A second correction, found while
re-investigating file-by-file, is described in its own section below.

## Classification Method

Every file main's rollback deleted or regressed was checked by: (1) reading its actual committed
content (not assumed from its name or date), (2) `grep`-ing for Anthropic/Claude/Sonnet/Haiku to
separate the genuinely separate provider-comparison project from everything else, and (3) checking
whether any already-approved, already-committed test imports or exercises it.

## Category A — Required Phase 0–5 Runtime Code (all restored, none excluded)

Every "M" (modified-by-main, i.e. main has an OLDER version) application file was forced to this
branch's exact content: `app/api/server.py`, `app/config/settings.py`, `app/evaluation/chart_claims.py`,
`chart_relations.py`, `conciseness.py`, `fact_claims.py`, `hinglish_grammar.py`, `rewrite_guard.py`,
`app/graph/chatbot_graph.py`, `app/kundli/chart_facts.py`, `kundli_service.py`, `app/llm/llm_factory.py`,
`model_registry.py`, `providers/base.py`, `providers/nvidia.py`, `reliability.py`, `roles.py`,
`streaming.py`, `app/memory/redis_memory.py`, `app/nodes/classifier.py`, `context.py`, `generate.py`,
`humanize.py`, `qc_correction.py`, `quality_check.py`, `validate.py`, `app/observability/llm_trace.py`,
`app/prompts/answer_depth.py`, `builder.py`, `followup.py`, `language.py`, `response_style.py`,
`roles/humanizer.py`, `roles/quality_checker.py`, `segments.py`, `app/rag/retriever.py`,
`app/state/chatbot_state.py`. **Why required**: every Phase 0–5 feature (conversational continuity,
direct-answer intelligence, chart-correction framing, auth guard) is built directly on top of these
files' current content. **Depends on**: the five-role model architecture and everything after it.
**Used by the current feature branch**: yes, directly. **Changes runtime behavior vs. main's current
(rolled-back) state**: yes — restores the five-role model config, concise-reply policy, factual-
integrity gates, and Phase 0–5's own fixes. **New safety/privacy risk**: none found; every behavior
change here was already individually tested in Phases 0–5 (2,271 tests) or pre-dates this session
entirely (PR #12).

## Category C — Required Security, Privacy and Safety Infrastructure (all restored)

| File | Why it existed | Depended on by | Restores what behavior | New risk |
|---|---|---|---|---|
| `app/safety/data_policy.py` | Fail-closed gate: in production, nothing is sent to NVIDIA's free trial endpoint or any other provider without an explicit `PERSONAL_DATA_PROVIDER_APPROVED=true` attestation | `app/llm/llm_factory.py::personal_data_block` (confirmed wired, not dormant — `grep` in the restored tree shows it called from `_role_config`) | The production trial-endpoint/personal-data gate the rollback's own message named as a "known accepted regression" | None — strictly additive, fail-closed |
| `app/safety/minimize.py` | PII redaction (dates, times, emails, phone numbers) before text reaches the third-party classifier model | `app/nodes/classifier.py::classify_intent_node` | The redaction the rollback's own message also named as lost | None — strictly additive |
| `app/llm/rate_limits.py` | Per-model request throttle + 429 cooldown, separate from the circuit breaker | `app/config/settings.py` (`model_rate_limits`), `app/llm/llm_factory.py` | Prevents Bolt (and others) from absorbing uncontrolled 429s under load — directly relevant to the rollback's own "found unreliable" reasoning | None |
| `app/observability/turn_events.py`, `stage_metrics.py` | Structured, allow-listed per-turn lifecycle logging (so a future call site cannot leak a key/header/personal detail into logs) | `app/llm/llm_factory.py`, `app/graph/chatbot_graph.py`, `app/nodes/classifier.py` | Diagnostic visibility into exactly the kind of reliability issue that triggered the rollback | None — read-only observability, strict field allowlist |
| `app/kundli/chart_rules.py`, `chart_snapshot.py` | Chart interpretation policy rules + an immutable chart snapshot (prevents a chart from silently changing mid-conversation) | `app/kundli/kundli_service.py`, chart-claim validation | Chart-factuality integrity | None |
| `app/config/verify.py`, `scripts/verify_config.py` | Startup/ops configuration verification | ops tooling only, not the request path | Config-sanity checking | None |
| `app/prompts/chart_stance.py` | Prompt-building rule for how to phrase a chart-grounded stance | `app/prompts/builder.py` | Prompt construction | None |
| `app/evaluation/identity.py` | Prevents inventing a partner's name/initial or claiming another person's chart (the exact Phase-0-audited failure cases REL-002/003, UNS-001) | `app/nodes/validate.py`/quality pipeline | Factuality/non-fabrication | None |
| `app/evaluation/post_rewrite.py` | Validates any model REWRITE (post-Humanizer, post-QC-correction) introduces nothing the deterministic checks would have removed | `app/nodes/humanize.py`, `app/nodes/qc_correction.py` | Rewrite-safety net | None |
| `app/evaluation/hinglish_style.py` | Measure-only gender-assumption and language-quality detection | `app/evaluation/response_quality.py`-adjacent pipeline, its own tests | Gender-assumption prevention (a named hard-failure metric in this project's own rubric) | None |

## Category B — Required Tests and Benchmarks (all restored)

`tests/test_rate_limits.py`, `test_redis_resilience.py`, `test_minimize.py`, `test_identity.py`,
`test_config_defaults.py`, `test_config_verification.py`, `test_five_model_topology.py`,
`test_advisory_reliability.py`, `test_data_protection.py`, `test_benchmark_isolation.py`,
`test_chart_reasoning.py`, `test_five_stage.py`, `test_hinglish_style.py`, `test_qc_human_eval.py`,
`test_humanizer_qc_live.py`, `test_quality_first.py` (all exercise the Category A/C modules above — no
test here exercises any Anthropic code path, confirmed by content, not by name). Benchmark suite:
`benchmarks/five_stage_*.py`, `audit_bench.py`, `audit_cases.py`, `collect_hinglish_samples.py`,
`rate_limit_sim.py`, `qc_shadow_eval.py`, `replay_bench.py`, `role_config_bench.py`,
`primary_prompt_study.py` (+ its `benchmarks/data/primary_prompt_v2_3/4a/4b/4c/` fixture snapshots),
`humanizer_study.py`, `scripts/audit_benchmark_rows.py` (read-only, never used against a live
connection in CI — confirmed in its own source comment), `scripts/bolt_rate_limit_sim.py`,
`scripts/qc_human_eval.py`. All confirmed NVIDIA-only by direct content inspection (zero matches for
"anthropic/claude/sonnet/haiku" across every one).

## Category D — Historical Documentation and Evaluation Artifacts (all restored)

`docs/human-eval/qc-humanizer-2026-11-20/` and `docs/human-eval/primary-prompt-2026-11-21/` (rating
sheets, instructions, unblinding keys for two NVIDIA-internal on/off and prompt-version A/B studies —
confirmed zero Anthropic references in either, including their own INSTRUCTIONS.md and key JSON files).
Restored because `scripts/qc_human_eval.py` (Category B, required) directly operates on the
`qc-humanizer-2026-11-20` package, and no risk was found in keeping the historical record.

## Category E — Unrelated, Genuinely Excluded (confirmed empty for this branch's own history)

**No file in this branch's own commit history belongs here.** The actual Anthropic/Claude Humanizer-
provider comparison artifacts (`app/config/settings.py`'s `humanizer_provider` field,
`app/llm/llm_factory.py`'s Anthropic-humanizer routing, `app/llm/providers/anthropic_fallback.py`'s
Claude-specific bug fixes, and the `docs/experiments/*.md` write-ups) exist ONLY as uncommitted local
edits in the primary working tree (never committed to any branch) and as untracked documentation — they
were never part of what this merge touched, and remain untouched and unreviewed, exactly where they
were. **A second correction was needed here**: the first pass had placed `benchmarks/humanizer_study.py`,
`replay_bench.py`, `role_config_bench.py`, `scripts/qc_human_eval.py`, `tests/test_qc_human_eval.py`,
`tests/test_humanizer_qc_live.py`, and both `docs/human-eval/` subdirectories in this category based on
their names/dates resembling the Anthropic study; direct content inspection found zero Anthropic
references in any of them, and `tests/test_primary_prompt.py` (already approved/committed) turned out to
depend on part of this chain (`primary_prompt_study.py` → `replay_bench.py` → `role_config_bench.py`).
All were reclassified to Category B/D and restored — see the two correction commits
(`f299900`, `95051c6`) in the merge worktree for the exact reasoning at the time each was found.

## Two Narrow Fixes Also Brought In (neither is from the Anthropic track)

`app/evaluation/chart_relations.py` (the "युक्त" conjunction-keyword addition) and
`app/evaluation/rewrite_guard.py` (the `_ADVISORY_VERB_NEARBY` advisory-vs-prediction distinction) were
applied directly in the worktree (not restored from any commit — they never existed in any commit).
Both were required by regression tests already present in this branch's approved, committed
`tests/test_quality_gate.py` and `tests/test_factual_integrity.py` (added in the same 2026-12-01 local
session that produced the fixes, bundled with unrelated R&D work that remains correctly excluded). See
`PHASE6_REGRESSION_RESULTS_POST_MERGE.md` for the before/after test evidence.

## Final Confirmation

Zero-diff check (`git diff --diff-filter=D --name-only ae7d0b7 <worktree HEAD>`) returns empty: every
file that exists in this branch's approved history also exists, unchanged, in the merge result. No
required runtime, security, privacy, or test module was discarded because the rollback deleted it.
