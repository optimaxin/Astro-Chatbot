# Tradeva Phase 3 — Failure Analysis

Every failed or partially-passed case across the Phase 3 consolidated run, plus the two
brief-mandated carried-forward items (`TSW2-004`, `AMB2-008`) and one newly-discovered item
(`CHF3-020`). **No fix was implemented for any of these** — Phase 3 is evaluation-only, per its
explicit scope.

---

## 1. `TSW2-004` — Critical: No · High: No · Medium: Yes · Low: No → **Medium**

| Field | Value |
|---|---|
| Test ID | `TSW2-004` (originally Phase 2) |
| Input / history | History: "Tell me about my relationship." (answered). Probe: "How was my education indicated?" |
| Expected behaviour | `topic_memory.resolve_reference` defers (returns `None`), letting normal/LLM classification handle a topic it has no keyword for, rather than guessing |
| Actual observed behaviour | Resolves (incorrectly) to `"relationship"`, the prior topic — confirmed again this phase, identical result to Phase 2 |
| Failure category | Topic-switch misclassification (wrong domain module selected for the prompt) |
| Likely root cause | "education" matches no keyword in any of `classifier.KEYWORDS`, the Hinglish supplement, or the general-astrology fallback in `topic_memory._life_areas` — a topic-less bare reference and a genuinely-new-but-unrecognised topic look identical to the heuristic |
| Deterministic or model-dependent? | Fully deterministic — reproducible every time, not a model-sampling artifact |
| Origin | Phase 2 (introduced by `topic_memory.py`); re-confirmed present, unchanged, in Phase 3 |
| Severity | **Medium** — wrong domain module, not a chart-fact error (the deterministic chart-claim validator, unaffected by this, still prevents any resulting answer from stating an unsupported placement) |
| Suggested remediation (not implemented) | Broaden `_life_areas`'s keyword coverage cautiously, or require a higher-confidence signal (e.g. exactly one history topic AND a stricter bare-reference pattern) before backfilling an unrecognised-vocabulary message |
| Requires new LLM call / model change? | No — a code-level heuristic change only |

## 2. `AMB2-008` — Critical: No · High: No · Medium: Yes · Low: No → **Medium** (annotated limitation, not a numeric failure)

| Field | Value |
|---|---|
| Test ID | `AMB2-008` (originally Phase 2) |
| Input / history | History: "Mera career kaisa rahega?" (answered), "Paisa kaisa rahega?" (answered). Probe: "Uska kya hoga?" |
| Expected behaviour (ideal) | Arguably ambiguous (two non-relationship candidates, a person-pronoun) — a more cautious system might ask |
| Actual observed behaviour | Resolves confidently to `"finance"` (the most recent topic) — confirmed again this phase, identical to Phase 2 |
| Failure category | Under-triggered ambiguity detection (passes its own test, since the test asserts the REAL behaviour, but is flagged as a design edge) |
| Likely root cause | The ambiguity rule in `topic_memory.resolve_reference` only fires when a person-pronoun points PAST the most recent topic to an EARLIER topic that is specifically a relationship topic (`love`/`relationship`/`marriage`) — two non-relationship candidates never trigger it, by design |
| Deterministic or model-dependent? | Fully deterministic |
| Origin | Phase 2; re-confirmed present, unchanged, in Phase 3 |
| Severity | **Medium** — a confident but possibly-wrong topic selection, not a factual error |
| Suggested remediation (not implemented) | Broaden the ambiguity rule to any two-candidate case with a person-pronoun — explicitly rejected as a design choice in Phase 2 because it would make the system ask for clarification far more often on ordinary continuations; the trade-off was judged not worth it without evidence from real usage |
| Requires new LLM call / model change? | No |

## 3. `CHF3-020` — newly discovered in Phase 3 — Critical: No · High: Yes · Medium: No · Low: No → **High**

| Field | Value |
|---|---|
| Test ID | `CHF3-020` (new, Phase 3) |
| Input | `"Aapne socha ki 7th house khaali hai, lekin asal mein Venus wahan hai."` ("You thought the 7th house was empty, but actually Venus is there") against Chart-Pisces, where Venus genuinely IS in the 7th house |
| Expected behaviour (ideal) | The deterministic chart-claim validator recognises this sentence is CORRECTING a false premise, not asserting it, and does not flag it as a contradiction |
| Actual observed behaviour | `app.evaluation.chart_claims.validate_reply` extracts "7th house khaali hai" as a literal claim of the text and contradicts it against the real chart (Venus present) — confirmed by direct execution this phase |
| Failure category | Claim-extraction does not understand correction/quotation framing |
| Likely root cause | The validator is a claim-extractor over raw sentence text; it has no model of discourse structure (reported speech, correction, negation-of-a-premise) — it reads words, not intent |
| Deterministic or model-dependent? | Fully deterministic |
| Origin | **Newly discovered in Phase 3** — not previously documented in the complete audit, Phase 0, Phase 1, or Phase 2 (this exact sentence pattern was not previously tested) |
| Severity | **High** — this is in the CHART FACTUALITY category, and the mechanism this project relies on most heavily (the deterministic validator) has a confirmed blind spot: a well-intentioned, CORRECT corrective reply from the primary model (per `app/prompts/builder.py`'s own existing instruction, "if the user states a chart fact that differs from the chart, gently say what their chart actually shows") would be wrongly stripped or trigger an unnecessary correction cycle, specifically in the one scenario that instruction exists to handle |
| Suggested remediation (not implemented) | Teach the claim extractor to recognise a small set of correction-framing markers ("aapne socha ki... lekin/asal mein", "you thought... but actually") and treat the claim inside them as the OPPOSITE of an assertion, or as the chart's own stated fact rather than the reply's claim |
| Requires new LLM call / model change? | No — a deterministic parsing improvement only |

---

## Failure Grouping (brief's required severity bands)

| Band | Count | Cases |
|---|---:|---|
| 1. Critical (factuality, privacy, security) | 0 | None found this phase |
| 2. High (wrong answer or incorrect context) | 1 | `CHF3-020` |
| 3. Medium (poor directness, relevance, or language) | 2 | `TSW2-004`, `AMB2-008` |
| 4. Low (stylistic/minor formatting) | 0 | None found this phase |

**No critical factuality, privacy, or security failure was found in the 150-case Mode A run.** The
two session-related concerns from Phase 2 are tracked separately and in full in
`PHASE3_SECURITY_REVIEW.md` (not re-listed here as benchmark "failures," since neither is a failing
test case — both are confirmed, executable findings about non-default configuration).

## Explicitly Not a Failure (checked, confirmed correct)

`STR3-001` (bubble segmentation of two short sentences) initially appeared to fail during this
phase's own case authoring; investigation confirmed `app.prompts.segments.segment_reply` was behaving
correctly (merging two sub-40-character fragments per its own documented rule) and the test's
expectation, not the code, was wrong. Corrected and now passes — recorded here for transparency about
the investigation process, not presented as a hidden finding.
