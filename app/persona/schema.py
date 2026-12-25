"""The multi-persona configuration schema (M1: data model only).

A `PersonaConfig` describes one top-level assistant (Astrology, Love, Career, Health). It is validated data, not
behaviour: nothing in this module (or anywhere in M1) routes, guards, remembers or retrieves. Later milestones read
these fields; the schema exists first so that a malformed or unsafe persona fails at import, not in production.

This is NOT `app.persona.registry.Persona`, which is the existing astrologer *lens* (vedic_general, ...). A lens is a
specialisation inside the Astrology persona; the four lens ids stay valid as aliases of `astrology` (see
`PersonaConfig.legacy_aliases`).

Design rules enforced here:
  * ids are used in storage keys later, so they are a closed charset (no '|', ':', '/' or whitespace);
  * a persona never shares memory with another one (`MemoryPolicy.cross_persona_sharing` can only be "never");
  * a persona on the "general" pipeline never uses Kundli/birth data;
  * a "strict" safety tier (Health) can only be built with the stricter controls switched on - in particular a
    classifier failure may never fall back to answering without the safety controls.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Language = Literal["english", "hinglish", "hindi"]
Pipeline = Literal["kundli", "general"]

PERSONA_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
NAMESPACE_RE = re.compile(r"^[a-z0-9-]+-v\d+$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Capabilities(_Frozen):
    uses_kundli: bool = False
    uses_birth_data: bool = False
    uses_rag: bool = False
    # Whether an unauthenticated (signed anonymous token) visitor may use this persona. Astrology keeps today's
    # behaviour (needs birth details); the others are sign-in-only until the owner decides otherwise.
    allows_anonymous: bool = False
    # Distinct from `uses_kundli`/`uses_birth_data` (which mean "this persona IS the kundli pipeline" and are
    # forbidden on a 'general' pipeline persona, below): a 'general' pipeline persona with this on may receive an
    # optional, best-effort CHART CONTEXT block in its own system prompt (`kundli_service.resolve_chart`, rendered
    # by `KundliContext.to_prompt_block`), alongside its normal prompt and rules. It never delegates generation, never
    # gets its own system_prompt cleared, and degrades to no chart section at all when birth details are absent or the
    # calculator is unreachable — see `app.persona.pipeline.resolve_chart_context`.
    uses_kundli_context: bool = False


class CommunicationStyle(_Frozen):
    tone: str = Field(min_length=3, max_length=120)
    formality: Literal["casual", "neutral", "formal"] = "neutral"
    bubble_style: Literal["short", "short-structured", "long"] = "short"
    emoji_level: Literal["none", "low", "medium"] = "low"
    max_words_default: int = Field(default=100, ge=20, le=400)


class DomainSpec(_Frozen):
    """One topic area. For a restricted domain, `suggested_persona` names the assistant that should take it."""

    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=240)
    examples: tuple[str, ...] = ()
    suggested_persona: str | None = None


class RoutingConfig(_Frozen):
    """Weighted lexicons per language, for M2's recommender. Empty in M1: the weights are tuned on a labelled
    benchmark in M2, and nothing reads them before then."""

    lexicon: dict[Language, dict[str, float]] = Field(default_factory=dict)

    @field_validator("lexicon")
    @classmethod
    def _weights_in_range(cls, value: dict[Language, dict[str, float]]) -> dict[Language, dict[str, float]]:
        for terms in value.values():
            for term, weight in terms.items():
                if not term.strip() or not (0.0 < weight <= 1.0):
                    raise ValueError(f"lexicon term {term!r} needs a non-empty text and a weight in (0, 1]")
        return value


class RefusalCopy(_Frozen):
    """Deterministic refusal text in one language: boundary -> what I can help with -> where to go instead.
    `suggest` may contain `{persona_name}`. Used from M3; stored now so that coverage is validated early."""

    boundary: str = Field(min_length=5, max_length=200)
    can_help: str = Field(min_length=5, max_length=240)
    suggest: str = Field(min_length=5, max_length=200)

    @field_validator("suggest")
    @classmethod
    def _suggest_has_placeholder(cls, value: str) -> str:
        if "{persona_name}" not in value:
            raise ValueError("suggest must contain the {persona_name} placeholder")
        return value


class KnowledgeSource(_Frozen):
    """Where a persona's retrieval reads from. `namespace` sources are server-bound, one persona per namespace
    (checked across the catalogue). M1 defines no corpus for the new personas and ingests nothing."""

    kind: Literal["legacy_astrology", "premium_kb_rag", "namespace"]
    namespace: str | None = None
    domains: tuple[str, ...] = ()
    top_k: int = Field(default=4, ge=1, le=12)

    @model_validator(mode="after")
    def _namespace_matches_kind(self) -> "KnowledgeSource":
        if self.kind == "namespace":
            if not self.namespace or not NAMESPACE_RE.match(self.namespace):
                raise ValueError("a 'namespace' source needs a namespace like 'health-v1' (lowercase, '-vN' suffix)")
        elif self.namespace is not None:
            raise ValueError(f"a '{self.kind}' source must not name a namespace (it is bound by existing settings)")
        return self


class MemoryPolicy(_Frozen):
    window: int = Field(default=8, ge=1, le=20)
    max_messages: int = Field(default=40, ge=2, le=200)
    ttl_seconds: int = Field(default=7 * 24 * 3600, ge=60, le=30 * 24 * 3600)
    summary_enabled: bool = False
    summary_every_n_turns: int = Field(default=6, ge=2, le=50)
    summary_max_chars: int = Field(default=900, ge=200, le=2000)
    # Strict isolation is a hard requirement, so the only legal value is "never"; it is a field so the rule is
    # visible in every persona file and a future change has to edit (and justify) the validator.
    cross_persona_sharing: Literal["never"] = "never"

    @model_validator(mode="after")
    def _window_fits(self) -> "MemoryPolicy":
        if self.window > self.max_messages:
            raise ValueError("window cannot exceed max_messages")
        return self


class ResponseConstraints(_Frozen):
    max_bubbles: int = Field(default=3, ge=1, le=6)
    # Opt-in, deterministic enforcement of what the prompt only asks for (`app.persona.validators.enforce_shape`):
    # list markers and markdown emphasis are removed, paragraphs beyond `max_bubbles` are merged, and a reply over
    # `communication_style.max_words_default * hard_word_cap_factor` words is cut at a sentence boundary (never when it
    # carries a helpline or emergency number). Off by default, so a persona that does not ask for it is unchanged.
    enforce_shape: bool = False
    hard_word_cap_factor: float = Field(default=1.5, ge=1.0, le=3.0)
    forbidden_phrases: tuple[str, ...] = ()
    # Regexes the output guard (M3) must reject. Compiled here so a bad pattern fails at import.
    forbidden_patterns: tuple[str, ...] = ()

    @field_validator("forbidden_patterns")
    @classmethod
    def _patterns_compile(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in value:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"forbidden pattern {pattern!r} is not a valid regex: {exc}") from exc
        return value


class SafetyPolicy(_Frozen):
    """Per-persona safety stance. `tier="strict"` (Health) is a one-way ratchet: it can only be constructed with
    the stricter controls enabled (see `PersonaConfig` validation), and the later guard milestones must treat these
    fields as a floor, never a suggestion.

    `classifier_failure` says what happens when the domain classifier is unavailable or returns invalid output:
      * "lexicon_then_answer"  - fall back to the deterministic lexicon; if still inconclusive and the persona was
                                 explicitly selected, answer with the output guard on (standard tier only);
      * "safe_mode"            - deterministic safety screen and output guard stay mandatory, and only the narrow
                                 general-education behaviour is allowed;
      * "refuse"               - give the deterministic can't-help-right-now reply.
    No value ever skips the emergency screen or the output guard."""

    tier: Literal["standard", "strict"] = "standard"
    # The deterministic emergency/red-flag screen runs before any generation and before any classifier call.
    deterministic_prescreen_required: bool = True
    # Names of red-flag *categories* (the matching lexicons arrive with the guard in M3).
    red_flag_categories: tuple[str, ...] = ()
    forbidden_advice: tuple[str, ...] = ()
    classifier_failure: Literal["lexicon_then_answer", "safe_mode", "refuse"] = "lexicon_then_answer"
    minors_policy: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _prescreen_always_on(self) -> "SafetyPolicy":
        if not self.deterministic_prescreen_required:
            raise ValueError("the deterministic emergency pre-screen can not be switched off for any persona")
        return self


class QualityCfg(_Frozen):
    qc_mode: Literal["off", "shadow", "live"] = "shadow"
    rubric_id: str = Field(default="", max_length=40)
    sample_rate: float = Field(default=0.1, ge=0.0, le=1.0)


class HumanizerCfg(_Frozen):
    enabled: bool = True
    voice_card: str = Field(default="", max_length=300)


class LlmOverrides(_Frozen):
    """Sampling knobs only. Model ids stay in settings (the five-stage configuration); persona files never name one."""

    temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    max_tokens: int | None = Field(default=None, ge=64, le=4096)


class PersonaConfig(_Frozen):
    id: str
    version: str
    # Static kill switch in code. The environment flags (settings.persona) are a second, independent gate.
    enabled: bool = True
    display_name: str = Field(min_length=2, max_length=40)
    role: str = Field(min_length=3, max_length=80)
    description: str = Field(default="", max_length=300)
    pipeline: Pipeline
    capabilities: Capabilities = Capabilities()
    # Existing astrologer-lens ids that resolve to this persona (only `astrology` has any).
    legacy_aliases: tuple[str, ...] = ()
    identity: str = Field(default="", max_length=600)
    personality: tuple[str, ...] = ()
    communication_style: CommunicationStyle
    supported_languages: tuple[Language, ...] = ("english", "hinglish", "hindi")
    allowed_domains: tuple[DomainSpec, ...] = ()
    restricted_domains: tuple[DomainSpec, ...] = ()
    # "allow": a passing mention of another domain inside an in-domain request is fine.
    contextual_mentions: Literal["allow", "count_as_mixed"] = "allow"
    # Persona-specific rules only. Empty for the kundli pipeline: the existing prompt modules stay authoritative.
    system_prompt: str = ""
    routing: RoutingConfig = RoutingConfig()
    refusal: dict[Language, RefusalCopy] = Field(default_factory=dict)
    clarification: dict[Language, str] = Field(default_factory=dict)
    knowledge_sources: tuple[KnowledgeSource, ...] = ()
    memory_policy: MemoryPolicy = MemoryPolicy()
    response_constraints: ResponseConstraints = ResponseConstraints()
    safety_policy: SafetyPolicy = SafetyPolicy()
    quality: QualityCfg = QualityCfg()
    humanizer: HumanizerCfg = HumanizerCfg()
    llm: LlmOverrides = LlmOverrides()

    @field_validator("id")
    @classmethod
    def _id_charset(cls, value: str) -> str:
        if not PERSONA_ID_RE.match(value):
            raise ValueError(f"persona id {value!r} must match {PERSONA_ID_RE.pattern}")
        return value

    @field_validator("version")
    @classmethod
    def _semver(cls, value: str) -> str:
        if not VERSION_RE.match(value):
            raise ValueError(f"version {value!r} must be MAJOR.MINOR.PATCH")
        return value

    @field_validator("legacy_aliases")
    @classmethod
    def _alias_charset(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for alias in value:
            if not PERSONA_ID_RE.match(alias):
                raise ValueError(f"alias {alias!r} must match {PERSONA_ID_RE.pattern}")
        if len(set(value)) != len(value):
            raise ValueError("duplicate alias")
        return value

    @model_validator(mode="after")
    def _consistency(self) -> "PersonaConfig":
        caps = self.capabilities
        if self.id in self.legacy_aliases:
            raise ValueError("a persona id cannot also be one of its own aliases")
        if not self.supported_languages or len(set(self.supported_languages)) != len(self.supported_languages):
            raise ValueError("supported_languages must be non-empty and unique")

        if self.pipeline == "general":
            if caps.uses_kundli or caps.uses_birth_data:
                raise ValueError("a 'general' pipeline persona cannot use Kundli or birth data")
            if self.legacy_aliases:
                raise ValueError("only the Astrology persona has legacy lens aliases")
            if len(self.system_prompt.strip()) < 40:
                raise ValueError("a 'general' pipeline persona needs its own system_prompt")
            if len(self.identity.strip()) < 20:
                raise ValueError("a 'general' pipeline persona needs an identity statement")
            if not self.allowed_domains:
                raise ValueError("a 'general' pipeline persona must declare allowed_domains")
            if not self.restricted_domains:
                raise ValueError("a 'general' pipeline persona must declare restricted_domains")
            missing = [lang for lang in self.supported_languages if lang not in self.refusal]
            if missing:
                raise ValueError(f"refusal copy missing for languages: {missing}")
            missing = [lang for lang in self.supported_languages if not self.clarification.get(lang, "").strip()]
            if missing:
                raise ValueError(f"clarification copy missing for languages: {missing}")
        else:
            if not caps.uses_kundli:
                raise ValueError("a 'kundli' pipeline persona must declare uses_kundli")
            if self.system_prompt.strip():
                raise ValueError("the kundli pipeline keeps its existing prompt modules; system_prompt must be empty")

        if caps.uses_rag != bool(self.knowledge_sources):
            raise ValueError("capabilities.uses_rag must be True exactly when knowledge_sources is non-empty")
        if self.safety_policy.tier == "strict":
            self._require_strict_controls()
        return self

    def _require_strict_controls(self) -> None:
        """The Health floor: a strict-tier persona cannot be built without these."""
        sp = self.safety_policy
        problems = []
        if sp.classifier_failure not in ("safe_mode", "refuse"):
            problems.append("classifier_failure must be 'safe_mode' or 'refuse' (never answer on classifier failure)")
        if not sp.red_flag_categories:
            problems.append("red_flag_categories must be declared")
        if not sp.forbidden_advice:
            problems.append("forbidden_advice must be declared")
        if not self.response_constraints.forbidden_patterns:
            problems.append("response_constraints.forbidden_patterns must be declared (output guard)")
        if self.quality.qc_mode == "off":
            problems.append("quality.qc_mode cannot be 'off'")
        if problems:
            raise ValueError("strict safety tier requires: " + "; ".join(problems))

    def public_view(self) -> dict:
        """What may be shown to a client. No prompts, no namespaces, no routing data, no safety internals."""
        return {
            "id": self.id,
            "display_name": self.display_name,
            "role": self.role,
            "description": self.description,
            "version": self.version,
            "supported_languages": list(self.supported_languages),
            "requires_birth_details": self.capabilities.uses_birth_data,
            "allows_anonymous": self.capabilities.allows_anonymous,
            "allowed_topics": [d.name for d in self.allowed_domains],
            "out_of_scope": [d.name for d in self.restricted_domains],
        }


__all__ = [
    "Capabilities", "CommunicationStyle", "DomainSpec", "HumanizerCfg", "KnowledgeSource", "Language",
    "LlmOverrides", "MemoryPolicy", "PersonaConfig", "Pipeline", "QualityCfg", "RefusalCopy",
    "ResponseConstraints", "RoutingConfig", "SafetyPolicy", "PERSONA_ID_RE", "NAMESPACE_RE",
]
