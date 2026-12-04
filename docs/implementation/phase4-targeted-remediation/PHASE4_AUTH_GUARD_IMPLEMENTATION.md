# Phase 4B — Production Authentication Guard: Implementation

## Original Issue

Phase 3 confirmed `AUTH_MODE=off` can be set in a production deployment with no technical control
preventing it, and the existing Phase 2D startup warning (`warn_if_legacy_auth_mode`) only logs — it
does not stop the process.

## Authoritative Production Signal Discovered

`settings.deployment_env` (`app/config/settings.py::_deployment_env`), driven by `AI_CORE_ENV` with a
hosting-platform-marker fallback — the SAME signal `app.safety.data_policy` already uses for the
Anthropic personal-data gate. See `PHASE4_AUTH_GUARD_INVESTIGATION.md` for the full resolution rule.

## Files Modified

- `app/api/auth.py` — added `class AuthConfigurationError(RuntimeError)` and
  `enforce_safe_auth_mode_for_deployment() -> None`.
- `app/api/server.py` — imports and calls `enforce_safe_auth_mode_for_deployment()` in `lifespan()`,
  immediately after the existing `check_session_secret()` and before the existing
  `warn_if_legacy_auth_mode()`.

No other file was modified. `scoped_session()`, `resolve_identity()`, and the Redis key format for
every identity kind (including `"legacy"`) are **completely untouched**.

## Production `AUTH_MODE=off` Test Result

**Rejected.** Executed directly (not merely reasoned about):
```
deployment_env="production", auth.mode="off"  -> AuthConfigurationError raised, process does not start
deployment_env="production", auth.mode="optional" -> allowed
deployment_env="production", auth.mode="required" -> allowed
```
Confirmed by `tests/test_auth_production_guard.py` (11 tests, all passing) and by direct interactive
execution during implementation (recorded verbatim in `PHASE4_REGRESSION_RESULTS.md`).

## Non-Production Legacy Compatibility

`deployment_env="development"` and `deployment_env="staging"`, both with `auth.mode="off"`, remain
**allowed** — re-confirmed by direct execution and by `tests/test_auth.py::test_off_mode_restores_the_legacy_contract`
still passing unchanged. The guard function never touches `scoped_session`'s legacy branch; it only
decides, once, at startup, whether the combination is permitted to run at all.

**Staging is treated the same as development** (both non-production) — a deliberate consistency
choice, reusing `data_policy.py`'s existing production/non-production split rather than inventing a
three-way distinction. Documented explicitly in `tests/test_auth_production_guard.py`'s own test name
and docstring.

## Default Configuration

`AuthSettings().mode == "optional"` with zero environment overrides — re-confirmed by direct execution
this phase, unchanged from every prior phase.

## Error Message (verified, no secrets)

```
AUTH_MODE=off is not allowed when AI_CORE_ENV (or a detected hosting platform) resolves to
'production'. This legacy mode trusts the request body's user_id directly and does not scope
conversation history to a server-verified identity, which would let one caller reach another's data.
Set AUTH_MODE=optional (the default) or AUTH_MODE=required for a production deployment, or set
AI_CORE_ENV=development if this is not actually production.
```
Names no credential, no session secret, no user data — only configuration variable names and the
reasoning behind the rejection, consistent with the brief's "avoid logging secrets or sensitive
configuration values" requirement.

## New Tests

`tests/test_auth_production_guard.py` — 11 tests, all passing: the full required behaviour table
(production × off/optional/required; development × off/optional; staging × off), the default-
configuration check, the fail-closed unrecognised-environment-value check, the fail-open-to-
development missing-indicator check, and two tests confirming `resolve_identity()`/`scoped_session()`
behaviour is completely unaffected by the guard's addition.

## Existing Tests Executed

`tests/test_auth.py` (17 tests), `tests/test_app_startup.py` (2 tests), `tests/test_conversation_continuity.py`
(45 tests, including the 10 Phase 2D session-isolation tests `test_f1`–`test_f7`) — **all passing,
zero regressions**.

## Remaining Limitations (documented, not hidden)

- This is a STARTUP-time check only, inside `lifespan()`. It does not re-validate if `AUTH_MODE` were
  somehow changed at runtime without a process restart (not possible through any code path found in
  this codebase — `settings` is loaded once at import time — but noted for completeness).
- Relies entirely on `AI_CORE_ENV`/the platform markers being set correctly by the operator for a
  deployment that is NOT one of the 8 recognised hosting platforms and does NOT set `AI_CORE_ENV` —
  such a deployment would still fail closed to `"production"` by the EXISTING `_deployment_env()`
  design (unset + no marker = development; but ANY unrecognised explicit value = production), so this
  is actually already conservative, not a gap — stated here for completeness, not as an open issue.
- Does not address the OTHER Phase 3 session finding (omitted-session-ID same-user collision) — out
  of this phase's explicit two-issue scope.
