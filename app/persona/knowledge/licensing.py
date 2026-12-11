"""The ingestion-eligibility policy for persona knowledge sources (M6.3).

`evaluate_source` is a deterministic, fail-closed function over a `SourceRecord`, its `ApprovalRecord`, the target
persona and an injected licence policy and clock. It returns an `EligibilityDecision`; the only outcome that admits a
source is `approved`, and it is reached only when *no* rule objects. Every problem is reported (in a fixed priority
order, the first being the headline), so a reviewer sees everything that blocks a source, not just the first thing.

What it is and is not:
  * It is a technical gate that keeps unreviewed, unknown-rights and wrong-persona material out of an ingestion
    manifest, and that lets a future ingestion tool refuse a source before embedding it.
  * It is NOT legal advice and does not establish legal compliance. It cannot tell whether a licence is genuine,
    whether a reviewer has authority, or whether an evidence reference exists. "Publicly accessible" is never a rights
    basis: a source needs a verified licence on the data owner's allow-list, or verified evidence of ownership or
    written permission, plus an unexpired approval.
  * It names no "good" licence. `LicencePolicy` is injected by the data owner and is empty by default, so with no
    policy supplied nothing is approvable. Choosing acceptable licences is not an engineering decision.

Approval is per persona: an approval names one persona and one namespace and is bound to one exact source version,
checksum and record digest. Nothing here lets an approval for one persona admit a source into another's corpus, and
Health additionally needs clinical review evidence and an explicit `permit_strict_tier` (off by default; the flag is on
the static bypass scan's list, so no runtime module may pass it).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Literal, Mapping

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError, field_validator, model_validator

from app.persona.knowledge.provenance import CORPUS_VERSION_RE, SOURCE_ID_RE, Provenance, validate_free_text
from app.persona.knowledge.source_record import (
    REQUIRED_USES, ApprovalRecord, SourceRecord, record_digest,
)
from app.persona.schema import PersonaConfig

Outcome = Literal[
    "approved",
    "invalid_record", "persona_scope_mismatch", "approval_mismatch", "rejected_by_reviewer", "pending_review",
    "expired_approval", "prohibited_usage", "prohibited_licence", "unknown_rights", "missing_license_evidence",
    "licence_not_allowed", "reviewer_role_insufficient", "attribution_unsatisfied", "clinical_review_missing",
    "health_not_permitted", "duplicate_identity",
]
# Headline order for a source with several problems: integrity and scope first, then the approval, then the rights.
PRIORITY: tuple[str, ...] = (
    "invalid_record", "persona_scope_mismatch", "approval_mismatch", "rejected_by_reviewer", "pending_review",
    "expired_approval", "prohibited_usage", "prohibited_licence", "unknown_rights", "missing_license_evidence",
    "licence_not_allowed", "reviewer_role_insufficient", "attribution_unsatisfied", "clinical_review_missing",
    "health_not_permitted", "duplicate_identity",
)
_RIGHTS_REVIEWERS = frozenset({"legal", "data_owner"})


def normalise_licence(value: str) -> str:
    return " ".join(value.casefold().split())


class LicencePolicy(BaseModel):
    """The data owner's licence allow- and deny-lists. Empty by default: nothing is allowed until someone decides."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: StrictStr
    allowed: frozenset[str] = frozenset()
    prohibited: frozenset[str] = frozenset()

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        return validate_free_text(value, "licence policy version")

    @field_validator("allowed", "prohibited")
    @classmethod
    def _names(cls, value: frozenset[str]) -> frozenset[str]:
        names = frozenset(normalise_licence(v) for v in value)
        if any(not n or not any(ch.isalnum() for ch in n) for n in names):
            raise ValueError("a licence name needs a letter or digit")
        return names

    @model_validator(mode="after")
    def _disjoint(self) -> "LicencePolicy":
        if self.allowed & self.prohibited:
            raise ValueError("a licence cannot be both allowed and prohibited")
        return self


@dataclass(frozen=True)
class EligibilityDecision:
    source_id: str
    persona_id: str
    outcome: Outcome
    reasons: tuple[Outcome, ...] = ()
    fields: tuple[str, ...] = ()       # for invalid_record: the names (never the values) of the offending fields

    @property
    def approved(self) -> bool:
        return self.outcome == "approved"


def _decision(source_id: str, persona_id: str, found: Iterable[str], fields: tuple[str, ...] = ()) -> EligibilityDecision:
    ordered = tuple(sorted(set(found), key=PRIORITY.index))
    if not ordered:
        return EligibilityDecision(source_id, persona_id, "approved")
    return EligibilityDecision(source_id, persona_id, ordered[0], ordered, fields)  # type: ignore[arg-type]


