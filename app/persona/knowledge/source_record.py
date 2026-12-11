"""Source provenance and approval records for persona knowledge documents (M6.3).

Two separate records describe one document that is a candidate for a persona's corpus:

  * `SourceRecord`   - what the document is and where it came from: identity, origin, checksum, rights basis, the
                       uses its rights allow and forbid, attribution. Written by whoever proposes the document.
  * `ApprovalRecord` - a reviewer's decision about one exact version of one record, for one persona and namespace.
                       It is bound to the record by the source id, version, checksum and a digest of the record, so
                       editing the record after approval (a different licence, wider usage) invalidates the approval.

Nothing here decides anything; `licensing.evaluate_source` does. Nothing here knows whether a licence is real, whether a
reviewer exists or whether an evidence reference resolves: these are *shape* checks and an integrity binding, not
authentication. The digest is not a signature - anyone can compute it - so an approval record is only as trustworthy
as the place it is stored.

Values that may be unknown are `Claim`s with an explicit state, so "we do not know", "not applicable", "someone stated
it" and "a reviewer checked it" can never be confused with each other or with a made-up value:

    verified        a reviewer checked the value against the source          (value required)
    unverified      asserted by whoever proposed the document, not checked   (value required)
    unknown         nobody knows                                             (no value)
    not_applicable  the question does not apply to this kind of source       (no value)

A field that is simply absent is "missing": the record does not parse and the source is not eligible.

Records hold facts about documents only. They have no field for a user, a conversation or any personal data, and
`extra="forbid"` keeps it that way.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator, model_validator

from app.persona.knowledge.provenance import (
    APPROVAL_ID_RE, MAX_ATTRIBUTION_CHARS, SHA256_RE, SOURCE_ID_RE, SOURCE_VERSION_RE, is_placeholder, parse_past_timestamp,
    parse_timestamp, validate_free_text,
)
from app.persona.schema import NAMESPACE_RE, PERSONA_ID_RE

ClaimState = Literal["verified", "unverified", "unknown", "not_applicable"]
Use = Literal["store", "embed", "retrieve", "quote", "redistribute"]
SourceType = Literal["book", "article", "web_page", "dataset", "internal_authored", "repository", "other"]
RightsBasis = Literal["licence", "owned_by_operator", "written_permission"]
Decision = Literal["pending", "approved", "rejected", "revoked"]
ReviewerRole = Literal["data_owner", "legal", "clinical", "content"]

# What a persona corpus does with a document: keep it, turn it into vectors, and feed retrieved passages to a model.
REQUIRED_USES: frozenset[str] = frozenset({"store", "embed", "retrieve"})
MAX_APPROVAL_DAYS = 730
_MAX_CLAIM_CHARS = 200
_LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8}){0,3}$")
_REPO_REF_RE = re.compile(r"^repo:[A-Za-z0-9._/:-]{3,150}$")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Claim(_Frozen):
    state: ClaimState
    value: StrictStr | None = None

    @model_validator(mode="after")
    def _shape(self) -> "Claim":
        if self.state in ("verified", "unverified"):
            if self.value is None:
                raise ValueError(f"a {self.state} claim needs a value")
            validate_free_text(self.value, "claim", _MAX_CLAIM_CHARS)
        elif self.value is not None:
            raise ValueError(f"a {self.state} claim carries no value")
        return self


def verified(value: str) -> Claim:
    return Claim(state="verified", value=value)


def unverified(value: str) -> Claim:
    return Claim(state="unverified", value=value)


UNKNOWN = Claim(state="unknown")
NOT_APPLICABLE = Claim(state="not_applicable")


def _origin_ok(value: str) -> bool:
    if _REPO_REF_RE.fullmatch(value):
        return True
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    # https only, a real host, no credentials in the authority, no whitespace
    return (parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc
            and not any(ch.isspace() for ch in value))


class SourceRecord(_Frozen):
    source_id: StrictStr
    persona_id: StrictStr
    namespace: StrictStr
    title: StrictStr
    source_type: SourceType
    creator: Claim
    origin: Claim
    published_on: Claim
    acquired_on: StrictStr
    language: Claim
    source_version: StrictStr
    content_sha256: StrictStr
    rights_basis: RightsBasis
    licence: Claim
    rights_evidence: Claim
    permitted_uses: frozenset[Use]
    prohibited_uses: frozenset[Use]
    attribution_required: Literal["yes", "no", "unknown"]
    attribution_text: StrictStr | None = None

    @field_validator("source_id")
    @classmethod
    def _source_id(cls, value: str) -> str:
        if not SOURCE_ID_RE.fullmatch(value) or is_placeholder(value):
            raise ValueError("source_id is malformed")
        return value

    @field_validator("persona_id")
    @classmethod
    def _persona(cls, value: str) -> str:
        if not PERSONA_ID_RE.fullmatch(value):
            raise ValueError("persona_id is not a valid persona id")
        return value

    @field_validator("namespace")
    @classmethod
    def _namespace(cls, value: str) -> str:
        if not NAMESPACE_RE.fullmatch(value):
            raise ValueError("namespace must look like '<persona>-v1'")
        return value

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return validate_free_text(value, "title", _MAX_CLAIM_CHARS)

    @field_validator("acquired_on")
    @classmethod
    def _acquired(cls, value: str) -> str:
        parse_past_timestamp(value, "acquired_on")
        return value

    @field_validator("source_version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not SOURCE_VERSION_RE.fullmatch(value) or is_placeholder(value):
            raise ValueError("source_version is malformed")
        return value

    @field_validator("content_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not SHA256_RE.fullmatch(value):
            raise ValueError("content_sha256 must be 64 lowercase hex characters")
        return value

    @field_validator("attribution_text")
    @classmethod
    def _attribution(cls, value: str | None) -> str | None:
        return None if value is None else validate_free_text(value, "attribution_text", MAX_ATTRIBUTION_CHARS)

    @model_validator(mode="after")
    def _consistent(self) -> "SourceRecord":
        if not re.fullmatch(rf"{re.escape(self.persona_id)}-v\d+", self.namespace):
            raise ValueError("the namespace must be '<persona_id>-vN': a source belongs to one persona's namespace")
        if self.origin.value is not None and not _origin_ok(self.origin.value):
            raise ValueError("origin must be an https URL without credentials, or a 'repo:' reference")
        if self.published_on.value is not None:
            parse_past_timestamp(self.published_on.value, "published_on")
        if self.language.value is not None and not _LANGUAGE_RE.fullmatch(self.language.value):
            raise ValueError("language must be a language tag such as 'en' or 'hi'")
        if self.licence.value is not None and len(self.licence.value) > 80:
            raise ValueError("the licence name must be at most 80 characters (it is stored with every chunk)")
        if self.permitted_uses & self.prohibited_uses:
            raise ValueError("a use cannot be both permitted and prohibited")
        if self.rights_basis == "licence" and self.licence.state == "not_applicable":
            raise ValueError("a source used under a licence cannot mark the licence as not applicable")
        if self.rights_basis != "licence" and self.licence.state != "not_applicable":
            raise ValueError("a source owned or used by permission has no licence: mark it not_applicable")
        if (self.attribution_required == "yes") != (self.attribution_text is not None):
            raise ValueError("attribution_text must be present if and only if attribution is required")
        return self


class ClinicalReview(_Frozen):
    reviewer: StrictStr
    evidence_ref: StrictStr
    reviewed_at: datetime

    @field_validator("reviewer")
    @classmethod
    def _reviewer(cls, value: str) -> str:
        return validate_free_text(value, "clinical reviewer")

    @field_validator("evidence_ref")
    @classmethod
    def _evidence(cls, value: str) -> str:
        return validate_free_text(value, "clinical evidence", _MAX_CLAIM_CHARS)

    @field_validator("reviewed_at", mode="before")
    @classmethod
    def _at(cls, value: Any) -> datetime:
        return parse_past_timestamp(value, "clinical reviewed_at")


class ApprovalRecord(_Frozen):
    approval_id: StrictStr
    source_id: StrictStr
    persona_id: StrictStr
    namespace: StrictStr
    source_version: StrictStr
    content_sha256: StrictStr
    record_digest: StrictStr
    decision: Decision
    reviewer: StrictStr
    reviewer_role: ReviewerRole
    reviewed_at: datetime
    expires_at: datetime | None = None
    clinical_review: ClinicalReview | None = None

    @field_validator("approval_id")
    @classmethod
    def _approval_id(cls, value: str) -> str:
        if not APPROVAL_ID_RE.fullmatch(value) or is_placeholder(value):
            raise ValueError("approval_id is malformed")
        return value

    @field_validator("source_id")
    @classmethod
    def _source_id(cls, value: str) -> str:
        if not SOURCE_ID_RE.fullmatch(value) or is_placeholder(value):
            raise ValueError("source_id is malformed")
        return value

    @field_validator("persona_id")
    @classmethod
    def _persona(cls, value: str) -> str:
        if not PERSONA_ID_RE.fullmatch(value):
            raise ValueError("persona_id is not a valid persona id")
        return value

    @field_validator("namespace")
    @classmethod
    def _namespace(cls, value: str) -> str:
        if not NAMESPACE_RE.fullmatch(value):
            raise ValueError("namespace must look like '<persona>-v1'")
        return value

    @field_validator("source_version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not SOURCE_VERSION_RE.fullmatch(value) or is_placeholder(value):
            raise ValueError("source_version is malformed")
        return value

    @field_validator("content_sha256", "record_digest")
    @classmethod
    def _hex(cls, value: str) -> str:
        if not SHA256_RE.fullmatch(value):
            raise ValueError("expected 64 lowercase hex characters")
        return value

    @field_validator("reviewer")
    @classmethod
    def _reviewer(cls, value: str) -> str:
        return validate_free_text(value, "reviewer")

    @field_validator("reviewed_at", mode="before")
    @classmethod
    def _reviewed_at(cls, value: Any) -> datetime:
        return parse_past_timestamp(value, "reviewed_at")

    @field_validator("expires_at", mode="before")
    @classmethod
    def _expires_at(cls, value: Any) -> datetime | None:
        return None if value is None else parse_timestamp(value, "expires_at")

    @model_validator(mode="after")
    def _consistent(self) -> "ApprovalRecord":
        if not re.fullmatch(rf"{re.escape(self.persona_id)}-v\d+", self.namespace):
            raise ValueError("the namespace must be '<persona_id>-vN'")
        if self.decision == "approved":
            if self.expires_at is None:
                raise ValueError("an approval must say when it expires: approvals are revalidated, never perpetual")
            if not self.reviewed_at < self.expires_at <= self.reviewed_at + timedelta(days=MAX_APPROVAL_DAYS):
                raise ValueError(f"an approval expires after it was given and within {MAX_APPROVAL_DAYS} days")
        return self


def record_digest(record: SourceRecord) -> str:
    """A canonical digest of every field of the record, so an approval can be tied to exactly what was reviewed."""
    data = record.model_dump(mode="json")
    data["permitted_uses"] = sorted(data["permitted_uses"])
    data["prohibited_uses"] = sorted(data["prohibited_uses"])
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = [
    "ApprovalRecord", "Claim", "ClinicalReview", "Decision", "MAX_APPROVAL_DAYS", "NOT_APPLICABLE", "REQUIRED_USES",
    "RightsBasis", "SourceRecord", "SourceType", "UNKNOWN", "Use", "record_digest", "unverified", "verified",
]
