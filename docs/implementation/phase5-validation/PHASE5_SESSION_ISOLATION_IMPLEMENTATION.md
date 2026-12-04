# Tradeva Phase 5C — Same-User Session Isolation: Implementation

## Decision: No Application Code Change

Per `PHASE5_SESSION_ISOLATION_INVESTIGATION.md` §6, no code was changed. This is a deliberate decision,
not an omission:

1. Cross-user isolation (the brief's highest-priority property) is already fully satisfied, by
   construction, and was not at risk at any point.
2. The one remaining gap — same-user, cross-conversation collision when `session_id` is omitted — is
   not reachable through the real, shipped frontend (traced and confirmed in the investigation doc),
   so there is no live bug in production to fix.
3. The gap is the DOCUMENTED, INTENDED behaviour of `ChatRequest.resolved_session_id()`'s fallback. Any
   change to it is an API contract change, which the brief's own stop condition requires to be
   explicitly approved, not made unilaterally: *"If the frontend does not provide a reliable
   conversation identifier and a safe backward-compatible solution cannot be established, do not invent
   one... document the precise API/client contract required and request approval."*

## The Precise Contract Change That Would Close the Gap (proposed, NOT applied)

If a product decision is made that the fallback should also isolate multiple conversations from a
single identity that omits `session_id`, the smallest, most backward-compatible change identified is:

**Option A — require `session_id` for any authenticated (non-legacy) identity, reject its absence.**
Would return a 422/400 instead of silently defaulting. Breaking for any caller that currently omits it
(none found in this codebase, but an external integration is possible and unauditable from here).

**Option B — keep the current default, but log a warning (not an error) the first time two different
`question` hashes are seen under the same fallback-derived key within a short window**, as an
operational signal rather than a behavior change — mirrors the existing `warn_if_legacy_auth_mode`
pattern (Phase 2D) exactly: loud, not silent, but non-breaking. This was considered and NOT implemented
this phase either, because it would require a new piece of state (a recent-question-hash cache) that
is itself a new mechanism outside Phase 5's bounded, two-issue-plus-two-fix scope, and the brief's
explicit instruction against introducing new state without justification.

**Recommendation, not a decision**: Option A, gated behind an opt-in setting
(e.g. `AUTH_REQUIRE_SESSION_ID=true`, mirroring the existing `AUTH_REQUIRE_SESSION_SECRET` pattern in
`app/api/auth.py`), defaulting to off (today's behaviour, unchanged) so no existing caller breaks
unless an operator explicitly opts in. This is offered for approval, not applied.

## Why No "Safe, Backward-Compatible" In-Between Was Found

The brief's "Preferred approach" asks to "reuse an existing stable per-conversation identifier if one
is already available" — one IS already available and already in exclusive use (`kundli-<chartKey>`),
which is why there is nothing to retrofit on the frontend side. The backend-only options above all
either (a) change behaviour only for callers who currently omit `session_id` (Option A, a contract
break for an unknown caller) or (b) add new state (Option B, out of this phase's additive-only,
no-new-mechanism scope). No option exists that closes the gap with zero behavioural change for every
possible caller — which is exactly why this is a product decision, not a bug fix.

## Test Evidence for This Decision

`tests/test_phase5_session_isolation.py::test_ses5_005` explicitly asserts the CURRENT collision
behaviour (not its absence) — so a future, deliberate change to close this gap will have to also
consciously update this test, rather than silently passing either way. This is the same transparency
principle Phase 4 used for `CHF3-020`'s stale Phase-3 expectation.
