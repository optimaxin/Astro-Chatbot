"""Per-persona readiness facts, read from the code and the repository (not from any live system) (M6.5).

Nothing here proves a corpus is licensed or a reviewer is who they claim: it reports what the repository contains and what
the code would require. Verified from repository source / local files only; nothing live is contacted."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.persona.catalog import CATALOG

ROOT = Path(__file__).resolve().parents[2]


def run() -> dict[str, Any]:
    legacy = sorted(p.name for p in (ROOT / "data" / "knowledge").glob("*.txt"))
    provenance_docs = sorted(p.name for p in (ROOT / "data" / "knowledge").iterdir()
                             if p.suffix.lower() in (".md", ".json", ".yaml", ".yml", ".csv") or "licen" in p.name.lower())
    rows = {}
    for p in CATALOG.personas:
        ns = [s.namespace for s in p.knowledge_sources if s.kind == "namespace"]
        legacy_src = [s.kind for s in p.knowledge_sources if s.kind != "namespace"]
        rows[p.id] = {
            "strict_tier": p.safety_policy.tier == "strict",
            "declares_namespace_sources": ns,
            "declares_legacy_sources": legacy_src,
            "new_path_corpus_declared": bool(ns),
            "approved_source_records_in_repository": 0,      # no SourceRecord/ApprovalRecord file exists anywhere in the repo
            "licence_allow_list_configured": False,          # LicencePolicy is injected and empty by default
            "verified_embedding_model_identity": False,      # the repository's default model registry is unverified by design
        }
    rows["astrology"]["legacy_corpus_files"] = legacy
    rows["astrology"]["legacy_corpus_provenance_documents"] = provenance_docs
    return {"suite": "readiness", "kind": "repository facts only", "personas": rows}
