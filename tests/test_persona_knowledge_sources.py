"""M6.3: the source provenance record, the approval record and their integrity binding. Shape and consistency only:
nothing here can show that a licence is real or a reviewer has authority, and the tests do not pretend otherwise."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.persona.knowledge.source_record import (
    NOT_APPLICABLE, UNKNOWN, ApprovalRecord, Claim, SourceRecord, record_digest, unverified, verified,
)
from tests.persona_knowledge_source_helpers import approval, clinical, record, sha


# ══ claims: unknown, missing, not applicable and verified are four different things ═════════════════════════════════
@pytest.mark.parametrize("state", ["verified", "unverified"])
def test_a_claim_that_asserts_a_value_must_carry_one(state):
    with pytest.raises(ValidationError):
        Claim(state=state)
    assert Claim(state=state, value="Some Publisher").value == "Some Publisher"


@pytest.mark.parametrize("state", ["unknown", "not_applicable"])
def test_a_claim_that_asserts_nothing_must_not_carry_a_value(state):
    with pytest.raises(ValidationError):
        Claim(state=state, value="a made-up value")
    assert Claim(state=state).value is None


@pytest.mark.parametrize("bad", ["", " ", "tbd", "N/A", "unknown", "none", "pending", "x", "\x00bad", "----"])
def test_a_placeholder_is_not_a_value(bad):
    with pytest.raises(ValidationError):
        Claim(state="verified", value=bad)


def test_the_four_states_stay_distinct_and_an_absent_field_is_a_parse_failure():
    assert len({verified("Acme").state, unverified("Acme").state, UNKNOWN.state, NOT_APPLICABLE.state}) == 4
    data = record().model_dump(mode="json")
    del data["creator"]                                           # missing is not the same as unknown
    with pytest.raises(ValidationError):
        SourceRecord.model_validate(data)
    with pytest.raises(ValidationError):
        Claim(state="maybe")


# ══ the source record ═════════════════════════════════════════════════
def test_a_well_formed_record_parses_and_holds_only_document_facts():
    rec = record()
    assert rec.persona_id == "career" and rec.namespace == "career-v1" and rec.licence.state == "verified"
    assert not {"user_id", "email", "name", "session", "query", "conversation"} & set(SourceRecord.model_fields)


@pytest.mark.parametrize("extra", ["user_id", "email", "session_id", "message"])
def test_a_record_cannot_carry_user_data(extra):
    data = record().model_dump(mode="json") | {extra: "anything"}
    with pytest.raises(ValidationError):
        SourceRecord.model_validate(data)


@pytest.mark.parametrize("over", [
    {"source_id": "x"}, {"source_id": "has space"}, {"source_id": "tbd"}, {"persona_id": "Career"},
    {"namespace": "career"}, {"namespace": "love-v1"}, {"namespace": "career-v1\n"}, {"namespace": "career_v1"},
    {"content_sha256": "abc"}, {"content_sha256": sha("x").upper()}, {"content_sha256": sha("x")[:-1]},
    {"source_version": ""}, {"source_version": "v 1"}, {"acquired_on": "yesterday"}, {"acquired_on": "2999-01-01"},
    {"acquired_on": "2026-13-40"}, {"acquired_on": 20260110}, {"title": "tbd"}, {"title": ""},
    {"source_type": "podcast"}, {"rights_basis": "found-it-online"},
])
def test_malformed_identity_and_integrity_fields_are_rejected(over):
    with pytest.raises(ValidationError):
        record(**over)


@pytest.mark.parametrize("origin", ["http://example.org/x", "https://user:pw@example.org/x", "ftp://example.org/x",
                                    "javascript:alert(1)", "https://example.org/a b", "example.org/x", "https://",
                                    "repo:", "file:///etc/passwd"])
def test_an_origin_must_be_an_https_url_without_credentials_or_a_repo_reference(origin):
    with pytest.raises(ValidationError):
        record(origin=verified(origin))


@pytest.mark.parametrize("origin", ["https://example.org/doc", "https://example.org:8443/a/b?c=d", "repo:tredev/docs/career.md"])
def test_valid_origins_are_accepted(origin):
    assert record(origin=verified(origin)).origin.value == origin


@pytest.mark.parametrize("field,value", [
    ("published_on", "2999-01-01"), ("published_on", "last spring"), ("language", "English"), ("language", "ee-"),
    ("language", "en_US"), ("language", "123"),
])
def test_dates_and_language_tags_are_validated_when_a_value_is_given(field, value):
    with pytest.raises(ValidationError):
        record(**{field: verified(value)})


def test_unknown_dates_origin_and_language_are_acceptable_in_a_record():
    rec = record(published_on=UNKNOWN, origin=UNKNOWN, language=UNKNOWN, creator=UNKNOWN)
    assert rec.published_on.state == "unknown"          # the *evaluator* decides whether that matters


def test_uses_cannot_be_both_permitted_and_prohibited():
    with pytest.raises(ValidationError):
        record(permitted_uses=frozenset({"store", "embed", "retrieve"}), prohibited_uses=frozenset({"embed"}))
    with pytest.raises(ValidationError):
        record(permitted_uses=frozenset({"teleport"}))


def test_rights_basis_and_licence_claim_must_agree():
    with pytest.raises(ValidationError):
        record(rights_basis="licence", licence=NOT_APPLICABLE)
    with pytest.raises(ValidationError):
        record(rights_basis="owned_by_operator", licence=verified("Test-Licence-1.0"))
    assert record(rights_basis="owned_by_operator", licence=NOT_APPLICABLE).licence.state == "not_applicable"


def test_a_licence_name_too_long_to_store_with_every_chunk_is_rejected():
    with pytest.raises(ValidationError):
        record(licence=verified("L" * 81))


@pytest.mark.parametrize("over,ok", [
    (dict(attribution_required="yes", attribution_text="(c) Test Author, Test-Licence-1.0"), True),
    (dict(attribution_required="yes", attribution_text=None), False),
    (dict(attribution_required="no", attribution_text="stray text"), False),
    (dict(attribution_required="unknown", attribution_text=None), True),
    (dict(attribution_required="unknown", attribution_text="stray"), False),
    (dict(attribution_required="maybe"), False),
    (dict(attribution_required="yes", attribution_text="tbd"), False),
])
def test_attribution_text_is_present_exactly_when_attribution_is_required(over, ok):
    if ok:
        record(**over)
    else:
        with pytest.raises(ValidationError):
            record(**over)


# ══ the digest: what an approval is bound to ══════════════════════════
def test_the_digest_is_stable_and_independent_of_set_order():
    a = record(permitted_uses=frozenset({"store", "embed", "retrieve", "quote"}))
    b = record(permitted_uses=frozenset({"quote", "retrieve", "embed", "store"}))
    assert record_digest(a) == record_digest(b) == record_digest(a)
    assert len(record_digest(a)) == 64


@pytest.mark.parametrize("over", [
    {"title": "A different title"}, {"source_version": "2.0"}, {"content_sha256": sha("other")},
    {"licence": verified("Other-Licence-2")}, {"licence": unverified("Test-Licence-1.0")},
    {"permitted_uses": frozenset({"store", "embed", "retrieve", "redistribute"})},
    {"prohibited_uses": frozenset({"quote"})}, {"attribution_required": "unknown"}, {"origin": UNKNOWN},
    {"rights_evidence": unverified("test-evidence-ref-1")}, {"namespace": "career-v2"},
])
def test_changing_any_field_changes_the_digest(over):
    assert record_digest(record(**over)) != record_digest(record())


# ══ the approval record ═══════════════════════════════════════════════
def test_a_valid_approval_parses():
    ap = approval(record())
    assert ap.decision == "approved" and ap.expires_at > ap.reviewed_at and ap.persona_id == "career"


@pytest.mark.parametrize("over", [
    {"reviewer": ""}, {"reviewer": "tbd"}, {"reviewer": "x"}, {"reviewer": "N/A"}, {"reviewer": "\n"},
    {"reviewer_role": "intern"}, {"decision": "maybe"}, {"approval_id": "a"}, {"approval_id": "has space"},
    {"record_digest": "nothex"}, {"content_sha256": "short"}, {"namespace": "love-v1"}, {"persona_id": "Career"},
])
def test_an_approval_needs_a_real_reviewer_and_well_formed_identifiers(over):
    with pytest.raises(ValidationError):
        approval(record(), **over)


@pytest.mark.parametrize("over", [
    {"reviewed_at": "not-a-date"}, {"reviewed_at": "2026-13-45"}, {"reviewed_at": 1767225600},
    {"reviewed_at": "2999-01-01"}, {"reviewed_at": None}, {"expires_at": "soon"}, {"expires_at": 1893456000},
    {"expires_at": "2026-02-01"},                                   # not after it was given
    {"expires_at": "2025-01-01"},                                   # before it was given
    {"expires_at": "2030-01-01"},                                   # longer than the maximum validity
    {"expires_at": None},                                           # an approval must expire
])
def test_invalid_approval_timestamps_are_rejected(over):
    with pytest.raises(ValidationError):
        approval(record(), **over)


@pytest.mark.parametrize("decision", ["pending", "rejected", "revoked"])
def test_only_an_approved_decision_must_carry_an_expiry(decision):
    ap = approval(record(), decision=decision, expires_at=None)
    assert ap.decision == decision and ap.expires_at is None


def test_clinical_review_evidence_needs_a_reviewer_an_evidence_reference_and_a_past_date():
    ap = approval(record("health"), clinical_review=clinical())
    assert ap.clinical_review.evidence_ref == "clinical-review-ref-1"
    for bad in ({"reviewer": "tbd"}, {"evidence_ref": ""}, {"reviewed_at": "2999-01-01"}, {"reviewed_at": "never"}):
        with pytest.raises(ValidationError):
            clinical(**bad)


def test_an_approval_is_immutable_and_rejects_unknown_fields():
    ap = approval(record())
    with pytest.raises(ValidationError):
        ap.decision = "pending"
    with pytest.raises(ValidationError):
        ApprovalRecord.model_validate(ap.model_dump(mode="json") | {"approved_for_everyone": True})
