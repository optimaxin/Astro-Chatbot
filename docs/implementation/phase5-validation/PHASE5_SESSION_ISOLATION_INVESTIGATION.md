# Tradeva Phase 5C — Same-User Session Isolation: Investigation

## 1. The Full Lifecycle, Traced (read, not assumed — see `PHASE5_PRE_IMPLEMENTATION_AUDIT.md` §5 for
   the line-numbered version)

Request → `ChatRequest` validation → `resolve_identity()` (server-derived identity, never from the
body) → `payload.resolved_session_id()` → `scoped_session(identity, session_id)` → Redis key used for
both retrieval and persistence. `/chat/history` independently re-derives the same two values from its
own request, with no separate trust boundary.

## 2. Where the Collision Actually Lives

`app/api/schemas.py:108-109`:
```python
def resolved_session_id(self) -> str:
    return self.session_id or f"user-{self.user_id}"
```
This is the ONLY place a collision can originate. `scoped_session()` (`app/api/auth.py:268-274`)
always prefixes whatever this returns with `identity.key` — a value `resolve_identity()` derives
exclusively from a server-verified bearer token or a server-issued signed anonymous token, never from
`body_user_id` (confirmed: `Identity("user", user_id, f"user:{user_id}")` uses the `user_id` returned
by `verify_bearer()`, not `payload.user_id`). **This means the collision can only ever occur WITHIN one
already-verified identity's own namespace — never across two different identities.** Re-verified
directly with `tests/test_phase5_session_isolation.py::test_ses5_005` (same user, two different
conversations, both omitting `session_id` → identical scoped key) and `::test_ses5_006` (the SAME
omission across two DIFFERENT users → still different keys).

## 3. Is It a Frontend Contract Problem, a Backend Fallback Problem, a Redis-Scoping Problem, or an
   Identity-Resolution Problem?

**None of the latter three.** Redis-key scoping (`scoped_session`) and identity resolution
(`resolve_identity`) are both already correct and fully tested (`PHASE2`/`PHASE3`/`PHASE4` session-
isolation cases, all still passing — `SEC2-001` through `SEC2-010`). The gap is narrowly in the
**backend's own default when a caller omits `session_id` entirely** — `resolved_session_id()`'s
fallback deterministically collapses every such request from one identity into ONE shared key,
regardless of whether the caller intended it as the same conversation or a different one. This is not
a frontend problem either, because:

## 4. Frontend Contract Already Traced (not assumed)

`web/frontend/src/sections/KundliSection/KundliChatWidget.tsx:115`:
```ts
const sessionId = `kundli-${chartKey}`;
```
`chartKey` (`App.tsx:96`, `KundliSection.tsx:1483`) is `` `${date}T${time}@${lat},${lon}` `` — derived
purely from the five birth scalars, **never from `user_id`**, and is a REQUIRED, non-optional field in
`aiCoreService.ask`/`askStream`'s TypeScript signatures (`sessionId: string`, confirmed by reading
`aiCoreService.ts:272-309`). Every single request this widget sends — `ask`, `askStream`, `history` —
always carries this value. **The real, only production caller never reaches `resolved_session_id()`'s
fallback at all.** Confirmed by grepping the entire `web/frontend/src` tree and `mobile/`: no other
caller of `/chat`, `/chat/stream`, or `/chat/history` exists.

## 5. Conclusion

| Design property (brief §5C) | Status |
|---|---|
| 1. Different users never access each other's history | ✅ Satisfied, by construction (`identity.key` is always server-derived and always the first segment) |
| 2. Different conversations of the same user never share history | ✅ Satisfied by the real frontend (always sends a distinct, stable per-conversation `session_id`); ⚠️ NOT enforced server-side for a hypothetical caller that omits it — see §6 |
| 3. Same-conversation requests retain correct history | ✅ Satisfied (`test_ses5_004`) |
| 4. Anonymous/authenticated history never mixes | ✅ Satisfied (`identity.kind` is part of `identity.key`'s own namespace: `"user:…"` vs `"anon:…"`) |
| 5. Existing API clients do not silently lose continuity | ✅ Satisfied — no change was made |
| 6. `session_id` is never trusted as a credential | ✅ Satisfied — it only ever selects WITHIN an already-verified identity's own namespace |
| 7. Redis keys retain identity scoping | ✅ Satisfied, unchanged |
| 8. Missing/invalid `session_id` has explicit, tested behaviour | ✅ Now explicitly tested (`test_ses5_005`, `test_ses5_008`) — behaviour itself is unchanged, by design (see §6) |

## 6. Why No Code Change Was Made

Per the brief's own stop condition: a code change here would be a **breaking API contract change**,
not a bug fix — `resolved_session_id()`'s fallback is intentional, documented in its own file
(`app/api/schemas.py:68-69`: "so a caller that does not manage sessions still gets a coherent per-user
conversation"), and Phase 2 already investigated this exact gap and explicitly deferred it for the
identical reason (`PHASE2_LIMITATIONS.md` §3). The real, shipped frontend does not depend on or trigger
the fallback at all, so there is no live production bug to fix — only a defensive gap in the API
contract for a caller this repository has no evidence of. Changing the default (e.g., making an
omitted `session_id` an error, or auto-generating a fresh one per request) would risk breaking an
unknown caller that currently relies on "one coherent conversation per user_id when I don't send a
session_id," which is exactly the documented contract today. See
`PHASE5_SESSION_ISOLATION_IMPLEMENTATION.md` for the precise contract change that WOULD close this gap,
offered for a separate approval decision, not applied.
