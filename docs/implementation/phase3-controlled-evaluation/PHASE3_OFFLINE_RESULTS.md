# Tradeva Phase 3 — Offline (Mode A) Results

**All results below are Mode A — deterministic, offline, no external LLM call, no live or fake-model
chatbot response used as evidence of quality.** Clearly separated from any baseline/current
comparison (`PHASE3_BASELINE_VS_CURRENT.md`) and from human/live evaluation (neither performed).

## 1. Consolidated Benchmark (`benchmarks/phase3_consolidated_eval.py`)

**Command:** `python -m benchmarks.phase3_consolidated_eval`

| | |
|---|---:|
| Total cases | 150 |
| Executed | 150 |
| Passed | 149 |
| Failed | 1 |

| Category | Cases | Passed | Failed |
|---|---:|---:|---|
| A. Chart factuality | 20 | 20 | — |
| B. Directness and answer quality | 30 | 30 | — |
| C. Conversational continuity | 35 | 34 | `TSW2-004` |
| D. Identity and personalization | 10 | 10 | — |
| E. Language quality | 28 | 28 | — |
| F. Repetition and response structure | 12 | 12 | — |
| G. Session isolation and security | 15 | 15 | — |

The one failure (`TSW2-004`) is explained in full in `PHASE3_FAILURE_ANALYSIS.md` and was not removed
or altered to pass, per the brief's explicit instruction.

## 2. Existing Regression Suite (reused, not re-implemented)

**Command** (every file individually named and pre-inspected, exactly as Phase 2's incident requires —
`pytest tests/` was never run):
```
pytest tests/test_direct_answer_relevance.py tests/test_conversation_continuity.py \
  tests/test_quality_first.py tests/test_five_roles.py tests/test_primary_prompt.py \
  tests/test_screenshot_regressions.py tests/test_quality_gate.py tests/test_factual_integrity.py \
  tests/test_hinglish_style.py tests/test_chart_reasoning.py tests/test_evaluation.py \
  tests/test_conciseness.py tests/test_concise_rewrite.py tests/test_identity.py \
  tests/test_multi_bubble.py tests/test_classifier_and_prompt.py tests/test_closing.py \
  tests/test_emergency_layer.py tests/test_minimize.py tests/test_model_roles.py \
  tests/test_offtopic.py tests/test_pipeline_quality.py tests/test_questions.py tests/test_auth.py \
  tests/test_safety.py tests/test_safety_gate.py tests/test_safety_regression.py \
  tests/test_chatbot_mvp.py tests/test_app_startup.py -q
```
**Result: 2,209 tests collected (exact count via `--collect-only -q`, summed per file), all passed,
zero failures.** No network access, no database/Redis/Pinecone access (confirmed: every file's
imports were read before running; `conftest.py`'s autouse isolation fixtures plus explicit
environment-variable blanking for `UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/
`PINECONE_API_KEY`/`AI_USAGE_DATABASE_URL` guarantee this).

`tests/test_integration.py` was again explicitly excluded — not read, not imported, not run.

## 3. Pre-Flight Safety Checks Performed

Every file in §1 and §2 was opened and its imports/fixtures checked before being run or imported,
per Stage-13-equivalent procedure (carried forward from Phase 1/2's own incident and remediation):
`benchmarks/phase3_consolidated_eval.py` imports only `app.kundli.*`, `app.evaluation.chart_claims`,
`app.prompts.*`, `app.nodes.classifier`/`topic_memory`/`repeat_guard`, `app.api.auth`,
`benchmarks.hinglish_quality.*`, and `benchmarks.phase2_conversation_cases` — all pure Python/
fixture-data modules, confirmed to construct no network client and perform no I/O.

## 4. Deterministic Language-Quality Evidence (detail, since this is new this phase)

`benchmarks/hinglish_quality/rules.py::check()` against the pre-existing gold/negative corpus
(confirmed real, not synthesized for this phase): every sampled gold example produced zero findings;
every sampled negative example had **at least one** of its annotated problems detected (not
necessarily all — the corpus's own documentation already states this checker's recall is partial,
confirmed again here rather than overstated). Exact per-case findings are in the benchmark's own
`detail` field, reproducible via `python -m benchmarks.phase3_consolidated_eval`.

## 5. Explicit Statement on Methodology

No number in this document was produced by a live or fake-model chatbot response. Every pass/fail
verdict comes from calling a real, current application function (chart-claim validation, Quality
Checker verdict parsing, the Hinglish rule checker, topic resolution, repeat detection, identity note
construction, or session-key scoping) against synthetic or pre-existing fixture input, or from a
pytest assertion against the same. This document does not and cannot answer "does the live chatbot
produce better responses" — see `PHASE3_FINAL_EVALUATION_REPORT.md` for that question's honest answer.
