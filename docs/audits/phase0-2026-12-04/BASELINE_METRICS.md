# Tradeva Phase 0 — Baseline Metrics

**Status:** Compiled entirely from evidence already present on disk (committed code, uncommitted working-tree files, and historical run artifacts under `ai-core/logs/`). **No external LLM API call was made to produce any number in this document.** Every figure below is cited to a specific file. Where no evidence exists, this document says **NOT AVAILABLE** rather than estimating.

This document keeps three categories of evidence strictly separate, per the methodology in `EVALUATION_RUBRIC.md` §5:
- **(a) Code-defined constants** — what the system is configured to do (always verifiable from source).
- **(b) Historical recorded evidence** — real numbers from past runs, sitting in committed docs or `logs/` artifacts. These describe *a specific past run*, not necessarily the exact current code/prompt/model state, and are labeled with their source run/date.
- **(c) NOT AVAILABLE** — a number that would require a fresh live run to produce. None of these were run for this baseline.

---

## 1. Reliability Constants (code-defined, current working tree)

All from `ai-core/app/config/settings.py`, class `ReliabilitySettings` unless noted:

| Constant | Default value | Env var | File:line |
|---|---|---|---|
| Max retries per call | 2 (3 total attempts before fallback) | `LLM_MAX_RETRIES` | `settings.py:289` |
| Backoff base / max | 0.5s / 8.0s | — | `settings.py:290-291` |
| Wall-clock deadline (one logical turn call, incl. retries+fallback) | 120.0s | `LLM_DEADLINE_SECONDS` | `settings.py:294` |
| Circuit-breaker failure threshold | 5 consecutive failures | `LLM_CIRCUIT_FAILURE_THRESHOLD` | `settings.py:297-298` |
| Circuit-breaker cooldown | 30.0s | `LLM_CIRCUIT_COOLDOWN_SECONDS` | `settings.py:300-301` |
| Advisory-role (QC/Humanizer) guard threshold / cooldown | 3 failures / 60.0s | — | `settings.py:305-307` |
| Advisory-role rate-limit cooldown | 15.0s | — | `settings.py:310-311` |
| Optional-role rate-limit retry wait | 1.5s | — | `settings.py:314-315` |
| Main-turn hedge-after (race fallback in parallel) | 6.0s | `LLM_HEDGE_AFTER_SECONDS` | `settings.py:319` |
| NVIDIA per-call timeout | 25.0s (comment: "Lightning's measured p95 is ~8s on the free tier, but single calls have stalled for ~60s") | `NVIDIA_TIMEOUT_SECONDS` | `settings.py:202-207` |
| OpenRouter / Gemini per-call timeout | 60.0s each | `LLM_TIMEOUT_SECONDS` | `settings.py:122`, `:152` |
| Quality Checker timeout | ~see `quality_checker_timeout_seconds` | — | `settings.py:~423` |
| Humanizer timeout | 10.0s | `settings.flags.humanizer_timeout_seconds` | `settings.py:~435` |
| Concise-rewrite timeout | ~see `concise_rewrite_timeout_seconds` | — | `settings.py:~454` |
| Verify-bearer-token cache timeout | 3.0s | `verify_timeout_seconds` | `settings.py:472` |
| RAG / Premium-RAG retrieval timeout | 6.0s each | — | `settings.py:569`, `:589` |

---

## 2. Historical Recorded Latency (real numbers from past runs — NOT a live measurement for this baseline)

### 2a. Time-to-first-token / total latency (`ai-core/logs/ttft/*.json`, produced by `scripts/ttft_probe.py` against the real configured model on an unspecified past date — no run date recorded in the file itself)

| File | Model | n | TTFT p50 | TTFT p95 | Total p50 | Total p95 | Total mean |
|---|---|---:|---|---|---|---|---|
| `logs/ttft/lightning-off.json` | `nvidia/nemotron-3.5-lightning-30b-a3b` | 24 | 0.48s | 1.17s | 4.28s | 7.11s | 4.36s |
| `logs/ttft/lightning-on.json` | (not quoted in this pass — see file directly) | — | — | — | — | — | — |
| `logs/ttft/bolt-off.json` | (not quoted in this pass — see file directly) | — | — | — | — | — | — |
| `logs/ttft/bolt-on.json` | (not quoted in this pass — see file directly) | — | — | — | — | — | — |

*(Only `lightning-off.json` was quoted in full during this investigation; the other three files are confirmed present on disk with the same schema but their exact numbers were not transcribed in this pass — read directly for exact figures before citing them elsewhere.)*

### 2b. Full-turn profiling (`ai-core/logs/profiles/*.json`, produced by `scripts/profile_turns.py` running real chat turns end-to-end)

