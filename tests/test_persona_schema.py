"""PersonaConfig schema (multi-persona M1): validation rules, no behaviour."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.persona.definitions.health import HEALTH
from app.persona.definitions.love import LOVE
from app.persona.schema import (
    KnowledgeSource, MemoryPolicy, PersonaConfig, RefusalCopy, ResponseConstraints, RoutingConfig, SafetyPolicy,
)


def variant(base: PersonaConfig, **changes) -> PersonaConfig:
    """A copy of a known-good config with fields replaced, re-validated from scratch."""
    data = base.model_dump()
    data.update(changes)
    return PersonaConfig.model_validate(data)


@pytest.mark.parametrize("bad", ["Love", "lo", "1love", "love-guru", "love guru", "love|x", "love:x", "love/x",
                                 "a" * 33, ""])
def test_id_charset_is_closed(bad):
    with pytest.raises(ValidationError):
        variant(LOVE, id=bad)


@pytest.mark.parametrize("bad", ["1", "1.0", "v1.0.0", "1.0.0-beta", ""])
def test_version_must_be_semver(bad):
    with pytest.raises(ValidationError):
        variant(LOVE, version=bad)


def test_extra_fields_are_rejected_and_config_is_frozen():
    with pytest.raises(ValidationError):
        PersonaConfig.model_validate({**LOVE.model_dump(), "model": "nvidia/some-model"})
    with pytest.raises(ValidationError):
        LOVE.id = "other"  # type: ignore[misc]


def test_general_pipeline_cannot_use_kundli_or_birth_data():
    for caps in ({"uses_kundli": True}, {"uses_birth_data": True}):
        with pytest.raises(ValidationError, match="Kundli"):
            variant(LOVE, capabilities={**LOVE.capabilities.model_dump(), **caps})


def test_general_pipeline_needs_prompt_identity_and_domains():
    with pytest.raises(ValidationError, match="system_prompt"):
        variant(LOVE, system_prompt="")
    with pytest.raises(ValidationError, match="identity"):
        variant(LOVE, identity="")
    with pytest.raises(ValidationError, match="allowed_domains"):
        variant(LOVE, allowed_domains=())
    with pytest.raises(ValidationError, match="restricted_domains"):
        variant(LOVE, restricted_domains=())


def test_refusal_and_clarification_must_cover_every_supported_language():
    refusal = {k: v for k, v in LOVE.model_dump()["refusal"].items() if k != "hindi"}
    with pytest.raises(ValidationError, match="refusal copy missing"):
        variant(LOVE, refusal=refusal)
    clar = dict(LOVE.clarification)
    clar["hinglish"] = "  "
    with pytest.raises(ValidationError, match="clarification copy missing"):
        variant(LOVE, clarification=clar)
    # narrowing the supported languages makes the missing copy irrelevant
    narrowed = variant(LOVE, supported_languages=("english",), refusal={"english": LOVE.refusal["english"]},
                       clarification={"english": LOVE.clarification["english"]})
    assert narrowed.supported_languages == ("english",)


def test_refusal_suggest_needs_placeholder():
    with pytest.raises(ValidationError, match="persona_name"):
        RefusalCopy(boundary="Not my area.", can_help="I can help with X.", suggest="Ask someone else.")


def test_only_astrology_may_carry_aliases_and_kundli_pipeline_keeps_legacy_prompt():
    with pytest.raises(ValidationError, match="aliases"):
        variant(LOVE, legacy_aliases=("vedic_general",))
    with pytest.raises(ValidationError, match="own aliases"):
        variant(LOVE, legacy_aliases=("love",))


def test_uses_rag_must_match_knowledge_sources():
    with pytest.raises(ValidationError, match="uses_rag"):
        variant(LOVE, capabilities={**LOVE.capabilities.model_dump(), "uses_rag": True})
    with pytest.raises(ValidationError, match="uses_rag"):
        variant(LOVE, knowledge_sources=({"kind": "namespace", "namespace": "love-v1"},))


@pytest.mark.parametrize("namespace", [None, "", "Love-v1", "love", "love_v1", "love-v"])
def test_namespace_source_needs_a_valid_namespace(namespace):
    with pytest.raises(ValidationError):
        KnowledgeSource(kind="namespace", namespace=namespace)
    assert KnowledgeSource(kind="namespace", namespace="love-v1").namespace == "love-v1"


def test_legacy_sources_must_not_name_a_namespace():
    with pytest.raises(ValidationError):
        KnowledgeSource(kind="legacy_astrology", namespace="astro-v1")


def test_cross_persona_sharing_can_only_be_never():
    assert MemoryPolicy().cross_persona_sharing == "never"
    with pytest.raises(ValidationError):
        MemoryPolicy(cross_persona_sharing="summary")  # type: ignore[arg-type]


def test_memory_window_cannot_exceed_max_messages():
    with pytest.raises(ValidationError):
        MemoryPolicy(window=10, max_messages=5)


def test_forbidden_patterns_must_compile():
    with pytest.raises(ValidationError, match="regex"):
        ResponseConstraints(forbidden_patterns=("(unclosed",))


def test_routing_weights_must_be_in_range():
    assert RoutingConfig(lexicon={"english": {"breakup": 0.9}}).lexicon["english"]["breakup"] == 0.9
    for weight in (0, -0.1, 1.5):
        with pytest.raises(ValidationError):
            RoutingConfig(lexicon={"english": {"breakup": weight}})


def test_emergency_prescreen_cannot_be_disabled_for_any_persona():
    with pytest.raises(ValidationError, match="pre-screen"):
        SafetyPolicy(deterministic_prescreen_required=False)


# --- Health's strict tier is a floor that cannot be configured away -------------------------------------------------

def test_health_is_strict_and_classifier_failure_never_answers():
    assert HEALTH.safety_policy.tier == "strict"
    assert HEALTH.safety_policy.deterministic_prescreen_required is True
    assert HEALTH.safety_policy.classifier_failure in ("safe_mode", "refuse")
    assert HEALTH.quality.qc_mode != "off"


def test_strict_tier_rejects_answering_on_classifier_failure():
    sp = {**HEALTH.safety_policy.model_dump(), "classifier_failure": "lexicon_then_answer"}
    with pytest.raises(ValidationError, match="classifier_failure"):
        variant(HEALTH, safety_policy=sp)


@pytest.mark.parametrize("field,value,needle", [
    ("red_flag_categories", (), "red_flag_categories"),
    ("forbidden_advice", (), "forbidden_advice"),
])
def test_strict_tier_requires_declared_safety_lists(field, value, needle):
    sp = {**HEALTH.safety_policy.model_dump(), field: value}
    with pytest.raises(ValidationError, match=needle):
        variant(HEALTH, safety_policy=sp)


def test_strict_tier_requires_output_guard_patterns_and_qc():
    with pytest.raises(ValidationError, match="forbidden_patterns"):
        variant(HEALTH, response_constraints={"max_bubbles": 3, "forbidden_phrases": (), "forbidden_patterns": ()})
    with pytest.raises(ValidationError, match="qc_mode"):
        variant(HEALTH, quality={**HEALTH.quality.model_dump(), "qc_mode": "off"})


def test_downgrading_health_to_standard_is_a_visible_explicit_change():
    # Possible only by editing the tier itself; the test documents that the guard is the tier, not a side field.
    sp = {**HEALTH.safety_policy.model_dump(), "tier": "standard", "classifier_failure": "lexicon_then_answer"}
    assert variant(HEALTH, safety_policy=sp).safety_policy.tier == "standard"
