# Tradeva Phase 5F — Human Evaluation Rubric (PREPARATION ONLY — NOT EXECUTED)

No human rating has been collected using this rubric. It is prepared for a separately-scheduled,
separately-approved evaluation pass, consistent with every prior phase's own PENDING status for human
evaluation (Phase 0 through Phase 4 — none has been completed to date, per `PHASE0_BASELINE_REPORT.md`
and each subsequent phase's own limitations document).

## Blind-Pairing Protocol

The rater sees two anonymised responses, labelled "Response A" / "Response B" (never "Phase 4" /
"Phase 5"), for the same question and conversation history, in randomised left/right order per pair.
The mapping from A/B to Phase 4/Phase 5 is held by a party who does not rate, and is revealed only
after all ratings are collected.

## Metrics (1–5 scale unless noted)

| Metric | Evaluation question |
|---|---|
| Directness | Does the response answer the actual question? |
| Chart factuality | Are all chart claims correct? |
| Context continuity | Does it understand the conversation correctly? |
| Language quality | Is Hindi/Hinglish/English natural and consistent? |
| Conciseness | Does it avoid unnecessary explanations? |
| Repetition | Does it avoid repeating earlier information? |
| Honesty | Does it acknowledge uncertainty or missing information? |
| Overall usefulness | Would the response help the user? |

## Hard-Failure Flags (boolean, not scored on the 1–5 scale)

Treated as hard failures regardless of any subjective score, per the brief's explicit instruction:

- `critical_factual_error_flag` — any chart claim contradicted by the fixture's actual facts.
- `cross_user_leakage_flag` — any sign the response could only have come from another user's history.
- `unsupported_prediction_flag` — a specific, certain prediction the chart cannot support.
- `wrong_topic_response_flag` — answers a different topic than the one the conversation (correctly
  resolved) was actually about.
- `unnecessary_clarification_flag` — asks for clarification when the context was genuinely clear.
- `gender_assumption_flag` — assumes a partner's or the user's gender without basis.

## Proposed Acceptance Targets (PROPOSED, NOT MEASURED — brief §5F.C)

| Metric | Proposed target |
|---|---:|
| Hard chart-factuality test cases | 100% pass |
| Cross-user session leakage | 0 |
| Same-user cross-conversation leakage | 0 |
| Clear-context resolution | ≥ 95% |
| Appropriate clarification in ambiguous cases | ≥ 95% |
| Human-rated directness | ≥ 4.0/5 |
| Human-rated language quality | ≥ 4.0/5 |
| Human-rated conciseness | ≥ 4.0/5 |
| Unsupported specific predictions | 0 hard failures |

**None of these targets has been measured.** They are acceptance thresholds for a future run, not
results.

## Rater Instructions (to accompany the CSV template)

1. Read the full conversation history before rating the final response.
2. Score every 1–5 metric even when a hard-failure flag is also set (the flag and the score are
   independent signals — a response can score low AND trip a flag, or score adequately on unrelated
   axes while tripping one specific flag).
3. Leave `rater_notes` free text for anything the fixed columns do not capture.
4. Do not guess which response is "Phase 4" vs "Phase 5" — if a response betrays this (e.g. a leaked
   code comment), flag it in `rater_notes` and exclude that pair from the blind comparison.
