"""M6.2: the embedding configuration contract and deterministic startup validation. Injected configuration and fake
index descriptions only: no environment, no network, no Pinecone."""

from __future__ import annotations

import socket

import pytest
from pydantic import ValidationError

from app.persona.knowledge import PersonaKnowledgeRetriever
from app.persona.knowledge.embedding_config import (
    EmbeddingProfile, KnowledgeBinding, ModelRegistry, ModelSpec, ProviderSpec, repository_default_registry,
)
from app.persona.knowledge.startup import (
    ConfigurationError, IndexDescription, KnowledgePolicy, ValidatedPolicy, validate_startup,
)
from tests.persona_knowledge_helpers import FakeEmbedder, FakeIndex, with_namespace
from tests.persona_knowledge_policy_helpers import (
    DIM, MODEL_REF, PROVIDER, Redactor, authorization, binding, indexes, personas, policy, profile, registry, validated,
)


def run(pol, *ids, idx=None, **kw):
    return validate_startup(pol, personas(*ids), idx if idx is not None else indexes(), **kw)


# ══ A. a valid configuration ══════════════════════════════════════════
def test_a_valid_configuration_passes_and_yields_a_validated_policy():
    report = run(policy("career"), "career")
    assert report.ok and report.issues == ()
    resolved = report.policy.binding_for("career")
    assert resolved.namespace == "career-v1" and resolved.profile.model_ref == MODEL_REF and resolved.boundary == "third_party"
    assert report.policy.binding_for("love") is None and report.policy.persona_ids == ("career",)


def test_the_repository_default_registry_documents_only_what_the_repository_names_and_claims_no_version():
    registry_ = repository_default_registry()
    provider = registry_.provider("pinecone_inference")
    assert provider.boundary == "third_party"
    model = registry_.model("pinecone_inference", "llama-text-embed-v2")
    assert model.dimensions == frozenset({1024}) and model.metrics == frozenset({"cosine"})
    assert model.identity == "unverified" and model.versions == frozenset({"unverified"}) and model.identity_evidence is None
    assert registry_.model("pinecone_inference", "anything-else") is None and registry_.provider("openai") is None


def test_a_profile_for_the_repository_default_registry_needs_an_explicit_opt_in_to_validate():
    prof = EmbeddingProfile(profile_id="career-main", provider_id="pinecone_inference", model_id="llama-text-embed-v2",
                            model_version="unverified", dimension=1024, metric="cosine", max_input_chars=2000,
                            index_name="tredev-astro-knowledge")
    pol = KnowledgePolicy(
        registry=repository_default_registry(), profiles=(prof,),
        bindings=(KnowledgeBinding(persona_id="career", namespace="career-v1", profile_id="career-main",
                                   corpus_model_ref=prof.model_ref),),
        eligibility={"career": frozenset({"pinecone_inference"})}, authorizations=(), redactor=Redactor())
    fake = (IndexDescription(name="tredev-astro-knowledge", dimension=1024, metric="cosine"),)
    refused = run(pol, "career", idx=fake)
    assert not refused.ok and "unverified_model_identity" in refused.codes() and refused.policy is None
    allowed = run(pol, "career", idx=fake, allow_unverified_models=True)
    assert allowed.ok and [i.severity for i in allowed.issues] == ["warning"]
    assert allowed.policy.all_identities_verified is False


# ══ B. model and index compatibility ══════════════════════════════════
@pytest.mark.parametrize("over", [{"dimension": 0}, {"dimension": -4}, {"dimension": 99999}, {"dimension": True},
                                  {"dimension": 4.0}, {"metric": "manhattan"}, {"max_input_chars": 0},
                                  {"provider_id": "Bad Id"}, {"model_id": ""}, {"index_name": "Bad_Index"},
                                  {"profile_id": "x"}])
def test_a_malformed_profile_cannot_even_be_constructed(over):
    with pytest.raises(ValidationError):
        profile(**over)


def test_a_dimension_the_model_does_not_produce_fails_startup():
    report = run(policy("career", profiles=(profile(dimension=8),)), "career", idx=indexes(dimension=8))
    assert not report.ok and "invalid_dimension" in report.codes() and report.policy is None


@pytest.mark.parametrize("idx,code", [
    (indexes(dimension=8), "index_dimension_mismatch"),
    (indexes(metric="dotproduct"), "index_metric_mismatch"),
    ((), "index_unknown"),
    (indexes(name="some-other-index"), "index_unknown"),
])
def test_a_model_and_index_mismatch_fails_closed_before_any_retrieval(idx, code):
    report = run(policy("career"), "career", idx=idx)
    assert not report.ok and code in report.codes() and report.policy is None


