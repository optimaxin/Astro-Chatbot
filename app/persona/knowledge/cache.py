"""Instance-scoped cache for persona retrieval (M6.1).

Nothing here is module-global: each retriever owns its cache (or is handed one), so no import side effect can make
two personas share state, and the legacy process-global caches (`app.rag.embeddings`, `premium_knowledge._CACHE`)
are neither read nor modified.

Keys are tuples, never joined strings, so no field can bleed into its neighbour. Every key carries the persona id,
the namespace and the embedding model, and a result key also carries the search parameters:

    ("emb", persona_id, namespace, model_id, redaction_version, text)
    ("res", persona_id, namespace, model_id, redaction_version, text, top_k, min_score)

`model_id` is the *effective* embedding identity: in a configured retriever it is `provider/model@version#<profile
fingerprint>`, so a change to any part of the embedding configuration (dimension, metric, index, input limit) is a new
key. `text` is the text that is actually embedded - the redacted text when a redaction policy applies - so the raw
query never becomes a cache key.

Only successful outcomes are cached. A failure is never cached, so an outage cannot outlive itself.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable

CacheKey = tuple


def embedding_key(persona_id: str, namespace: str, model_id: str, text: str, redaction_version: str = "none") -> CacheKey:
    return ("emb", persona_id, namespace, model_id, redaction_version, text)


def result_key(persona_id: str, namespace: str, model_id: str, text: str, top_k: int, min_score: float,
               redaction_version: str = "none") -> CacheKey:
    return ("res", persona_id, namespace, model_id, redaction_version, text, top_k, min_score)


class BoundedTTLCache:
    """Thread-safe LRU with a time-to-live. Values are expected to be immutable (tuples, frozen models)."""

    def __init__(self, max_entries: int = 512, ttl_seconds: float = 600.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if max_entries < 1 or ttl_seconds <= 0:
            raise ValueError("max_entries must be >= 1 and ttl_seconds > 0")
        self._max = max_entries
        self._ttl = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._data: OrderedDict[CacheKey, tuple[float, Any]] = OrderedDict()

    def get(self, key: CacheKey) -> Any | None:
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            expires, value = hit
            if self._clock() >= expires:
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def put(self, key: CacheKey, value: Any) -> None:
        with self._lock:
            self._data[key] = (self._clock() + self._ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self._max:
                self._data.popitem(last=False)

    def discard(self, key: CacheKey) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)


__all__ = ["BoundedTTLCache", "CacheKey", "embedding_key", "result_key"]
