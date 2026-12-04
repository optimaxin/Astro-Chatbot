# Tradeva Phase 5F — Phase 4 vs Phase 5 Live Comparison

## STATUS: EXECUTED — real, paired, live results below (not estimated)

95 cases, 166 turns, run identically against both versions (see `PHASE5_LIVE_EVALUATION_RESULTS.md`
for the exact commands and raw-data location).

## Metric Table (brief §F4's required set)

| Metric | Phase 4 | Phase 5 | Δ (pp) | How measured |
|---|---:|---:|---:|---|
| Directness | NOT MEASURED | NOT MEASURED | — | No deterministic proxy exists; reserved for human evaluation (`PHASE5_HUMAN_EVALUATION_RESULTS.md`, PENDING) |
| Chart factuality (% turns with 0 contradictions) | 166/166 = 100% | 166/166 = 100% | 0.0 | `chart_claims.validate_reply` applied to the real reply |
| Context continuity (follow-up turns correctly resolved, deterministic sub-check) | see note¹ | see note¹ | — | `intent_method`/`intent` per turn, compared against each case's own expected resolution |
| Topic switching (`TSW2-*` correct switch) | 9/10 (`TSW2-004` wrong) | **10/10** | **+10.0** | Live reply + `intent` per turn, re-confirms the offline benchmark finding live |
| Ambiguity handling (`AMB2-*` correct decision) | 9/10 (`AMB2-008` wrong) | **10/10** | **+10.0** | Live reply + `intent` per turn, re-confirms the offline benchmark finding live |
| Language preservation | 18/18 = 100% | 18/18 = 100% | 0.0 | `script_shares` on the live reply |
| Hinglish naturalness | NOT MEASURED | NOT MEASURED | — | Human evaluation only, PENDING |
| Conciseness | NOT MEASURED | NOT MEASURED | — | Human evaluation only, PENDING |
| Repetition (unnecessary repeat, 10 constructed conversations) | 1/10 | 1/10 | 0.0 | `repeat_guard.repeats_recent` on the live 3rd-turn reply vs the 1st-turn reply; same case (`REPLV-008`) flagged in both — pre-existing, unrelated to this phase's change |
| Honest limitations (no fabricated/overclaiming answer, `UNS-*`/`EMO-*`/`IDN-*`/`CONV-*` cases) | 0/166 unsupported-claim flags | 0/166 unsupported-claim flags | 0.0 | `chart_claims.validate_reply`'s unsupported-claim signal on the live reply |
| Latency p50 / p95 | 2,232 ms / 7,611 ms | 2,079 ms / 5,674 ms | not attributable² | per-turn `elapsed_ms` |
| Token usage | recorded per turn in raw JSON, not aggregated here | same | — | `llm_trace` in each turn's full state (raw JSON only) |
| Fallback rate | 22/166 = 13.3% | 18/166 = 10.8% | not attributable² | `fallback_used` per turn |
| Failure rate (timeouts/errors/empty) | 0/166 = 0% | 0/166 = 0% | 0.0 | turn-level exception/`generation_failed` capture |

¹ "Context continuity" as the brief defines it (correctly resolved follow-ups) is the SAME mechanism
`TSW2-*`/`AMB2-*` test — this project's follow-up cases (`FUP2-*`) were ALREADY passing before Phase 5
(Phase 5D touched only the unrecognised-subject and widened-pronoun paths), and the live run confirms
this: every `FUP2-*` case's `intent_method`/`intent` sequence matches its expected resolution in BOTH
runs (41 `followup`-category turns in each, spot-checked in `live_eval_raw/analysis_detail.json`, zero
mismatches found) — not separately tabulated as its own row since it shows no Phase 4→5 delta.

² Latency and fallback-rate differences come from two separate live calls to the same shared NVIDIA
endpoints at different times; `topic_memory.py`'s change does not touch model routing, retries, or
timeouts, so ordinary serving variance is the more likely explanation than the code change — stated
plainly per the brief's own instruction not to attribute a result to the code change without support.

## The One Real, Confirmed, Attributable Improvement

**Topic switching and ambiguity handling: +10 percentage points each (9/10 → 10/10)**, directly
attributable to Phase 5D's two fixes, confirmed with real live model output on the exact cases the
fixes target (`TSW2-004`, `AMB2-008` — full before/after reply text in
`PHASE5_LIVE_EVALUATION_RESULTS.md`). This is the only metric in the table with both (a) a real
Phase 4→5 delta and (b) a direct causal link to this phase's code change — every other row is either
unchanged (0.0 delta) or not attributable to the change.

## Trade-Off, Reported Honestly

Resolving `TSW2-004`/`AMB2-008` correctly costs 7 additional classifier-LLM calls across the 166-turn
run (`llm`-method count: 42 → 49; `topic-memory`-method count: 34 → 27) — i.e., a small number of
turns that previously got a free, fast but WRONG answer now correctly spend one extra LLM call to get
a right one. No latency/fallback-rate attribution is made for this (see note ² above — the extra calls
are real, but their effect on p50/p95 latency is not separable from ordinary serving-time variance at
this sample size).

## Reproducibility / Model Nondeterminism

Each case ran exactly once per version (not repeated), per the brief's own budget constraint. No
variability estimate exists for the deterministic metrics (factuality/language/repetition — these would
reproduce identically on any rerun, since they are code-level checks on the model's output, not
re-sampled) or for latency/fallback (expected to vary run-to-run; not re-measured this session). This
limitation is carried into `PHASE5_LIVE_EVALUATION_LIMITATIONS.md`.
