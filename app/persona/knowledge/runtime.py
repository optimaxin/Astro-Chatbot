"""The runtime face of persona knowledge retrieval (M6.4): the object the persona graph calls.

`PersonaKnowledgeRetriever` can still be built without an approval ledger, which the M6.1 to M6.3 unit tests rely on.
`KnowledgeRuntime` closes that door for production use:

  * it is built from a `ValidatedPolicy` (so embedding, index and privacy configuration were validated at startup),
    one `EligibleCorpus` per persona (the approval ledger, built by `licensing.build_eligible_corpus` from trusted,
    server-held records), and injected `index` / `embedder` objects;
  * every per-persona retriever it creates carries that persona's corpus and is told to REQUIRE one, so a persona with
    no corpus gets a `failed` result (`approved_corpus_missing`) and never an unchecked search;
  * the corpus for a persona is looked up by the persona's canonical id from the server-held mapping. No caller can
    supply, swap or widen a corpus, a namespace, a filter or an embedding configuration;
  * each persona has its own retriever and its own cache, so no result object is ever shared between personas;
  * it never raises: any unexpected error is a `failed` result.

It makes no decision about what a failure means for a conversation; that belongs to the graph's retrieval stage
(`app.persona.retrieval_stage`). There is no factory here that builds a runtime from settings or the environment: a
production wiring needs a verified model identity, a licence allow-list and an approved corpus, none of which exist yet,
and this module will not invent them.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from app.persona.knowledge.licensing import EligibleCorpus
from app.persona.knowledge.retriever import PersonaKnowledgeRetriever, RetrievalConfig, VectorIndex
from app.persona.knowledge.startup import ValidatedPolicy
from app.persona.knowledge.types import KnowledgeResult
from app.persona.schema import PERSONA_ID_RE, PersonaConfig

_UNKNOWN = "unknown"


class KnowledgeRuntime:
    def __init__(self, *, policy: ValidatedPolicy, index: VectorIndex | None, embedder: Any,
                 corpora: Mapping[str, EligibleCorpus], required: Iterable[str] = (),
                 config: RetrievalConfig | None = None,
                 wall_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        if type(policy) is not ValidatedPolicy:
            raise TypeError("policy must come from startup.validate_startup(...).raise_if_failed()")
        ledger: dict[str, EligibleCorpus] = {}
        for key, corpus in dict(corpora).items():
            if type(corpus) is not EligibleCorpus:
                raise TypeError("every corpus must come from licensing.build_eligible_corpus(...)")
            if key != corpus.persona_id:
                raise ValueError("a corpus is registered under its own persona id only")
            ledger[key] = corpus
        needed = frozenset(required)
        if not all(isinstance(p, str) and PERSONA_ID_RE.fullmatch(p) for p in needed):
            raise ValueError("required must hold valid persona ids")
        self._policy = policy
        self._index, self._embedder = index, embedder
        self._corpora = ledger
        self._required = needed
        self._cfg = config
        self._wall_clock = wall_clock
        self._retrievers: dict[str, PersonaKnowledgeRetriever] = {}
        self._lock = threading.Lock()

    def is_required(self, persona_id: str) -> bool:
        """True when a turn for this persona must not be answered without usable, approved knowledge."""
        return persona_id in self._required

    def has_corpus(self, persona_id: str) -> bool:
        return persona_id in self._corpora

    def retrieve(self, persona: PersonaConfig, query: str) -> KnowledgeResult:
        pid = persona.id if isinstance(persona, PersonaConfig) and PERSONA_ID_RE.fullmatch(persona.id) else _UNKNOWN
        try:
            retriever = self._retriever_for(persona, pid)
            if retriever is None:
                return KnowledgeResult.failure(pid, "approved_corpus_missing" if pid != _UNKNOWN else "invalid_persona")
            return retriever.retrieve(persona, query)
        except Exception:                                               # noqa: BLE001 - the contract is "never raise"
            return KnowledgeResult.failure(pid, "backend_error")

    def _retriever_for(self, persona: Any, pid: str) -> PersonaKnowledgeRetriever | None:
        if pid == _UNKNOWN:
            return None
        corpus = self._corpora.get(pid)
        if corpus is None:
            return None
        with self._lock:
            retriever = self._retrievers.get(pid)
            if retriever is None:
                retriever = PersonaKnowledgeRetriever(
                    self._index, self._embedder, policy=self._policy, config=self._cfg, approved_corpus=corpus,
                    require_approved_corpus=True, wall_clock=self._wall_clock)
                self._retrievers[pid] = retriever
            return retriever

    def close(self) -> None:
        with self._lock:
            retrievers, self._retrievers = list(self._retrievers.values()), {}
        for retriever in retrievers:
            retriever.close()


__all__ = ["KnowledgeRuntime"]
