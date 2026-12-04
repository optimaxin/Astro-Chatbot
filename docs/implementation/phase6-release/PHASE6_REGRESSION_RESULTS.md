# Tradeva Phase 6 — Regression Results (final pre-commit confirmation)

Every file was individually inspected (imports/fixtures/decorators) before being run, per the standing
Phase 1 rule. `tests/test_integration.py` was not read, imported, or run (standing exclusion —
`@needs_openrouter`, does not reliably skip in this dev `.env`). No live NVIDIA/Anthropic/Pinecone/
production-database call occurred during this phase's test runs.

## Command and Result

```
pytest tests/test_correction_framing.py tests/test_auth_production_guard.py \
  tests/test_direct_answer_relevance.py tests/test_conversation_continuity.py \
  tests/test_phase5_topic_continuity.py tests/test_phase5_session_isolation.py \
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

**Result: 2,271 tests collected, all passing, zero failures, zero skips, exit code 0.**

```
python -m benchmarks.phase2_conversation_cases
```
**Result: `{"total": 80, "passed": 80, "failed": 0}`**

```
python -m benchmarks.phase3_consolidated_eval
```
**Result: `{"total": 150, "passed": 149, "failed": 1}`** — the one failure is `CHF3-020`, the
pre-existing, documented, stale Phase-3-era expectation explained in `PHASE4_CHART_VALIDATOR_
IMPLEMENTATION.md` and reconfirmed unchanged in every subsequent phase. **150/150 is not claimed.**

## Coverage of the Brief's Required Checks (§6)

| Required check | Covered by | Result |
|---|---|---|
| Phase 2 benchmark | `benchmarks.phase2_conversation_cases` | 80/80 |
| Phase 3 consolidated benchmark | `benchmarks.phase3_consolidated_eval` | 149/150 (`CHF3-020` only) |
| Phase 5 topic continuity tests | `tests/test_phase5_topic_continuity.py` | 14/14 (in the 2,271 total) |
| Session isolation tests | `tests/test_phase5_session_isolation.py` | 14/14 (in the 2,271 total) |
| Chart validation tests | `tests/test_correction_framing.py`, `tests/test_factual_integrity.py`, `tests/test_chart_reasoning.py` | all passing (in the 2,271 total) |
| Authentication tests | `tests/test_auth_production_guard.py`, `tests/test_auth.py` | all passing (in the 2,271 total) |
| Other approved offline regression | remaining 24 files in the combined command | all passing |

No test in this list was skipped or reported as passed without being executed this session.
