"""Builders for the M6.3 provenance, licensing and traceability tests. Plain values, no network, no Pinecone."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from app.persona.knowledge.licensing import LicencePolicy, build_eligible_corpus
from app.persona.knowledge.source_record import (
    ApprovalRecord, ClinicalReview, SourceRecord, record_digest, verified,
)
from tests.persona_knowledge_helpers import with_namespace

NOW = datetime(2026, 3, 1, tzinfo=timezone.utc)          # inside every approval window the builders create
LICENCE = "Test-Licence-1.0"
POLICY = LicencePolicy(version="test-policy-1", allowed=frozenset({LICENCE}), prohibited=frozenset({"Banned-Licence-9"}))


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def record(pid: str = "career", n: int = 1, **over: Any) -> SourceRecord:
    base: dict[str, Any] = dict(
        source_id=f"{pid}-src-{n}", persona_id=pid, namespace=f"{pid}-v1", title="A test source", source_type="article",
        creator=verified("Test Author"), origin=verified("https://example.org/doc"), published_on=verified("2020-05-01"),
        acquired_on="2026-01-10", language=verified("en"), source_version="1.0", content_sha256=sha(f"{pid}-{n}"),
        rights_basis="licence", licence=verified(LICENCE), rights_evidence=verified("test-evidence-ref-1"),
        permitted_uses=frozenset({"store", "embed", "retrieve"}), prohibited_uses=frozenset(),
        attribution_required="no", attribution_text=None,
    )
    return SourceRecord(**{**base, **over})


def clinical(**over: Any) -> ClinicalReview:
    base = dict(reviewer="Test Clinician", evidence_ref="clinical-review-ref-1", reviewed_at="2026-02-01")
    return ClinicalReview(**{**base, **over})


def approval(rec: SourceRecord, **over: Any) -> ApprovalRecord:
    base: dict[str, Any] = dict(
        approval_id=f"appr-{rec.source_id}", source_id=rec.source_id, persona_id=rec.persona_id, namespace=rec.namespace,
        source_version=rec.source_version, content_sha256=rec.content_sha256, record_digest=record_digest(rec),
        decision="approved", reviewer="Test Reviewer", reviewer_role="data_owner", reviewed_at="2026-02-01",
        expires_at="2027-02-01",
    )
    return ApprovalRecord(**{**base, **over})


def persona(pid: str = "career"):
    return with_namespace(pid)


def good(pid: str = "career", n: int = 1, **over: Any):
    """A source and its matching approval."""
    rec = record(pid, n, **over)
    return rec, approval(rec)


def corpus(pid: str = "career", count: int = 2, *, version: str = "1.0.0", now: datetime = NOW, **over: Any):
    """An eligible corpus of `count` approved sources, and the build that made it."""
    pairs = [good(pid, n, **over) for n in range(1, count + 1)]
    build = build_eligible_corpus(persona(pid), pairs, policy=POLICY, corpus_version=version, now=now)
    assert not build.rejected, build.rejected
    return build.corpus