def target_namespace(persona: PersonaConfig) -> str | None:
    """The persona's one declared `<id>-vN` namespace, or None (no corpus declared, ambiguity, or a foreign name)."""
    names = [s.namespace for s in persona.knowledge_sources if s.kind == "namespace"]
    if len(names) != 1 or not isinstance(names[0], str) or not re.fullmatch(rf"{re.escape(persona.id)}-v\d+", names[0]):
        return None
    return names[0]


def _gated(persona: PersonaConfig) -> bool:
    return persona.safety_policy.tier == "strict" or persona.id == "health"


def evaluate_source(record: SourceRecord, approval: ApprovalRecord | None, *, persona: PersonaConfig,
                    policy: LicencePolicy, now: datetime, permit_strict_tier: bool = False) -> EligibilityDecision:
    return _judge(record, approval, persona, policy, now, permit_strict_tier)


def _judge(record: Any, approval: Any, persona: Any, policy: Any, now: Any, permit_strict_tier: Any) -> EligibilityDecision:
    source_id = record.source_id if isinstance(record, SourceRecord) else ""
    persona_id = persona.id if isinstance(persona, PersonaConfig) else ""
    try:
        found = _evaluate(record, approval, persona, policy, now, permit_strict_tier)
    except Exception:  # any surprise is a refusal, never an approval
        found = ["invalid_record"]
    return _decision(source_id, persona_id, found)


def _evaluate(record: Any, approval: Any, persona: Any, policy: Any, now: Any, permit_strict_tier: Any) -> list[str]:
    if (not isinstance(record, SourceRecord) or not (approval is None or isinstance(approval, ApprovalRecord))
            or not isinstance(persona, PersonaConfig) or not isinstance(policy, LicencePolicy)
            or not isinstance(now, datetime) or now.tzinfo is None or not isinstance(permit_strict_tier, bool)):
        return ["invalid_record"]
    try:   # a model built with model_construct()/model_copy(update=...) skipped validation: validate it again
        record = SourceRecord.model_validate(record.model_dump(mode="json"))
        approval = None if approval is None else ApprovalRecord.model_validate(approval.model_dump(mode="json"))
    except ValidationError:
        return ["invalid_record"]
    found: list[str] = []

    # ── ownership and scope: the source, its approval and the target persona must all name the same corpus
    namespace = target_namespace(persona)
    if namespace is None or record.persona_id != persona.id or record.namespace != namespace:
        found.append("persona_scope_mismatch")

    # ── the approval: one persona, one namespace, one exact version of one exact record
    if approval is None:
        found.append("pending_review")
    else:
        if (approval.persona_id != persona.id or approval.namespace != namespace
                or approval.persona_id != record.persona_id or approval.namespace != record.namespace):
            found.append("persona_scope_mismatch")
        if ((approval.source_id, approval.source_version, approval.content_sha256, approval.record_digest)
                != (record.source_id, record.source_version, record.content_sha256, record_digest(record))):
            found.append("approval_mismatch")
        if approval.decision in ("rejected", "revoked"):
            found.append("rejected_by_reviewer")
        elif approval.decision == "pending":
            found.append("pending_review")
        elif approval.reviewed_at > now:
            found.append("approval_mismatch")       # an approval dated after the moment of evaluation is not credible
        elif approval.expires_at is None or approval.expires_at <= now:
            found.append("expired_approval")

    # ── rights: what the source may be used for, and on what basis
    if record.prohibited_uses & REQUIRED_USES or not REQUIRED_USES <= record.permitted_uses:
        found.append("prohibited_usage")
    if record.rights_basis == "licence":
        if record.licence.state != "verified" or record.licence.value is None:
            found.append("unknown_rights")
        else:
            name = normalise_licence(record.licence.value)
            if name in policy.prohibited:
                found.append("prohibited_licence")
            elif name not in policy.allowed:
                found.append("licence_not_allowed")
    elif approval is not None and approval.reviewer_role not in _RIGHTS_REVIEWERS:
        found.append("reviewer_role_insufficient")   # ownership or permission is for the data owner or legal to attest
    if record.rights_evidence.state != "verified":
        found.append("missing_license_evidence")
    if record.attribution_required == "unknown":
        found.append("attribution_unsatisfied")

    # ── Health: strict governance, and never implied by any other approval
    if _gated(persona):
        if approval is None or approval.clinical_review is None:
            found.append("clinical_review_missing")
        if not permit_strict_tier:
            found.append("health_not_permitted")
    return found


