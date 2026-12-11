"""Persona catalogue and the four persona definitions (multi-persona M1)."""

from __future__ import annotations

import json

import pytest

from app.persona import registry
from app.persona.catalog import CATALOG, CatalogError, PersonaCatalog
from app.persona.definitions.astrology import ASTROLOGY
from app.persona.definitions.career import CAREER
from app.persona.definitions.health import HEALTH
from app.persona.definitions.love import LOVE

TOP_LEVEL = ("astrology", "love", "career", "health")


def test_catalogue_has_exactly_the_agreed_top_level_ids_in_order():
    assert CATALOG.ids == TOP_LEVEL
    assert [p.id for p in CATALOG.personas] == list(TOP_LEVEL)


def test_alias_map_covers_exactly_the_existing_astrologer_lenses():
    # Drift guard: adding/removing a lens in registry.py must be mirrored in the Astrology descriptor.
    assert set(CATALOG.aliases) == set(registry.PERSONAS)
    assert set(ASTROLOGY.legacy_aliases) == set(registry.PERSONAS)
    assert set(CATALOG.aliases.values()) == {"astrology"}
    assert registry.DEFAULT_PERSONA_ID in CATALOG.aliases


def test_new_ids_do_not_collide_with_existing_lens_ids():
    assert not set(TOP_LEVEL) & set(registry.PERSONAS)


def test_astrology_is_the_kundli_pipeline_and_the_others_are_general():
    assert ASTROLOGY.pipeline == "kundli" and ASTROLOGY.capabilities.uses_kundli
    for cfg in (LOVE, CAREER, HEALTH):
        assert cfg.pipeline == "general"
        assert not cfg.capabilities.uses_kundli and not cfg.capabilities.uses_birth_data


def test_astrology_descriptor_does_not_replace_existing_prompts():
    assert ASTROLOGY.system_prompt == ""


def test_new_personas_define_no_corpus_and_no_cross_sharing():
    for cfg in (LOVE, CAREER, HEALTH):
        assert cfg.knowledge_sources == () and not cfg.capabilities.uses_rag
        assert cfg.memory_policy.cross_persona_sharing == "never"
        assert not cfg.capabilities.allows_anonymous


def test_every_suggested_persona_exists_and_is_not_self():
    for cfg in CATALOG.personas:
        for domain in (*cfg.allowed_domains, *cfg.restricted_domains):
            if domain.suggested_persona:
                assert domain.suggested_persona in CATALOG.ids
                assert domain.suggested_persona != cfg.id


def test_every_non_astrology_persona_can_redirect_the_other_domains():
    assert {d.suggested_persona for d in LOVE.restricted_domains} >= {"astrology", "career", "health"}
    assert {d.suggested_persona for d in CAREER.restricted_domains} >= {"astrology", "love", "health"}
    assert {d.suggested_persona for d in HEALTH.restricted_domains} >= {"astrology", "love", "career"}


def test_no_persona_file_names_a_model_id():
    blob = json.dumps([p.model_dump() for p in CATALOG.personas], ensure_ascii=False).lower()
    for needle in ("nemotron", "nvidia/", "claude", "gemini", "gpt-", "llama", "laguna"):
        assert needle not in blob, needle


def test_non_astrology_copy_has_no_astrology_wording_outside_the_redirect():
    for cfg in (LOVE, CAREER, HEALTH):
        copy = [c.boundary + c.can_help for c in cfg.refusal.values()] + list(cfg.clarification.values())
        for text in copy:
            assert "astrolog" not in text.lower() and "kundli" not in text.lower() and "chart" not in text.lower()


def test_health_documents_its_strict_floor():
    assert HEALTH.safety_policy.tier == "strict"
    assert {"self_harm", "poisoning_overdose", "chest_pain"} <= set(HEALTH.safety_policy.red_flag_categories)
    assert "prescriptions and dosages" in HEALTH.safety_policy.forbidden_advice
    for tier_persona in (LOVE, CAREER, ASTROLOGY):
        assert tier_persona.safety_policy.tier == "standard"


def test_public_view_exposes_no_prompts_namespaces_or_safety_internals():
    for cfg in CATALOG.personas:
        view = cfg.public_view()
        text = json.dumps(view, ensure_ascii=False)
        assert cfg.system_prompt[:30] not in text if cfg.system_prompt else True
        assert set(view) == {"id", "display_name", "role", "description", "version", "supported_languages",
                             "requires_birth_details", "allows_anonymous", "allowed_topics", "out_of_scope"}
        assert "namespace" not in text and "classifier_failure" not in text


def test_requires_birth_details_only_for_astrology():
    assert ASTROLOGY.public_view()["requires_birth_details"] is True
    assert not any(c.public_view()["requires_birth_details"] for c in (LOVE, CAREER, HEALTH))


# --- cross-persona validation -------------------------------------------------------------------------------------

def _clone(cfg, **changes):
    return type(cfg).model_validate({**cfg.model_dump(), **changes})


def test_duplicate_ids_rejected():
    with pytest.raises(CatalogError, match="duplicate persona id"):
        PersonaCatalog((ASTROLOGY, LOVE, LOVE))


def test_alias_colliding_with_a_persona_id_rejected():
    bad = _clone(ASTROLOGY, legacy_aliases=("vedic_general", "love"))
    with pytest.raises(CatalogError, match="collides"):
        PersonaCatalog((bad, LOVE))


def test_alias_claimed_twice_rejected():
    other = _clone(LOVE)  # general personas cannot carry aliases, so use a second kundli-style persona
    kundli_b = _clone(ASTROLOGY, id="astro_two", legacy_aliases=("vedic_general",))
    with pytest.raises(CatalogError, match="claimed by both"):
        PersonaCatalog((ASTROLOGY, kundli_b, other))


def test_suggested_persona_must_exist():
    dom = {"name": "Something", "description": "", "examples": (), "suggested_persona": "nope"}
    bad = _clone(LOVE, restricted_domains=(*[d.model_dump() for d in LOVE.restricted_domains], dom))
    with pytest.raises(CatalogError, match="does not exist"):
        PersonaCatalog((ASTROLOGY, bad))


def test_a_namespace_cannot_be_shared_between_personas():
    src = ({"kind": "namespace", "namespace": "shared-v1", "domains": (), "top_k": 4},)
    caps = {**LOVE.capabilities.model_dump(), "uses_rag": True}
    a = _clone(LOVE, knowledge_sources=src, capabilities=caps)
    b = _clone(CAREER, knowledge_sources=src, capabilities={**CAREER.capabilities.model_dump(), "uses_rag": True})
    with pytest.raises(CatalogError, match="used by both"):
        PersonaCatalog((ASTROLOGY, a, b, HEALTH))


def test_default_persona_must_exist():
    with pytest.raises(CatalogError, match="default persona"):
        PersonaCatalog((LOVE,))


def test_catalogue_is_read_only():
    with pytest.raises(TypeError):
        CATALOG.aliases["x"] = "astrology"  # type: ignore[index]
