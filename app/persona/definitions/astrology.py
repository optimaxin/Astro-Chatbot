"""Astrology: the existing production Kundli chatbot, described as a persona (descriptor only).

Nothing here changes how it behaves. The existing graph (`build_graph`), prompt modules, guards and memory keys stay
authoritative; this record exists so the catalogue can list Astrology next to the new personas, resolve the four
existing lens ids to it, and (later) offer a redirect when someone asks it a non-astrology question.
"""

from __future__ import annotations

from app.persona.schema import (
    Capabilities, CommunicationStyle, DomainSpec, HumanizerCfg, KnowledgeSource, PersonaConfig, QualityCfg,
    SafetyPolicy,
)

ASTROLOGY = PersonaConfig(
    id="astrology",
    version="1.0.0",
    display_name="Astrology",
    role="Kundli reader",
    description="Vedic astrology and your Kundli: planets, houses, dashas, yogas and compatibility.",
    pipeline="kundli",
    capabilities=Capabilities(uses_kundli=True, uses_birth_data=True, uses_rag=True, allows_anonymous=True),
    # The four existing astrologer lenses (app/persona/registry.py). A test keeps this in step with that file.
    legacy_aliases=("vedic_general", "love_relationships", "career_finance", "marriage_compatibility"),
    communication_style=CommunicationStyle(tone="warm, plain-spoken, unhurried", formality="casual",
                                           bubble_style="short", emoji_level="low", max_words_default=110),
    allowed_domains=(
        DomainSpec(name="Vedic astrology and the user's Kundli"),
        DomainSpec(name="Planets, houses, dashas, yogas, transits"),
        DomainSpec(name="Astrological compatibility"),
    ),
    restricted_domains=(
        DomainSpec(name="Diet and fitness plans", suggested_persona="health"),
        DomainSpec(name="Resume and interview preparation", suggested_persona="career"),
        DomainSpec(name="Relationship advice without a chart", suggested_persona="love"),
    ),
    # Existing guards (app/safety/*) and the existing graph decide scope for this persona; nothing is reimplemented.
    knowledge_sources=(KnowledgeSource(kind="legacy_astrology"), KnowledgeSource(kind="premium_kb_rag")),
    # Reflects today's behaviour; the existing quality/humanizer settings in app.config.settings remain authoritative.
    # `humanizer.enabled=True` is accurate for this persona only because its turns run in the LEGACY graph, whose real
    # Humanizer node is governed by `HUMANIZER_MODE` (not by this flag, which the persona graph never reads for it).
    safety_policy=SafetyPolicy(tier="standard"),
    quality=QualityCfg(qc_mode="shadow", rubric_id="kundli-legacy"),
    humanizer=HumanizerCfg(enabled=True, voice_card="existing Kundli Humanizer role prompt"),
)
