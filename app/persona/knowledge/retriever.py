"""The persona-specific retriever (M6.1): fail-closed, one namespace per persona, mandatory persona filter.

What it guarantees, and where each guarantee lives:

  * the namespace is read from the validated `PersonaConfig` only - there is no namespace, filter or persona-string
    parameter anywhere in the API (`_resolve_namespace`);
  * a persona can only read a namespace named `<its own id>-vN` (so a mis-declared config cannot point Love at
    `career-v1`), and a strict-tier persona (Health) cannot retrieve at all unless the operator constructs the
    retriever with `allow_strict_tier=True`;
  * every search carries `namespace=<resolved>` and `filter={"persona": {"$eq": <id>}}`; there is exactly one query
    shape and no code path that issues an unfiltered, re-filtered or other-namespace query, whatever fails;
  * every returned match is re-verified (`validation.build_chunk`) against the active persona and the provenance
    contract before it is exposed;
  * every failure becomes a `KnowledgeResult(status="failed", reason=...)`; `retrieve` does not raise.

The vector index and embedder are injected, nothing is imported from `app.rag`, and no settings, flags or network
are touched at import or construction. The retriever does not redact the query: the caller must pass text it is
willing to send to the embedding provider (M6.4 decides where redaction happens).
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Protocol, Sequence

from app.persona.knowledge.cache import BoundedTTLCache, embedding_key, result_key
from app.persona.knowledge.embedding import EmbeddingError, QueryEmbedder, validate_model_id, validate_vector
from app.persona.knowledge.types import KnowledgeChunk, KnowledgeResult, Reason
from app.persona.knowledge.validation import ChunkRejected, build_chunk
from app.persona.schema import NAMESPACE_RE, PERSONA_ID_RE, KnowledgeSource, PersonaConfig

log = logging.getLogger("app.persona.knowledge")

_UNKNOWN_PERSONA = "unknown"
_MISSING = object()


class VectorIndex(Protocol):
    """The slice of a Pinecone `Index` the retriever uses. Injected; never constructed here."""

    def query(self, *, vector: Sequence[float], top_k: int, namespace: str, filter: Mapping[str, Any],
              include_metadata: bool, include_values: bool) -> Any:
        ...


@dataclass(frozen=True)
class RetrievalConfig:
    timeout_seconds: float = 6.0        # one budget for embedding plus search
    min_score: float = 0.10
    max_query_chars: int = 1000
    max_chunk_chars: int = 4000
    max_vector_dimension: int = 4096
    max_workers: int = 8
    cache_ttl_seconds: float = 600.0
    cache_max_entries: int = 512

    def __post_init__(self) -> None:
        if not (math.isfinite(self.timeout_seconds) and self.timeout_seconds > 0):
            raise ValueError("timeout_seconds must be positive")
        if not math.isfinite(self.min_score):
            raise ValueError("min_score must be finite")
        if min(self.max_query_chars, self.max_chunk_chars, self.max_vector_dimension, self.max_workers,
               self.cache_max_entries) < 1 or self.cache_ttl_seconds <= 0:
            raise ValueError("limits must be positive")


def persona_filter(persona_id: str) -> dict[str, dict[str, str]]:
    """The mandatory metadata filter. Refuses to build anything but a non-empty, well-formed persona filter."""
    if not isinstance(persona_id, str) or not PERSONA_ID_RE.fullmatch(persona_id):
        raise ValueError("a persona filter needs a valid persona id")
    return {"persona": {"$eq": persona_id}}


def normalise_query(query: str) -> str:
    """NFKC, whitespace collapsed. This exact string is both embedded and cached, so they can never disagree."""
    return " ".join(unicodedata.normalize("NFKC", query).split())


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, _MISSING)
    return getattr(obj, name, _MISSING)


def _is_real(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class _Timeout(Exception):
    pass


class PersonaKnowledgeRetriever:
    def __init__(self, index: VectorIndex | None, embedder: QueryEmbedder | None, *,
                 config: RetrievalConfig | None = None, cache: BoundedTTLCache | None = None,
                 allow_strict_tier: bool = False, embedding_dimension: int | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._index = index
        self._embedder = embedder
        self._cfg = config or RetrievalConfig()
        # `is not None`, not `or`: an empty cache has len 0 and is falsy, which would silently drop an injected cache
        self._cache = cache if cache is not None else BoundedTTLCache(self._cfg.cache_max_entries,
                                                                      self._cfg.cache_ttl_seconds)
        self._allow_strict = allow_strict_tier
        self._dimension = embedding_dimension
        self._clock = clock
        self._executor: ThreadPoolExecutor | None = None
        self._executor_lock = threading.Lock()

    # ---- public ------------------------------------------------------------------------------------------------

    def retrieve(self, persona: PersonaConfig, query: str, *, top_k: int | None = None) -> KnowledgeResult:
        pid = persona.id if isinstance(persona, PersonaConfig) and PERSONA_ID_RE.fullmatch(persona.id) \
            else _UNKNOWN_PERSONA
        try:
            return self._retrieve(persona, pid, query, top_k)
        except Exception as exc:  # the contract is "never raise": an unexpected bug is a failure, not a crash
            log.error("persona knowledge: unexpected %s (persona=%s)", type(exc).__name__, pid)
            return KnowledgeResult.failure(pid, "backend_error")

    def close(self) -> None:
        with self._executor_lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)

    # ---- pipeline ----------------------------------------------------------------------------------------------

    def _retrieve(self, persona: Any, pid: str, query: Any, top_k: Any) -> KnowledgeResult:
        fail = lambda reason: self._failure(pid, reason)  # noqa: E731

        if not isinstance(persona, PersonaConfig) or pid == _UNKNOWN_PERSONA or not persona.enabled:
            return fail("invalid_persona")
        if persona.safety_policy.tier == "strict" and not self._allow_strict:
            return fail("strict_tier_not_enabled")
        resolved = self._resolve_namespace(persona)
        if isinstance(resolved, str):
            return fail(resolved)  # type: ignore[arg-type]
        namespace, source = resolved

        if self._index is None or self._embedder is None:
            return fail("missing_configuration")
        text = self._clean_query(query)
        k = self._clean_top_k(top_k, source)
        if text is None or k is None:
            return fail("invalid_query")
        try:
            model_id = validate_model_id(self._embedder)
        except EmbeddingError:
            return fail("embedding_error")

        min_score = self._cfg.min_score
        rkey = result_key(pid, namespace, model_id, text, k, min_score)
        cached = self._cache.get(rkey)
        if isinstance(cached, KnowledgeResult) and cached.persona_id == pid and cached.status in ("ok", "empty"):
            return cached.model_copy(update={"cached": True})
        if cached is not None:
            self._cache.discard(rkey)  # an entry that fails its own persona check is dropped, not trusted

        deadline = self._clock() + self._cfg.timeout_seconds
        vector = self._embed(pid, namespace, model_id, text, deadline)
        if isinstance(vector, str):
            return fail(vector)  # type: ignore[arg-type]

        # The only query shape: resolved namespace + mandatory persona filter. Nothing below can widen it.
        try:
            response = self._run(lambda: self._index.query(  # type: ignore[union-attr]
                vector=list(vector), top_k=k, namespace=namespace, filter=persona_filter(pid),
                include_metadata=True, include_values=False), deadline)
        except _Timeout:
            return fail("timeout")
        except TimeoutError:
            return fail("timeout")
        except Exception as exc:
            log.warning("persona knowledge: search failed (%s, persona=%s)", type(exc).__name__, pid)
            return fail("backend_error")

        result = self._interpret(response, pid, namespace, k, min_score)
        if result.status in ("ok", "empty") and result.rejected == 0:
            self._cache.put(rkey, result)
        elif result.rejected:
            log.warning("persona knowledge: %d chunk(s) rejected (persona=%s status=%s reason=%s)",
                        result.rejected, pid, result.status, result.reason)
        return result

    def _failure(self, pid: str, reason: Reason) -> KnowledgeResult:
        log.info("persona knowledge: failed closed (persona=%s reason=%s)", pid, reason)
        return KnowledgeResult.failure(pid, reason)

    @staticmethod
    def _resolve_namespace(persona: PersonaConfig) -> tuple[str, KnowledgeSource] | Reason:
        sources = [s for s in persona.knowledge_sources if s.kind == "namespace"]
        if not sources:
            return "no_knowledge_source"
        if len(sources) != 1:
            return "invalid_namespace"          # ambiguity is refused, never resolved by picking one
        source = sources[0]
        namespace = source.namespace
        if not isinstance(namespace, str) or not NAMESPACE_RE.fullmatch(namespace):
            return "invalid_namespace"
        if not re.fullmatch(rf"{re.escape(persona.id)}-v\d+", namespace):
            return "invalid_namespace"          # a persona may only read its own `<id>-vN` namespace
        return namespace, source

    def _clean_query(self, query: Any) -> str | None:
        if not isinstance(query, str):
            return None
        text = normalise_query(query)
        if not text or len(text) > self._cfg.max_query_chars:
            return None
        if any(not ch.isprintable() for ch in text):
            return None
        return text

    @staticmethod
    def _clean_top_k(top_k: Any, source: KnowledgeSource) -> int | None:
        if top_k is None:
            return source.top_k
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= source.top_k:
            return None
        return top_k

    def _embed(self, pid: str, namespace: str, model_id: str, text: str, deadline: float) -> tuple[float, ...] | Reason:
        ekey = embedding_key(pid, namespace, model_id, text)
        hit = self._cache.get(ekey)
        if isinstance(hit, tuple):
            return hit
        try:
            raw = self._run(lambda: self._embedder.embed_query(text), deadline)  # type: ignore[union-attr]
        except (_Timeout, TimeoutError):
            return "timeout"
        except Exception as exc:
            log.warning("persona knowledge: embedding failed (%s, persona=%s)", type(exc).__name__, pid)
            return "embedding_error"
        try:
            vector = validate_vector(raw, expected_dimension=self._dimension,
                                     max_dimension=self._cfg.max_vector_dimension)
        except EmbeddingError:
            return "embedding_error"
        self._cache.put(ekey, vector)
        return vector

    # ---- response handling -------------------------------------------------------------------------------------

    def _interpret(self, response: Any, pid: str, namespace: str, k: int, min_score: float) -> KnowledgeResult:
        fail = lambda reason, rejected=0: KnowledgeResult.failure(pid, reason, rejected=rejected)  # noqa: E731
        matches = _field(response, "matches")
        if not isinstance(matches, (list, tuple)) or len(matches) > k:
            return fail("malformed_response")
        reported = _field(response, "namespace")
        if reported is not _MISSING and reported not in (None, ""):
            if not isinstance(reported, str):
                return fail("malformed_response")
            if reported != namespace:
                return fail("namespace_mismatch")
        if not matches:
            return KnowledgeResult.empty(pid)

        accepted: list[KnowledgeChunk] = []
        reasons: list[str] = []
        seen: set[str] = set()
        for match in matches:
            chunk_id, score = _field(match, "id"), _field(match, "score")
            if not isinstance(chunk_id, str) or not chunk_id or len(chunk_id) > 200 or not _is_real(score):
                return fail("malformed_response")
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            try:
                accepted.append(build_chunk(chunk_id, score, _field(match, "metadata"), pid,
                                            self._cfg.max_chunk_chars))
            except ChunkRejected as rejected:
                reasons.append(rejected.reason)

        if not accepted and reasons:
            return fail("persona_mismatch" if "persona_mismatch" in reasons else "invalid_metadata", len(reasons))
        kept = sorted((c for c in accepted if c.score >= min_score), key=lambda c: c.score, reverse=True)[:k]
        if not kept:
            return KnowledgeResult.empty(pid, rejected=len(reasons))
        return KnowledgeResult(status="ok", reason="ok", persona_id=pid, chunks=tuple(kept), rejected=len(reasons))

    # ---- timeout plumbing --------------------------------------------------------------------------------------

    def _pool(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=self._cfg.max_workers,
                                                    thread_name_prefix="persona-knowledge")
            return self._executor

    def _run(self, fn: Callable[[], Any], deadline: float) -> Any:
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise _Timeout
        future = self._pool().submit(fn)
        done, _ = wait([future], timeout=remaining)
        if not done:
            future.cancel()
            raise _Timeout
        return future.result()  # re-raises whatever the injected callable raised


__all__ = ["PersonaKnowledgeRetriever", "RetrievalConfig", "VectorIndex", "normalise_query", "persona_filter"]
