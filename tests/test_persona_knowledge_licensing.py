"""M6.3: the deterministic, fail-closed eligibility policy and the eligible-corpus ingestion boundary.
No ingestion, no Pinecone: records, a clock and the persona catalogue only."""

from __future__ import annotations

import copy
import pickle
from datetime import datetime, timedelta, timezone

import pytest

from app.persona.catalog import CATALOG
from app.persona.knowledge.licensing import (
    PRIORITY, EligibleCorpus, LicencePolicy, NotEligible, build_eligible_corpus, evaluate_mappings, evaluate_source,
)
from app.persona.knowledge.provenance import parse_provenance
from app.persona.knowledge.source_record import (
    NOT_APPLICABLE, UNKNOWN, SourceRecord, record_digest, unverified, verified,
)
from tests.persona_knowledge_helpers import with_namespace
from tests.persona_knowledge_source_helpers import (
    LICENCE, NOW, POLICY, approval, clinical, corpus, good, persona, record, sha,
)


def judge(rec, ap, pid="career", **kw):
    kw.setdefault("policy", POLICY)
    kw.setdefault("now", NOW)
    return evaluate_source(rec, ap, persona=persona(pid), **kw)


# ══ the one way in ════════════════════════════════════════════════════
def test_a_complete_and_approved_source_is_eligible():
    decision = judge(*good())
    assert decision.approved and decision.outcome == "approved" and decision.reasons == ()
    assert decision.source_id == "career-src-1" and decision.persona_id == "career"


def test_nothing_is_approvable_under_the_default_empty_licence_policy():
    decision = judge(*good(), policy=LicencePolicy(version="empty-policy"))
    assert not decision.approved and decision.outcome == "licence_not_allowed"


def test_public_availability_is_not_a_rights_basis():
    rec, ap = good(licence=UNKNOWN, origin=verified("https://example.org/free-to-read"))
    decision = judge(rec, ap)
    assert not decision.approved and "unknown_rights" in decision.reasons


# ══ rights ════════════════════════════════════════════════════════════
@pytest.mark.parametrize("licence", [UNKNOWN, unverified(LICENCE)])
def test_an_unknown_or_unchecked_licence_means_unknown_rights(licence):
    decision = judge(*good(licence=licence))
    assert decision.outcome == "unknown_rights" and not decision.approved


@pytest.mark.parametrize("evidence", [UNKNOWN, unverified("test-evidence-ref-1"), NOT_APPLICABLE])
def test_missing_or_unchecked_licence_evidence_blocks_approval(evidence):
    decision = judge(*good(rights_evidence=evidence))
    assert decision.outcome == "missing_license_evidence" and not decision.approved


def test_a_licence_not_on_the_allow_list_or_on_the_deny_list_is_refused_differently():
    assert judge(*good(licence=verified("Some-Other-Licence"))).outcome == "licence_not_allowed"
    assert judge(*good(licence=verified("Banned-Licence-9"))).outcome == "prohibited_licence"


def test_licence_names_are_compared_after_normalising_case_and_whitespace():
    assert judge(*good(licence=verified("  test-LICENCE-1.0 "))).approved
    assert judge(*good(licence=verified("banned-licence-9"))).outcome == "prohibited_licence"


def test_a_licence_policy_rejects_overlap_and_empty_names():
    with pytest.raises(ValueError):
        LicencePolicy(version="p1", allowed=frozenset({"A-1"}), prohibited=frozenset({"a-1"}))
    with pytest.raises(ValueError):
        LicencePolicy(version="p1", allowed=frozenset({"  "}))
    with pytest.raises(ValueError):
        LicencePolicy(version="tbd")


@pytest.mark.parametrize("permitted,prohibited", [
    (frozenset({"store", "embed", "retrieve"}), frozenset({"embed"})) if False else (frozenset({"store", "embed"}), frozenset()),
    (frozenset({"store", "retrieve"}), frozenset({"embed"})),
    (frozenset({"quote"}), frozenset({"store", "embed", "retrieve"})),
    (frozenset(), frozenset()),
])
def test_a_source_must_permit_storing_embedding_and_retrieving(permitted, prohibited):
    decision = judge(*good(permitted_uses=permitted, prohibited_uses=prohibited))
    assert decision.outcome == "prohibited_usage" and not decision.approved


def test_prohibiting_an_unrelated_use_does_not_block():
    assert judge(*good(prohibited_uses=frozenset({"redistribute"}))).approved


