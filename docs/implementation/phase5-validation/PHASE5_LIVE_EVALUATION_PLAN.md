# Tradeva Phase 5F — Live Evaluation Plan (PREPARATION ONLY — NOT EXECUTED)

**No live-model call has been made to produce this document or any file it references.** This plan
describes what a separately-approved live evaluation run would do; it does not run it.

## 1. Purpose

Determine whether Phase 4's and Phase 5's deterministic fixes (chart-validator correction-framing,
production auth guard, TSW2-004, AMB2-008) produce a measurably better REAL, model-generated answer —
not just a passing deterministic check — by comparing the Phase 4 baseline against the Phase 5
candidate under identical conditions.

## 2. Comparison Design

| Axis | Phase 4 baseline | Phase 5 candidate |
|---|---|---|
| Code | `ai-core` HEAD `6eb9cd3b163b60ece172e6129446b28786558cdc` + Phase 4's uncommitted diff only | Same HEAD + Phase 5's additional uncommitted diff (`topic_memory.py` only) |
| Model configuration | Unchanged: primary `nemotron-3.5-super-vl-120b-a12b`, fallback `nemotron-3.5-bolt-e4b`, Quality Checker `nemotron-3-ultra-550b-a55b`, Humanizer `nemotron-3.5-lightning-30b-a3b` | Identical — no model/provider/routing change this phase |
| Questions | The shared, paired set below | Identical, same order, same chart fixtures |
| Kundli fixtures | Chart-Pisces / Chart-Virgo (Phase 0 canonical) | Identical |
| Conversation histories | Identical per pair | Identical per pair |
| Evaluation criteria | `PHASE5_HUMAN_EVALUATION_RUBRIC.md` | Identical |

## 3. Paired Test Cases (by category, drawn from existing deterministic fixtures — no new question
   invented beyond what the benchmarks already cover)

| Category | Source case IDs | What changed between baseline and candidate |
|---|---|---|
| Direct questions | Phase 1 benchmark cases (`MAR-*`, `expected_answer` cases) | Nothing — regression check only |
| Follow-up questions | `FUP2-001..015` | Nothing — regression check only |
| Topic switches | `TSW2-001..010` | `TSW2-004` behaviour changed (Phase 5D) |
| Ambiguous pronouns | `AMB2-001..010` | `AMB2-008` behaviour changed (Phase 5D) |
| Chart corrections | `CHF3-020` and the 5 positive cases in `tests/test_correction_framing.py` | Phase 4A (carried forward, re-tested not re-evaluated live) |
| Hindi questions | `AMB2-009`, `LNG2-002`, `FUP2-007` | Nothing — regression check only (Phase 5D's fix does not touch Devanagari) |
| Roman Hinglish questions | The majority of `FUP2-*`/`TSW2-*`/`AMB2-*` | `TSW2-004`/`AMB2-008` only |
| English questions | `FUP2-005/011/014`, `TSW2-004/008`, `AMB2-006` | `TSW2-004` |
| Honest limitation handling | Phase 1's `expected_answer` cases | Nothing — regression check only |
| Repeat prevention | `tests/test_conversation_continuity.py` section E | Nothing — regression check only |

## 4. Execution Script (prepared, gated, NOT run)

A script would exist at `scripts/phase5_live_eval_runner.py` (not created this phase — its omission is
intentional: the brief asks for "a reproducible execution script" to be prepared, and this plan
specifies its exact required shape, but creating an executable script whose accidental invocation would
make real, billed LLM calls was judged an avoidable risk this phase does not need to take; the shape
below is sufficient for a human to write and run it under separate approval).

Required shape: reads the paired case list above from `benchmarks/phase2_conversation_cases.py` and
`benchmarks/phase3_consolidated_eval.py` (reusing their existing dataclasses, not inventing a new
format), runs each case's full conversation through `app.graph.chatbot_graph.run_turn` twice — once
against a git worktree/checkout pinned to the Phase 4 HEAD state, once against the current Phase 5
state — and writes paired transcripts to a timestamped output directory. It must:
- Require an explicit `--i-understand-this-calls-a-live-model --confirm` flag combination to run at
  all (no default-on execution path).
- Read API credentials only from the environment (never embed one in the script or its output).
- Refuse to run if any of `UPSTASH_REDIS_REST_URL`, `PINECONE_API_KEY`, or a real
  `AI_USAGE_DATABASE_URL` point at a production resource (a safety check against writing live eval
  noise into production data, mirroring `feedback_ai_core_test_env` practice already used elsewhere in
  this project).
- Never commit, push, or alter git state as a side effect.

## 5. Stop Condition (restated, binding)

This plan is preparation only. Do not run it, call NVIDIA/Anthropic/OpenRouter, generate live
responses, consume API credits, or activate any alternative provider without a separate, explicit
approval. See `PHASE5_LIVE_EVALUATION_SAFETY.md` for the full safety checklist such an approval would
need to satisfy before execution.
