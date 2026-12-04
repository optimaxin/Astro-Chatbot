# Tradeva Phase 3 — Evaluation Plan

## Mode A — Offline Deterministic Evaluation (authorized, performed this phase)

**Scope:** every mechanism Phases 1 and 2 actually changed, exercised against real current source
with synthetic/fixture inputs — never a live or fake-model-generated chatbot response presented as
evidence of chatbot quality. Implemented in `ai-core/benchmarks/phase3_consolidated_eval.py`
(150 cases) plus the existing pytest suites (2,209 tests, reused unchanged).

**What Mode A can establish:** whether the deterministic guards, checks, and resolution mechanisms
behave as designed against known inputs. **What Mode A cannot establish:** whether the real primary
model, given the current prompts, actually produces better conversational responses in practice —
that requires either Mode B or a human evaluation pass, neither performed here.

Every Mode A result is labeled with how it was produced:
- **unit** — a direct call to a real application function with synthetic or fixture input, no I/O.
- **integration** — a flow through more than one real component (e.g. `RedisMemory` against `FakeRedis`).
- **static** — a fact read directly from source/configuration, not a function call.

None of Mode A's evidence is labeled "live" or "human" — those columns are left empty, honestly,
throughout every Phase 3 document that has them.

## Mode B — Live-Model Evaluation (NOT authorized this phase; plan only)

**Status: prepared, not executed. Requires explicit separate approval before any call is made.**

### Exact models (current configuration, unchanged — re-verified in `PHASE3_PRE_EVALUATION_AUDIT.md`)
- Primary: `nvidia/nemotron-3.5-super-vl-120b-a12b`
- Fallback: `nvidia/nemotron-3.5-bolt-e4b`
- Quality Checker: `nvidia/nemotron-3-ultra-550b-a55b`
- Humanizer: `nvidia/nemotron-3.5-lightning-30b-a3b`

### What would actually be called, if approved
For each evaluated conversation turn, `app.graph.chatbot_graph.run_turn(question, session_id, user_id, ...)`
against the real NVIDIA endpoint (`https://integrate.api.nvidia.com/v1`, confirmed in
`app/llm/providers/nvidia.py`), using only synthetic test identities (`user_id` values never tied to
a real account) and the two canonical synthetic chart fixtures already used throughout Phases 0–3
(Chart-Pisces, Chart-Virgo) — never real user data, per the brief's explicit prohibition.

### Candidate case set for Mode B (if approved)
The natural candidates are the subset of existing cases that are ALREADY fully specified and were
only ever "prepared, not executed" for lack of a live-call authorization:
- Phase 0's 150-case `BENCHMARK_SPECIFICATION.md` (never executed against any model).
- The 8 mandatory Phase 1 test scenarios (MAR-001, REL-002/003, DAS-001, GEN-001, EMO-001, UNS-004,
  CONV-001) plus their negative controls.
- The 20 brief-mandated Phase 2 conversation examples (A–E worked examples, 6 mandatory test
  categories).
- A baseline-vs-current pair for each: the SAME input run once against the current implementation (no
  "before Phase 1" model-level baseline exists to run against, since no model/prompt was reverted —
  see `PHASE3_BASELINE_VS_CURRENT.md` for why a deterministic-mechanism comparison is the correct
  substitute, not a second live run).

### Estimated scope and what is and is not knowable about cost in advance
- Roughly 150–180 distinct conversation turns would be a representative set.
- Per the five-stage architecture (confirmed unchanged in all prior phases), a single turn makes
  between 2 and 5 LLM calls depending on path (classification, primary answer, Quality Checker,
  optional QC-correction, optional Humanizer) — call it 3 calls/turn on average, so **roughly
  450–540 total LLM calls** for a full pass over the candidate set above.
- **Dollar cost cannot be estimated responsibly**: `ai-core/docs/audits/phase0-2026-12-04/BASELINE_METRICS.md`
  §3 already found that NVIDIA's per-token price for this account's specific tier is **unconfirmed** in
  this repository's own price table (`settings.pricing.table`/`MODEL_PRICES`) — the same finding holds
  now, re-confirmed, not re-estimated. **Latency** can be bounded from historical evidence instead:
  `BASELINE_METRICS.md` §2 recorded a real historical full-turn profile (`baseline.json`, 24 turns)
  averaging ~15.5s per turn; 150–180 turns run sequentially (to respect "do not run uncontrolled
  parallel requests") would take on the order of **35–45 minutes of wall-clock time**, not including
  Humanizer-specific latency (~1.4–2.3s per call per the same historical data) for the subset of turns
  that trigger it.
- **Required environment variables** (already present in this checkout, not newly provisioned):
  `NVIDIA_API_KEY` (or equivalent configured key), `AUTH_MODE` left at its default, no Anthropic key
  needed since the Humanizer provider stays `nvidia`.

### Safety constraints for Mode B, if approved
1. Synthetic identities and the two canonical chart fixtures only.
2. Identical inputs recorded for repeatability.
3. No provider/model change — the table above, unchanged.
4. Model IDs and full configuration recorded in the run's own metadata (already done automatically by
   `app.observability.llm_trace`/`turn_events`).
5. Raw outputs, timestamps, latency and token usage recorded (the pipeline already does this per turn
   via `app.llm.usage_tracker`/`logs/usage.jsonl` when not test-isolated).
6. Fallback activation, failed requests and retries recorded (`app.llm.reliability`'s existing
   classification, already observable in `llm_trace`).
7. All limitations of the run stated in the resulting report.
8. No API key ever appears in any report, log excerpt, or file this process produces.
9. Requests run sequentially, respecting the existing per-model rate limiter
   (`app/llm/rate_limits.py`) — no parallel burst.

**This plan is not an authorization to proceed. No call described above was made in Phase 3.**

## Human Evaluation (prepared, not performed)

See `PHASE3_HUMAN_EVALUATION_TEMPLATE.csv` and §6 of the original brief's rubric, reproduced there in
full. Consistent with every prior phase's finding (Phase 0's baseline, Phase 1's and Phase 2's own
limitations documents): **no human evaluation has ever been performed for this project, at any phase,
and none was performed in Phase 3.**
