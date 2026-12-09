"""Multi-persona feature flags (M1): all OFF by default, fail closed, and wired to nothing else."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.config.settings import PersonaFlags, settings

FLAG_VARS = ("MULTI_PERSONA_ENABLED", "PERSONA_LOVE_ENABLED", "PERSONA_CAREER_ENABLED", "PERSONA_HEALTH_ENABLED")
APP = Path(__file__).resolve().parents[1] / "app"


@pytest.fixture
def clean_env(monkeypatch):
    for name in FLAG_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_every_flag_defaults_off_with_no_environment(clean_env):
    flags = PersonaFlags()
    assert (flags.multi_persona_enabled, flags.love_enabled, flags.career_enabled, flags.health_enabled) == (
        False, False, False, False)
    for pid in ("astrology", "love", "career", "health", "unknown"):
        assert flags.allows(pid) is False


@pytest.mark.parametrize("raw", ["", " ", "0", "false", "no", "off", "maybe", "enabled", "2", "tru"])
def test_anything_but_an_explicit_on_value_stays_off(clean_env, raw):
    for name in FLAG_VARS:
        clean_env.setenv(name, raw)
    flags = PersonaFlags()
    assert not any((flags.multi_persona_enabled, flags.love_enabled, flags.career_enabled, flags.health_enabled))


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on"])
def test_explicit_on_values_enable_a_flag(clean_env, raw):
    clean_env.setenv("MULTI_PERSONA_ENABLED", raw)
    clean_env.setenv("PERSONA_HEALTH_ENABLED", raw)
    flags = PersonaFlags()
    assert flags.allows("health") and not flags.allows("love") and not flags.allows("career")


def test_master_flag_is_required(clean_env):
    for name in FLAG_VARS[1:]:
        clean_env.setenv(name, "true")
    flags = PersonaFlags()
    assert not any(flags.allows(p) for p in ("love", "career", "health"))
    clean_env.setenv("MULTI_PERSONA_ENABLED", "true")
    assert all(PersonaFlags().allows(p) for p in ("love", "career", "health"))


def test_process_settings_are_off_unless_the_environment_says_otherwise(clean_env):
    # The module-level settings object is built at import; with the variables unset it must be fully off.
    from app.config.settings import Settings

    assert Settings().persona == PersonaFlags()
    assert not Settings().persona.multi_persona_enabled


def test_the_flags_object_is_immutable():
    with pytest.raises(Exception):
        settings.persona.multi_persona_enabled = True  # type: ignore[misc]


# M2 wires exactly one consumer: the /api/v1 router (and, through it, routing). Nothing else in the existing application
# may read the flags or import the persona modules: no graph node, guard, memory or retrieval code (those are M3-M6).
FLAG_READERS = {"config/settings.py", "persona/resolver.py", "persona/routing.py", "api/v1.py"}
PERSONA_IMPORTERS = {"api/v1.py"}


def test_flags_are_read_only_by_the_persona_package_and_the_v1_router():
    offenders = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        text = path.read_text(encoding="utf-8")
        if re.search(r"settings\.persona\.\w|^\s*from app\.config\.settings import[^\n]*PersonaFlags", text, re.M) and rel not in FLAG_READERS:
            offenders.append(rel)
    assert offenders == []


def test_new_persona_modules_are_imported_only_by_the_v1_router():
    """No graph node, guard, memory, retrieval or legacy-API module imports the new persona modules."""
    new = re.compile(r"^\s*(from|import) app\.persona\.(schema|catalog|resolver|definitions|routing|lexicon)\b"
                     r"|^\s*from app\.persona import (schema|catalog|resolver|definitions|routing|lexicon)\b", re.M)
    # the detector itself must not be vacuous
    assert new.search("from app.persona.routing import recommend\n")
    assert new.search("    from app.persona import resolver\n")
    assert not new.search("from app.persona.registry import get_persona\n")
    offenders = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        if rel.startswith("persona/") or rel in PERSONA_IMPORTERS:
            continue
        if new.search(path.read_text(encoding="utf-8")):
            offenders.append(rel)
    assert offenders == []


def test_the_routing_llm_flags_default_off_and_fail_closed(clean_env):
    for name in ("PERSONA_ROUTING_LLM_FALLBACK", "PERSONA_ROUTING_LLM_TIMEOUT"):
        clean_env.delenv(name, raising=False)
    flags = PersonaFlags()
    assert flags.routing_llm_fallback_enabled is False and flags.routing_llm_timeout_seconds == 6.0
    for raw in ("", "0", "false", "maybe", "enabled"):
        clean_env.setenv("PERSONA_ROUTING_LLM_FALLBACK", raw)
        assert PersonaFlags().routing_llm_fallback_enabled is False
    clean_env.setenv("PERSONA_ROUTING_LLM_FALLBACK", "true")
    assert PersonaFlags().routing_llm_fallback_enabled is True
    # the master and per-persona gates are not widened by it
    assert not PersonaFlags().allows("health")
    for raw, want in (("0", 1.0), ("999", 30.0), ("nonsense", 6.0), ("2.5", 2.5)):
        clean_env.setenv("PERSONA_ROUTING_LLM_TIMEOUT", raw)
        assert PersonaFlags().routing_llm_timeout_seconds == want
