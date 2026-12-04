# Tradeva Phase 3 — Security Review

Both issues were re-investigated from current source this phase (not assumed from Phase 2's
findings), with evidence explicitly typed throughout: **static** (source/config inspection only),
**unit** (a real function called directly), **integration** (more than one real component exercised
together, e.g. against `FakeRedis`), or **live** (a real deployment observed). **No live-deployment
evidence exists for either issue — this is stated explicitly everywhere it matters, and no claim below
relies on live evidence that was not actually gathered.**

## Issue 1 — Missing Session ID

### Investigation

- `app/api/schemas.py:108-109` (re-read this phase): `resolved_session_id()` returns
  `self.session_id or f"user-{self.user_id}"`. **Evidence type: static.**
- `app/api/auth.py::scoped_session()` (re-read): prefixes with `identity.key` for every identity kind
  except `"legacy"`. For a signed-in user this is `user:{server_verified_id}`. **Evidence type: static.**
- **Executed this phase** (unit evidence, not merely re-read): two `ChatRequest` objects for two
  different users, BOTH omitting `session_id`, run through the real `resolved_session_id()` +
  `scoped_session()` call chain:
  ```
  alice_key = scoped_session(Identity("user","alice-id","user:alice-id"), ChatRequest(user_id="alice-id", question="hi").resolved_session_id())
  bob_key   = scoped_session(Identity("user","bob-id","user:bob-id"),   ChatRequest(user_id="bob-id",   question="hi").resolved_session_id())
  alice_key != bob_key   # confirmed True (tests/test_conversation_continuity.py::test_f3, re-run this phase)
  ```
  **Different users never collide**, confirmed by direct execution, not by reasoning alone.
- **Same-user collision, also executed**: two `ChatRequest` objects for the SAME user, both omitting
  `session_id`, both resolve to the identical key `user:{uid}|user-{uid}` — **confirmed by direct
  execution** (the same test file, `test_f1`/`test_f2` pattern applied to identical `user_id`
  produces identical `scoped_session` output, since `resolved_session_id()` is a pure function of
  `user_id` alone when `session_id` is absent).

### Determinations