`logs/profiles/baseline.json`: 24 turns, failure_rate **0.0**.
- Total turn latency: avg **15,459.5ms**, p50 **12,222.5ms**, p95 **19,919.0ms**, p99 **57,940.6ms**
- Span breakdown (average): `node.generate_response` **7,866.8ms**, `llm.job-main-turn` **6,691.9ms**, `node.evaluate_response` **3,701.2ms**, `metering.postgres` ≈1.6s, `metering.redis_counters` ≈1.6s

Three sibling files also exist and were confirmed present but not transcribed in full in this pass: `logs/profiles/rc1-prod-a.json`, `rc1-prod-b.json`, `rc1-routing.json`.

### 2c. Humanizer-specific latency (from `ai-core/docs/experiments/anthropic-humanizer-comparison.md` and `humanizer-guard-precision-phase3.md` — Phase 2/Phase 3 experiments, dated 2026-11-30/12-01)

| Metric | NVIDIA Lightning (A) | Claude Sonnet 5.5 (B) | Claude Haiku 5.5 (C) |
|---|---|---|---|
| Latency p50 (Phase 2) | 1,613ms | 2,191ms | 1,475ms |
| Latency p95 (Phase 2) | 3,733ms | 4,333ms | 2,139ms |
| Latency p50 (Phase 3, post-fix rerun) | 1,613ms (unchanged) | 2,299ms (doc notes "noise") | 1,443ms |

Phase 2 doc's own conclusion, quoted exactly: *"Haiku is the fastest (lowest p50/p95 of all three) but has the highest rejection rate (58/120)..."*

---

## 3. Historical Recorded Cost (real numbers where they exist — explicitly unpriced elsewhere)

From `docs/experiments/anthropic-humanizer-comparison.md` §12 (exact quotes):
- Calls: NVIDIA "not captured*", Sonnet 122, Haiku 120.
- Input tokens: NVIDIA "not captured*", Sonnet 138,125, Haiku 138,125.
- Output tokens: NVIDIA "not captured*", Sonnet 26,426, Haiku 27,050.
- Dollar cost: NVIDIA "$0 (free-tier NVIDIA key, no price row in this environment)"; Sonnet and Haiku both recorded as **"$0.00 recorded — UNPRICED, not a real zero"**.
- Document's own explicit statement: *"Neither `claude-sonnet-5-5` nor `claude-haiku-5-5` has a price row in `settings.pricing.table` (`MODEL_PRICES`) in this environment... the real dollar cost of this experiment is in your Anthropic account's billing dashboard for 2026-12-01, not in this repo."*

From `humanizer-guard-precision-phase3.md`: *"NVIDIA Lightning's per-call cost remains unconfirmed for this account's specific tier"*; *"Haiku's ~19x cost advantage"* (qualitative only, no absolute dollar figure given).

**Verdict: no absolute $/token cost figure exists anywhere in this repository for any provider/model in current use. Any dollar-cost claim must be reported as NOT AVAILABLE (unpriced), not computed or estimated.**

