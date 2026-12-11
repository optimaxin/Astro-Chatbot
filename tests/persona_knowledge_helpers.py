"""Fakes for the M6.1 persona-retrieval tests. No Pinecone, no embedding provider, no network, no settings."""

from __future__ import annotations

import hashlib
import threading
import time
from types import SimpleNamespace
from typing import Any

from app.persona.catalog import CATALOG
from app.persona.knowledge import PersonaKnowledgeRetriever, RetrievalConfig
from app.persona.schema import PersonaConfig

PERSONAS = ("astrology", "love", "career", "health")


def with_namespace(persona_id: str, namespace: str | None = None, *, top_k: int = 4, enabled: bool = True) -> PersonaConfig:
    """A *validated* copy of a catalogue persona that declares one namespace source. Test-only: the real catalogue
    declares no corpus for any new persona and M6.1 adds none."""
    data = CATALOG.get(persona_id).model_dump()
    data["knowledge_sources"] = [{"kind": "namespace", "namespace": namespace or f"{persona_id}-v1", "top_k": top_k}]
    data["capabilities"]["uses_rag"] = True
    data["enabled"] = enabled
    return PersonaConfig.model_validate(data)


def meta(persona: str, n: int = 1, /, **over: Any) -> dict[str, Any]:
    base = {
        "persona": persona, "source_id": f"{persona}-doc-{n}", "licence": "Test-Licence-1.0",
        "reviewed_by": "Test Reviewer", "reviewed_at": "2026-01-15", "corpus_version": "1.0.0",
        "source_version": "1.0", "approval_id": f"appr-{persona}-{n}",
        "source_sha256": hashlib.sha256(f"{persona}-doc-{n}".encode()).hexdigest(), "attribution_required": False,
        "text": f"A passage about {persona}, number {n}.", "heading": "ignored extra key",
    }
    base.update(over)
    return base


def rec(persona: str, n: int = 1, score: float = 0.8, /, **over: Any) -> dict[str, Any]:
    return {"id": f"{persona}-{n}", "score": score, "metadata": meta(persona, n, **over)}


class FakeIndex:
    """Behaves like a vector store (namespace + `$eq` filter), or misbehaves on purpose."""

    def __init__(self, corpus: dict[str, list[dict]] | None = None, *, honor_filter: bool = True,
                 honor_namespace: bool = True, response: Any = None, raises: BaseException | None = None,
                 block: threading.Event | None = None, as_object: bool = False, delay: float = 0.0) -> None:
        self.corpus = corpus or {}
        self.honor_filter, self.honor_namespace = honor_filter, honor_namespace
        self.response, self.raises, self.block, self.as_object, self.delay = response, raises, block, as_object, delay
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def query(self, **kw: Any) -> Any:
        with self._lock:
            self.calls.append(kw)
        if self.delay:
            time.sleep(self.delay)
        if self.block is not None:
            self.block.wait(5)
        if self.raises is not None:
            raise self.raises
        if self.response is not None:
            return self.response
        spaces = [kw["namespace"]] if self.honor_namespace else list(self.corpus)
        found = [r for ns in spaces for r in self.corpus.get(ns, [])]
        if self.honor_filter:
            want = kw["filter"]["persona"]["$eq"]
            found = [r for r in found if r["metadata"].get("persona") == want]
        found = sorted(found, key=lambda r: r["score"], reverse=True)[: kw["top_k"]]
        if self.as_object:
            return SimpleNamespace(matches=[SimpleNamespace(**r) for r in found], namespace=kw["namespace"])
        return {"matches": found, "namespace": kw["namespace"]}


class FakeEmbedder:
    def __init__(self, model_id: str = "fake/embed@1", *, dim: int = 4, raises: BaseException | None = None,
                 result: Any = None, block: threading.Event | None = None) -> None:
        self.model_id, self.dim, self.raises, self.result, self.block = model_id, dim, raises, result, block
        self.calls: list[str] = []
        self._lock = threading.Lock()

    def embed_query(self, text: str) -> Any:
        with self._lock:
            self.calls.append(text)
        if self.block is not None:
            self.block.wait(5)
        if self.raises is not None:
            raise self.raises
        if self.result is not None:
            return self.result
        digest = hashlib.sha256(text.encode()).digest()
        return [digest[i] / 255 for i in range(self.dim)]


def unconfigured(*args: Any, **kwargs: Any) -> PersonaKnowledgeRetriever:
    """A retriever with no embedding/privacy policy: for tests of the isolation logic only (no redaction)."""
    return PersonaKnowledgeRetriever(*args, allow_unconfigured=True, **kwargs)


def full_corpus() -> dict[str, list[dict]]:
    """One namespace per persona, each holding only its own persona's chunks."""
    return {f"{p}-v1": [rec(p, 1, 0.9), rec(p, 2, 0.7), rec(p, 3, 0.5)] for p in PERSONAS}


def make(corpus=None, *, embedder=None, config: RetrievalConfig | None = None, allow_strict_tier: bool = False,
         **index_kw):
    index = FakeIndex(full_corpus() if corpus is None else corpus, **index_kw)
    emb = embedder or FakeEmbedder()
    retriever = unconfigured(index, emb, config=config or RetrievalConfig(timeout_seconds=2.0),
                             allow_strict_tier=allow_strict_tier)
    return retriever, index, emb
