# Tradeva Phase 0 — Baseline Report

**Phase:** 0 of the Tradeva Conversational Intelligence Improvement Project. **Audit-only** — no application code, prompts, configuration, dependencies, databases, Redis, Pinecone indexes, or deployment were modified. No external LLM API call was made. This document and its sibling Phase 0 deliverables are the only new files created.

---

## 1. Executive Summary

This baseline confirms, re-verifies against the current (unchanged) working tree, and extends the prior complete audit (`ai-core/docs/audits/TRADEVA_COMPLETE_CHATBOT_AUDIT.md`) with two things that audit did not cover in depth: (a) a precise catalogue of every real chart fixture available for benchmark grounding, and (b) a thorough check of what latency/cost/reliability evidence genuinely exists on disk versus what would require a live run. Both turned out richer than assumed: there are **two** distinct, fully-usable canonical charts (not one), and `ai-core/logs/` holds **substantial pre-existing historical measurement data** (a 29,089-line usage ledger, a 42,168-line latency-trace log, multiple profiling and TTFT runs, and a 120-case frozen Hinglish/Hindi/English dataset) that had not been inventoried before.

The current architecture, model configuration, and known quality gaps are unchanged from the prior full audit (the `ai-core` working tree is byte-identical in state to that audit — same uncommitted changes, confirmed via `git status` before and after this Phase 0 pass). This report does not re-derive those findings; it cites them and adds the fixture/metrics layer needed to run a real benchmark against them.

**Phase 0 acceptance criteria status: see §9. All criteria that can be satisfied via static inspection are satisfied; criteria requiring a live run or human raters are explicitly marked PENDING, not fabricated.**

---

## 2. Repository Snapshot

See `REPOSITORY_PRESERVATION_REPORT.md` for the full before/after comparison. Summary:

| Repo | Branch | HEAD | Uncommitted state |
|---|---|---|---|
| `d:\TredevAstro` (parent) | `fix/kundli-chat-sequential-bubbles` | `394cb95` | Untracked: `ai-core/`, `ai-playground/`, `ganesh-chaturthi/`, `playground/` (nested repos/dirs, not tracked content) |
| `d:\TredevAstro\ai-core` | `feat/nvidia-kundli-chatbot` | `6eb9cd3` | 16 modified files, 6 untracked paths (listed in full in `REPOSITORY_PRESERVATION_REPORT.md`) — **identical** to the state recorded in the prior full audit |
| `d:\TredevAstro\playground` | `playground` | `321e68c` | Clean (no uncommitted changes) |

`ai-core-main-verify/` and `ai-core-recovered/` at the parent root are backup/verification copies, not the live service, and were not touched.

---

## 3. Actual Current Architecture (verified, re-confirmed unchanged)

