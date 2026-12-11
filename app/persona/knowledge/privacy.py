"""The privacy boundary in front of every embedding call (M6.2).

Two controls, both mandatory in a configured retriever:

1. **Redaction.** The text that reaches an embedding provider is the output of a *versioned* redaction policy. The
   version is part of every cache key, so changing the policy can never serve an entry made under the old one.
   After redaction the text is scanned again with the built-in detector; if anything detectable survives, or the
   redactor raises, retrieval fails closed rather than sending the text.

2. **Provider eligibility.** A persona may only use a provider that is listed for it in an explicit, default-deny
   eligibility table. For a *sensitive* persona (Love, Health, and any strict-tier persona) a provider outside our
   own infrastructure additionally needs a `ProviderAuthorization` record naming who authorised it, when, and for
   which redaction policy version; a record for an older version is stale and rejected.

What this does NOT do, and does not claim:
  * Pattern redaction is a mitigation, not a guarantee. It removes contact details, identifiers, dates and times;
    it cannot recognise a name, a place, a health condition or the details of a relationship written in free text.
    That residual risk is exactly why Love and Health need an explicit authorisation for third-party providers and
    why Health stays disabled.
  * An authorisation record states that someone with authority decided to allow a provider. This module cannot check
    that the person has that authority or what the provider's retention, training or compliance terms are. Nothing
    here makes any claim about a provider's privacy practices.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator

from app.persona.knowledge.embedding_config import PROVIDER_ID_RE, ProviderSpec
from app.persona.knowledge.provenance import parse_past_timestamp, validate_free_text
from app.persona.schema import PERSONA_ID_RE

REDACTION_VERSION = "r1"
REDACTION_VERSION_RE = re.compile(r"^r\d{1,3}$")

# Personas whose queries are sensitive by nature. Health is also covered by the strict-tier test at the call sites.
SENSITIVE_PERSONAS: frozenset[str] = frozenset({"love", "health"})

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_MONTHS = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
           r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")

# Order matters: the more specific identifiers are removed before the generic number rules can split them.
_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("email", re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), "[email]"),
    ("url", re.compile(r"\b(?:https?://|www\.)\S+", re.I), "[url]"),
    ("ip", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I), "[id]"),
    ("aadhaar", re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"), "[id]"),
    ("card", re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[card]"),
    ("date", re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b|\b\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}\b"), "[date]"),
    ("date", re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\.?,?\s+\d{{2,4}}\b", re.I), "[date]"),
    ("date", re.compile(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{2,4}}\b", re.I), "[date]"),
    ("phone", re.compile(r"(?<![\w\[])\+?\d[\d\s\-().]{7,}\d(?![\w\]])"), "[phone]"),
    ("time", re.compile(r"\b\d{1,2}[:.]\d{2}(?:\s*(?:am|pm|a\.m\.|p\.m\.))?(?!\d)|\b\d{1,2}\s*(?:am|pm)\b", re.I),
     "[time]"),
    ("number", re.compile(r"\b\d{6,}\b"), "[number]"),
    ("handle", re.compile(r"(?<![\w\[])@\w{3,}"), "[handle]"),
)
_PLACEHOLDER = re.compile(r"\[(?:email|url|ip|id|card|phone|date|time|number|handle)\]")


@dataclass(frozen=True)
class Redacted:
    text: str = field(repr=False)             # never appears in a repr, a traceback or a log line built from one
    policy_version: str
    counts: tuple[tuple[str, int], ...] = ()


class QueryRedactor(Protocol):
    version: str

    def redact(self, text: str) -> str:
        ...


class RegexRedactorV1:
    """The built-in policy. Its `version` identifies this exact rule set: edit a rule and the version must change."""

    version = REDACTION_VERSION

    def redact(self, text: str) -> str:
        return apply_rules(text)[0]


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_DEVANAGARI_DIGITS)


def apply_rules(text: str) -> tuple[str, Counter]:
    out, counts = _normalise(text), Counter()
    for name, pattern, token in _RULES:
        out, n = pattern.subn(token, out)
        if n:
            counts[name] += n
    return out, counts


def contains_sensitive(text: str) -> bool:
    """True if the built-in detector still finds something in `text` (placeholders themselves never match)."""
    _, counts = apply_rules(_PLACEHOLDER.sub("", text))
    return bool(counts)


class RedactionError(Exception):
    """The text could not be made safe to send; the caller must fail closed."""


def redact_query(text: str, redactor: QueryRedactor) -> Redacted:
    """Run `redactor`, then verify its output. Raises `RedactionError` for anything but a clean, non-empty result."""
    version = getattr(redactor, "version", None)
    if not isinstance(version, str) or not REDACTION_VERSION_RE.fullmatch(version):
        raise RedactionError("the redaction policy has no valid version")
    try:
        cleaned = redactor.redact(text)
    except Exception as exc:
        raise RedactionError(f"redactor raised {type(exc).__name__}") from None
    if not isinstance(cleaned, str):
        raise RedactionError("redactor returned a non-string")
    cleaned = " ".join(cleaned.split())
    if contains_sensitive(cleaned):
        raise RedactionError("detectable personal data survived redaction")
    if not any(ch.isalpha() for ch in _PLACEHOLDER.sub("", cleaned)):
        raise RedactionError("nothing but placeholders is left of the query")
    counts = tuple(sorted(apply_rules(text)[1].items())) if isinstance(redactor, RegexRedactorV1) else ()
    return Redacted(text=cleaned, policy_version=version, counts=counts)


# ── provider eligibility ──────────────────────────────────────────────────────────────────────────────────────────
class ProviderAuthorization(BaseModel):
    """An explicit, dated decision to let `persona_id` send (redacted) queries to `provider_id`."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    persona_id: StrictStr
    provider_id: StrictStr
    authorized_by: StrictStr
    authorized_at: datetime
    redaction_version: StrictStr

    @field_validator("persona_id")
    @classmethod
    def _persona(cls, value: str) -> str:
        if not PERSONA_ID_RE.fullmatch(value):
            raise ValueError("invalid persona id")
        return value

    @field_validator("provider_id")
    @classmethod
    def _provider(cls, value: str) -> str:
        if not re.fullmatch(PROVIDER_ID_RE, value):
            raise ValueError("invalid provider id")
        return value

    @field_validator("authorized_by")
    @classmethod
    def _by(cls, value: str) -> str:
        return validate_free_text(value, "authorized_by")

    @field_validator("authorized_at", mode="before")
    @classmethod
    def _at(cls, value: object) -> datetime:
        return parse_past_timestamp(value, "authorized_at")

    @field_validator("redaction_version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not REDACTION_VERSION_RE.fullmatch(value):
            raise ValueError("invalid redaction version")
        return value


def is_sensitive(persona_id: str, *, strict_tier: bool = False) -> bool:
    return strict_tier or persona_id in SENSITIVE_PERSONAS


def eligibility_issue(persona_id: str, provider: ProviderSpec, *, sensitive: bool,
                      eligibility: Mapping[str, frozenset[str]], authorizations: Sequence[ProviderAuthorization],
                      redaction_version: str) -> str | None:
    """None when the persona may use the provider, else the startup issue code. Default deny."""
    if provider.provider_id not in eligibility.get(persona_id, frozenset()):
        return "provider_not_eligible"
    if sensitive and provider.boundary == "third_party":
        matching = [a for a in authorizations if a.persona_id == persona_id and a.provider_id == provider.provider_id]
        if not matching:
            return "missing_privacy_authorization"
        if not any(a.redaction_version == redaction_version for a in matching):
            return "authorization_stale"
    return None


__all__ = [
    "REDACTION_VERSION", "SENSITIVE_PERSONAS", "ProviderAuthorization", "QueryRedactor", "Redacted", "RedactionError",
    "RegexRedactorV1", "apply_rules", "contains_sensitive", "eligibility_issue", "is_sensitive", "redact_query",
]
