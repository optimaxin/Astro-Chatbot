# Phase 4B — Production Authentication Guard: Investigation

## Step 1 — Identifying the Authoritative Production Signal

Searched the actual application configuration (not assumed) for an existing production indicator,
per the brief's explicit instruction not to invent one:

```
grep -n "deployment_env|DEPLOYMENT_ENV|RENDER|K_SERVICE|DYNO|NODE_ENV|APP_ENV|ENVIRONMENT" app/config/settings.py
```

Found: `app/config/settings.py:77-90` already defines `_PLATFORM_MARKERS` (`RENDER`, `K_SERVICE`,
`DYNO`, `FLY_APP_NAME`, `RAILWAY_ENVIRONMENT`, `VERCEL`, `AWS_EXECUTION_ENV`, `WEBSITE_SITE_NAME`) and
`_deployment_env()`, which `AuthSettings`-adjacent `Settings.deployment_env` (line 729) already
exposes. This is **already the authoritative production signal in this codebase** — confirmed by
finding its only other consumer, `app/safety/data_policy.py`, which uses it for the Anthropic
personal-data gate (`blocked_reason()`): *"In PRODUCTION nothing is sent to a trial endpoint... In
PRODUCTION nothing is sent to any other external provider until the operator has attested..."*

**Resolution rule** (`_deployment_env()`, read directly, not assumed):
1. `AI_CORE_ENV` set to `dev`/`development`/`local`/`test` → `"development"`.
2. `AI_CORE_ENV` set to `staging`/`stage` → `"staging"`.
3. `AI_CORE_ENV` set to anything else recognised or not → `"production"` (fail-closed: an
   unrecognised value is production, never development — confirmed by the function's own code, not
   its docstring alone).
4. `AI_CORE_ENV` entirely unset → `"production"` if ANY of the 8 hosting-platform markers is present
   in the environment, else `"development"` (so a deployed service that forgot to set the variable
   fails closed, per the existing, unchanged design).

**No new production signal was invented.** This is the single most load-bearing design decision in
this phase: reusing the exact mechanism `data_policy.py` already trusts for an equally serious
data-exposure decision, rather than introducing a second, possibly-conflicting notion of
"production" (e.g. a separate `NODE_ENV`/`APP_ENV` check, which this repository's Python service does
not itself read — those are the Node/Express backend's variables, a different service, confirmed by
grep: no reference to `NODE_ENV` or `APP_ENV` anywhere under `ai-core/app/`).

## Existing Tests That Pin Legacy Authentication Behaviour (read before any change)

- `tests/test_auth.py::test_off_mode_restores_the_legacy_contract` — asserts the exact unprefixed
  Redis key for `AUTH_MODE=off`. **Not run in production in this test** (the test's own `env` fixture
  does not set `AI_CORE_ENV` or any platform marker, so `deployment_env` resolves to `"development"`
  in this test's process — confirmed by re-running it after the Phase 4B guard was added: it still
  passes unchanged, since the guard never fires outside production).
- `tests/test_app_startup.py` — a real `TestClient` boot test. Read before any change: it does not set
  `AUTH_MODE=off`, so the new guard does not affect it either way; re-run after the change, still
  passing.

## Step 1 Outcome

**A reliable production signal exists and was found, not invented.** Phase 4B proceeds to
implementation — the "stop and report" branch of Step 1 (brief §6) is not taken, since this condition
did not arise.
