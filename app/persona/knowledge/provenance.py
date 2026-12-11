"""The provenance contract for documents in a persona's knowledge base (M6.1).

Every chunk stored for a new persona must carry these six fields, as plain strings, in its vector metadata:

    persona          the owning persona id (also the mandatory query filter key)
    source_id        stable id of the source document
    licence          the licence or permission under which the text may be used
    reviewed_by      who reviewed the source for this persona
    reviewed_at      ISO-8601 date or datetime of that review (not in the future)
    corpus_version   MAJOR.MINOR.PATCH of the corpus release the chunk belongs to

This module only *checks the shape*. It cannot confirm that a licence is real or that a reviewer exists, and it
deliberately holds no list of "approved" licences or reviewers: inventing those is not an engineering decision. A
placeholder ("unknown", "tbd", "n/a" ...) is rejected so that an unfilled field can never pass as a filled one.
Which licences are acceptable is a policy owned by the ingestion milestone and the data owner.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError, field_validator

from app.persona.schema import PERSONA_ID_RE

PROVENANCE_FIELDS: tuple[str, ...] = (
    "persona", "source_id", "licence", "reviewed_by", "reviewed_at", "corpus_version",
)

SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,119}$")
CORPUS_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_MAX_FREE_TEXT = 80
_FUTURE_TOLERANCE = timedelta(days=1)

# A field that was "filled in" with nothing. Compared case-insensitively after stripping punctuation.
PLACEHOLDERS: frozenset[str] = frozenset({
    "", "unknown", "unspecified", "tbd", "tba", "todo", "none", "null", "nil", "na", "n/a", "pending",
    "placeholder", "unreviewed", "unlicensed", "unlicenced", "test", "dummy", "sample", "xxx", "?", "-", "--",
})


class ProvenanceError(ValueError):
    """The provenance fields are missing or malformed."""


def _is_placeholder(value: str) -> bool:
    return value.strip().strip(".!?").casefold() in PLACEHOLDERS


def _free_text(value: str, label: str) -> str:
    cleaned = value.strip()
    if not 2 <= len(cleaned) <= _MAX_FREE_TEXT:
        raise ValueError(f"{label} must be 2-{_MAX_FREE_TEXT} characters")
    if not cleaned.isprintable():
        raise ValueError(f"{label} contains control characters")
    if _is_placeholder(cleaned):
        raise ValueError(f"{label} is a placeholder")
    if not any(ch.isalnum() for ch in cleaned):
        raise ValueError(f"{label} must contain a letter or digit")
    return cleaned


def parse_past_timestamp(value: Any, label: str) -> datetime:
    """An ISO-8601 date or datetime string, timezone-aware (UTC if none was given), not in the future."""
    # Strings only: a number or a datetime object in metadata is a malformed record, not a convenience.
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO-8601 string")
    text = value.strip()
    try:
        if len(text) == 10:
            parsed = datetime.combine(date.fromisoformat(text), datetime.min.time(), tzinfo=timezone.utc)
        else:
            parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid ISO-8601 date") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed > datetime.now(timezone.utc) + _FUTURE_TOLERANCE:
        raise ValueError(f"{label} is in the future")
    return parsed


validate_free_text = _free_text


class Provenance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    persona: StrictStr
    source_id: StrictStr
    licence: StrictStr
    reviewed_by: StrictStr
    reviewed_at: datetime
    corpus_version: StrictStr

    @field_validator("persona")
    @classmethod
    def _persona(cls, value: str) -> str:
        if not PERSONA_ID_RE.fullmatch(value):
            raise ValueError("persona is not a valid persona id")
        return value

    @field_validator("source_id")
    @classmethod
    def _source_id(cls, value: str) -> str:
        if not SOURCE_ID_RE.fullmatch(value) or _is_placeholder(value):
            raise ValueError("source_id is malformed")
        return value

    @field_validator("licence")
    @classmethod
    def _licence(cls, value: str) -> str:
        return _free_text(value, "licence")

    @field_validator("reviewed_by")
    @classmethod
    def _reviewed_by(cls, value: str) -> str:
        return _free_text(value, "reviewed_by")

    @field_validator("corpus_version")
    @classmethod
    def _corpus_version(cls, value: str) -> str:
        if not CORPUS_VERSION_RE.fullmatch(value):
            raise ValueError("corpus_version must be MAJOR.MINOR.PATCH")
        return value

    @field_validator("reviewed_at", mode="before")
    @classmethod
    def _reviewed_at(cls, value: Any) -> datetime:
        return parse_past_timestamp(value, "reviewed_at")


def parse_provenance(metadata: Mapping[str, Any]) -> Provenance:
    """Build a `Provenance` from vector metadata, or raise `ProvenanceError`. Extra metadata keys are ignored;
    a missing, non-string or malformed provenance key is not."""
    if not isinstance(metadata, Mapping):
        raise ProvenanceError("metadata is not a mapping")
    missing = [name for name in PROVENANCE_FIELDS if name not in metadata]
    if missing:
        raise ProvenanceError(f"missing provenance fields: {missing}")
    try:
        return Provenance(**{name: metadata[name] for name in PROVENANCE_FIELDS})
    except ValidationError as exc:
        # field names only: the values may be the very thing that is wrong, and are not logged
        bad = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        raise ProvenanceError(f"invalid provenance fields: {bad}") from None


__all__ = ["PLACEHOLDERS", "PROVENANCE_FIELDS", "Provenance", "ProvenanceError", "parse_past_timestamp",
           "parse_provenance", "validate_free_text"]
