# Tradeva Phase 4 — Final Report: Targeted Safety & Reliability Remediation

## A. Phase 4 Status

**Complete**, within the exact two-issue scope authorized: CHF3-020 (chart validator
correction-framing blind spot) and `AUTH_MODE=off` (missing production authentication guard). No
other application behaviour was changed. No new mandatory LLM call was introduced. No model/provider
was changed. No deploy, commit, push, or live evaluation occurred.

## B. Chart Validator Remediation (CHF3-020)

- **Root cause**: `validate_reply`'s per-sentence extractors had no awareness of attribution/
  correction framing ("you thought X, but actually Y"), and `house_empty_claims` specifically had no
  negation awareness at all. See `PHASE4_CHART_VALIDATOR_INVESTIGATION.md`.
- **Fix**: `_defuse_attributed_premise()` in `app/evaluation/chart_claims.py` (applied once, per
  sentence, before any extractor runs) plus a clause-scoped negation check added to
  `house_empty_claims()` in `app/evaluation/chart_reasoning.py`. Both are pure, deterministic
  regex/string transforms — no model call. See `PHASE4_CHART_VALIDATOR_IMPLEMENTATION.md`.
- **Verification**: 5 positive + 6 negative + 3 ambiguous cases executed directly against
  `Chart-Pisces`, confirming the false contradiction is gone while every genuine contradiction is
  still caught. `tests/test_correction_framing.py` — 21/21 passing. All pre-existing chart-validator,
  quality-gate, and rewrite-guard tests re-run with zero regressions.
- **Known, documented limitation**: a fixed list of attribution/correction phrasings; an unrecognised
  phrasing falls back to the prior, more conservative behaviour (brief-mandated trade-off, not an
  oversight). See `PHASE4_LIMITATIONS.md` §1.

## C. Authentication Guard

- **Root cause**: `AUTH_MODE=off` could be set in a production deployment with no technical control
  preventing it; the existing warning only logs.
- **Production signal used**: the EXISTING `settings.deployment_env` (`app/config/settings.py`),
  already trusted by `app/safety/data_policy.py` for the Anthropic personal-data gate — reused, not
  invented. See `PHASE4_AUTH_GUARD_INVESTIGATION.md`. **Phase 4B was not BLOCKED** — a reliable signal
  was found.
- **Fix**: `AuthConfigurationError` + `enforce_safe_auth_mode_for_deployment()` in `app/api/auth.py`,
  called from `app/api/server.py::lifespan()` before the app can start serving requests, when
  `deployment_env == "production"` and `auth.mode == "off"`. Non-production (`development`/`staging`)
  legacy `AUTH_MODE=off` remains fully allowed, unchanged. See `PHASE4_AUTH_GUARD_IMPLEMENTATION.md`.
- **Verification**: full required environment × mode matrix executed directly; `tests/test_auth_production_guard.py`
  — 11/11 passing; existing `test_auth.py`, `test_app_startup.py`, `test_conversation_continuity.py`
  re-run with zero regressions.
- **Evidence tier, explicitly**: static + unit + integration (`TestClient` boot). **No live deployment
  evidence** — not authorized this phase, stated plainly, not implied. See `PHASE4_SECURITY_VERIFICATION.md`.

## D. Regression Results

| Test group | Passed | Failed | Notes |
|---|---:|---:|---|
| Chart validator group | 381 | 0 | 21 new + 360 existing |
| Authentication group | 75 | 0 | 11 new + 64 existing |
| Startup/configuration | 2 | 0 | within `test_app_startup.py` |
| Phase 3 benchmark | 148 | 2 | `TSW2-004` pre-existing/unchanged; `CHF3-020` fix-working-correctly, not a regression (see §E below and `PHASE4_REGRESSION_RESULTS.md`) |
| Full approved offline suite | 2,241 | 0 | exact commands/counts in `PHASE4_REGRESSION_RESULTS.md` |

`pytest tests/` was never run broadly; `tests/test_integration.py` was not run. No live NVIDIA/Anthropic/
OpenRouter call was made.

## E. Existing Limitations (unchanged, not fixed this phase)

`TSW2-004` and `AMB2-008` carried forward exactly as Phase 3 left them. The Phase 3 session-collision
finding (omitted `session_id`, same `user_id`) remains open — out of this phase's authorized two-issue
scope. No new defect was discovered during Phase 4. Full detail: `PHASE4_LIMITATIONS.md`.

## F. Security Assessment

The new auth guard is strictly additive — it can only turn an allowed startup into a rejected one under
one new condition; `scoped_session()`/`resolve_identity()` are byte-for-byte unchanged. The
chart-validator fix is narrow (regex/clause-scoped) and was verified not to weaken any existing
factuality check via 6 explicit negative-control cases plus the full existing factual-integrity/
chart-reasoning/quality-gate suites. Full tiered evidence: `PHASE4_SECURITY_VERIFICATION.md`.

## G. Performance and Architecture

Both fixes are pure deterministic string/regex transforms or a single boolean startup check — no new
network call, no new LLM role, no new graph node, no change to call counts on the hot path. No
performance measurement was necessary or taken (nothing in this phase alters runtime behaviour on the
request path in a way that could change latency).

## H. Repository Preservation

Parent repo: untracked paths unchanged since session start, no commit. `ai-core`: HEAD unchanged
(`6eb9cd3b163b60ece172e6129446b28786558cdc`); exactly 2 tracked files further modified
(`chart_claims.py`, `chart_reasoning.py`) plus `auth.py`/`server.py` further modified from their
already-modified Phase 2 state; exactly 2 new untracked test files
(`test_correction_framing.py`, `test_auth_production_guard.py`) plus this phase's 10 documentation
files; every other modified/untracked path pre-existing and untouched. `playground`: HEAD unchanged
(`321e68c76c102216623b31f3e67084e1acad1963`), working tree clean, untouched. Full detail:
`PHASE4_REPOSITORY_PRESERVATION.md`.

## I. Final Recommendation

Both authorized Phase 4 issues are remediated, verified by direct execution (not asserted), and fully
regression-tested with zero regressions in the approved offline suite. Per the brief's explicit final
instruction, **Phase 4 stops here.** No Phase 5, no live-model evaluation, no deployment, and no
commit/push has been performed or will be performed without separate explicit approval.
