"""Persona resolver (multi-persona M1): strict and legacy resolution, flag gating."""

from __future__ import annotations

import pytest

from app.config.settings import PersonaFlags
from app.persona import registry
from app.persona.resolver import (
    DEFAULT_LENS_ID, PersonaDisabled, PersonaNotFound, is_enabled, list_available, resolve_legacy, resolve_persona,
)

ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
ALL_OFF = PersonaFlags()


def test_astrology_always_resolves_even_with_every_flag_off():
    r = resolve_persona("astrology", flags=ALL_OFF)
    assert r.persona_id == "astrology" and r.lens_id is None and not r.via_alias


@pytest.mark.parametrize("lens", sorted(registry.PERSONAS))
def test_existing_lens_ids_resolve_to_astrology_with_that_lens(lens):
    r = resolve_persona(lens, flags=ALL_OFF)
    assert r.persona_id == "astrology" and r.lens_id == lens and r.via_alias


@pytest.mark.parametrize("pid", ["love", "career", "health"])
def test_new_personas_are_disabled_by_default(pid):
    with pytest.raises(PersonaDisabled) as exc:
        resolve_persona(pid, flags=ALL_OFF)
    assert exc.value.code == "persona_disabled" and exc.value.status_hint == 403


@pytest.mark.parametrize("pid", ["love", "career", "health"])
def test_new_personas_resolve_only_with_master_and_own_flag(pid):
    own = {"love": "love_enabled", "career": "career_enabled", "health": "health_enabled"}[pid]
    assert resolve_persona(pid, flags=ALL_ON).persona_id == pid
    with pytest.raises(PersonaDisabled):                      # own flag only, no master
        resolve_persona(pid, flags=PersonaFlags(**{own: True}))
    with pytest.raises(PersonaDisabled):                      # master only, no own flag
        resolve_persona(pid, flags=PersonaFlags(multi_persona_enabled=True))


def test_enabling_one_persona_does_not_enable_another():
    flags = PersonaFlags(multi_persona_enabled=True, love_enabled=True)
    assert resolve_persona("love", flags=flags).persona_id == "love"
    for other in ("career", "health"):
        with pytest.raises(PersonaDisabled):
            resolve_persona(other, flags=flags)


@pytest.mark.parametrize("bad", [None, "", "   ", "nope", "love_guru", "career_mentor", "LOVE-GURU", 7, 3.5, [], {},
                                 b"love", "a" * 65, "love|x", "love:x", "../love"])
def test_strict_resolution_never_falls_back(bad):
    with pytest.raises(PersonaNotFound) as exc:
        resolve_persona(bad, flags=ALL_ON)
    assert exc.value.code == "persona_not_found" and exc.value.status_hint == 404


def test_not_found_error_does_not_echo_an_unbounded_input():
    with pytest.raises(PersonaNotFound) as exc:
        resolve_persona("z" * 5000, flags=ALL_ON)
    assert len(exc.value.persona_id) <= 64


def test_ids_are_case_and_whitespace_insensitive():
    assert resolve_persona("  LoVe ", flags=ALL_ON).persona_id == "love"
    assert resolve_persona("Career_Finance", flags=ALL_OFF).lens_id == "career_finance"


def test_static_kill_switch_overrides_flags():
    from app.persona.catalog import PersonaCatalog
    from app.persona.definitions.astrology import ASTROLOGY
    from app.persona.definitions.career import CAREER
    from app.persona.definitions.health import HEALTH
    from app.persona.definitions.love import LOVE

    off = type(LOVE).model_validate({**LOVE.model_dump(), "enabled": False})
    catalog = PersonaCatalog((ASTROLOGY, off, CAREER, HEALTH))
    assert not is_enabled(off, ALL_ON)
    with pytest.raises(PersonaDisabled):
        resolve_persona("love", flags=ALL_ON, catalog=catalog)


def test_list_available_follows_the_flags_in_catalogue_order():
    assert [c.id for c in list_available(ALL_OFF)] == ["astrology"]
    assert [c.id for c in list_available(ALL_ON)] == ["astrology", "love", "career", "health"]
    partial = PersonaFlags(multi_persona_enabled=True, health_enabled=True)
    assert [c.id for c in list_available(partial)] == ["astrology", "health"]


# --- legacy resolution: same answers as today's registry, only ever Astrology ---------------------------------------

@pytest.mark.parametrize("lens", sorted(registry.PERSONAS))
def test_legacy_known_lens_is_kept(lens):
    r = resolve_legacy(lens)
    assert r.persona_id == "astrology" and r.lens_id == lens
    assert registry.get_persona(lens).id == r.lens_id


@pytest.mark.parametrize("value", [None, "", "  ", "unknown", 5, "love", "career", "health", "love_guru"])
def test_legacy_unknown_or_new_ids_fall_back_to_the_default_lens(value):
    r = resolve_legacy(value)
    assert r.persona_id == "astrology" and r.lens_id == DEFAULT_LENS_ID
    assert registry.get_persona(value if isinstance(value, str) else None).id == DEFAULT_LENS_ID


def test_legacy_default_lens_matches_the_registry_default():
    assert DEFAULT_LENS_ID == registry.DEFAULT_PERSONA_ID


def test_legacy_resolution_ignores_flags_so_old_clients_never_reach_new_personas():
    # Even with everything on, an old-style request naming `love` stays Astrology.
    assert resolve_legacy("love").persona_id == "astrology"
