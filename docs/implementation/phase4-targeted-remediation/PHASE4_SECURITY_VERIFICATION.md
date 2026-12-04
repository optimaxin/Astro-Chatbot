# Tradeva Phase 4 — Security Verification

Scope: the new production authentication guard (`enforce_safe_auth_mode_for_deployment`), per the
brief's explicit instruction to distinguish static/unit/integration/live evidence and not to claim
"live" coverage without an actual live call.

## 1. Static Evidence (read, not executed)

- `app/api/auth.py::enforce_safe_auth_mode_for_deployment` — read in full. Single condition:
  `settings.deployment_env == "production" and settings.auth.mode == "off"`. No other branch, no
  silent pass-through, no `try/except` that could swallow the raised error.
- `app/api/server.py::lifespan` — read in full. Call order confirmed:
  `setup_logging()` → `check_session_secret()` → `enforce_safe_auth_mode_for_deployment()` →
  `warn_if_legacy_auth_mode()` → the rest of startup. The guard runs **before** any route is
  registered as reachable (FastAPI's `lifespan` context manager blocks app startup on an unhandled
  exception, confirmed by reading FastAPI's own `lifespan` contract — the ASGI server does not reach
  the "application startup complete" state, so no request can be served).
- `app/config/settings.py::_deployment_env` — read in full (see
  `PHASE4_AUTH_GUARD_INVESTIGATION.md` §"Resolution rule"). Fail-closed by construction: unset env var
  + no platform marker → development (explicit, intentional default for local dev); ANY other
  unrecognised string → production. No code path returns an unhandled/unknown third state.
- Error message (`PHASE4_AUTH_GUARD_IMPLEMENTATION.md`) read and confirmed to contain no secret,
  token, session value, or user data — only configuration variable names.

## 2. Unit Evidence (executed, no network, no process)

`tests/test_auth_production_guard.py` — 11 tests, all executed and passing this phase:
- production × `off` → raises `AuthConfigurationError` (the core fix).
- production × `optional` → no raise.
- production × `required` → no raise.
- development × `off` → no raise (legacy compatibility preserved).
- development × `optional` → no raise.
- staging × `off` → no raise (staging deliberately treated as non-production).
- default `AuthSettings()` (`mode="optional"`) with no environment override → no raise.
- unrecognised `AI_CORE_ENV` value → resolves to production → `off` raises (fail-closed check).
- no `AI_CORE_ENV` and no platform marker → resolves to development → `off` does not raise
  (fail-open-to-development-only check, confirmed intentional per existing `_deployment_env` design).
- `resolve_identity()` behaviour unaffected by the guard's mere presence (guard is not called from
  that function; it only runs once at startup).
- `scoped_session()` Redis-key format unaffected (same reasoning).

## 3. Integration Evidence (executed, in-process `TestClient`, no external services)

`tests/test_app_startup.py` (2 tests, existing, re-run this phase) — boots the real FastAPI app via
`TestClient`, which executes the real `lifespan()` function, including the newly-added guard call, in
a realistic ASGI startup sequence (not a mocked one). Both pass. Neither test's environment resolves to
`production`, so this confirms the guard does **not** interfere with the ordinary, allowed startup
path — it does not independently confirm the production-reject path boots-and-halts behaviour inside a
real ASGI server process (that would require deliberately starting a process with
`AI_CORE_ENV` unset and a platform marker present, or `AI_CORE_ENV=production`, and `AUTH_MODE=off`,
and observing process exit — not done this phase, see §4).

## 4. Live Evidence

**None, and none was authorized.** No real deployment, container, or hosting-platform environment was
started this phase. The production-reject path's effect on an actual running process (rather than a
direct function call or `TestClient` lifespan invocation) is **NOT MEASURED** — this is stated
explicitly, not implied. The unit-level evidence (§2) proves the function itself raises correctly under
every combination in the required table; the integration evidence (§3) proves the call is wired into
the real startup sequence FastAPI executes; it does not, by itself, prove an actual process exits
non-zero in a live container — that would require starting one, which is out of this phase's
authorization (brief: "Do not... deploy").

## 5. No Weakening Found

- `scoped_session()`'s legacy (`auth.mode == "off"`) branch is read, unchanged, byte-for-byte, from
  before Phase 4 (confirmed by diff: the guard addition touches only `auth.py`'s module-level
  additions and `server.py`'s `lifespan`, not `scoped_session`/`resolve_identity`).
- No existing test of session isolation, identity resolution, or Redis key scoping was modified or
  skipped to make this guard pass.
- The guard is strictly additive: it can only turn an ALLOWED startup into a REJECTED one (under the
  single new condition); it cannot loosen any existing check.

## 6. Residual Risk (documented, not hidden)

Depends entirely on `AI_CORE_ENV`/the hosting-platform markers correctly reflecting the real deployment
target. An operator who deploys to a real production host that is NOT one of the 8 recognised
platforms (`RENDER`, `K_SERVICE`, `DYNO`, `FLY_APP_NAME`, `RAILWAY_ENVIRONMENT`, `VERCEL`,
`AWS_EXECUTION_ENV`, `WEBSITE_SITE_NAME`) and does not set `AI_CORE_ENV` would see `deployment_env`
resolve to `"development"`, and the guard would not fire. This is a pre-existing characteristic of
`_deployment_env()` itself (not introduced or changed by Phase 4) and is out of this phase's two-issue
scope to redesign.
