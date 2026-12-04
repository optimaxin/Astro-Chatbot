# Tradeva Phase 5F.7 — API Budget and Safety Controls (PROPOSAL ONLY — NOT EXECUTED)

## 1. Per-Turn Call Estimate (derived from the real, unmodified pipeline — `app/graph/chatbot_graph.py`)

| Call | Fires on | Rate |
|---|---|---:|
| Classifier (`ROLE_CLASSIFY`, `poolside/laguna-xs-2.1`) | Only when `topic_memory.resolve_reference` defers (per Phase 2's finding, roughly half of follow-up-shaped turns; all first turns) | ~0.7/turn |
| Main answer (`ROLE_MAIN`, `nemotron-3.5-super-vl-120b-a12b`, or fallback `nemotron-3.5-bolt-e4b` on a retry/circuit-open) | Every turn | 1.0/turn |
| Humanizer (`ROLE_HUMANIZE`, `nemotron-3.5-lightning-30b-a3b`) | Every turn (`humanizer_mode=live`, the current default — unchanged) | 1.0/turn |
| Quality Checker (`ROLE_QUALITY`, `nemotron-3-ultra-550b-a55b`) | A SAMPLE only (`quality_checker_mode=shadow`, current default — unchanged, see `PHASE5_PRE_LIVE_AUDIT.md` §4) | ~0.1/turn |
| Evaluator (`ROLE_EVALUATE`, RAG groundedness judge) | Only when `enable_evaluation`/RAG retrieval actually fires for the turn's intent | ~0.2/turn (conservative) |

**Estimated average: ~3.0 LLM calls per turn** (0.7 + 1.0 + 1.0 + 0.1 + 0.2, rounded up for retry
margin).

## 2. Total Call Estimate

- ~235 turns (per `PHASE5_LIVE_BENCHMARK_SELECTION.md`) × ~3.0 calls/turn × **2 runs** (Phase 4 baseline
  + Phase 5 candidate) = **≈ 1,410 LLM calls total**.
- Retry margin: `max_retries=2`, `rate_limit_max_retries=1` (existing, unchanged settings) could add up
  to ~30% more calls in the worst case (every call retried once) — **upper bound ≈ 1,850 calls.**

## 3. Token Estimate

| Component | Est. tokens/call |
|---|---:|
| Main-answer input (system prompt + chart facts + history) | ~1,800 |
| Main-answer output | ~350 |
| Classifier input/output | ~400 / ~60 |
| Humanizer input/output | ~500 / ~350 |
| Quality Checker input/output | ~1,200 / ~250 |
| Evaluator input/output | ~800 / ~150 |

Weighted by the call-mix in §1: **≈ 1,900 tokens/call average** → **≈ 1,410 × 1,900 ≈ 2.7M tokens**
total for the planned run (≈ 3.5M at the upper-bound call count).

## 4. Cost Estimate

`settings.pricing.for_model(...)` resolves to **(0.0, 0.0)** for every NVIDIA model used
(`nvidia/nemotron-3.5-super-vl-120b-a12b`, `nemotron-3.5-bolt-e4b`, `nemotron-3-ultra-550b-a55b`,
`nemotron-3.5-lightning-30b-a3b`) and for the classifier (`poolside/laguna-xs-2.1`) — confirmed by
direct query against the live settings object, not assumed. **This project's own pricing configuration
records $0.00 for this NVIDIA beta/free-tier catalogue.** The real constraint is therefore the rate
limit and call-count budget below, not a dollar figure — reported honestly rather than inventing a
per-token price the project's own config does not have.

## 5. Proposed Hard Limits (bounded, non-negotiable once approved)

- **Max LLM calls for this run: 2,000** (above the 1,850 upper-bound estimate, as a hard ceiling — the
  run aborts if reached, it does not silently continue).
- **Max wall-clock duration: 3 hours** (the primary model's 15/min rate limit, 2 concurrent, naturally
  paces ~235×2=470 main-model calls at ≥16 minutes minimum; 3 hours gives ample margin for retries/
  cooldowns without an indefinite run).
- **Concurrency: bounded to 2** (matching `model_rate_limits`'s own `:2` concurrency figure for the two
  primary/fallback models — no additional concurrency is introduced).
- **No automatic repeated run after a failure** — a failed case is recorded as `generation_failed` and
  the run proceeds to the next case; the whole run is never silently restarted.
- **No fallback to a different provider** — if NVIDIA is unavailable (circuit open, repeated timeouts),
  the run halts and reports this, it does not switch to OpenRouter, Gemini, or Anthropic.
- **Fixed test inputs only** — every input is a byte-identical fixture question/history from
  `PHASE5_LIVE_BENCHMARK_SELECTION.md`, never generated or paraphrased at run time.
- **No production credential or real user data in the script or its output** — API keys read only from
  the environment; output files contain only the synthetic Chart-Pisces/Chart-Virgo fixture data.
- **No change to any provider default** — `quality_checker_mode`, `humanizer_mode`,
  `humanizer_provider`, and every model id are used exactly as currently configured (§1 of
  `PHASE5_PRE_LIVE_AUDIT.md`).

## 6. If the Budget Is Exceeded

The run stops immediately (per brief §F7) — no partial-result extrapolation, no "close enough" claim.
Whatever cases completed before the stop are reported as completed; the rest are reported as
`not_run`, never silently omitted from the final count.