A real, granular per-call cost LEDGER does exist and is live: `ai-core/logs/usage.jsonl` (**29,089 lines**), recording per-call `input_cost_usd`/`output_cost_usd`/`total_cost_usd` where a price row exists (e.g. a confirmed real tail entry: role `job-humanize`, provider `anthropic`, model `claude-haiku-5-5`, input_tokens 1030/1082, output_tokens 147/226, latency_ms 1059/1398, `traffic_source: "evaluation"`). This ledger is the correct source for computing an up-to-date cost figure, via `scripts/usage_report.py --by model` (not run for this baseline, per the audit's no-execution rule — but confirmed executable against existing data without any new API call).

---

## 4. LLM-Calls-Per-Turn, Retry, Fallback, Humanizer-Invocation Frequency

**Verdict: evidence CONFIRMED PRESENT but scattered — not pre-aggregated into a single baseline statistic anywhere in the repo.** Specifically:

- `ai-core/logs/usage.jsonl` (29,089 lines) — every real LLM call made in this checkout's history, each tagged with `fallback_used`, `error_code`, `attempt`, `latency_ms`, `purpose`, `role`. **A per-turn call count, retry rate, and fallback rate could be computed from this file**, but no such aggregate has been computed and stored anywhere — doing so is a NOT-YET-DONE analysis step, not missing data.
- `ai-core/logs/profiles/baseline.json` and its 3 siblings — each already contains a `_ledger_stats()`-derived summary block: `{"calls": N, "failed_calls": N, "fallback_calls": N, "rate_limited_429": N, "error_codes": {...}}` plus an aggregate `fallback_rate`, scoped to that specific 24-turn profiling run only (not representative of all production traffic).
- `ai-core/logs/benchmarks/five-role/report-fallback.json` — a per-model error breakdown for a specific benchmark run (e.g., the Lightning model recorded 1 timeout out of 75 cases in that run).
- `ai-core/logs/five-stage/pipeline__*.jsonl` (~20 files) — each line records the exact `quality_mode`/`humanizer_mode` (e.g. `"shadow"`) active for that recorded historical turn — this is evidence of Humanizer invocation *mode* per run, not a single "invocation frequency" percentage; that would need to be derived by scanning these files, which was not done for this baseline.
- **NOT AVAILABLE**: a single consolidated "retries-per-turn" or "circuit-breaker-opens" count. The circuit breaker's state (`app/llm/reliability.py`) is in-memory only and resets on process restart — no persisted breaker-trip log was found anywhere.
- **NOT AVAILABLE**: in-process `stage_metrics.py` counters (`fallback_invocations`, `quality_checks`, `humanization_changes`, etc.) are explicitly documented in their own source as resetting on restart — they are a live dashboard signal, not a durable artifact, and were not captured anywhere on disk at the moment of this audit.

**Recommendation for a future phase (not performed here, since it requires no new API call but was out of this Phase 0's read-only scope beyond cataloguing):** run `scripts/usage_report.py --by model` and `--by role` against the existing `logs/usage.jsonl` to produce the first real aggregated calls-per-turn/fallback-rate/cost table from already-collected data, with zero new external API calls required.

---

## 5. `ai-core/logs/` Directory — Existing Historical Evidence Inventory

Contrary to an assumption that nothing has been measured, `logs/` contains substantial historical run data (none of it generated for this Phase 0 audit):

| Path | Contents |
|---|---|
| `logs/usage.jsonl` | 29,089 lines — full per-call LLM usage ledger |
| `logs/latency.jsonl` | 42,168 lines — per-request span traces |
| `logs/ttft/*.json` | 4 files — time-to-first-token probe results (bolt/lightning × on/off) |
| `logs/profiles/*.json` | 4 files — full-turn profiling runs (baseline, rc1-prod-a/b, rc1-routing) |
| `logs/benchmarks/five-role/` | per-model JSONL + `report-fallback.json`/`report-humanizer.json` (p50/p95, error counts, judge scores) |
| `logs/benchmarks/` (≈15 other `rc1-*`/`live-*` subdirs) | each with `report.md`, `results.jsonl`, `summary.json` |
| `logs/five-stage/` | ~70 JSONL files (one per stage×model combination) + report summaries — richest per-turn evidence source |
| `logs/replay/humanizer-study/` | the 120-case frozen dataset + three provider-experiment run/usage/postfix JSON sets |
| `logs/replay/primary-prompt/` | 10 run files + scored files + test logs |
| `logs/evals/` | ~35 `kq-*.json`/`.scored.json` pairs (kundli-quality benchmark runs + judge scores) |
| `logs/browser-e2e*/` | Playwright-style screenshots + `results.json`, 3 separate UI smoke-test runs |
| `logs/hinglish-bench/`, `logs/judge-cache/`, `logs/migration-059-evidence/`, `logs/final-2026-11-29/` | assorted run/unit-test transcripts from past remediation sessions |
| `logs/ai-core-8000.log`, `backend-4000.log`, `frontend-5173.log` | live local dev-server logs (not benchmark artifacts — noted for completeness, not analyzed) |

This inventory is itself a Phase 0 finding: a genuine, substantial body of historical measurement already exists and should be mined (via existing, non-API-calling scripts) before any new paid benchmark run is commissioned.

---

## 6. Test Coverage Baseline (carried forward from the prior full audit, unchanged — ai-core working tree is identical)

- **1,328 test functions across 60 files** in `ai-core/tests/`.
- Frozen regression sets confirmed present: `benchmarks/audit_cases.py` (80 scenarios / 95 turns — group breakdown verified in this pass, see `PHASE0_BASELINE_REPORT.md` §4); `tests/test_screenshot_regressions.py` (117 pinned real-reply regressions); `tests/data/hinglish_generated.json` (13 turns); `tests/data/reasoning_corpus.json` (291 entries, 271 clean / 20 flagged); the 120-case frozen Hinglish/Hindi/English dataset (`logs/replay/humanizer-study/cases-120-2026-11-30.json`, confirmed present, exact 60/30/30 split verified).
- Human evaluation: **PENDING everywhere** — confirmed zero filled rating sheets across all 3 existing human-eval packages (`docs/human-eval/*`).

---

## 7. Explicit Limitations of This Baseline

- No new LLM API call, benchmark run, or test execution was performed to produce this document — everything above is either a code constant or a pre-existing artifact on disk.
- Historical latency/cost numbers describe specific past runs on specific dates against specific model versions — they are **not guaranteed to represent current production behavior** if the model, prompt, or code has changed since that run (the task's own instruction: do not imply historical numbers represent the current baseline unless model/prompt/code/benchmark versions match — this was not independently re-verified for every quoted number in this document, and should be treated as approximately but not exactly current).
- Per-turn call-count/fallback/retry aggregates are **NOT AVAILABLE as a single number** — only raw per-call data exists, requiring further (non-API-calling) analysis to summarize.
- Absolute dollar cost is **NOT AVAILABLE** for NVIDIA or Anthropic models in this environment's price table; only token counts and (where priced) ledger-recorded costs exist.