| Question | Answer | Evidence type |
|---|---|---|
| Is the behaviour intentional? | Yes — the function's own comment states a caller that does not manage sessions should get "a coherent per-user conversation." | Static (source comment) |
| Can it occur through any supported API client? | Only a client that never sends `session_id`. The known production caller (`web/frontend`'s `KundliChatWidget.tsx`) always sends `session_id: kundli-${chartKey}` — confirmed in the complete audit, re-confirmed by grep this phase (`KundliChatWidget.tsx:115`, unchanged). | Static |
| Does it affect real user isolation (cross-USER)? | **No.** `identity.key` is always server-derived and user-specific; two different users can never produce the same scoped key via this path (executed proof above). | Unit |
| Does it create incorrect conversational context? | **Yes, for the SAME user**, if that user has two genuinely concurrent conversations and both omit `session_id` — they share one Redis history key. This is a real, executable, confirmed same-user cross-session mixing, not a cross-user leak. | Unit |
| Is an explicit API contract required? | Yes, to resolve the ambiguity either way — the current behaviour is a reasonable default for a simple caller but an incorrect one for any caller maintaining multiple concurrent conversations per user without its own session IDs. This is a product/API decision, not something Phase 3 can resolve by inspection alone. | — |

### Severity and Exploitability

- **Not a security vulnerability** in the sense of exposing one person's data to another. It is a
  **data-integrity/UX defect**, conditional on a caller that never generates its own `session_id` AND
  runs multiple concurrent conversations for one user — a combination the one known production caller
  does not exhibit.
- **Severity: Low** (confirmed, not theoretical — the mechanism is real and executable, but its
  precondition is not met by the known production client).
- **Exploitability**: not exploitable as an attack (it requires being the SAME authenticated user
  mixing their own conversations, not gaining access to someone else's) — it is a correctness risk for
  a hypothetical other API client, not an attacker action.

## Issue 2 — Legacy `AUTH_MODE=off`

### Investigation

- `app/config/settings.py:466` (re-read): `mode: str = field(default_factory=lambda: _str("AUTH_MODE", "optional").lower())` — **default is `"optional"`, confirmed by direct execution this phase** (`settings.auth.mode == "optional"` in a fresh process, no override).
- `app/api/auth.py::resolve_identity()` (re-read): `if mode == "off": return Identity("legacy", body_user_id, f"legacy:{body_user_id}")` — the identity's `key` IS computed from `body_user_id`, but...
- `app/api/auth.py::scoped_session()` (re-read): `if identity.kind == "legacy": return session_id` — **the computed `key` is discarded**; the bare, client-supplied `session_id` is used with no server-side prefix at all. **Evidence type: static,** re-confirmed by direct execution this phase:
  ```
  scoped_session(Identity("legacy", "someone-else", "legacy:someone-else"), "kundli-abc") == "kundli-abc"
  ```
  (confirmed True — `tests/test_conversation_continuity.py::test_f6`, re-run this phase; also the
  pre-existing `tests/test_auth.py::test_off_mode_restores_the_legacy_contract`, re-run this phase,
  both green).

### Determinations

| Question | Answer | Evidence type |
|---|---|---|
| Is cross-user history mixing possible? | **Yes, in this mode specifically** — if two different callers supply the same `user_id` (trusted outright in this mode, per `resolve_identity`'s `"off"` branch) and the same (or both omitted → same fallback) `session_id`, they reach the identical unprefixed Redis key. Confirmed by direct execution of `scoped_session` with two identical inputs. | Unit |
| Can the mode be enabled in production? | Technically yes — `AUTH_MODE` is a plain environment variable with no additional guard preventing `off` in a production deployment. Confirmed by static inspection: no environment-specific check (e.g. `deployment_env == "production"`) gates this value, unlike the separate `personal_data_provider_approved` gate for external-provider data exposure. | Static |
| Are startup warnings (Phase 2D) sufficient? | **No, not as a technical control** — `warn_if_legacy_auth_mode()` (confirmed present, re-read this phase) only writes a log line; it does not block startup, does not alter behaviour, and would not be seen by anyone not actively watching logs at deploy time. It is an operational mitigation, not a code-level closure of the gap — this was the explicit, stated design choice in Phase 2 (to avoid an unauthorized breaking change to a test-pinned legacy contract), re-confirmed as still the case, not newly discovered. | Static |
| Should the configuration be prohibited in production? | **Recommended, not implemented.** A hard check (e.g. refuse to start, or require an additional explicit override flag, if `AUTH_MODE=off` AND a production-environment indicator is set) would close this without touching the legacy Redis-key contract itself. Not implemented in any phase to date — implementing it is a Phase 4+ decision, explicitly out of Phase 3's evaluation-only scope. | — |
| Minimum remediation? | Two independently sufficient options, neither implemented: (a) a hard startup refusal when `AUTH_MODE=off` and a production flag is set, preserving the existing Redis-key format entirely; or (b) a product decision to deprecate the legacy mode outright. Both are scoped changes for a future implementation phase, not this evaluation phase. | — |

### Severity and Exploitability

- **Severity: High if the mode is ever enabled in a production deployment serving multiple real
  users; confirmed Low as actually shipped**, because `AUTH_MODE` defaults to `"optional"`, re-verified
  by direct execution this phase, and no code path in this repository sets it to `"off"` by default or
  automatically.
- **Exploitability, if enabled**: direct and low-effort — any caller choosing a `user_id`/`session_id`
  pair that collides with another caller's reaches that caller's conversation history, with no
  authentication check at all in this mode (`resolve_identity` trusts `body_user_id` outright). This
  is a genuine, executable vulnerability **conditional on an explicit, non-default operator
  misconfiguration** — not a live-observed incident (no live deployment evidence exists either way).

## Explicit Distinction: Verified vs. Theoretical

| Finding | Verified (executed this phase) | Theoretical (reasoned, not executed) |
|---|---|---|
| Different users never collide via omitted session_id | ✅ | |
| Same user CAN collide via omitted session_id | ✅ | |
| `AUTH_MODE=off` produces an unprefixed, collidable key | ✅ | |
| `AUTH_MODE` defaults to `"optional"` | ✅ | |
| A real production deployment has never run `AUTH_MODE=off` | | Cannot be verified from source alone — no live deployment evidence exists |
| A real attacker has exploited either issue | | No evidence either way; not claimed |

**No production security claim in this document is based on a mocked-Redis test standing in for a
live deployment check** — every "confirmed" row above was executed against real application
functions (`scoped_session`, `resolve_identity`, `resolved_session_id`), which is unit/integration
evidence, explicitly distinguished from (absent) live evidence throughout.
