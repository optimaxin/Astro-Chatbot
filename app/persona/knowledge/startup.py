"""Deterministic startup validation of the knowledge configuration (M6.2).

`validate_startup` is a pure function over injected values: the model registry, the profiles, the persona bindings,
the provider eligibility table and authorisations, the redaction policy, the personas, and *descriptions* of the
target indexes. It never opens a connection, reads the environment, or calls Pinecone; the index descriptions are
handed in by the caller (in tests, fakes; in production, whatever the wiring layer reads from the real index, which
M6.2 does not do).

It returns a `StartupReport`. Only a report with no errors carries a `ValidatedPolicy`, and the retriever accepts
nothing else, so retrieval cannot run on a configuration that has not passed every check. A model whose identity is
`unverified` (see `embedding_config`) fails startup unless the caller passes `allow_unverified_models=True`, which
downgrades it to a warning and is meant for tests and local experiments only. A persona with no binding
is not an error (it simply cannot retrieve and says so with `embedding_config_missing`); a persona that declares a
namespace but has no binding is reported as a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.persona.knowledge.embedding_config import (
    INDEX_NAME_RE, EmbeddingProfile, KnowledgeBinding, Metric, ModelRegistry,
)
from app.persona.knowledge.privacy import (
    REDACTION_VERSION_RE, ProviderAuthorization, QueryRedactor, eligibility_issue, is_sensitive, redact_query,
    RedactionError,
)
from app.persona.schema import NAMESPACE_RE, PERSONA_ID_RE, PersonaConfig

_TOKEN = object()
_PROBE = "write to probe.user@example.com or call +91 98765 43210"


class IndexDescription(BaseModel):
    """What an index looks like, as reported by whoever wired it (a fake in tests). Not fetched here."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    name: str = Field(pattern=INDEX_NAME_RE)
    dimension: StrictInt = Field(ge=1, le=4096)
    metric: Metric


@dataclass(frozen=True)
class KnowledgePolicy:
    """The unvalidated, injected configuration."""

    registry: ModelRegistry
    profiles: Sequence[EmbeddingProfile]
    bindings: Sequence[KnowledgeBinding]
    eligibility: Mapping[str, frozenset[str]]
    authorizations: Sequence[ProviderAuthorization]
    redactor: QueryRedactor


@dataclass(frozen=True)
class StartupIssue:
    code: str
    subject: str
    detail: str
    severity: Literal["error", "warning"] = "error"


@dataclass(frozen=True)
class ResolvedBinding:
    persona_id: str
    namespace: str
    profile: EmbeddingProfile
    boundary: str
    identity_verified: bool = False


class ConfigurationError(Exception):
    """The knowledge configuration failed startup validation."""

    def __init__(self, issues: Sequence[StartupIssue]) -> None:
        self.issues = tuple(issues)
        super().__init__("; ".join(f"{i.code}[{i.subject}]" for i in issues if i.severity == "error"))


class ValidatedPolicy:
    """Only `validate_startup` can build one, and only from a configuration with no errors."""

    __slots__ = ("_bindings", "redactor", "redaction_version")

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("ValidatedPolicy cannot be subclassed")

    def __init__(self, token: object, bindings: Mapping[str, ResolvedBinding], redactor: QueryRedactor) -> None:
        if token is not _TOKEN:
            raise TypeError("a ValidatedPolicy can only be produced by validate_startup()")
        object.__setattr__(self, "_bindings", MappingProxyType(dict(bindings)))
        object.__setattr__(self, "redactor", redactor)
        object.__setattr__(self, "redaction_version", redactor.version)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a ValidatedPolicy is immutable")

    def binding_for(self, persona_id: str) -> ResolvedBinding | None:
        return self._bindings.get(persona_id)

    @property
    def persona_ids(self) -> tuple[str, ...]:
        return tuple(self._bindings)

    @property
    def all_identities_verified(self) -> bool:
        return bool(self._bindings) and all(b.identity_verified for b in self._bindings.values())


