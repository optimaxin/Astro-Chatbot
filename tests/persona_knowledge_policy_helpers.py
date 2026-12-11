"""Builders for the M6.2 embedding-configuration, privacy and startup tests. Injected values and fakes only."""

from __future__ import annotations

from typing import Any, Iterable

from app.persona.catalog import CATALOG
from app.persona.knowledge import PersonaKnowledgeRetriever, RetrievalConfig
from app.persona.knowledge.embedding_config import (
    EmbeddingProfile, KnowledgeBinding, ModelRegistry, ModelSpec, ProviderSpec,
)
from app.persona.knowledge.privacy import ProviderAuthorization, RegexRedactorV1
from app.persona.knowledge.startup import IndexDescription, KnowledgePolicy, ValidatedPolicy, validate_startup
from app.persona.schema import PersonaConfig
from tests.persona_knowledge_helpers import FakeEmbedder, FakeIndex, full_corpus, with_namespace

PROVIDER, MODEL, VERSION = "fakeprov", "fakemodel", "1"
MODEL_REF = f"{PROVIDER}/{MODEL}@{VERSION}"
INDEX = "fake-index"
DIM = 4


def registry(boundary: str = "third_party", *, allowed_personas=None, dimensions=(DIM,), versions=(VERSION,),
             max_input_chars: int = 500, extra_models: Iterable[ModelSpec] = ()) -> ModelRegistry:
    model = ModelSpec(model_id=MODEL, versions=frozenset(versions), dimensions=frozenset(dimensions),
                      metrics=frozenset({"cosine"}), max_input_chars=max_input_chars,
                      allowed_personas=None if allowed_personas is None else frozenset(allowed_personas),
                      identity="verified", identity_evidence="test-fixture-evidence")
    return ModelRegistry((ProviderSpec(provider_id=PROVIDER, boundary=boundary, models=(model, *extra_models)),))


def profile(**over: Any) -> EmbeddingProfile:
    base = dict(profile_id="main-profile", provider_id=PROVIDER, model_id=MODEL, model_version=VERSION, dimension=DIM,
                metric="cosine", max_input_chars=400, index_name=INDEX)
    return EmbeddingProfile(**{**base, **over})


def binding(pid: str, **over: Any) -> KnowledgeBinding:
    base = dict(persona_id=pid, namespace=f"{pid}-v1", profile_id="main-profile", corpus_model_ref=MODEL_REF)
    return KnowledgeBinding(**{**base, **over})


def authorization(pid: str, *, provider: str = PROVIDER, version: str = "r1") -> ProviderAuthorization:
    return ProviderAuthorization(persona_id=pid, provider_id=provider, authorized_by="Test Authoriser",
                                 authorized_at="2026-02-01", redaction_version=version)


def indexes(dimension: int = DIM, metric: str = "cosine", name: str = INDEX) -> tuple[IndexDescription, ...]:
    return (IndexDescription(name=name, dimension=dimension, metric=metric),)


def personas(*ids: str) -> list[PersonaConfig]:
    """The real four personas, with a test namespace declared on each requested id."""
    return [with_namespace(p.id) if p.id in ids else p for p in CATALOG.personas]


def policy(*ids: str, boundary: str = "third_party", eligible: bool = True, authorize: Iterable[str] = (),
           redactor: Any = None, **over: Any) -> KnowledgePolicy:
    base = dict(
        registry=registry(boundary),
        profiles=(profile(),),
        bindings=tuple(binding(pid) for pid in ids),
        eligibility={pid: frozenset({PROVIDER}) for pid in ids} if eligible else {},
        authorizations=tuple(authorization(pid) for pid in authorize),
        redactor=redactor or RegexRedactorV1(),
    )
    return KnowledgePolicy(**{**base, **over})


def validated(*ids: str, permit_strict_tier: bool = False, **kw: Any) -> ValidatedPolicy:
    return validate_startup(policy(*ids, **kw), personas(*ids), indexes(),
                            permit_strict_tier=permit_strict_tier).raise_if_failed()


class Redactor:
    """A configurable fake redactor."""

    def __init__(self, version: str = "r1", fn=None) -> None:
        self.version, self._fn = version, fn

    def redact(self, text: str) -> str:
        return self._fn(text) if self._fn else RegexRedactorV1().redact(text)


def embedder(model_ref: str = MODEL_REF, **kw: Any) -> FakeEmbedder:
    return FakeEmbedder(model_ref, dim=kw.pop("dim", DIM), **kw)


def configured(pol: ValidatedPolicy, *, index: FakeIndex | None = None, emb: Any = None, **kw: Any):
    index = index or FakeIndex(full_corpus())
    if not isinstance(getattr(index, "index_name", None), str):
        index.index_name = INDEX          # a policy-mode retriever needs an index that can name itself
    emb = emb or embedder()
    kw.setdefault("config", RetrievalConfig(timeout_seconds=2.0))
    return PersonaKnowledgeRetriever(index, emb, policy=pol, **kw), index, emb
