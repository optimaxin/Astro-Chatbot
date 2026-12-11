"""The embedding interface for persona retrieval (M6.1). No provider is imported here: the embedder is injected.

An embedder must say which model (and version) produced its vectors, because the query vector has to come from the
same model as the stored corpus and because the cache key includes it. Nothing in this package calls the legacy
`app.rag.embeddings`, whose process-global cache is keyed by text alone.
"""

from __future__ import annotations

import math
from typing import Protocol, Sequence, runtime_checkable


class EmbeddingError(Exception):
    """The embedder failed or returned something unusable."""


class DimensionMismatch(EmbeddingError):
    """The vector is well formed but not of the configured dimension."""


@runtime_checkable
class QueryEmbedder(Protocol):
    model_id: str  # e.g. "<provider>/<model>@<version>"; part of every cache key

    def embed_query(self, text: str) -> Sequence[float]:
        ...


def validate_model_id(embedder: object) -> str:
    model_id = getattr(embedder, "model_id", None)
    if not isinstance(model_id, str) or not model_id.strip() or not model_id.isprintable() or len(model_id) > 120:
        raise EmbeddingError("the embedder must declare a printable model_id")
    return model_id.strip()


def validate_vector(raw: object, *, expected_dimension: int | None, max_dimension: int) -> tuple[float, ...]:
    """A non-empty sequence of finite real numbers, of the declared dimension when one is declared."""
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise EmbeddingError("embedding is not a sequence")
    if not 0 < len(raw) <= max_dimension:
        raise EmbeddingError("embedding has an unusable length")
    if expected_dimension is not None and len(raw) != expected_dimension:
        raise DimensionMismatch("embedding dimension does not match the configured dimension")
    out: list[float] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
            raise EmbeddingError("embedding holds a non-finite or non-numeric value")
        out.append(float(item))
    return tuple(out)


__all__ = ["DimensionMismatch", "EmbeddingError", "QueryEmbedder", "validate_model_id", "validate_vector"]
