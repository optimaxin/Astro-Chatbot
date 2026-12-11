"""The server-controlled embedding configuration contract (M6.2).

Nothing here is read from a request, a header, a body or a persona prompt: the registry, the profiles and the
bindings are constructed by the application at startup from injected configuration and checked by
`startup.validate_startup` before any retrieval can run.

  * `ModelRegistry`    - the closed set of (provider, model, version) combinations this code base has agreed to
                         use, with the dimensions, metrics and input limit each supports and the personas each
                         may serve. Adding an entry is a reviewed code change, not a setting.
  * `EmbeddingProfile` - one concrete embedding setup: provider, model, version, dimension, metric, input limit
                         and the index it targets.
  * `KnowledgeBinding` - ties one persona's namespace to a profile and records which model the corpus in that
                         namespace was built with, so a profile change that would query an index with vectors from a
                         different model is caught at startup instead of silently returning nonsense.

Model identity is explicit, never guessed. Every `ModelSpec` declares whether its identity is `verified` (with a
reference to the evidence, e.g. a ticket or a provider document id) or `unverified`. The only registry this module
ships, `repository_default_registry()`, describes what the repository's own settings name and nothing more; the
repository records no model version, so that spec is `unverified`, carries the literal version `unverified`, and
`validate_startup` refuses it unless the caller explicitly accepts unverified identities (tests and local experiments).
A verified registry is built by the application from configuration that someone has checked against the real provider
and index; this module cannot do that check and does not pretend to. Versions such as `latest` or `default` are
ambiguous (they name a moving target) and are rejected everywhere.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Iterable, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator, model_validator

from app.persona.knowledge.provenance import validate_free_text
from app.persona.schema import NAMESPACE_RE, PERSONA_ID_RE

Metric = Literal["cosine", "dotproduct", "euclidean"]
Boundary = Literal["in_process", "self_hosted", "third_party"]

PROVIDER_ID_RE = r"^[a-z][a-z0-9_]{1,39}$"
MODEL_ID_RE = r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,79}$"
VERSION_RE = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$"
PROFILE_ID_RE = r"^[a-z][a-z0-9_-]{2,47}$"
INDEX_NAME_RE = r"^[a-z0-9][a-z0-9-]{0,44}$"
MAX_DIMENSION = 4096

# The one version label that means "the repository does not know". It is honest, not a version.
UNVERIFIED_VERSION = "unverified"
# Labels that name a moving target or say nothing; a configuration may never rely on them.
AMBIGUOUS_VERSIONS: frozenset[str] = frozenset({
    "", "latest", "default", "current", "stable", "unknown", "any", "auto", "none", "null", "nil", "na", "tbd", "tba",
    "todo", "main", "master", "dev", "nightly", "head", "newest", "recent", "test", "placeholder",
})
Identity = Literal["verified", "unverified"]


def is_ambiguous_version(value: str) -> bool:
    return value.strip().lower().strip("._-") in AMBIGUOUS_VERSIONS


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class ModelSpec(_Frozen):
    model_id: str = Field(pattern=MODEL_ID_RE)
    versions: frozenset[str]
    dimensions: frozenset[int]
    metrics: frozenset[Metric]
    max_input_chars: StrictInt = Field(ge=1, le=100_000)
    # None: no model-level restriction. A set: only those personas may be assigned this model.
    allowed_personas: frozenset[str] | None = None
    # Required, no default: whoever writes a spec must say whether its identity has been checked against the provider.
    identity: Identity
    # For `verified`: where the evidence lives (a ticket, a provider document id). Shape-checked only; this code
    # cannot confirm that the evidence exists.
    identity_evidence: str | None = None

    @field_validator("versions")
    @classmethod
    def _versions(cls, value: frozenset[str]) -> frozenset[str]:
        if not value or any(not re.fullmatch(VERSION_RE, v) for v in value):
            raise ValueError("a model needs at least one well-formed version")
        if any(is_ambiguous_version(v) for v in value):
            raise ValueError("a model version must not be an ambiguous label such as 'latest' or 'default'")
        return value

    @field_validator("identity_evidence")
    @classmethod
    def _evidence(cls, value: str | None) -> str | None:
        return None if value is None else validate_free_text(value, "identity_evidence")

    @model_validator(mode="after")
    def _identity_is_explicit(self) -> "ModelSpec":
        if self.identity == "unverified":
            if self.versions != frozenset({UNVERIFIED_VERSION}) or self.identity_evidence is not None:
                raise ValueError(f"an unverified model has exactly the version {UNVERIFIED_VERSION!r} and no evidence; "
                                 "a version number is a claim that needs evidence")
        elif UNVERIFIED_VERSION in self.versions or not self.identity_evidence:
            raise ValueError("a verified model needs real versions and a reference to its evidence")
        return self

    @field_validator("dimensions")
    @classmethod
    def _dimensions(cls, value: frozenset[int]) -> frozenset[int]:
        if not value or any(isinstance(d, bool) or not 1 <= d <= MAX_DIMENSION for d in value):
            raise ValueError(f"dimensions must be non-empty integers in 1..{MAX_DIMENSION}")
        return value

    @field_validator("metrics")
    @classmethod
    def _metrics(cls, value: frozenset[str]) -> frozenset[str]:
        if not value:
            raise ValueError("a model needs at least one metric")
        return value

    @field_validator("allowed_personas")
    @classmethod
    def _personas(cls, value: frozenset[str] | None) -> frozenset[str] | None:
        if value is not None and (not value or any(not PERSONA_ID_RE.fullmatch(p) for p in value)):
            raise ValueError("allowed_personas must be None or a non-empty set of persona ids")
        return value


class ProviderSpec(_Frozen):
    provider_id: str = Field(pattern=PROVIDER_ID_RE)
    # Where the query text goes. `third_party` means it leaves infrastructure we operate.
    boundary: Boundary
    models: tuple[ModelSpec, ...]

    @field_validator("models")
    @classmethod
    def _unique_models(cls, value: tuple[ModelSpec, ...]) -> tuple[ModelSpec, ...]:
        if not value or len({m.model_id for m in value}) != len(value):
            raise ValueError("a provider needs one or more uniquely named models")
        return value


class ModelRegistry:
    def __init__(self, providers: Iterable[ProviderSpec]) -> None:
        by_id: dict[str, ProviderSpec] = {}
        for provider in providers:
            if not isinstance(provider, ProviderSpec) or provider.provider_id in by_id:
                raise ValueError("the registry needs unique ProviderSpec entries")
            by_id[provider.provider_id] = provider
        self._providers = by_id

    def provider(self, provider_id: str) -> ProviderSpec | None:
        return self._providers.get(provider_id)

    def model(self, provider_id: str, model_id: str) -> ModelSpec | None:
        provider = self._providers.get(provider_id)
        return next((m for m in provider.models if m.model_id == model_id), None) if provider else None

    @property
    def provider_ids(self) -> tuple[str, ...]:
        return tuple(self._providers)


class EmbeddingProfile(_Frozen):
    profile_id: str = Field(pattern=PROFILE_ID_RE)
    provider_id: str = Field(pattern=PROVIDER_ID_RE)
    model_id: str = Field(pattern=MODEL_ID_RE)
    model_version: str = Field(pattern=VERSION_RE)
    dimension: StrictInt = Field(ge=1, le=MAX_DIMENSION)
    metric: Metric
    max_input_chars: StrictInt = Field(ge=1, le=100_000)
    index_name: str = Field(pattern=INDEX_NAME_RE)

    @field_validator("model_version")
    @classmethod
    def _version(cls, value: str) -> str:
        if is_ambiguous_version(value):
            raise ValueError("model_version must name one exact version, not 'latest', 'default' or similar")
        return value

    @property
    def model_ref(self) -> str:
        """`provider/model@version`: what an injected embedder must declare as its `model_id`."""
        return f"{self.provider_id}/{self.model_id}@{self.model_version}"

    @property
    def fingerprint(self) -> str:
        """Identifies the *effective* configuration. Any change (dimension, metric, index, input limit...) changes it."""
        canonical = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    @property
    def cache_identity(self) -> str:
        return f"{self.model_ref}#{self.fingerprint}"


class KnowledgeBinding(_Frozen):
    persona_id: str
    namespace: str
    profile_id: str = Field(pattern=PROFILE_ID_RE)
    # The model the corpus in `namespace` was embedded with. Declared by whoever owns the corpus; must equal the
    # profile's model_ref, or queries would be embedded in a different vector space from the stored documents.
    corpus_model_ref: StrictStr

    @field_validator("persona_id")
    @classmethod
    def _persona(cls, value: str) -> str:
        if not PERSONA_ID_RE.fullmatch(value):
            raise ValueError("persona_id is not a valid persona id")
        return value

    @field_validator("namespace")
    @classmethod
    def _namespace(cls, value: str) -> str:
        if not NAMESPACE_RE.fullmatch(value):
            raise ValueError("namespace must look like '<persona>-v1'")
        return value


def repository_default_registry() -> ModelRegistry:
    """What this repository names, with no claim about the live service: the hosted Pinecone model in
    `app/config/settings.py` (`EMBEDDING_MODEL=llama-text-embed-v2`, 1024 dimensions, cosine index). The repository
    records no model version, so the spec is `unverified` and `validate_startup` rejects it unless unverified
    identities are explicitly accepted. This is a development default, not a verified production configuration."""
    return ModelRegistry((
        ProviderSpec(provider_id="pinecone_inference", boundary="third_party", models=(
            ModelSpec(model_id="llama-text-embed-v2", versions=frozenset({UNVERIFIED_VERSION}),
                      dimensions=frozenset({1024}), metrics=frozenset({"cosine"}), max_input_chars=8000,
                      identity="unverified"),
        )),
    ))


__all__ = [
    "AMBIGUOUS_VERSIONS", "Boundary", "EmbeddingProfile", "Identity", "KnowledgeBinding", "Metric", "ModelRegistry",
    "ModelSpec", "ProviderSpec", "UNVERIFIED_VERSION", "is_ambiguous_version", "repository_default_registry",
]
