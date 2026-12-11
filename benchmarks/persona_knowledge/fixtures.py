"""Deterministic fakes for the persona-knowledge evaluation (M6.5). Nothing here touches a network, Pinecone, an embedding
provider or a model: the index is an in-memory cosine store, the embedder is a hashed bag-of-words, time is injectable.

WHAT THIS MEASURES AND WHAT IT DOES NOT. These fakes exercise the retriever's own logic (namespace and filter handling,
validation, provenance and approval checks, caching, timeouts, redaction, ranking order, thread handling). They say
nothing about the relevance of a real embedding model, a real index or a real corpus: a lexical fake agrees with a lexical
label by construction. Every number produced from them is a harness or regression number, never a quality claim."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.persona.knowledge import KnowledgeRuntime, RetrievalConfig, validate_startup
from tests.persona_knowledge_graph_helpers import Clock
from tests.persona_knowledge_helpers import with_namespace
from tests.persona_knowledge_policy_helpers import INDEX, MODEL_REF, indexes, personas, policy, profile, registry
from tests.persona_knowledge_source_helpers import corpus

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests" / "data" / "persona_knowledge_eval"
DIM = 1024
PERSONAS = ("career", "love")                   # the only two with synthetic material; Health and Astrology have none by design
_TOKEN = re.compile(r"[a-z]+")
_STOP = frozenset("a an and the to of in on for with how do i my me is are be at it as or by from that this what your".split())


def load_jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def canary(persona: str, passage_id: str) -> str:
    """A token that occurs nowhere else: its appearance in any output of another persona is a leak."""
    return f"zz{persona}canary{passage_id}"


def foreign_canary(persona: str, text: str) -> bool:
    """True when `text` carries the canary of any persona other than `persona`."""
    return any(f"zz{p}canary" in text for p in PERSONAS if p != persona)


class LexEmbedder:
    """Hashed bag-of-words with L2 normalisation. `model_id` is what the validated policy expects."""

    def __init__(self, model_id: str = MODEL_REF, *, dim: int = DIM, delay: float = 0.0,
                 block: threading.Event | None = None, fail: Callable[[], bool] | None = None) -> None:
        self.model_id, self.dim, self.delay, self.block, self.fail = model_id, dim, delay, block, fail
        self.calls = 0
        self._lock = threading.Lock()

    def vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in _TOKEN.findall(text.lower()):
            if word in _STOP:
                continue
            vec[int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm else [1.0] + [0.0] * (self.dim - 1)

    def embed_query(self, text: str) -> list[float]:
        with self._lock:
            self.calls += 1
        if self.block is not None:
            self.block.wait(10)
        if self.delay:
            time.sleep(self.delay)
        if self.fail is not None and self.fail():
            raise RuntimeError("injected embedding failure")
        return self.vector(text)


@dataclass
class SimIndex:
    """An in-memory vector store with real cosine scores. `fault` makes it misbehave on purpose:
    `ignore_filter`, `ignore_namespace`, `ignore_both` (it returns other personas' records), `report_other_namespace`.
    `handed_foreign` counts the foreign records it actually returned, which proves a fault was really exercised."""

    embed: LexEmbedder
    fault: str = "none"
    latency: float = 0.0
    fail: Callable[[], bool] | None = None
    index_name: str = INDEX
    store: dict[str, list[dict]] = field(default_factory=dict)
    calls: list[dict] = field(default_factory=list)
    handed_foreign: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, namespace: str, rec_id: str, text: str, metadata: dict) -> None:
        self.store.setdefault(namespace, []).append(
            {"id": rec_id, "vector": self.embed.vector(text), "metadata": {**metadata, "text": text}})

    def query(self, *, vector, top_k, namespace, filter, include_metadata, include_values) -> dict:  # noqa: A002
        with self._lock:
            self.calls.append({"namespace": namespace, "filter": filter, "top_k": top_k})
        if self.latency:
            time.sleep(self.latency)
        if self.fail is not None and self.fail():
            raise RuntimeError("injected search failure")
        spaces = list(self.store) if self.fault in ("ignore_namespace", "ignore_both") else [namespace]
        want = filter["persona"]["$eq"]
        found = []
        for ns in spaces:
            for r in self.store.get(ns, []):
                if self.fault not in ("ignore_filter", "ignore_both") and r["metadata"].get("persona") != want:
                    continue
                score = sum(a * b for a, b in zip(vector, r["vector"]))
                found.append({"id": r["id"], "score": float(score), "metadata": dict(r["metadata"])})
        found.sort(key=lambda m: m["score"], reverse=True)
        found = found[:top_k]
        with self._lock:
            self.handed_foreign += sum(1 for m in found if m["metadata"].get("persona") != want)
        reported = "career-v1" if self.fault == "report_other_namespace" and namespace != "career-v1" else namespace
        return {"matches": found, "namespace": reported}


class SwitchRedactor:
    """The shipped regex redactor that can be made to fail AFTER startup validation (a redactor that fails its self-test
    cannot start at all, so the interesting case is one that breaks later)."""

    version = "r1"

    def __init__(self) -> None:
        self.broken = False
        from app.persona.knowledge.privacy import RegexRedactorV1
        self._inner = RegexRedactorV1()

    def redact(self, text: str) -> str:
        if self.broken:
            raise RuntimeError("redactor down")
        return self._inner.redact(text)


@dataclass
class Rig:
    runtime: KnowledgeRuntime
    index: SimIndex
    embedder: LexEmbedder
    clock: Clock
    ledgers: dict
    passages: dict[str, dict]                    # passage id -> row
    configs: dict                                # persona id -> PersonaConfig with a test namespace
    redactor: SwitchRedactor | None = None


def build_rig(*, fault: str = "none", latency: float = 0.0, index_fail=None, embed_delay: float = 0.0, embed_fail=None,
              embed_block=None, config: RetrievalConfig | None = None, required: tuple[str, ...] = (),
              clock: Clock | None = None, tweak: Callable[[str, dict], dict] | None = None,
              personas_in: tuple[str, ...] = PERSONAS, approved_sources: int = 4, contaminate: bool = False) -> Rig:
    """A runtime over the synthetic corpus: one approved corpus and one namespace per persona. `tweak(pid, metadata)` may
    corrupt the stored provenance (to simulate drift between the index and the approval ledger). `contaminate=True` also
    files every persona's records in the other personas' namespaces, so a store that ignores the persona filter has
    something foreign to hand back."""
    clock = clock or Clock()
    emb = LexEmbedder(delay=embed_delay, block=embed_block, fail=embed_fail)
    index = SimIndex(emb, fault=fault, latency=latency, fail=index_fail)
    rows = load_jsonl("synthetic_corpus.jsonl")
    full = {pid: corpus(pid, 4) for pid in personas_in}
    ledgers = {pid: corpus(pid, approved_sources) for pid in personas_in}       # fewer sources approved = revoked rest
    redactor = SwitchRedactor()
    for r in rows:
        pid = r["persona"]
        if pid not in ledgers:
            continue
        meta = full[pid].metadata_for(f"{pid}-src-{r['source']}")
        if tweak is not None:
            meta = tweak(pid, meta)
        text = f"{r['text']} {canary(pid, r['id'])}"
        index.add(f"{pid}-v1", r["id"], text, meta)
        if contaminate:                      # the same record also sits in every OTHER persona's namespace
            for other in ledgers:
                if other != pid:
                    index.add(f"{other}-v1", r["id"], text, meta)
    pol = validate_startup(
        policy(*personas_in, registry=registry(dimensions=(DIM,)), profiles=(profile(dimension=DIM),),
               authorize=personas_in, redactor=redactor),
        personas(*personas_in), indexes(DIM)).raise_if_failed()
    runtime = KnowledgeRuntime(policy=pol, index=index, embedder=emb, corpora=ledgers, required=required,
                               config=config or RetrievalConfig(timeout_seconds=2.0), wall_clock=clock)
    return Rig(runtime, index, emb, clock, ledgers, {r["id"]: r for r in rows},
               {pid: with_namespace(pid) for pid in personas_in}, redactor)


__all__ = ["DIM", "LexEmbedder", "PERSONAS", "Rig", "SimIndex", "SwitchRedactor", "build_rig", "canary", "foreign_canary", "load_jsonl"]