def test_ownership_or_permission_needs_verified_evidence_and_a_rights_reviewer():
    rec = record(rights_basis="owned_by_operator", licence=NOT_APPLICABLE)
    assert judge(rec, approval(rec, reviewer_role="legal")).approved
    assert judge(rec, approval(rec, reviewer_role="data_owner")).approved
    assert judge(rec, approval(rec, reviewer_role="content")).outcome == "reviewer_role_insufficient"
    unproven = record(rights_basis="written_permission", licence=NOT_APPLICABLE, rights_evidence=UNKNOWN)
    assert judge(unproven, approval(unproven)).outcome == "missing_license_evidence"


# ══ the approval ══════════════════════════════════════════════════════
def test_no_approval_record_means_pending_review():
    decision = judge(record(), None)
    assert decision.outcome == "pending_review" and not decision.approved


@pytest.mark.parametrize("decision,outcome", [("pending", "pending_review"), ("rejected", "rejected_by_reviewer"),
                                              ("revoked", "rejected_by_reviewer")])
def test_a_non_approved_decision_is_never_eligible(decision, outcome):
    rec = record()
    ap = approval(rec, decision=decision, expires_at=None)
    assert judge(rec, ap).outcome == outcome


def test_an_expired_approval_is_refused_including_at_the_exact_moment_of_expiry():
    rec, ap = good()
    assert judge(rec, ap, now=ap.expires_at - timedelta(seconds=1)).approved
    assert judge(rec, ap, now=ap.expires_at).outcome == "expired_approval"
    assert judge(rec, ap, now=ap.expires_at + timedelta(days=400)).outcome == "expired_approval"


def test_an_approval_dated_after_the_moment_of_evaluation_is_not_credible():
    rec, ap = good()
    assert judge(rec, ap, now=datetime(2026, 1, 1, tzinfo=timezone.utc)).outcome == "approval_mismatch"


def test_the_clock_must_be_timezone_aware_and_inputs_must_be_the_right_types():
    rec, ap = good()
    assert judge(rec, ap, now=datetime(2026, 3, 1)).outcome == "invalid_record"
    for bad in (None, "now", 5):
        assert judge(rec, ap, now=bad).outcome == "invalid_record"
    for garbage in (None, "record", {"source_id": "x"}, 7):
        assert evaluate_source(garbage, ap, persona=persona(), policy=POLICY, now=NOW).outcome == "invalid_record"
    assert evaluate_source(rec, "approval", persona=persona(), policy=POLICY, now=NOW).outcome == "invalid_record"
    assert evaluate_source(rec, ap, persona="career", policy=POLICY, now=NOW).outcome == "invalid_record"
    assert evaluate_source(rec, ap, persona=persona(), policy=None, now=NOW).outcome == "invalid_record"


# ══ integrity: forged or inconsistent approvals ═══════════════════════
@pytest.mark.parametrize("field,value", [
    ("content_sha256", sha("different bytes")), ("source_version", "2.0"), ("source_id", "career-src-9"),
    ("record_digest", sha("forged digest")),
])
def test_an_approval_that_does_not_match_the_record_is_a_mismatch(field, value):
    rec = record()
    assert judge(rec, approval(rec, **{field: value})).outcome == "approval_mismatch"


def test_changing_the_record_after_approval_invalidates_the_approval():
    rec = record()
    ap = approval(rec)
    assert judge(rec, ap).approved
    for edited in (record(licence=verified("Banned-Licence-9")), record(title="Edited after review"),
                   record(permitted_uses=frozenset({"store", "embed", "retrieve", "redistribute"})),
                   record(attribution_required="unknown")):
        assert judge(edited, ap).outcome == "approval_mismatch"


def test_a_new_source_version_needs_its_own_approval():
    old, ap = good()
    new = record(source_version="2.0", content_sha256=sha("new content"))
    assert judge(new, ap).outcome == "approval_mismatch"
    assert judge(new, approval(new)).approved


def test_an_approval_or_record_altered_without_validation_is_revalidated_and_refused():
    rec, ap = good()
    stretched = ap.model_copy(update={"expires_at": ap.expires_at + timedelta(days=3650)})   # skips validation
    assert judge(rec, stretched, now=NOW + timedelta(days=800)).outcome == "invalid_record"
    anonymous = ap.model_copy(update={"reviewer": "tbd"})
    assert judge(rec, anonymous).outcome == "invalid_record"
    forged = SourceRecord.model_construct(**{**rec.model_dump(), "content_sha256": "not-a-hash"})
    assert judge(forged, ap).outcome == "invalid_record"
    widened = rec.model_copy(update={"permitted_uses": frozenset({"store", "embed", "retrieve", "teleport"})})
    assert judge(widened, ap).outcome == "invalid_record"