def _field_names(exc: ValidationError, prefix: str) -> tuple[str, ...]:
    return tuple(sorted({prefix + ".".join(str(p) for p in err["loc"]) if err.get("loc") else prefix + "record"
                         for err in exc.errors()}))


def _parse(model: type[BaseModel], data: Any, prefix: str) -> tuple[Any, tuple[str, ...]]:
    if isinstance(data, model):
        return data, ()
    if not isinstance(data, Mapping):
        return None, (prefix + model.__name__,)
    try:
        return model.model_validate(dict(data)), ()
    except ValidationError as exc:
        return None, _field_names(exc, prefix)


def _safe_id(data: Any) -> str:
    candidate = data.get("source_id") if isinstance(data, Mapping) else getattr(data, "source_id", None)
    return candidate if isinstance(candidate, str) and SOURCE_ID_RE.fullmatch(candidate) else ""


def evaluate_mappings(record_data: Any, approval_data: Any, *, persona: PersonaConfig, policy: LicencePolicy,
                      now: datetime, permit_strict_tier: bool = False) -> EligibilityDecision:
    """As `evaluate_source`, from raw mappings (JSON, a manifest file). Missing or malformed data is `invalid_record`;
    only field names are reported, never values."""
    record, bad = _parse(SourceRecord, record_data, "")
    approval, bad_approval = (None, ()) if approval_data is None else _parse(ApprovalRecord, approval_data, "approval.")
    if record is None or bad_approval:
        pid = persona.id if isinstance(persona, PersonaConfig) else ""
        return _decision(_safe_id(record_data), pid, ["invalid_record"], bad + bad_approval)
    return _judge(record, approval, persona, policy, now, permit_strict_tier)


# ── the ingestion boundary: only approved sources get into an eligible corpus ─────────────────────────────────────
class NotEligible(Exception):
    """A source (or a chunk of it) is not covered by the eligible corpus."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class CorpusEntry:
    source_id: str
    source_version: str
    content_sha256: str
    approval_id: str
    expires_at: datetime
    licence_label: str
    reviewer: str
    reviewed_at: datetime
    attribution_required: bool
    attribution_text: str | None


_TOKEN = object()


class EligibleCorpus:
    """The set of approved sources for ONE persona and namespace at one corpus version. Only `build_eligible_corpus`
    can make one, so an ingestion tool that accepts only this type cannot be handed an unapproved source."""

    __slots__ = ("persona_id", "namespace", "corpus_version", "_entries")

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("EligibleCorpus cannot be subclassed")

    def __init__(self, token: object, persona_id: str, namespace: str, corpus_version: str,
                 entries: Iterable[CorpusEntry]) -> None:
        if token is not _TOKEN:
            raise TypeError("an EligibleCorpus can only be produced by build_eligible_corpus()")
        object.__setattr__(self, "persona_id", persona_id)
        object.__setattr__(self, "namespace", namespace)
        object.__setattr__(self, "corpus_version", corpus_version)
        object.__setattr__(self, "_entries", {e.source_id: e for e in sorted(entries, key=lambda e: e.source_id)})

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("an EligibleCorpus is immutable")

    @property
    def entries(self) -> tuple[CorpusEntry, ...]:
        return tuple(self._entries.values())

    def entry(self, source_id: str) -> CorpusEntry | None:
        return self._entries.get(source_id)

    def metadata_for(self, source_id: str) -> dict[str, Any]:
        """The provenance metadata an ingestion tool must attach to every chunk of this source."""
        entry = self._entries.get(source_id)
        if entry is None:
            raise NotEligible("unknown_source")
        meta: dict[str, Any] = {
            "persona": self.persona_id, "source_id": entry.source_id, "licence": entry.licence_label,
            "reviewed_by": entry.reviewer, "reviewed_at": entry.reviewed_at.isoformat(),
            "corpus_version": self.corpus_version, "source_version": entry.source_version,
            "approval_id": entry.approval_id, "source_sha256": entry.content_sha256,
            "attribution_required": entry.attribution_required,
        }
        if entry.attribution_text is not None:
            meta["attribution_text"] = entry.attribution_text
        return meta

    def require_ingestable(self, source_id: str, content_sha256: str, now: datetime) -> CorpusEntry:
        """For a future ingestion tool, before it embeds anything: the source must be in the corpus, the bytes it is
        about to embed must be the bytes that were approved, and the approval must not have lapsed."""
        entry = self._entries.get(source_id)
        if entry is None:
            raise NotEligible("unknown_source")
        if entry.content_sha256 != content_sha256:
            raise NotEligible("checksum_mismatch")
        if now.tzinfo is None or entry.expires_at <= now:
            raise NotEligible("approval_expired")
        return entry

    def check(self, provenance: Provenance, now: datetime) -> str | None:
        """None if a retrieved chunk's provenance is exactly what this corpus approved, else the reason it is not."""
        if provenance.persona != self.persona_id:
            return "persona_mismatch"
        entry = self._entries.get(provenance.source_id)
        if entry is None:
            return "unknown_source"
        if provenance.source_version != entry.source_version:
            return "version_mismatch"
        if provenance.source_sha256 != entry.content_sha256:
            return "checksum_mismatch"
        if provenance.approval_id != entry.approval_id:
            return "approval_mismatch"
        if provenance.corpus_version != self.corpus_version:
            return "corpus_version_mismatch"
        if (provenance.licence, provenance.reviewed_by, provenance.reviewed_at) != (
                entry.licence_label, entry.reviewer, entry.reviewed_at):
            return "review_mismatch"
        if (provenance.attribution_required, provenance.attribution_text) != (
                entry.attribution_required, entry.attribution_text):
            return "attribution_mismatch"
        if now.tzinfo is None or entry.expires_at <= now:
            return "approval_expired"
        return None


