"""Persona-specific knowledge retrieval (M6.1): a standalone, fail-closed retriever. Not wired into any graph, route
or flag, and independent of `app.rag` (the Astrology RAG stays exactly as it was). See `retriever.py`."""

from app.persona.knowledge.cache import BoundedTTLCache
from app.persona.knowledge.embedding import EmbeddingError, QueryEmbedder
from app.persona.knowledge.provenance import Provenance, ProvenanceError, parse_provenance
from app.persona.knowledge.retriever import PersonaKnowledgeRetriever, RetrievalConfig, persona_filter
from app.persona.knowledge.types import KnowledgeChunk, KnowledgeResult

__all__ = [
    "BoundedTTLCache", "EmbeddingError", "KnowledgeChunk", "KnowledgeResult", "PersonaKnowledgeRetriever",
    "Provenance", "ProvenanceError", "QueryEmbedder", "RetrievalConfig", "parse_provenance", "persona_filter",
]