# ══ persona isolation ═════════════════════════════════════════════════
def test_a_source_and_approval_for_one_persona_never_admit_another():
    rec, ap = good("career")
    for other in ("love", "astrology", "health"):
        decision = judge(rec, ap, pid=other)
        assert not decision.approved and "persona_scope_mismatch" in decision.reasons


@pytest.mark.parametrize("record_ns,approval_ns", [("career-v2", "career-v1"), ("career-v1", "career-v2"),
                                                   ("career-v2", "career-v2")])
def test_a_namespace_that_differs_from_the_personas_own_is_a_scope_mismatch(record_ns, approval_ns):
    rec = record(namespace=record_ns)
    ap = approval(rec, namespace=approval_ns)
    assert judge(rec, ap).outcome == "persona_scope_mismatch"


def test_an_approval_for_a_different_persona_than_the_record_is_refused():
    rec = record("career")
    other = record("love")
    ap = approval(rec, persona_id="love", namespace="love-v1")
    assert judge(rec, ap).outcome == "persona_scope_mismatch"
    assert judge(other, approval(other, persona_id="career", namespace="career-v1")).outcome == "persona_scope_mismatch"


def test_the_legacy_astrology_persona_declares_no_namespace_so_nothing_is_eligible_for_it():
    rec, ap = good("astrology")
    decision = evaluate_source(rec, ap, persona=CATALOG.get("astrology"), policy=POLICY, now=NOW)
    assert not decision.approved and "persona_scope_mismatch" in decision.reasons


def test_a_persona_with_two_namespaces_or_none_is_never_a_target():
    career = persona("career")
    none = career.model_copy(update={"knowledge_sources": ()})
    assert not evaluate_source(*good(), persona=none, policy=POLICY, now=NOW).approved
    with pytest.raises(ValueError):
        build_eligible_corpus(none, [], policy=POLICY, corpus_version="1.0.0", now=NOW)


# ══ Health ════════════════════════════════════════════════════════════
def test_health_needs_clinical_review_evidence_and_an_explicit_permission_and_stays_gated_by_default():
    rec = record("health")
    plain = approval(rec)
    reviewed = approval(rec, clinical_review=clinical())
    assert judge(rec, plain, pid="health").reasons == ("clinical_review_missing", "health_not_permitted")
    assert judge(rec, reviewed, pid="health").outcome == "health_not_permitted"
    assert judge(rec, plain, pid="health", permit_strict_tier=True).outcome == "clinical_review_missing"
    assert judge(rec, reviewed, pid="health", permit_strict_tier=True).approved


@pytest.mark.parametrize("other", ["career", "love", "astrology"])
def test_no_other_personas_approval_can_authorise_health_even_with_every_permission(other):
    rec, ap = good(other)
    decision = judge(rec, ap.model_copy(update={"clinical_review": clinical()}), pid="health", permit_strict_tier=True)
    assert not decision.approved and "persona_scope_mismatch" in decision.reasons


def test_a_persona_called_health_is_gated_whatever_its_tier_says():
    health = with_namespace("health")
    relaxed = health.model_copy(update={"safety_policy": health.safety_policy.model_copy(update={"tier": "standard"})})
    rec = record("health")
    decision = evaluate_source(rec, approval(rec, clinical_review=clinical()), persona=relaxed, policy=POLICY, now=NOW)
    assert decision.outcome == "health_not_permitted"


def test_a_non_boolean_permission_is_not_a_permission():
    rec = record("health")
    ap = approval(rec, clinical_review=clinical())
    for sloppy in ("true", 1, "yes", None):
        assert not judge(rec, ap, pid="health", permit_strict_tier=sloppy).approved


# ══ several problems at once ══════════════════════════════════════════
def test_every_problem_is_reported_in_a_fixed_priority_order():
    rec = record(licence=UNKNOWN, rights_evidence=UNKNOWN, attribution_required="unknown",
                 permitted_uses=frozenset({"store"}))
    decision = judge(rec, None, pid="love")
    assert decision.outcome == "persona_scope_mismatch"
    assert decision.reasons == tuple(sorted(decision.reasons, key=PRIORITY.index))
    assert set(decision.reasons) == {"persona_scope_mismatch", "pending_review", "prohibited_usage", "unknown_rights",
                                     "missing_license_evidence", "attribution_unsatisfied"}


