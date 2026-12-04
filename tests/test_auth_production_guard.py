"""Phase 4B — production authentication guard.

`AUTH_MODE=off` trusts the request body's `user_id` directly and `scoped_session()` does not prefix
its Redis key with any server-derived identity in that mode (see `app.api.auth.warn_if_legacy_auth_mode`'s
docstring and Phase 3's `PHASE3_SECURITY_REVIEW.md`). Phase 2 added a startup WARNING for this; Phase 3
found a warning is not a technical control. This file tests the Phase 4B fail-closed REJECTION:
`app.api.auth.enforce_safe_auth_mode_for_deployment`, called at startup, raises
`AuthConfigurationError` (the process does not start) only when `deployment_env == "production"` AND
`auth.mode == "off"`.

Reuses the SAME production signal `app.safety.data_policy` already uses (`settings.deployment_env`) —
not a new, possibly-conflicting notion of "production". No LLM call, no network, no real Redis/env
file write anywhere in this file; every test mutates the in-process `settings` object directly and
restores it afterward.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.api.auth import AuthConfigurationError, enforce_safe_auth_mode_for_deployment


@pytest.fixture(autouse=True)
def _isolated_settings():
    """Every test mutates `settings.auth`/`settings.deployment_env` directly (never `os.environ`,
    never the real `.env` file) and restores the originals afterward — isolated from every other test."""
    from app.config import settings as settings_module

    s = settings_module.settings
    original_auth, original_env = s.auth, s.deployment_env
    yield s
    object.__setattr__(s, "auth", original_auth)
    object.__setattr__(s, "deployment_env", original_env)


def _set(s, *, env: str, mode: str) -> None:
    object.__setattr__(s, "deployment_env", env)
    object.__setattr__(s, "auth", dataclasses.replace(s.auth, mode=mode))


# ═══════════════════════ Required behaviour table (brief §6, Step 2) ═══════════════════════

def test_production_auth_mode_off_is_rejected(_isolated_settings) -> None:
    _set(_isolated_settings, env="production", mode="off")
    with pytest.raises(AuthConfigurationError, match="AUTH_MODE=off is not allowed"):
        enforce_safe_auth_mode_for_deployment()


def test_production_auth_mode_optional_is_allowed(_isolated_settings) -> None:
    _set(_isolated_settings, env="production", mode="optional")
    enforce_safe_auth_mode_for_deployment()   # must not raise


def test_production_auth_mode_required_is_allowed(_isolated_settings) -> None:
    _set(_isolated_settings, env="production", mode="required")
    enforce_safe_auth_mode_for_deployment()   # must not raise


def test_development_auth_mode_off_preserves_existing_behaviour(_isolated_settings) -> None:
    _set(_isolated_settings, env="development", mode="off")
    enforce_safe_auth_mode_for_deployment()   # must not raise — the existing legacy contract is untouched


def test_staging_auth_mode_off_is_treated_like_development(_isolated_settings) -> None:
    """Deliberate consistency choice (documented in PHASE4_AUTH_GUARD_IMPLEMENTATION.md): this reuses
    the exact same production/non-production split `app.safety.data_policy` already uses for the
    Anthropic gate, where staging is treated as non-production throughout the codebase — not a new,
    separate interpretation invented for this guard."""
    _set(_isolated_settings, env="staging", mode="off")
    enforce_safe_auth_mode_for_deployment()   # must not raise


def test_development_auth_mode_optional_is_allowed(_isolated_settings) -> None:
    _set(_isolated_settings, env="development", mode="optional")
    enforce_safe_auth_mode_for_deployment()


def test_default_configuration_is_optional() -> None:
    """No environment override at all: confirms the shipped default, not a test-only value."""
    from app.config.settings import AuthSettings

    assert AuthSettings().mode == "optional"


def test_unrecognised_environment_value_fails_closed_to_production(monkeypatch) -> None:
    """An invalid/unrecognised AI_CORE_ENV resolves to 'production' (app.config.settings._deployment_env's
    own existing, unchanged fail-closed design) — re-confirmed here at the point this guard actually
    reads it, not merely asserted."""
    monkeypatch.setenv("AI_CORE_ENV", "totally-not-a-real-environment-name")
    from app.config.settings import _deployment_env

    assert _deployment_env() == "production"


def test_missing_environment_indicator_with_no_platform_marker_is_development(monkeypatch) -> None:
    """The documented OTHER half of the fail-closed design: a completely unset AI_CORE_ENV with no
    hosting-platform marker present defaults to development (a bare local/test machine) — re-confirmed
    directly, not assumed, since this guard's safety depends on this distinction being correct."""
    from app.config.settings import _PLATFORM_MARKERS

    monkeypatch.delenv("AI_CORE_ENV", raising=False)
    for marker in _PLATFORM_MARKERS:
        monkeypatch.delenv(marker, raising=False)
    from app.config.settings import _deployment_env

    assert _deployment_env() == "development"


# ═══════════════════ Existing resolve_identity()/scoped_session() behaviour, unaffected ═══════════════════

def test_resolve_identity_legacy_branch_is_unaffected_by_the_guard(_isolated_settings) -> None:
    """The guard only runs once, at startup — it never changes what resolve_identity()/scoped_session()
    do for an individual request. Re-confirmed directly: the legacy identity-resolution path still
    behaves exactly as before in a non-production environment where AUTH_MODE=off is actually allowed."""
    from app.api.auth import resolve_identity, scoped_session

    _set(_isolated_settings, env="development", mode="off")
    identity = resolve_identity(authorization=None, session_token=None, body_user_id="someone-else", has_birth=False)
    assert identity.kind == "legacy" and identity.user_id == "someone-else"
    assert scoped_session(identity, "kundli-abc") == "kundli-abc"   # the pinned legacy contract, unchanged


def test_scoped_session_signed_in_user_behaviour_is_unaffected(_isolated_settings) -> None:
    from app.api.auth import Identity, scoped_session

    _set(_isolated_settings, env="production", mode="optional")
    user = Identity("user", "u1", "user:u1")
    assert scoped_session(user, "kundli-xyz") == "user:u1|kundli-xyz"


__all__: list[str] = []
