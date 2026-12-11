"""Persona-specific knowledge retrieval: a standalone, fail-closed retriever (M6.1) with a validated embedding and
privacy configuration (M6.2). Not wired into any graph, route or flag, and independent of `app.rag` (the Astrology RAG
stays exactly as it was). See `retriever.py`, `startup.py` and `privacy.py`."""

from app.persona.knowledge.cache import BoundedTTLCache
from app.persona.knowledge.embedding import EmbeddingError, QueryEmbedder
from app.persona.knowledge.embedding_config import (
    EmbeddingProfile, KnowledgeBinding, ModelRegistry, ModelSpec, ProviderSpec, repository_default_registry,
)
from app.persona.knowledge.privacy import (
    REDACTION_VERSION, ProviderAuthorization, QueryRedactor, RegexRedactorV1, redact_query,
)
from app.persona.knowledge.context import citations, render_reference_block
from app.persona.knowledge.licensing import (
    EligibilityDecision, EligibleCorpus, LicencePolicy, NotEligible, build_eligible_corpus, evaluate_mappings,
    evaluate_source,
)
from app.persona.knowledge.provenance import Provenance, ProvenanceError, parse_provenance
from app.persona.knowledge.retriever import PersonaKnowledgeRetriever, RetrievalConfig, persona_filter
from app.persona.knowledge.runtime import KnowledgeRuntime
from app.persona.knowledge.startup import (
    ConfigurationError, IndexDescription, KnowledgePolicy, StartupReport, ValidatedPolicy, validate_startup,
)
from app.persona.knowledge.source_record import ApprovalRecord, Claim, SourceRecord, record_digest
from app.persona.knowledge.types import Citation, KnowledgeChunk, KnowledgeResult

__all__ = [
    "ApprovalRecord", "Citation", "Claim", "EligibilityDecision", "EligibleCorpus", "LicencePolicy", "NotEligible",
    "SourceRecord", "build_eligible_corpus", "citations", "evaluate_mappings", "evaluate_source", "record_digest",
    "render_reference_block",
    "BoundedTTLCache", "ConfigurationError", "EmbeddingError", "EmbeddingProfile", "IndexDescription", "KnowledgeBinding",
    "KnowledgeChunk", "KnowledgePolicy", "KnowledgeRuntime", "KnowledgeResult", "ModelRegistry", "ModelSpec", "PersonaKnowledgeRetriever",
    "Provenance", "ProvenanceError", "ProviderAuthorization", "ProviderSpec", "QueryEmbedder", "QueryRedactor",
    "REDACTION_VERSION", "RegexRedactorV1", "RetrievalConfig", "StartupReport", "ValidatedPolicy", "repository_default_registry",
    "parse_provenance", "persona_filter", "redact_query", "validate_startup",
]