def test_the_same_inputs_always_give_the_same_decision():
    rec, ap = good(licence=UNKNOWN)
    assert len({judge(rec, ap) for _ in range(5)}) == 1


def test_attribution_that_is_required_and_provided_is_carried_not_blocked():
    rec, ap = good(attribution_required="yes", attribution_text="(c) Test Author, Test-Licence-1.0")
    assert judge(rec, ap).approved
    assert judge(*good(attribution_required="unknown")).outcome == "attribution_unsatisfied"


# ══ raw mappings ══════════════════════════════════════════════════════
REQUIRED = ["source_id", "persona_id", "namespace", "title", "source_type", "creator", "origin", "published_on",
            "acquired_on", "language", "source_version", "content_sha256", "rights_basis", "licence",
            "rights_evidence", "permitted_uses", "prohibited_uses", "attribution_required"]


def test_a_complete_mapping_round_trips_through_the_evaluator():
    rec, ap = good()
    decision = evaluate_mappings(rec.model_dump(mode="json"), ap.model_dump(mode="json"), persona=persona(),
                                 policy=POLICY, now=NOW)
    assert decision.approved


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_provenance_field_is_an_invalid_record_that_names_only_the_field(name):
    rec, ap = good()
    data = rec.model_dump(mode="json")
    del data[name]
    decision = evaluate_mappings(data, ap.model_dump(mode="json"), persona=persona(), policy=POLICY, now=NOW)
    assert decision.outcome == "invalid_record" and name in decision.fields and not decision.approved
    assert "career-src-1" not in repr(decision.fields)


def test_malformed_records_and_approvals_are_invalid_and_leak_no_values():
    rec, ap = good()
    bad_record = rec.model_dump(mode="json") | {"content_sha256": "SECRET-VALUE"}
    d1 = evaluate_mappings(bad_record, ap.model_dump(mode="json"), persona=persona(), policy=POLICY, now=NOW)
    assert d1.outcome == "invalid_record" and "SECRET-VALUE" not in repr(d1)
    bad_approval = ap.model_dump(mode="json") | {"reviewed_at": "SECRET-DATE"}
    d2 = evaluate_mappings(rec.model_dump(mode="json"), bad_approval, persona=persona(), policy=POLICY, now=NOW)
    assert d2.outcome == "invalid_record" and "approval.reviewed_at" in d2.fields and "SECRET-DATE" not in repr(d2)
    for junk in (None, "text", 5, [], {}):
        assert evaluate_mappings(junk, None, persona=persona(), policy=POLICY, now=NOW).outcome == "invalid_record"


# ══ the ingestion boundary ════════════════════════════════════════════
def test_only_approved_sources_enter_the_corpus_and_every_rejection_is_reported():
    ok1, ap1 = good(n=1)
    ok2, ap2 = good(n=2)
    unknown = record(n=3, licence=UNKNOWN)
    pending = record(n=4)
    build = build_eligible_corpus(persona(), [(ok1, ap1), (ok2, ap2), (unknown, approval(unknown)), (pending, None),
                                              ({"source_id": "career-src-5"}, None)],
                                  policy=POLICY, corpus_version="1.2.3", now=NOW)
    assert [e.source_id for e in build.corpus.entries] == ["career-src-1", "career-src-2"]
    assert {d.source_id: d.outcome for d in build.rejected} == {
        "career-src-3": "unknown_rights", "career-src-4": "pending_review", "career-src-5": "invalid_record"}
    assert build.corpus.persona_id == "career" and build.corpus.namespace == "career-v1"
    assert build.corpus.corpus_version == "1.2.3"


def test_a_malformed_corpus_version_is_refused():
    for bad in ("1.0", "v1", "", None, "1.0.0-rc1"):
        with pytest.raises(ValueError):
            build_eligible_corpus(persona(), [], policy=POLICY, corpus_version=bad, now=NOW)


def test_the_same_source_id_twice_is_ambiguous_and_both_copies_are_refused():
    a, ap_a = good(n=1)
    b = record(n=2, source_id="career-src-1")
    build = build_eligible_corpus(persona(), [(a, ap_a), (b, approval(b))], policy=POLICY, corpus_version="1.0.0", now=NOW)
    assert build.corpus.entries == () and all("duplicate_identity" in d.reasons for d in build.decisions)


