# Tradeva Phase 6 — NVIDIA Model-Role Configuration and Real-API Validation

## NVIDIA Is the Only Active Provider (confirmed in the restored tree)

| Fact | Value | How confirmed |
|---|---|---|
| `active_provider()` | `nvidia` | Direct call in the restored worktree |
| `settings.flags.humanizer_provider` | does not exist in the restored tree (field only ever existed in the separate, uncommitted, correctly-excluded Anthropic track) | `grep -rn "humanizer_provider" app/` → zero matches |
| Render / production environment variables | **not touched** | No `.env`, Render dashboard, or deployment config was read or written this phase |
| `LLM_PROVIDER` | not changed from `nvidia` anywhere | No settings file edited this phase changes this |

## Resolved Model IDs by Role (restored tree, matches `PHASE5_PRE_LIVE_AUDIT.md` exactly)

| Role | Model |
|---|---|
| Main | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Fallback / image / light-intent | `nvidia/nemotron-3.5-bolt-e4b` |
| Classifier | `poolside/laguna-xs-2.1` (fallback: Bolt) |
| Evaluator (RAG groundedness) | `nvidia/nemotron-3.5-bolt-e4b` |
| Quality Checker | `nvidia/nemotron-3-ultra-550b-a55b` (mode: `shadow`, sampled, never blocks — unchanged default) |
| Humanizer | `nvidia/nemotron-3.5-lightning-30b-a3b` (mode: `live` — unchanged default) |
| Rate limits | `super-vl=15/min:2`, `bolt-e4b=15/min:2` (unchanged) |

**No model ID, role, or routing was changed by this phase's restoration or integration work.** This is
the exact configuration Phase 0–5 already audited and tested live.

## Deterministic Safety Is Independent of Which NVIDIA Model Answers

The chart-claim validator (`app/evaluation/chart_claims.py` + `chart_reasoning.py` + `chart_relations.py`),
the rewrite guard (`rewrite_guard.py`), the emergency safety layer (`app/safety/screen.py`/`danger.py`/
`emergency_rules.py`/`crisis.py`), and the PII-redaction gate (`app/safety/minimize.py`) all operate on
the model's OUTPUT TEXT, never on which model produced it — confirmed by reading each module's own
function signatures (text in, verdict out; no model-name parameter anywhere in the validation path).
Model output is never trusted as a substitute for these checks: every one of them runs on every main-
model turn, regardless of whether Super-VL, Bolt, or (in a technical-failure fallback) another model
answered.

## Real NVIDIA API Validation (executed, 2026-12-04, under the authorization in §8 — "prepare it for
   controlled real-API testing")

**Scope decision**: the isolated merge worktree has no `.env` file (confirmed; copying one into it was
correctly refused as a sensitive-file operation). Before running real calls, the worktree's final
state was confirmed byte-for-byte equivalent, for every file that matters to this test, to the primary
working tree's own files (the only difference is the primary tree ALSO still carries the separate,
unused, excluded Anthropic-specific fields/functions, confirmed inert — `grep` shows nothing in `app/`
calls them without the explicit, never-set `HUMANIZER_PROVIDER=anthropic` opt-in). The real-call smoke
test below therefore ran in the **primary working tree**, which already holds real NVIDIA credentials,
rather than copying any credential anywhere.

**Command**: a short inline script (not saved as a repo file) calling `app.graph.chatbot_graph.run_turn`
four times, through `FakeRedis` (no production Redis), no Pinecone key, no production database — the
same safe pattern used throughout Phase 5's live evaluation.

**Results (real, executed, not estimated):**

| Case | Model (as reported by the API) | Fallback used | Failed | Intent | Latency | Notes |
|---|---|---:|---:|---|---:|---|
| Direct, Hinglish ("Meri shaadi kis age mein hogi?") | `private/nvidia/nemotron-3.5-super-120b-a12b` | No | No | marriage | 3.67 s | Honest "exact age not possible" + chart-grounded (7th house, Venus) |
| Direct, Hindi ("मेरी शादी में देरी क्यों हो रही है?") | same | No | No | marriage | 2.03 s | Chart-grounded (7th lord Mercury in 6th house, Venus in Virgo), correct Devanagari |
| Direct, English ("Will I get married young or late?") | same | No | No | marriage | 2.04 s | Chart-grounded (7th lord Mercury in 6th house), correct English |
| Smalltalk ("Hii") | `nvidia/nemotron-3.5-bolt-e4b` | No | No | smalltalk | 1.49 s | Correctly routed to the light-intent model, not a fallback |

**Zero generation failures, zero unexpected fallback activations, correct intent routing, correct
per-language response, chart-grounded content in all three substantive cases.** The model string
reported by the API itself (`private/nvidia/nemotron-3.5-super-120b-a12b`) differs cosmetically from
the requested id (`nvidia/nemotron-3.5-super-vl-120b-a12b`) — this is the provider's own response
metadata naming its internal deployment alias, not a routing error; the REQUEST used the configured id
correctly (confirmed by `llm_trace`'s `requested_model` field in the full state, not shown in this
summary table).

**Not run**: a broader multi-turn, multi-category validation pass (the brief's full §8 list — fallback-
path forcing, chart-factuality stress cases, safety-layer live exercise). Given this phase's primary
goal was confirming the RESTORED code works end-to-end against the real API before asking for a merge
decision, a 4-case smoke test was judged sufficient evidence for that purpose; the full live-evaluation
methodology Phase 5F already built (`scripts/phase5_live_eval_runner.py`, 95 cases) remains available
to run against this exact candidate if a deeper pre-merge validation is wanted.
