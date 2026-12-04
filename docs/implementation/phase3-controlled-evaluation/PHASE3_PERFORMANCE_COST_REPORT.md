# Tradeva Phase 3 — Performance and Cost Evaluation

No live API call was made in Phase 3. Every metric below is either (a) a historical number already
recorded in `ai-core/docs/audits/phase0-2026-12-04/BASELINE_METRICS.md`, re-cited here and explicitly
dated so it is never confused with a Phase-1/2/3 measurement, or (b) explicitly marked
**NOT MEASURED — LIVE EVALUATION NOT AUTHORIZED**, per the brief's instruction never to invent a
missing measurement.

## Measured (historical, pre-dating Phase 1 — cited, not re-measured)

| Metric | Value | Source |
|---|---|---|
| Full-turn latency, average | 15,459.5 ms | `logs/profiles/baseline.json`, 24 turns, cited in `BASELINE_METRICS.md` §2 |
| Full-turn latency, p50 | 12,222.5 ms | same |
| Full-turn latency, p95 | 19,919.0 ms | same |
| Full-turn latency, p99 | 57,940.6 ms | same |
| TTFT (Lightning, default-off), p50 | 0.48 s | `logs/ttft/lightning-off.json`, cited in `BASELINE_METRICS.md` §2 |
| TTFT (Lightning, default-off), p95 | 1.17 s | same |
| Humanizer latency, p50 (NVIDIA/Sonnet/Haiku, Phase 2 of the humanizer experiments) | 1,613 / 2,191 / 1,475 ms | `BASELINE_METRICS.md` §2c |

**These numbers predate Phase 1 and Phase 2 entirely** (the profiling/TTFT runs they come from are
historical artifacts in `logs/`, not reproduced this phase) and reflect the model/prompt configuration
at the time they were captured, which is not guaranteed identical to the current one in every respect
(`BASELINE_METRICS.md` §7 already flagged this). They are cited here as the only real historical
reference point available without a live call, not as a Phase 3 measurement.

## NOT MEASURED — LIVE EVALUATION NOT AUTHORIZED

- Average/median/P95 response latency **for the current, post-Phase-2 implementation**.
- Token usage per turn under the current implementation.
- Number of LLM calls per turn under the current implementation (see "Structural" below for what
  CAN be said without a live call).
- Fallback frequency under the current implementation.
- Quality Checker invocation frequency under the current implementation.
- Humanizer invocation frequency under the current implementation.
- Redis interaction overhead under the current implementation.
- Pinecone retrieval overhead under the current implementation.
- Any dollar cost figure — `BASELINE_METRICS.md` §3 already found NVIDIA's per-token price for this
  account's tier unconfirmed in this repository's own price table; re-confirmed unchanged this phase
  (no new price row was added by any phase).

## Structural LLM-Call Impact (confirmed by source inspection and unit execution — not a live measurement)

**Phase 2A (`app.nodes.topic_memory`) structurally removes an LLM call for the specific subset of
turns it resolves.** This is not a latency/cost *measurement* (no live call was timed), but a
*structural* fact, verified this phase by reading the call graph directly:

- Before Phase 2A: a bare reference with no keyword match (`classify_unambiguous` returns `None`)
  falls through unconditionally to `classify()`'s LLM branch — one real model call
  (`app/nodes/classifier.py`, baseline, confirmed by the extracted `git show HEAD` copy used in
  `PHASE3_BASELINE_VS_CURRENT.md`).
- After Phase 2A: the identical case is resolved by `topic_memory.resolve_reference` — a pure,
  in-process function with no I/O — and `classify_intent_node` returns before ever reaching
  `classify()`. Confirmed by reading `app/nodes/classifier.py::classify_intent_node`'s current control
  flow: the `resolve_reference` branch `return`s directly.
- **Net effect, for this specific subset of turns**: one fewer LLM call, strictly. For every other
  turn (the question names its own topic, or is ambiguous), the call pattern is unchanged from before.

**No other phase removed or added an LLM call.** Phase 1's `directness` check and Phase 2B's
`identity_name_note` both ride inside existing calls (the Quality Checker call, the primary generation
call's system prompt respectively) — zero net change to call count. Phase 2C's widened repeat-guard
window uses the same regeneration call budget as before (at most one extra call on a detected repeat,
unchanged from the pre-Phase-2 mechanism — only the SET of prior turns compared against got larger,
not the call pattern).

## Honest Overall Statement

**No latency or cost improvement is claimed as measured.** The one structural claim above (topic
resolution removes a call for a specific subset of turns) is a call-count fact verified by reading
the code, not a timed before/after comparison — reported as such, not inflated into a latency number
that was never measured. A real latency/cost comparison requires Mode B (live-model evaluation),
which was not authorized or performed in Phase 3.