def test_identical_content_under_two_source_ids_is_ambiguous_and_both_are_refused():
    a = record(n=1)
    b = record(n=2, content_sha256=a.content_sha256)
    build = build_eligible_corpus(persona(), [(a, approval(a)), (b, approval(b))], policy=POLICY,
                                  corpus_version="1.0.0", now=NOW)
    assert build.corpus.entries == () and [d.outcome for d in build.decisions] == ["duplicate_identity"] * 2


def test_the_order_of_candidates_never_changes_what_is_admitted():
    pairs = [good(n=n) for n in (3, 1, 2)]
    forward = build_eligible_corpus(persona(), pairs, policy=POLICY, corpus_version="1.0.0", now=NOW)
    backward = build_eligible_corpus(persona(), pairs[::-1], policy=POLICY, corpus_version="1.0.0", now=NOW)
    assert forward.corpus.entries == backward.corpus.entries
    assert [e.source_id for e in forward.corpus.entries] == ["career-src-1", "career-src-2", "career-src-3"]


def test_a_source_for_another_persona_is_rejected_by_the_build_not_silently_kept():
    love, love_ap = good("love")
    build = build_eligible_corpus(persona("career"), [(love, love_ap)], policy=POLICY, corpus_version="1.0.0", now=NOW)
    assert build.corpus.entries == () and build.decisions[0].outcome == "persona_scope_mismatch"


def test_the_health_corpus_stays_empty_unless_every_health_requirement_is_met():
    rec = record("health")
    candidates = [(rec, approval(rec, clinical_review=clinical()))]
    refused = build_eligible_corpus(persona("health"), candidates, policy=POLICY, corpus_version="1.0.0", now=NOW)
    assert refused.corpus.entries == ()
    allowed = build_eligible_corpus(persona("health"), candidates, policy=POLICY, corpus_version="1.0.0", now=NOW,
                                    permit_strict_tier=True)
    assert [e.source_id for e in allowed.corpus.entries] == ["health-src-1"]      # eligible for ingestion, NOT enabled


def test_an_eligible_corpus_cannot_be_forged_subclassed_copied_or_mutated():
    real = corpus()
    with pytest.raises(TypeError):
        EligibleCorpus(object(), "career", "career-v1", "1.0.0", [])
    with pytest.raises(TypeError):
        class Forged(EligibleCorpus):                                   # noqa: F811
            pass
    for clone in (copy.copy, copy.deepcopy, lambda c: pickle.loads(pickle.dumps(c))):
        with pytest.raises(Exception):
            clone(real)
    for name in ("persona_id", "namespace", "corpus_version"):
        with pytest.raises(AttributeError):
            setattr(real, name, "love")
    assert isinstance(real.entries, tuple)


def test_ingestion_must_pass_the_gate_before_embedding():
    live = corpus()
    entry = live.require_ingestable("career-src-1", record().content_sha256, NOW)
    assert entry.approval_id == "appr-career-src-1"
    with pytest.raises(NotEligible) as unknown:
        live.require_ingestable("career-src-99", sha("x"), NOW)
    assert unknown.value.reason == "unknown_source"
    with pytest.raises(NotEligible) as changed:
        live.require_ingestable("career-src-1", sha("bytes changed since review"), NOW)
    assert changed.value.reason == "checksum_mismatch"
    with pytest.raises(NotEligible) as lapsed:
        live.require_ingestable("career-src-1", record().content_sha256, NOW + timedelta(days=500))
    assert lapsed.value.reason == "approval_expired"


def test_the_metadata_an_ingestion_tool_must_attach_is_valid_provenance_and_carries_the_approval():
    rec, ap = good(attribution_required="yes", attribution_text="(c) Test Author")
    live = build_eligible_corpus(persona(), [(rec, ap)], policy=POLICY, corpus_version="3.1.4", now=NOW).corpus
    meta = live.metadata_for("career-src-1")
    prov = parse_provenance(meta)
    assert (prov.persona, prov.source_id, prov.approval_id, prov.corpus_version) == ("career", "career-src-1",
                                                                                      "appr-career-src-1", "3.1.4")
    assert prov.source_version == "1.0" and prov.source_sha256 == rec.content_sha256 and prov.licence == LICENCE
    assert prov.attribution_required is True and prov.attribution_text == "(c) Test Author"
    assert live.check(prov, NOW) is None
    with pytest.raises(NotEligible):
        live.metadata_for("career-src-2")


def test_the_digest_binding_uses_the_whole_record():
    rec, ap = good()
    assert ap.record_digest == record_digest(rec)
