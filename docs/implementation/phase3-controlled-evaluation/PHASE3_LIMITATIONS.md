# Tradeva Phase 3 — Limitations

## 1. What Phase 3 Could Not Establish

**The central question — "are chatbot answers demonstrably better?" — cannot be fully answered by
this phase.** Mode A (offline, deterministic) can and does establish that specific mechanisms exist,
behave as designed on known inputs, and in one case (the repeat-guard window) are directly,
executably better than the pre-Phase-1/2 baseline on identical input. It cannot establish that real
users, receiving real model-generated answers, experience a better conversation — that requires Mode B
(live-model evaluation) and/or a human evaluation pass, neither authorized nor performed this phase.

## 2. Carried-Forward Limitations (Phase 0, 1, 2 — re-confirmed, not re-solved)

- Human evaluation has never been performed for this project, at any phase, for any mechanism —
  re-confirmed again this phase (the Phase 3 human-evaluation template is, like all its predecessors,
  blank).
- No live-model benchmark has ever been run against the current (post-Phase-2) implementation —
  Phase 0's 150-case benchmark remains PREPARED — NOT EXECUTED.
- The omitted-`session_id` same-user collision (Phase 2, re-verified in `PHASE3_SECURITY_REVIEW.md`)
  remains an open API-contract question, not resolved in any phase to date.
- `AUTH_MODE=off`'s unprefixed Redis key (Phase 2, re-verified) remains an intentional legacy contract
  with only an operational (not code-level) mitigation.
- `TSW2-004` and `AMB2-008` (Phase 2) remain unresolved, re-confirmed present and unchanged this phase.

## 3. New Limitations Discovered This Phase

- `CHF3-020`: the deterministic chart-claim validator does not understand correction/quotation
  framing and can misflag a correctly-corrective reply as contradicting the chart — see
  `PHASE3_FAILURE_ANALYSIS.md` §3. This is a **newly discovered** finding, not present in any prior
  phase's documentation, surfaced specifically by Phase 3's chart-factuality category (which no prior
  phase built an executable test for).
- The pre-existing `benchmarks/hinglish_quality/rules.py::check()` deterministic Hinglish checker has
  confirmed, honest, partial recall against its own annotated negative examples (not every annotated
  problem in a negative example is detected) — this was already implicitly known from that corpus's own
  documentation, but Phase 3 is the first phase to execute it and record the result rather than cite
  the corpus's self-description alone.

## 4. Methodological Limitations of This Phase's Own Evaluation

- The 150-case consolidated benchmark (`benchmarks/phase3_consolidated_eval.py`) evaluates
  deterministic MECHANISMS, not generated chatbot responses. A 149/150 pass rate on this benchmark is
  evidence the guards and resolvers work as designed on the inputs tested — it is not evidence about
  response quality on the full space of real user phrasing, which only a live/human evaluation can
  speak to.
- The baseline-vs-current comparison (`PHASE3_BASELINE_VS_CURRENT.md`) is mechanism-level, for the
  reasons given there (no committed pre-Phase-1 model/prompt state exists to run a live comparison
  against, and no live call was authorized regardless). One real, executed side-by-side comparison
  (the repeat-guard window) was produced; the other three mechanisms (topic resolution, directness,
  identity) are compared by confirmed absence-in-baseline rather than a timed/scored delta, since they
  did not exist at all before Phase 1/2.
- Security findings are static/unit/integration evidence only, explicitly labeled as such throughout
  `PHASE3_SECURITY_REVIEW.md` — no live deployment was inspected, and none of the findings claim to be
  observed in production traffic.
- Performance/cost reporting is entirely historical citation (predating Phase 1) plus structural
  (call-count) reasoning — no new timing or token measurement was taken this phase.

## 5. Unresolved Session-Security Concerns (summary; full detail in `PHASE3_SECURITY_REVIEW.md`)

Neither of the two session-related findings was remediated in Phase 3 — remediation is explicitly out
of this evaluation-only phase's scope. Both are now evaluated with full severity/exploitability/
evidence-type rigor and are ready, as documented findings, for a future implementation phase's
explicit scoping and approval.

## 6. Features/Questions Deferred to a Future Phase

- Whether to implement a hard production-environment check against `AUTH_MODE=off`.
- Whether to change `resolved_session_id()`'s omitted-session_id fallback (an explicit API-contract
  decision, not a bug fix).
- Whether to broaden `topic_memory`'s keyword coverage to close the `TSW2-004` gap, and at what cost
  in increased clarification-asking frequency.
- Whether to teach the chart-claim validator correction-framing awareness (`CHF3-020`).
- The entire Mode B live-model evaluation plan (`PHASE3_EVALUATION_PLAN.md`) — prepared, not executed,
  awaiting explicit approval.
- The entire human-evaluation pass (`PHASE3_HUMAN_EVALUATION_TEMPLATE.csv`) — prepared, not executed.