Full detail is in `TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §§2–3; summarized here for Phase 0 completeness:

`web/frontend` (React/Vite) → **directly** to `ai-core` FastAPI service via SSE (`POST /chat/stream`), entirely bypassing the Node backend for the AI chat path → `app/api/server.py` resolves identity/chart → `app/graph/chatbot_graph.py` runs a 12-node LangGraph (several nodes, especially `validate_reply`, are themselves ~9-stage internal pipelines) → response assembled and segmented server-side (`app/prompts/segments.py`) → frontend `bubbleDelivery.ts` paces the already-segmented bubbles client-side (ignoring the server's real per-segment SSE events, which are emitted but unconsumed by the current widget — confirmed deliberate, since segments must clear a fact-preservation guard before being final).

Session identity: three kinds (`user` bearer-verified, `anon` server-signed, `legacy` client-trusted/rollback-only, **not the default**). Chart identity: always server-recomputed from 5 bounded birth scalars, never accepted pre-computed from the client.

---

## 4. Model and LLM-Call Inventory

| Stage | Model/provider (current default config) | Invocation condition | Purpose | Mandatory/optional |
|---|---|---|---|---|
| Intent classification | `poolside/laguna-xs-2.1` (NVIDIA), fallback Bolt | Only when the deterministic keyword fast-path (`classify_unambiguous`) returns no confident match | Resolve intent + follow-up flag | Mandatory (keyword path is free; LLM path conditional) |
| Primary answer | `nvidia/nemotron-3.5-super-vl-120b-a12b` ("Super-VL") | Every answerable turn | Generate the user-facing astrology response | Mandatory |
| Primary fallback | `nvidia/nemotron-3.5-bolt-e4b` ("Bolt") | On primary timeout/5xx/429/empty/malformed/circuit-open; also hedged in parallel after 6.0s | Keep the turn alive if Super-VL fails or is slow | Conditional |
| Chart-claim repair (inside `validate_reply`) | Same primary/fallback chain | Only if the deterministic claim validator finds a contradicted claim | One corrective regeneration attempt | Conditional, rare |
| Language-gate / Hinglish grammar correction | Primary model, temp 0.0 | Only on specific flagged sentences after deterministic Hinglish checks still find an issue | Targeted copy-edit of flagged sentences only | Conditional |
| Repeat-guard regeneration | Primary model | Only if the reply near-verbatim-matches the single immediately-prior assistant turn | One regeneration attempt | Conditional, rare |
| Conciseness rewrite | LLM-assisted (model role not separately itemized in the prior audit; see `app/nodes/concise.py`) | When the reply exceeds a length budget for the classified answer-depth | Trim length | Conditional |
| Quality Checker | `nvidia/nemotron-3-ultra-550b-a55b` ("Ultra") | Skipped for failed/non-model-authored/smalltalk/off-topic/clarification/safety-gated/simple-non-direct replies; self-grading explicitly refused; sampled in `shadow` mode, every eligible reply in `live` mode (current default) | Independent second-model factual/style re-check | Conditional (frequent under the current `live` default) |
| QC-correction rewrite | Primary model | Only on a QC `CONFIRMED_ERROR` verdict | One bounded correction attempt, else strip/safe-fallback | Conditional, rare |
| Humanizer | `nvidia/nemotron-3.5-lightning-30b-a3b` (default) or `claude-sonnet-5-5` (opt-in only, `HUMANIZER_PROVIDER=anthropic`, off everywhere today) | Skipped for safety/fallback/simple-non-direct replies; otherwise runs if deterministic Hinglish-style issue count ≥1 or QC supplied style hints | Language polish only (guarded against fact changes) | Conditional (frequent) |
| Sampled quality judge | Separate `ROLE_EVALUATE` model | Sampled subset of live traffic (`evaluation_sample_rate`) | Analytics/reward scoring only — never gates a reply | Optional/sampled |
| Gemini→Anthropic-Haiku chain | `claude-haiku-5-5` | Only if `LLM_PROVIDER=gemini` (not the active default) and Gemini fails | Unrelated fallback chain, not reachable under current config | Inactive by default |

**Important correction carried forward from the prior audit**: the primary answer model is **Super-VL**, not "Lightning" as some internal documentation/comments still (stale-ly) state — Lightning is the current default Humanizer model. The running code reads `settings.nvidia.main` at call time, which resolves to Super-VL.

**Redundancy flagged (unchanged finding)**: up to 3 independent LLM "fix the wording" passes (language-gate, conciseness, Humanizer) and 2 independent LLM factual-correctness judges (the deterministic-validator's repair call, and the separate Quality Checker model) can fire on the same turn.

**Deterministic (non-LLM) stages, for contrast**: input safety screening, chart computation (Swiss Ephemeris, fully pre-LLM), chart-claim extraction/verification, rewrite-guard fact-diffing, repeat-guard string matching, Hinglish mechanical-correctness checks (grammar/spelling/script/register), bubble segmentation, output safety re-screening.

---

## 5. Current Test Coverage

1,328 test functions across 60 files (unchanged from the prior full audit — see that document §13 for the full breakdown by subsystem). Strongest coverage: chart-fact correctness, hallucination guards, repetition detection, gender-neutrality, the five-stage model-role architecture. Confirmed absent: a dedicated test for the exact marriage-age conversational-continuity scenario; any empathy/emotional-intelligence detector; any test that validates the LLM-judge's own scoring against real human ratings.

---

## 6. Existing Benchmark Evidence

Full detail in `BASELINE_METRICS.md`. Summary of what exists (all pre-dating this Phase 0 audit, none executed as part of it):
- `benchmarks/audit_cases.py`: 80 scenarios / 95 turns, offline (79 turns) + live (16 turns) split, pinned by `tests/test_audit_cases.py`.
- A 120-case frozen Hinglish(60)/Hindi(30)/English(30) dataset (`logs/replay/humanizer-study/cases-120-2026-11-30.json`), confirmed present, used in two internal Humanizer-comparison experiment phases with real (non-human) latency/rejection-rate numbers recorded.
- Extensive `logs/` historical artifacts (usage ledger, latency traces, TTFT probes, full-turn profiles, per-model benchmark reports) — richer than assumed; see `BASELINE_METRICS.md` §5 for the full inventory.
- **Zero filled human-rating sheets anywhere in the repository**, across all 3 existing human-eval packages.

---

## 7. Baseline Measurement Limitations

- All latency/cost figures in `BASELINE_METRICS.md` are **historical** (from specific past runs on specific dates) and were not re-measured live for this baseline, per the no-external-API-call constraint. They should be treated as directionally informative, not as a guaranteed current-state measurement, unless the exact model/prompt/code version is confirmed to match (not independently re-verified line-by-line for every number in this pass).
- No dollar-cost figure exists for NVIDIA or Anthropic models in this environment's price table — cost conclusions are limited to token counts and whichever ledger rows happen to have a configured price.
- Per-turn LLM-call-count, retry-rate, and fallback-rate aggregates are not pre-computed anywhere; raw data to compute them exists (`logs/usage.jsonl`) but computing the aggregate was out of this Phase 0 pass's scope (it would require running the existing, non-API-calling `scripts/usage_report.py` against existing data — flagged as a natural next step, not performed here).
- Two distinct canonical chart fixtures exist (not one) — any future benchmark run must track which chart each case used, since `BENCHMARK_SPECIFICATION.md`'s Chart-Pisces and Chart-Virgo have materially different facts (different Lagna, different Mahadasha, only one has a dosha and a name field).

---

## 8. Known Gaps (carried forward, unchanged) and Confirmed vs. Unverified

**Confirmed (from direct source reading, this pass and the prior full audit):**
- No guard anywhere checks response relevance/directness to the literal question (Quality Checker's `relevance` check is non-blocking by design).
- No topic-continuity or pronoun/reference-resolution mechanism exists; follow-up coherence depends on keyword recurrence.
- The user's own name is dropped at chart-context ingestion and never stored (Chart-Virgo's fixture has a name field; the pipeline does not read it).
- Repeat-guard only compares to the single immediately-prior turn, near-verbatim only.
- `ai-core`'s uncommitted working-tree state is unchanged between the prior full audit and this Phase 0 pass.
- Two distinct, independently-used canonical chart fixtures exist in the test suite (not previously itemized this precisely).
- `ai-core/logs/` contains substantial historical measurement data (not previously inventoried).

**NOT VERIFIED (explicitly, not guessed):**
- Whether current production traffic's actual fallback/retry/Humanizer-invocation rate matches any historical `logs/` snapshot — would require a fresh, live-traffic aggregation.
- Exact current $/token pricing for NVIDIA's specific account tier — explicitly absent from the repo's own price table.
- Whether any of the historical latency numbers in `BASELINE_METRICS.md` still hold exactly given possible unlogged infra/model changes since those runs — the uncommitted code changes present today postdate at least some of these historical artifacts.

**No fabricated score, model result, or benchmark outcome appears anywhere in this baseline or its sibling documents.**

---

## 9. Phase 0 Acceptance Criteria — Status

| # | Criterion | Status |
|---|---|---|
| 1 | Actual current architecture verified | ✅ Done (§3, full detail in prior audit) |
| 2 | Primary + all secondary model roles documented | ✅ Done (§4) |
| 3 | Every LLM call stage inventoried | ✅ Done (§4) |
| 4 | Complete 150-case benchmark specification exists | ✅ `BENCHMARK_SPECIFICATION.md` |
| 5 | Hinglish dominant benchmark language | ✅ ~85% of cases (§2 of spec) |
| 6 | Multi-turn continuity cases included | ✅ 20 FUP cases, including the 3 brief-mandated conversations verbatim |
| 7 | Astrology grounding and relevance separately evaluated | ✅ Rubric separates "Astrology fact accuracy" and "Directness and relevance" as distinct weighted categories |
| 8 | Complete scoring rubric exists | ✅ `EVALUATION_RUBRIC.md` |
| 9 | Human evaluation templates prepared but blank | ✅ `HUMAN_EVALUATION_TEMPLATE.csv` — status explicitly PENDING |
| 10 | Historical metrics clearly separated from new baseline measurements | ✅ `BASELINE_METRICS.md` §§2–3 labeled by source/date; §7 states limitations explicitly |
| 11 | No fabricated scores or model results | ✅ Confirmed (§8 above) |
| 12 | No application source or configuration changed | ✅ Confirmed (`REPOSITORY_PRESERVATION_REPORT.md`) |
| 13 | Existing uncommitted work preserved | ✅ Confirmed identical before/after |
| 14 | No external API calls or production modifications | ✅ Confirmed |
| 15 | Repository preservation report confirms the result | ✅ `REPOSITORY_PRESERVATION_REPORT.md` |

**All 15 criteria satisfied for what can be established via static inspection. Items requiring a live run (actual benchmark execution, actual human ratings) are intentionally not performed in Phase 0 and are marked PENDING/NOT EXECUTED throughout, per the mission brief's explicit scope.**

---

## 10. Initial Priorities for the Next Phase (directional only — not an implementation plan)

Unchanged from the prior full audit's prioritization, now with a concrete benchmark to measure against:
1. Close the relevance/directness gap (highest leverage — affects the largest share of benchmark categories: MAR, REL, CAR, FIN, UNS).
2. Add explicit topic-continuity/reference-resolution handling (directly measurable via the FUP-001/002/003 cases and the 10+ no-shared-keyword FUP cases in the roster).
3. Add the missing user-name field (directly measurable via IDN-001).
4. Widen the repeat-guard window (directly measurable via the §6 repetition-evaluation protocol in `BENCHMARK_SPECIFICATION.md`).
5. Before promoting any pending experiment (Humanizer, five-stage routing), run a real human-evaluation pass using `EVALUATION_RUBRIC.md` and `HUMAN_EVALUATION_TEMPLATE.csv` against a sample of `BENCHMARK_SPECIFICATION.md` cases — this is the precondition the project's own standing rule already requires ("no role goes live without human ratings") and which Phase 0 confirms has never been satisfied.

**No implementation work should begin from this report without explicit review and approval. Phase 0 stops here.**
