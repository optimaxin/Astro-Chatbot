# Tradeva Phase 5F — Live Evaluation Results

## STATUS: EXECUTED (2026-12-04), under explicit user approval

Real NVIDIA API calls were made. 95 cases, 166 conversational turns, run TWICE (Phase 4 baseline,
Phase 5 candidate) against identical fixtures, identical questions, identical conversation order,
identical model configuration — the only difference between the two runs is
`app/nodes/topic_memory.py`'s content (Phase 4's pre-fix version vs Phase 5's candidate version),
confirmed byte-identical restoration afterward (see `PHASE5_REPOSITORY_PRESERVATION.md` addendum
below).

## Exact Commands

```
python -m scripts.phase5_live_eval_runner --i-understand-this-calls-a-live-model --confirm --version phase5
# app/nodes/topic_memory.py temporarily replaced with the reconstructed Phase 4 (pre-Phase-5D) content
python -m scripts.phase5_live_eval_runner --i-understand-this-calls-a-live-model --confirm --version phase4
# app/nodes/topic_memory.py restored; restoration verified byte-identical, Phase 2 benchmark re-confirmed 80/80
```

Environment: `UPSTASH_REDIS_REST_URL`/`UPSTASH_REDIS_REST_TOKEN`/`PINECONE_API_KEY`/
`AI_USAGE_DATABASE_URL` blanked (in-process `FakeRedis`, no Pinecone key, no production database — no
production resource was touched). `settings.flags.humanizer_provider` confirmed `"nvidia"` at the start
of each run (logged to stderr); Anthropic was never called.

## Raw Results

95/95 cases completed in each run, 166/166 turns in each run, **zero `generation_failed` turns, zero
turn-level exceptions, in either run.** Raw per-turn data: `docs/implementation/phase5-validation/
live_eval_raw/phase4_results.json`, `phase5_results.json` (full request/response text, model used,
latency, intent routing per turn — not summarized away).

## Headline Metrics

| Metric | Phase 4 baseline | Phase 5 candidate |
|---|---:|---:|
| Cases / turns completed | 95 / 166 | 95 / 166 |
| Generation failures | 0 | 0 |
| Fallback-model usage | 22/166 (13.3%) | 18/166 (10.8%) |
| Latency p50 | 2,232 ms | 2,079 ms |
| Latency p95 | 7,611 ms | 5,674 ms |
| Chart-factuality contradictions (`chart_claims.validate_reply` applied to the REAL live reply) | 0/166 | 0/166 |
| Unsupported-claim flags (same validator) | 0/166 | 0/166 |
| Language preservation (Hindi/English script match) | 18/18 (100%) | 18/18 (100%) |
| Repetition flagged (`repeat_guard.repeats_recent`, 10 constructed conversations) | 1/10 | 1/10 (same case, `REPLV-008`) |
| Intent resolved via `topic-memory` (free, no classifier LLM call) | 34/166 | 27/166 |
| Intent resolved via `llm` classifier call | 42/166 | 49/166 |

**Fallback rate and latency differences are NOT attributed to the code change** — both runs call the
same live, shared NVIDIA endpoints at different wall-clock times, so ordinary serving variance (queue
depth, upstream load) fully explains a difference this size; `topic_memory.py`'s change does not touch
model routing or retry logic. This is stated plainly rather than claimed as an improvement.

**The `topic-memory` vs `llm` split DOES reflect the code change directly, and is expected**: Phase 5D's
fix makes `resolve_reference` defer (return `None`) for cases it previously (wrongly) resolved via the
free `topic-memory` path — trading a small number of extra classifier LLM calls for correctness on
exactly the cases the fix targets (confirmed below).

## Case-Level Confirmation: `TSW2-004` and `AMB2-008`, Live

**`TSW2-004`** ("Tell me about my relationship." → "How was my education indicated?"):
- Phase 4 baseline: `intent_method=["keyword", "topic-memory"]`, final `intent="relationship"` — the
  bug, reproduced live. Reply: *"Your education is traditionally indicated through intelligence and
  learning ability. The Moon in Pisces in the 1st house suggests intuitive learning..."* — a
  relationship-framed, generic answer, not grounded in the chart's actual education-indicating house.
- Phase 5 candidate: `intent_method=["keyword", "llm"]`, final `intent="general_astrology"` — correctly
  deferred to the classifier, which resolved the real topic. Reply: *"Education is a strong area for
  you, with the Moon ruling your fifth house from the first house. This suggests natural curiosity and
  a good memory..."* — correctly grounded in the 5th house (the actual astrological education
  indicator), not a relationship-framed answer.

**`AMB2-008`** ("Mera career kaisa rahega?" → "Paisa kaisa rahega?" → "Uska kya hoga?"):
- Phase 4 baseline: final `intent="finance"`, resolved confidently (the bug). Reply: *"Abhi ki Venus
  Antardasha (June 2024 se April 2027) mein paisa aasani se aa sakta hai."* — answers finance
  specifically, without ever surfacing that "uska" was ambiguous between career and finance.
- Phase 5 candidate: final `intent="clarification"` (routed via `rule:clarify`). Reply: *"Aap kis
  baare mein jaanna chahte hain: shaadi, career, paisa, health ya kuch aur? Bataiye, phir main aapki
  kundli mein bilkul wahi dekhkar bataunga."* — a real, live, natural-language clarifying question,
  confirming the deterministic fix changes actual user-facing behaviour, not just an offline assertion.

## Deterministic (Objective) Metrics — Ground Truth, Not an LLM Judge

Chart factuality, language preservation, and repetition above were scored by applying the project's
own EXISTING, already-proven deterministic functions (`app.evaluation.chart_claims.validate_reply`,
`app.prompts.language.script_shares`, `app.nodes.repeat_guard.repeats_recent`) to the REAL live-
generated text — not an LLM judge, and not a subjective human rating. Directness, conciseness, and
Hinglish naturalness are NOT reported here because this project has no deterministic, reliable proxy
for them — see `PHASE5_HUMAN_EVALUATION_RESULTS.md` (still PENDING) for those.

## What Was NOT Measured

- Human-rated subjective quality (directness, naturalness, conciseness, overall usefulness) — PENDING,
  no human rater was available this session (see `PHASE5_HUMAN_EVALUATION_RESULTS.md`).
- Token/cost totals beyond what each run's own metrics recorded per turn (available in the raw JSON,
  not aggregated into a dollar figure — the project's own pricing table is $0 for every model used, see
  `PHASE5_LIVE_EVALUATION_BUDGET.md` §4).
- Statistical significance / repeated-run variance estimation (brief §F3's "repeated runs for selected
  cases") — not performed this session; both runs are a single pass each.
