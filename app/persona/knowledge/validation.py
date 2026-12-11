"""Per-chunk validation: a match from the vector store is untrusted until it passes here (M6.1).

The requested namespace is the authoritative boundary (the store is queried with it and nothing else); this module
adds the second lock, the chunk's own metadata, and never assumes the store echoes a namespace in metadata.
"""

from __future__ import annotations

from typing import Any, Literal, Mapping

from app.persona.knowledge.provenance import ProvenanceError, parse_provenance
from app.persona.knowledge.types import KnowledgeChunk
from app.persona.schema import PERSONA_ID_RE

RejectReason = Literal["persona_mismatch", "invalid_metadata"]
_ALLOWED_CONTROL = {"\n", "\r", "\t"}


class ChunkRejected(Exception):
    def __init__(self, reason: RejectReason) -> None:
        super().__init__(reason)
        self.reason: RejectReason = reason


def _clean_text(value: Any, max_chars: int) -> str:
    if not isinstance(value, str):
        raise ChunkRejected("invalid_metadata")
    text = value.strip()
    if not text or len(text) > max_chars:
        raise ChunkRejected("invalid_metadata")
    if any((not ch.isprintable()) and ch not in _ALLOWED_CONTROL for ch in text):
        raise ChunkRejected("invalid_metadata")
    return text


def build_chunk(chunk_id: str, score: float, metadata: Any, expected_persona: str, max_chars: int) -> KnowledgeChunk:
    """Return a `KnowledgeChunk`, or raise `ChunkRejected` with why. A chunk is accepted only if its own `persona`
    equals the active persona, its provenance is complete and well formed, and its text is usable."""
    if not isinstance(metadata, Mapping):
        raise ChunkRejected("invalid_metadata")
    claimed = metadata.get("persona")
    if not isinstance(claimed, str) or not PERSONA_ID_RE.fullmatch(claimed):
        raise ChunkRejected("invalid_metadata")
    if claimed != expected_persona:
        raise ChunkRejected("persona_mismatch")
    try:
        provenance = parse_provenance(metadata)
    except ProvenanceError:
        raise ChunkRejected("invalid_metadata") from None
    if provenance.persona != expected_persona:  # unreachable while the two checks agree; kept as the last lock
        raise ChunkRejected("persona_mismatch")
    text = _clean_text(metadata.get("text"), max_chars)
    try:
        return KnowledgeChunk(id=chunk_id, text=text, score=score, provenance=provenance)
    except ValueError:
        raise ChunkRejected("invalid_metadata") from None


__all__ = ["ChunkRejected", "build_chunk"]