@dataclass(frozen=True)
class CorpusBuild:
    corpus: EligibleCorpus
    decisions: tuple[EligibilityDecision, ...]

    @property
    def rejected(self) -> tuple[EligibilityDecision, ...]:
        return tuple(d for d in self.decisions if not d.approved)


def build_eligible_corpus(persona: PersonaConfig, candidates: Iterable[tuple[Any, Any]], *, policy: LicencePolicy,
                          corpus_version: str, now: datetime, permit_strict_tier: bool = False) -> CorpusBuild:
    """Evaluate every `(source, approval)` candidate for `persona` and keep only the approved ones. A source id or a
    checksum that appears more than once is ambiguous and is refused in every copy, never resolved by picking one."""
    if not isinstance(persona, PersonaConfig) or target_namespace(persona) is None:
        raise ValueError("the persona declares no single '<id>-vN' namespace to build a corpus for")
    if not isinstance(corpus_version, str) or not CORPUS_VERSION_RE.fullmatch(corpus_version):
        raise ValueError("corpus_version must be MAJOR.MINOR.PATCH")
    parsed = []
    for record_like, approval_like in candidates:
        record, bad = _parse(SourceRecord, record_like, "")
        approval, bad_approval = (None, ()) if approval_like is None else _parse(ApprovalRecord, approval_like, "approval.")
        parsed.append((record, approval, bad, bad_approval, record_like))
    ids = Counter(r.source_id for r, *_ in parsed if r is not None)
    hashes = Counter(r.content_sha256 for r, *_ in parsed if r is not None)

    decisions: list[EligibilityDecision] = []
    entries: list[CorpusEntry] = []
    for record, approval, bad, bad_approval, record_like in parsed:
        if record is None or bad_approval:
            decisions.append(_decision(_safe_id(record_like), persona.id, ["invalid_record"], bad + bad_approval))
            continue
        decision = _judge(record, approval, persona, policy, now, permit_strict_tier)
        if ids[record.source_id] > 1 or hashes[record.content_sha256] > 1:
            decision = _decision(record.source_id, persona.id, [*decision.reasons, "duplicate_identity"])
        decisions.append(decision)
        if decision.approved and approval is not None:
            entries.append(CorpusEntry(
                source_id=record.source_id, source_version=record.source_version, content_sha256=record.content_sha256,
                approval_id=approval.approval_id, expires_at=approval.expires_at,  # type: ignore[arg-type]
                licence_label=record.licence.value if record.licence.value is not None else record.rights_basis,
                reviewer=approval.reviewer, reviewed_at=approval.reviewed_at,
                attribution_required=record.attribution_required == "yes", attribution_text=record.attribution_text))
    corpus = EligibleCorpus(_TOKEN, persona.id, target_namespace(persona), corpus_version, entries)  # type: ignore[arg-type]
    return CorpusBuild(corpus, tuple(decisions))


__all__ = [
    "CorpusBuild", "CorpusEntry", "EligibilityDecision", "EligibleCorpus", "LicencePolicy", "NotEligible", "Outcome",
    "PRIORITY", "build_eligible_corpus", "evaluate_mappings", "evaluate_source", "normalise_licence",
    "target_namespace",
]
