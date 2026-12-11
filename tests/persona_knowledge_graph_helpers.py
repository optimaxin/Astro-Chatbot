"""Builders for the M6.4 tests: the M5 persona graph wired to a `KnowledgeRuntime` made only of fakes (a fake vector
index, a fake embedder, a fake generator, an in-process Redis). No Pinecone, no provider, no network."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from app.persona.catalog import CATALOG, PersonaCatalog
from app.persona.knowledge import KnowledgeRuntime, RetrievalConfig
from tests.persona_knowledge_helpers import FakeIndex
from tests.persona_knowledge_policy_helpers import INDEX, embedder, validated
from tests.persona_knowledge_source_helpers import NOW, corpus
from tests.persona_knowledge_helpers import with_namespace
from tests.persona_m5_helpers import GOOD, MSG, make_env

PASSAGE = "Interviews reward preparation: practise data structures and write down your project stories."


def catalog_with(*ids: str) -> PersonaCatalog:
    """The real four personas, with a test knowledge namespace declared on each requested id."""
    return PersonaCatalog([with_namespace(p.id) if p.id in ids else p for p in CATALOG.personas])


def chunk(live, pid: str, n: int = 1, *, text: str = PASSAGE, score: float = 0.9, **over: Any) -> dict:
    """One index record whose provenance is exactly what the approved corpus `live` says it must be."""
    return {"id": f"{pid}-c{n}", "score": score, "metadata": {**live.metadata_for(f"{pid}-src-{n}"), "text": text, **over}}


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw: Any) -> None:
        self.now = self.now + timedelta(**kw)


def health_kenv(monkeypatch, **kw: Any) -> SimpleNamespace:
    """`kenv` for the strict-tier Health persona. The strict-tier permission is a test-only construction switch, so it
    lives here (tests may name it) and never in a benchmark or runtime module, where the bypass scan forbids it."""
    return kenv(monkeypatch, ids=("health",), corpora={}, pol_kwargs={"permit_strict_tier": True}, **kw)


def kenv(monkeypatch, *, ids: tuple[str, ...] = ("career",), corpora: dict | None = None, records: dict | None = None,
         required: tuple[str, ...] = (), index: FakeIndex | None = None, emb: Any = None, runtime: bool = True,
         clock: Clock | None = None, config: RetrievalConfig | None = None, pol_kwargs: dict | None = None,
         **env_kw: Any) -> SimpleNamespace:
    """A persona-graph environment where each persona in `ids` declares a knowledge namespace and has an approved
    corpus. `corpora` / `records` override the ledger / the stored chunks per persona; `runtime=False` leaves the graph
    without any knowledge runtime."""
    env = make_env(monkeypatch, reply=lambda messages: GOOD["career"], **env_kw)
    clock = clock or Clock()
    ledger = corpora if corpora is not None else {pid: corpus(pid, 2) for pid in ids}
    stored = records if records is not None else {f"{pid}-v1": [chunk(ledger[pid], pid)] for pid in ids if pid in ledger}
    index = index or FakeIndex(stored)
    if not isinstance(getattr(index, "index_name", None), str):
        index.index_name = INDEX
    emb = emb or embedder()
    cat = catalog_with(*ids)
    rt = None
    if runtime:
        pol = validated(*ids, authorize=ids, **(pol_kwargs or {}))
        rt = KnowledgeRuntime(policy=pol, index=index, embedder=emb, corpora=ledger, required=required,
                              config=config or RetrievalConfig(timeout_seconds=2.0), wall_clock=clock)
    env.index, env.emb, env.rt, env.clock, env.catalog, env.corpora = index, emb, rt, clock, cat, ledger
    base_run = env.run

    def run(persona="career", message=None, **kw):
        kw.setdefault("catalog", cat)
        kw.setdefault("knowledge", rt)
        return base_run(persona, message or MSG.get(persona, MSG["career"]), **kw)

    env.run = run
    env.reset_calls = lambda: (env.index.calls.clear(), env.emb.calls.clear(), env.gen.calls.clear())
    return env


def no_calls(env) -> None:
    """No embedding, no search and no model call happened."""
    assert env.emb.calls == [] and env.index.calls == [] and env.gen.calls == []


def last_user(env) -> str:
    return env.gen.calls[-1]["messages"][-1]["content"]


def system_of(env) -> str:
    return env.gen.calls[-1]["messages"][0]["content"]


def run_in_threads(fns) -> list:
    out: list = [None] * len(fns)

    def work(i, fn):
        out[i] = fn()

    threads = [threading.Thread(target=work, args=(i, f)) for i, f in enumerate(fns)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    return out