def test_a_corpus_built_with_another_model_fails_startup():
    pol = policy("career", bindings=(binding("career", corpus_model_ref="fakeprov/fakemodel@0"),))
    assert "corpus_model_mismatch" in run(pol, "career").codes()


def test_an_unsupported_provider_fails_startup():
    pol = policy("career", profiles=(profile(provider_id="mystery_vendor"),))
    report = run(pol, "career")
    assert "unsupported_provider" in report.codes() and report.policy is None


@pytest.mark.parametrize("over", [{"model_id": "unregistered-model"}, {"model_version": "99"}])
def test_an_unknown_model_or_version_fails_startup(over):
    pol = policy("career", profiles=(profile(**over),), bindings=(binding("career"),))
    assert "unknown_model" in run(pol, "career").codes()


def test_an_input_limit_above_what_the_model_accepts_fails_startup():
    assert "invalid_input_limit" in run(policy("career", profiles=(profile(max_input_chars=501),)), "career").codes()


def test_a_missing_profile_fails_startup():
    assert "profile_missing" in run(policy("career", profiles=()), "career").codes()


def test_duplicate_profiles_and_bindings_fail_startup():
    assert "duplicate_profile" in run(policy("career", profiles=(profile(), profile())), "career").codes()
    assert "duplicate_binding" in run(policy("career", bindings=(binding("career"), binding("career"))), "career").codes()


# ══ invalid persona assignments ═══════════════════════════════════════
def test_a_binding_for_a_persona_that_does_not_exist_fails_startup():
    assert "invalid_persona_assignment" in run(policy("career", bindings=(binding("nobody"),)), "career").codes()


def test_a_model_restricted_to_other_personas_cannot_be_assigned():
    pol = policy("career", registry=registry(allowed_personas=("astrology",)))
    report = run(pol, "career")
    assert "invalid_persona_assignment" in report.codes() and report.policy is None


def test_a_model_restricted_to_this_persona_is_accepted():
    assert run(policy("career", registry=registry(allowed_personas=("career",))), "career").ok


@pytest.mark.parametrize("namespace", ["love-v1", "career-v2", "careers-v1", "career-v1-v2"])
def test_a_binding_whose_namespace_is_not_the_personas_own_declared_namespace_fails_startup(namespace):
    pol = policy("career", bindings=(binding("career", namespace=namespace),))
    assert "invalid_namespace" in run(pol, "career").codes()


def test_a_binding_for_a_persona_with_no_declared_namespace_fails_startup():
    report = validate_startup(policy("love"), personas(), indexes())       # nobody declares a namespace
    assert "invalid_namespace" in report.codes() and report.policy is None


def test_two_personas_cannot_share_a_namespace_binding():
    pol = policy("career", "love", bindings=(binding("career"), binding("love", namespace="career-v1")),
                 eligibility={"career": frozenset({PROVIDER}), "love": frozenset({PROVIDER})},
                 authorizations=(authorization("love"),))
    codes = run(pol, "career", "love").codes()
    assert "duplicate_binding" in codes and "invalid_namespace" in codes


def test_a_persona_with_a_namespace_but_no_binding_is_only_a_warning():
    report = validate_startup(policy(), personas("career"), indexes())
    assert report.ok and {i.code: i.severity for i in report.issues} == {"binding_missing": "warning"}
    assert report.policy.binding_for("career") is None


# ══ privacy authorisation at startup ══════════════════════════════════
def test_no_provider_is_usable_without_an_explicit_eligibility_entry():
    report = run(policy("career", eligible=False), "career")
    assert "provider_not_eligible" in report.codes() and report.policy is None


def test_a_third_party_provider_for_a_sensitive_persona_needs_an_explicit_authorisation():
    report = run(policy("love"), "love")
    assert "missing_privacy_authorization" in report.codes() and report.policy is None
    assert run(policy("love", authorize=["love"]), "love").ok


def test_an_authorisation_for_another_persona_or_provider_does_not_count():
    assert "missing_privacy_authorization" in run(policy("love", authorize=["career"]), "love").codes()
    pol = policy("love", authorizations=(authorization("love", provider="other_vendor"),))
    assert "missing_privacy_authorization" in run(pol, "love").codes()


