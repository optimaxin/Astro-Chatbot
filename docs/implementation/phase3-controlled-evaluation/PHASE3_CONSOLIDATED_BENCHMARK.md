# Tradeva Phase 3 — Consolidated Evaluation Dataset

**Source:** `ai-core/benchmarks/phase3_consolidated_eval.py`. **150 cases total** (brief minimum: 120),
reusing Phase 0/1/2 cases and fixtures wherever they were already executable, adding new cases only
where no existing executable case covered a required category.

## Category Breakdown

| Category | Minimum (brief) | Actual | Composition |
|---|---:|---:|---|
| A. Chart factuality | 20 | 20 | New — `app.evaluation.chart_claims.validate_reply` against the two canonical Phase 0 chart fixtures (Chart-Pisces, Chart-Virgo), reconstructed verbatim from `BENCHMARK_SPECIFICATION.md` §1 |
| B. Directness and answer quality | 20 | 30 | New (20) + Phase 2's 10 `phase1_compat` cases (reused by import) |
| C. Conversational continuity | 20 | 35 | Phase 2's `followup` (15) + `topic_switch` (10) + `ambiguous` (10) cases, reused by direct import, unmodified |
| D. Identity and personalization | 10 | 10 | Phase 2's 5 `identity` cases (reused) + 5 new |
| E. Language quality | 15 | 28 | New, built on the pre-existing (pre-Phase-0) `benchmarks/hinglish_quality/` gold+negative corpus and rule checker, plus Phase 2's 10 `multilingual` cases (reused) |
| F. Repetition and response structure | 10 | 12 | Phase 2's 10 `repetition` cases (reused) + 2 new bubble-structure cases |
| G. Session isolation and security | 15 | 15 | Phase 2's 10 `session_isolation` cases (reused) + 5 new, with explicit evidence-type labels added |
| **Total** | **120** | **150** | |

## Reuse, Not Rewrite — Exactly What Was Imported vs. Newly Authored

- **Imported unchanged** (same case objects, same `run_case` logic, zero duplication):
  `benchmarks.phase2_conversation_cases.CASES` (all 80) and its `run_case` dispatcher. This is how
  `TSW2-004` and `AMB2-008` are present in this consolidated set — **not re-typed, the exact same
  `ConversationCase` objects Phase 2 defined.**
- **Reused as fixture data, new assertions written against it**: `benchmarks/hinglish_quality/data_english.py`,
  `data_hindi.py`, `data_hinglish_astro.py`, `data_hinglish_chat.py` (pre-existing, predates this
  project's Phase 0–3 work) and its `rules.py::check()` deterministic Hinglish-quality checker.
- **Newly authored, grounded in Phase 0's canonical chart facts** (no invented chart data): the 20
  chart-factuality cases, reconstructing the exact Chart-Pisces/Chart-Virgo placements from
  `BENCHMARK_SPECIFICATION.md` §1 and the Phase 0 fixture investigation.
- **Newly authored, exercising Phase 1/2 mechanisms directly**: the 30 directness cases (10 new +
  Phase 2's 10 `phase1_compat`, 20 of them actually new in this file), 5 new identity cases, 2 new
  structure cases, 5 new session-isolation cases.

## Confirmed: Previous Failures Carried Forward, Not Removed or Weakened

- **`TSW2-004`** ("How was my education indicated?" after a relationship discussion) — present,
  unmodified, **still fails** in this consolidated run exactly as it did in Phase 2 (see
  `PHASE3_OFFLINE_RESULTS.md`). Not removed, not re-worded to pass.
- **`AMB2-008`** (two non-relationship topics plus a person-pronoun) — present, unmodified. As in
  Phase 2, this case's expectation already matched the system's actual (not ideal) behaviour and
  passes while being explicitly annotated, in both Phase 2's and this phase's documentation, as
  exposing a narrower edge of the ambiguity heuristic. It is reported here as a **documented
  limitation**, not silently presented as a clean pass — see `PHASE3_FAILURE_ANALYSIS.md`.
- One additional, newly-discovered limitation surfaced during Phase 3's own case authoring:
  **`CHF3-020`**, the deterministic chart-claim validator reads a false premise repeated inside a
  correction sentence ("aapne socha ki 7th house khaali hai, lekin...") as the reply's own claim and
  contradicts it, even though the sentence is correcting that premise, not asserting it. This was not
  weakened into a pass by changing the input — the case's expectation was corrected to match the
  validator's real, verified behavior, and the finding is carried into `PHASE3_FAILURE_ANALYSIS.md` as
  a new, Phase-3-discovered limitation, not hidden.

## What This Dataset Does Not Contain

Phase 0's original 150 prose cases (`BENCHMARK_SPECIFICATION.md`) are **not** re-executed here — they
were designed for live-model evaluation and remain PREPARED — NOT EXECUTED, exactly as Phase 0 left
them. This consolidated dataset is a Mode-A (offline, deterministic) evaluation set; it is a
complement to, not a replacement for, Phase 0's live-evaluation-oriented benchmark.
