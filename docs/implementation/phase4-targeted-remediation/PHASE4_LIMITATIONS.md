# Tradeva Phase 4 — Limitations

Phase 4 was scoped to exactly two issues. This document states, honestly and without softening, what
remains unresolved — both the two NEW fixes' own residual limitations, and every PRE-EXISTING Phase
0–3 finding that Phase 4 did **not** touch.

## 1. Chart Validator Fix (CHF3-020) — Residual Limitation

`_defuse_attributed_premise` recognises a **fixed list** of attribution markers ("you
thought/said/mentioned/assumed/believed", "your assumption", "aapne socha/kaha/bola/maana",
"aap keh/kah rahe hain/ho/the", "aapka assumption", and Hindi-script equivalents) paired with a fixed
list of correction markers ("but", "however", "although", "lekin", "asal mein", "vastav mein", and
Hindi-script equivalents). A correction phrased with **neither** of these exact constructions is left
to the pre-existing, more conservative behaviour — meaning it could, in principle, still reproduce the
original CHF3-020 class of false contradiction for a differently-worded correction the fixed lists do
not recognise. This is the deliberate, brief-mandated conservative trade-off ("if the sentence cannot
be classified confidently, retain conservative existing validation behavior"), not an oversight. No
specific unhandled phrasing was found to currently occur in any existing test fixture, benchmark case,
or real logged conversation reviewed this phase — but none of those sources is an exhaustive list of
real user phrasing, so this remains an open, bounded risk, not a closed one.

`house_empty_claims`'s new negation check is scoped to the SAME clause-boundary logic (`_clause()`)
already used elsewhere in that module; it inherits any limitation already present in `_clause()` itself
(unchanged by Phase 4, not re-audited beyond confirming it is reused correctly).

## 2. Authentication Guard — Residual Limitation (restated from `PHASE4_SECURITY_VERIFICATION.md` §6)

The guard's correctness depends on `deployment_env` resolving accurately. An unrecognised real-world
hosting platform with `AI_CORE_ENV` unset resolves to `"development"`, and the guard does not fire —
a pre-existing characteristic of `_deployment_env()`, not newly introduced, and out of this phase's
scope to redesign.

The guard is startup-time only; it does not re-check at runtime (not reachable anyway, since
`settings` is loaded once at import time in this codebase — confirmed by reading `app/config/settings.py`,
not assumed).

## 3. Pre-Existing Findings — Explicitly Unchanged by Phase 4

| Finding | Phase found | Status after Phase 4 |
|---|---|---|
| `TSW2-004` | Phase 2 | **Unchanged — still fails**, exactly as Phase 3 left it. Out of Phase 4's two-issue scope. |
| `AMB2-008` | Phase 2/3 | **Unchanged — still an annotated, accepted limitation** (passes but flagged), exactly as Phase 3 left it. |
| Missing/omitted-`session_id` same-`user_id` collision risk (Phase 3 security review) | Phase 3 | **Not addressed.** Phase 4's brief named exactly two issues (CHF3-020 and `AUTH_MODE=off`); this session-collision finding was explicitly a *different* Phase 3 finding and was not in Phase 4's authorized scope. It remains open. |
| `HUMANIZER_PROVIDER=anthropic` opt-in path (never activated, Anthropic Sonnet fallback) | Phase 0 | **Unchanged — still opt-in-only, still never activated this phase.** No model/provider change was made or authorized. |
| Every other Phase 0/1/2/3 documented limitation not listed above (see each phase's own `*_LIMITATIONS.md`/`*_FAILURE_ANALYSIS.md`) | Various | **Unchanged.** Phase 4 did not re-audit or re-attempt any of them; this document does not restate them all here to avoid silent drift from those phases' own authoritative text — refer to the originals. |

## 4. New Findings Discovered During Phase 4

None. No new defect, outside the two authorized issues, was discovered during Phase 4's investigation,
implementation, or regression testing. (If one had been, this document would name it here rather than
silently fixing it — per the brief's explicit scope boundary: "Do not... modify unrelated application
behavior.")

## 5. What "148/150" Does Not Mean

The Phase 3 benchmark's 148/150 result (`PHASE4_REGRESSION_RESULTS.md` §C) must not be read as "two
things are now broken." One of the two (`TSW2-004`) is a pre-existing, unchanged, already-documented
limitation. The other (`CHF3-020`) is the fix working correctly against a now-stale Phase-3-era
expectation — not a defect. Neither number should be quoted on its own without this context.