@dataclass(frozen=True)
class StartupReport:
    issues: tuple[StartupIssue, ...]
    policy: ValidatedPolicy | None = field(default=None, repr=False)

    @property
    def errors(self) -> tuple[StartupIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def ok(self) -> bool:
        return not self.errors and self.policy is not None

    def codes(self) -> set[str]:
        return {i.code for i in self.issues}

    def raise_if_failed(self) -> ValidatedPolicy:
        if not self.ok or self.policy is None:
            raise ConfigurationError(self.issues)
        return self.policy


def validate_startup(policy: KnowledgePolicy, personas: Iterable[PersonaConfig], indexes: Iterable[IndexDescription],
                     *, permit_strict_tier: bool = False, allow_unverified_models: bool = False) -> StartupReport:
    issues: list[StartupIssue] = []
    add = lambda code, subject, detail, severity="error": issues.append(  # noqa: E731
        StartupIssue(code, subject, detail, severity))

    by_persona = {p.id: p for p in personas}
    index_by_name: dict[str, IndexDescription] = {}
    for description in indexes:
        known = index_by_name.setdefault(description.name, description)
        if known != description:
            # Silently keeping one of two disagreeing descriptions could hide a dimension or metric mismatch.
            add("index_description_conflict", description.name, "two different descriptions were supplied for one index")
    table_ok = _check_eligibility_table(policy.eligibility, add)
    profiles: dict[str, EmbeddingProfile] = {}
    for profile in policy.profiles:
        if profile.profile_id in profiles:
            add("duplicate_profile", profile.profile_id, "two profiles share an id")
        profiles[profile.profile_id] = profile

    redactor_ok = _check_redactor(policy.redactor, add)
    redaction_version = getattr(policy.redactor, "version", "")

    resolved: dict[str, ResolvedBinding] = {}
    seen_namespaces: dict[str, str] = {}
    seen_personas: set[str] = set()
    for binding in policy.bindings:
        subject = binding.persona_id
        start = len(issues)
        if binding.persona_id in seen_personas:
            add("duplicate_binding", subject, "a persona may have only one knowledge binding")
        seen_personas.add(binding.persona_id)
        if binding.namespace in seen_namespaces and seen_namespaces[binding.namespace] != binding.persona_id:
            add("duplicate_binding", subject, "a namespace may be bound to only one persona")
        seen_namespaces.setdefault(binding.namespace, binding.persona_id)

        persona = by_persona.get(binding.persona_id)
        strict = False
        if persona is None:
            add("invalid_persona_assignment", subject, "the binding names a persona that does not exist")
        else:
            strict = persona.safety_policy.tier == "strict" or persona.id == "health"
            _check_namespace(persona, binding, add)
            if strict and not permit_strict_tier:
                add("health_not_permitted", subject, "retrieval for a strict-tier persona is not enabled")

        profile = profiles.get(binding.profile_id)
        if profile is None:
            add("profile_missing", subject, f"no embedding profile {binding.profile_id!r}")
        else:
            provider = _check_profile(profile, binding, policy.registry, index_by_name, add,
                                     allow_unverified_models)
            if provider is not None and redactor_ok and table_ok:
                issue = eligibility_issue(
                    binding.persona_id, provider, sensitive=is_sensitive(binding.persona_id, strict_tier=strict),
                    eligibility=policy.eligibility, authorizations=policy.authorizations,
                    redaction_version=redaction_version)
                if issue:
                    add(issue, subject, f"provider {provider.provider_id!r} is not usable for this persona")
            if persona is not None and provider is not None and not any(i.severity == "error" for i in issues[start:]):
                spec = policy.registry.model(profile.provider_id, profile.model_id)
                resolved[binding.persona_id] = ResolvedBinding(
                    binding.persona_id, binding.namespace, profile, provider.boundary,
                    identity_verified=spec is not None and spec.identity == "verified")

    for persona in by_persona.values():
        declared = [s for s in persona.knowledge_sources if s.kind == "namespace"]
        if declared and persona.id not in {b.persona_id for b in policy.bindings}:
            add("binding_missing", persona.id, "the persona declares a namespace but has no embedding binding",
                "warning")

    if any(i.severity == "error" for i in issues):
        return StartupReport(tuple(issues))
    return StartupReport(tuple(issues), ValidatedPolicy(_TOKEN, resolved, policy.redactor))


def _check_redactor(redactor: QueryRedactor, add) -> bool:
    version = getattr(redactor, "version", None)
    if not isinstance(version, str) or not REDACTION_VERSION_RE.fullmatch(version):
        add("redaction_policy_invalid", "redactor", "the redaction policy has no valid version (expected 'r1', 'r2'...)")
        return False
    try:
        redact_query(_PROBE, redactor)
    except RedactionError:
        add("redaction_policy_invalid", "redactor", "the redaction policy failed its self-test (a probe email and phone "
            "number survived, or it raised)")
        return False
    return True


def _check_namespace(persona: PersonaConfig, binding: KnowledgeBinding, add) -> None:
    sources = [s.namespace for s in persona.knowledge_sources if s.kind == "namespace"]
    ns = binding.namespace
    if not NAMESPACE_RE.fullmatch(ns) or not re.fullmatch(rf"{re.escape(persona.id)}-v\d+", ns):
        add("invalid_namespace", persona.id, "a persona's namespace must be named '<persona id>-vN'")
    elif sources != [ns]:
        add("invalid_namespace", persona.id, "the binding's namespace is not the persona's single declared namespace")


def _check_eligibility_table(table: object, add) -> bool:
    """The table is default-deny by lookup, so its shape matters: a bare string would make `in` a substring test."""
    if not isinstance(table, Mapping):
        add("invalid_eligibility", "eligibility", "the provider eligibility table must be a mapping")
        return False
    ok = True
    for persona_id, providers in table.items():
        if (not isinstance(persona_id, str) or not PERSONA_ID_RE.fullmatch(persona_id)
                or not isinstance(providers, (frozenset, set, tuple, list))
                or any(not isinstance(p, str) for p in providers)):
            add("invalid_eligibility", str(persona_id)[:40], "each persona must map to a collection of provider ids")
            ok = False
    return ok


def _check_profile(profile: EmbeddingProfile, binding: KnowledgeBinding, registry: ModelRegistry,
                   index_by_name: Mapping[str, IndexDescription], add, allow_unverified: bool = False):
    subject = binding.persona_id
    provider = registry.provider(profile.provider_id)
    if provider is None:
        add("unsupported_provider", subject, f"provider {profile.provider_id!r} is not in the model registry")
        return None
    model = registry.model(profile.provider_id, profile.model_id)
    if model is None:
        add("unknown_model", subject, f"model {profile.model_id!r} is not registered for provider "
            f"{profile.provider_id!r}")
        return provider
    if model.identity != "verified":
        if allow_unverified:
            add("unverified_model_identity", subject, f"model {profile.model_id!r} has no verified identity",
                "warning")
        else:
            add("unverified_model_identity", subject, f"model {profile.model_id!r} has no verified identity; a verified "
                "registry is required")
    if profile.model_version not in model.versions:
        add("unknown_model", subject, f"version {profile.model_version!r} of {profile.model_id!r} is not registered")
    if profile.dimension not in model.dimensions:
        add("invalid_dimension", subject, f"{profile.dimension} is not a dimension of {profile.model_id!r}")
    if profile.metric not in model.metrics:
        add("invalid_metric", subject, f"{profile.metric!r} is not a metric of {profile.model_id!r}")
    if profile.max_input_chars > model.max_input_chars:
        add("invalid_input_limit", subject, "the profile's input limit exceeds what the model accepts")
    if model.allowed_personas is not None and binding.persona_id not in model.allowed_personas:
        add("invalid_persona_assignment", subject, f"model {profile.model_id!r} is not approved for this persona")
    description = index_by_name.get(profile.index_name)
    if description is None:
        add("index_unknown", subject, f"no description was supplied for index {profile.index_name!r}")
    else:
        if description.dimension != profile.dimension:
            add("index_dimension_mismatch", subject, f"the index is {description.dimension}-dimensional, the profile "
                f"{profile.dimension}")
        if description.metric != profile.metric:
            add("index_metric_mismatch", subject, f"the index uses {description.metric!r}, the profile {profile.metric!r}")
    if binding.corpus_model_ref != profile.model_ref:
        add("corpus_model_mismatch", subject, "the corpus was not embedded with the profile's model")
    return provider


__all__ = [
    "ConfigurationError", "IndexDescription", "KnowledgePolicy", "ResolvedBinding", "StartupIssue", "StartupReport",
    "ValidatedPolicy", "validate_startup",
]
