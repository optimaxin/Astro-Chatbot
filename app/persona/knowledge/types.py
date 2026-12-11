"""Result and chunk types for persona retrieval (M6.1).

Three outcomes, never conflated:

  * `ok`     - at least one chunk passed every check;
  * `empty`  - the store answered correctly and nothing relevant exists (a legitimate, trustworthy "no knowledge");
  * `failed` - retrieval did not complete or could not be verified (outage, timeout, bad response, bad metadata,
               missing configuration). A failure is NOT evidence that a question is outside the persona's domain
               and callers must not treat it as such.

A failed or empty result carries no chunks. Nothing here names a namespace: the namespace is an internal storage
detail that never reaches a prompt, a log line or a client.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

from app.persona.knowledge.provenance import Provenance

Status = Literal["ok", "empty", "failed"]

Reason = Literal[
    "ok",
    "no_matching_chunks",       # empty: store answered, nothing (above the score floor) matched
    "missing_configuration",    # failed: no vector index client or no embedder was supplied
    "invalid_persona",          # failed: not a PersonaConfig, malformed id, or statically disabled
    "no_knowledge_source",      # failed: the persona declares no namespace source (Astrology stays on the legacy path)
    "invalid_namespace",        # failed: zero/several namespace sources, malformed, or not this persona's own
    "strict_tier_not_enabled",  # failed: a strict-tier persona (Health) while strict retrieval is not switched on
    "invalid_query",            # failed: empty, oversize or non-text query
    "embedding_error",          # failed: the embedder raised or returned an unusable vector
    "timeout",                  # failed: embedding plus search exceeded the time budget
    "backend_error",            # failed: the vector store raised
    "malformed_response",       # failed: the store's response is not the expected shape
    "namespace_mismatch",       # failed: the response says it came from a different namespace than requested
    "persona_mismatch",         # failed: every returned chunk belonged to another persona
    "invalid_metadata",         # failed: every returned chunk had missing or malformed metadata or provenance
    # M6.2: embedding configuration, compatibility and privacy
    "embedding_config_missing",  # failed: no validated embedding binding for this persona
    "model_mismatch",           # failed: the injected embedder is not the model the binding names
    "index_mismatch",           # failed: the injected index declares a different index than the binding names
    "dimension_mismatch",       # failed: the vector's length is not the configured dimension
    "redaction_failed",         # failed: the query could not be made safe to send to the embedding provider
    # M6.3: provenance and licensing
    "unapproved_source",        # failed: every returned chunk came from a source the eligible corpus does not cover
    # M6.4: runtime enforcement
    "approved_corpus_missing",  # failed: runtime retrieval was required to carry an approved corpus and has none
]

FAILURE_REASONS: frozenset[str] = frozenset({
    "missing_configuration", "invalid_persona", "no_knowledge_source", "invalid_namespace",
    "strict_tier_not_enabled", "invalid_query", "embedding_error", "timeout", "backend_error",
    "malformed_response", "namespace_mismatch", "persona_mismatch", "invalid_metadata",
    "embedding_config_missing", "model_mismatch", "index_mismatch", "dimension_mismatch", "redaction_failed",
    "unapproved_source", "approved_corpus_missing",
})


@dataclass(frozen=True)
class Citation:
    """Where a passage came from, built only from its validated provenance. Never from the passage text."""

    persona_id: str
    source_id: str
    source_version: str
    approval_id: str
    attribution_required: bool
    attribution_text: str | None


class KnowledgeChunk(BaseModel):
    """One retrieved passage that passed every check. Immutable."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: StrictStr = Field(min_length=1, max_length=200)
    text: StrictStr = Field(min_length=1)
    score: StrictFloat | StrictInt
    provenance: Provenance

    @model_validator(mode="after")
    def _finite_score(self) -> "KnowledgeChunk":
        if not math.isfinite(float(self.score)):
            raise ValueError("score must be finite")
        return self

    @property
    def persona_id(self) -> str:
        return self.provenance.persona

    @property
    def citation(self) -> Citation:
        p = self.provenance
        return Citation(p.persona, p.source_id, p.source_version, p.approval_id, p.attribution_required,
                        p.attribution_text)


class KnowledgeResult(BaseModel):
    """What the retriever returns. Never raises to the caller; check `status`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Status
    reason: Reason
    persona_id: str
    chunks: tuple[KnowledgeChunk, ...] = ()
    # Chunks dropped by validation inside an otherwise usable result (a contamination signal worth alerting on).
    rejected: int = Field(default=0, ge=0)
    cached: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> "KnowledgeResult":
        if self.status == "ok":
            if self.reason != "ok" or not self.chunks:
                raise ValueError("an 'ok' result needs reason 'ok' and at least one chunk")
        elif self.status == "empty":
            if self.reason != "no_matching_chunks" or self.chunks:
                raise ValueError("an 'empty' result needs reason 'no_matching_chunks' and no chunks")
        else:
            if self.reason not in FAILURE_REASONS or self.chunks:
                raise ValueError("a 'failed' result needs a failure reason and no chunks")
        wrong = [c.id for c in self.chunks if c.persona_id != self.persona_id]
        if wrong:
            raise ValueError("a result can only hold chunks of its own persona")
        return self

    @property
    def usable(self) -> bool:
        return self.status == "ok"

    @property
    def failed(self) -> bool:
        """True when retrieval did not complete or could not be verified. Not a statement about the question."""
        return self.status == "failed"

    @classmethod
    def failure(cls, persona_id: str, reason: Reason, *, rejected: int = 0) -> "KnowledgeResult":
        return cls(status="failed", reason=reason, persona_id=persona_id, rejected=rejected)

    @classmethod
    def empty(cls, persona_id: str, *, rejected: int = 0) -> "KnowledgeResult":
        return cls(status="empty", reason="no_matching_chunks", persona_id=persona_id, rejected=rejected)


__all__ = ["Citation", "FAILURE_REASONS", "KnowledgeChunk", "KnowledgeResult", "Reason", "Status"]