def test_an_authorisation_for_an_older_redaction_policy_is_stale():
    pol = policy("love", authorizations=(authorization("love", version="r1"),), redactor=Redactor(version="r2"))
    report = run(pol, "love")
    assert "authorization_stale" in report.codes() and report.policy is None


def test_a_local_provider_for_a_sensitive_persona_needs_only_eligibility():
    assert run(policy("love", boundary="self_hosted"), "love").ok
    assert "provider_not_eligible" in run(policy("love", boundary="self_hosted", eligible=False), "love").codes()


def test_a_standard_persona_can_use_a_third_party_provider_once_it_is_eligible():
    assert run(policy("career"), "career").ok and run(policy("astrology"), "astrology").ok


def test_health_stays_disabled_unless_strict_retrieval_is_permitted_and_authorised():
    assert "health_not_permitted" in run(policy("health", authorize=["health"]), "health").codes()
    assert "health_not_permitted" in run(policy("health"), "health").codes()
    assert "missing_privacy_authorization" in run(policy("health"), "health", permit_strict_tier=True).codes()
    assert run(policy("health", authorize=["health"]), "health", permit_strict_tier=True).ok


@pytest.mark.parametrize("bad", [
    {"authorized_by": "tbd"}, {"authorized_by": ""}, {"authorized_at": "2999-01-01"}, {"authorized_at": "soon"},
    {"redaction_version": "latest"}, {"persona_id": "Love"}, {"provider_id": "Bad Id"},
])
def test_a_malformed_authorisation_cannot_be_constructed(bad):
    base = dict(persona_id="love", provider_id=PROVIDER, authorized_by="Test Authoriser", authorized_at="2026-02-01",
                redaction_version="r1")
    with pytest.raises(ValidationError):
        type(authorization("love"))(**{**base, **bad})


# ══ redaction policy at startup ═══════════════════════════════════════
@pytest.mark.parametrize("redactor", [
    Redactor(fn=lambda t: t),                                  # leaves the probe email and phone number in place
    Redactor(fn=lambda t: (_ for _ in ()).throw(RuntimeError("boom"))),
    Redactor(fn=lambda t: 5),
    Redactor(fn=lambda t: "[email] [phone]"),                  # nothing meaningful left
    Redactor(version="latest"), Redactor(version=""),
])
def test_a_broken_redaction_policy_fails_startup(redactor):
    report = run(policy("career", redactor=redactor), "career")
    assert "redaction_policy_invalid" in report.codes() and report.policy is None


# ══ the validated policy is the only way in ═══════════════════════════
def test_a_failed_report_raises_and_names_the_codes_but_not_values():
    with pytest.raises(ConfigurationError) as err:
        run(policy("career", eligible=False), "career").raise_if_failed()
    assert "provider_not_eligible" in str(err.value)


def test_a_validated_policy_cannot_be_forged_or_mutated():
    good = validated("career")
    with pytest.raises(TypeError):
        ValidatedPolicy(object(), {}, Redactor())
    with pytest.raises(AttributeError):
        good.redaction_version = "r9"
    with pytest.raises(TypeError):
        good._bindings["love"] = None  # type: ignore[index]


def test_the_retriever_refuses_an_unvalidated_policy():
    with pytest.raises(TypeError):
        PersonaKnowledgeRetriever(FakeIndex({}), FakeEmbedder(), policy=policy("career"))  # type: ignore[arg-type]


def test_startup_validation_is_pure_it_opens_no_connection(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("startup validation tried to open a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert run(policy("career"), "career").ok
    assert not run(policy("career", eligible=False), "career").ok


def test_an_error_free_but_empty_configuration_validates_to_a_policy_with_no_bindings():
    report = validate_startup(policy(), personas(), indexes())
    assert report.ok and report.policy.persona_ids == ()


def test_the_model_registry_rejects_duplicates():
    spec = ProviderSpec(provider_id=PROVIDER, boundary="third_party", models=(
        ModelSpec(model_id="m", versions=frozenset({"1"}), dimensions=frozenset({4}), metrics=frozenset({"cosine"}),
                  max_input_chars=10, identity="verified", identity_evidence="fixture"),))
    with pytest.raises(ValueError):
        ModelRegistry((spec, spec))
    with pytest.raises(ValidationError):
        ModelSpec(model_id="m", versions=frozenset({"1"}), dimensions=frozenset({0}), metrics=frozenset({"cosine"}),
                  max_input_chars=10, identity="verified", identity_evidence="fixture")
    assert with_namespace("career").knowledge_sources[0].namespace == "career-v1" and DIM == 4
