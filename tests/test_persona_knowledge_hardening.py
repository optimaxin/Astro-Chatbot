"""M6.2.1: security review of the M6.2 embedding configuration, privacy boundary and bypass flags.

Four themes: (1) model identity is explicit and never guessed, (2) the test-only bypass cannot reach runtime code,
(3) provider authorisation is default-deny and the privacy claims stay honest, (4) a misconfiguration always fails
closed. Fakes only: no environment, no network, no Pinecone."""

from __future__ import annotations

import copy
import hashlib
import logging
import pickle
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.persona.catalog import CATALOG
from app.persona.knowledge import PersonaKnowledgeRetriever, RetrievalConfig
from app.persona.knowledge import privacy as privacy_module
from app.persona.knowledge.privacy import RegexRedactorV1
from app.persona.knowledge.embedding_config import (
    AMBIGUOUS_VERSIONS, ModelRegistry, ModelSpec, ProviderSpec, UNVERIFIED_VERSION,
    repository_default_registry,
)
from app.persona.knowledge.startup import (
    ConfigurationError, IndexDescription, ValidatedPolicy, validate_startup,
)
from tests.persona_knowledge_helpers import FakeEmbedder, FakeIndex, full_corpus, unconfigured, with_namespace
from tests.persona_knowledge_policy_helpers import (
    DIM, INDEX, MODEL, MODEL_REF, PROVIDER, Redactor, authorization, binding, configured, embedder, indexes, personas,
    policy, profile, registry, validated,
)

ROOT = Path(__file__).resolve().parents[1]
CAREER = with_namespace("career")
LOVE = with_namespace("love")
Q = "how do I prepare for a software engineering interview"


def run(pol, *ids, idx=None, **kw):
    return validate_startup(pol, personas(*ids), idx if idx is not None else indexes(), **kw)


def spec(**over):
    base = dict(model_id=MODEL, versions=frozenset({"1"}), dimensions=frozenset({DIM}), metrics=frozenset({"cosine"}),
                max_input_chars=500, identity="verified", identity_evidence="fixture-evidence-1")
    return ModelSpec(**{**base, **over})


# ══ 1. model identity is explicit, never guessed ══════════════════════
def test_a_model_spec_must_state_its_identity_status():
    base = dict(model_id=MODEL, versions=frozenset({"1"}), dimensions=frozenset({DIM}), metrics=frozenset({"cosine"}),
                max_input_chars=500)
    with pytest.raises(ValidationError):
        ModelSpec(**base)                                                   # no `identity`: refused, not defaulted
    with pytest.raises(ValidationError):
        ModelSpec(**base, identity="probably-fine")


@pytest.mark.parametrize("version", sorted(AMBIGUOUS_VERSIONS - {""}) + ["LATEST", "Default", "-latest-", "_stable_"])
def test_an_ambiguous_version_is_rejected_everywhere(version):
    with pytest.raises(ValidationError):
        spec(versions=frozenset({version}))
    with pytest.raises(ValidationError):
        profile(model_version=version)


def test_a_verified_identity_needs_real_versions_and_evidence():
    for bad in (dict(identity_evidence=None), dict(identity_evidence="tbd"), dict(identity_evidence=""),
                dict(versions=frozenset({UNVERIFIED_VERSION}))):
        with pytest.raises(ValidationError):
            spec(**bad)
    assert spec().identity == "verified"


def test_an_unverified_identity_can_only_be_the_honest_label_without_evidence():
    ok = spec(identity="unverified", versions=frozenset({UNVERIFIED_VERSION}), identity_evidence=None)
    assert ok.identity == "unverified"
    for bad in (dict(versions=frozenset({"2"})), dict(identity_evidence="fixture-evidence-1"),
                dict(versions=frozenset({UNVERIFIED_VERSION, "2"}))):
        with pytest.raises(ValidationError):
            spec(**{**dict(identity="unverified", versions=frozenset({UNVERIFIED_VERSION}), identity_evidence=None), **bad})


def test_the_repository_default_does_not_invent_a_version():
    model = repository_default_registry().model("pinecone_inference", "llama-text-embed-v2")
    assert model.identity == "unverified" and model.versions == frozenset({UNVERIFIED_VERSION})
    assert "v2" not in model.versions and model.identity_evidence is None


def test_an_unverified_model_fails_startup_and_yields_no_policy():
    unverified = ModelRegistry((ProviderSpec(provider_id=PROVIDER, boundary="third_party", models=(
        spec(identity="unverified", versions=frozenset({UNVERIFIED_VERSION}), identity_evidence=None),)),))
    pol = policy("career", registry=unverified, profiles=(profile(model_version=UNVERIFIED_VERSION),),
                 bindings=(binding("career", corpus_model_ref=f"{PROVIDER}/{MODEL}@{UNVERIFIED_VERSION}"),))
    refused = run(pol, "career")
    assert not refused.ok and refused.policy is None and "unverified_model_identity" in refused.codes()
    with pytest.raises(ConfigurationError):
        refused.raise_if_failed()
    accepted = run(pol, "career", allow_unverified_models=True)
    assert accepted.ok and accepted.policy.all_identities_verified is False
    assert [i.code for i in accepted.issues] == ["unverified_model_identity"] and accepted.issues[0].severity == "warning"


def test_a_verified_registry_reports_verified_identities():
    report = run(policy("career"), "career")
    assert report.ok and report.policy.all_identities_verified is True
    assert report.policy.binding_for("career").identity_verified is True


@pytest.mark.parametrize("over,code", [
    ({"model_version": "9"}, "unknown_model"),                      # a version nobody registered
    ({"model_version": UNVERIFIED_VERSION}, "unknown_model"),       # claiming "unverified" against a verified spec
    ({"model_id": "ghost-model"}, "unknown_model"),
    ({"provider_id": "ghost_provider"}, "unsupported_provider"),
])
def test_an_unregistered_or_unverified_identity_never_validates(over, code):
    ref = f"{over.get('provider_id', PROVIDER)}/{over.get('model_id', MODEL)}@{over.get('model_version', '1')}"
    report = run(policy("career", profiles=(profile(**over),), bindings=(binding("career", corpus_model_ref=ref),)),
                 "career")
    assert not report.ok and code in report.codes() and report.policy is None


# ══ 3. validated-policy integrity ═════════════════════════════════════
def test_a_validated_policy_cannot_be_forged_subclassed_copied_or_mutated():
    real = validated("career")
    with pytest.raises(TypeError):
        ValidatedPolicy(object(), {}, Redactor())
    with pytest.raises(TypeError):
        class Forged(ValidatedPolicy):                                    # noqa: F811
            pass
    for clone in (copy.copy, copy.deepcopy, lambda p: pickle.loads(pickle.dumps(p))):
        with pytest.raises(Exception):
            clone(real)
    with pytest.raises(AttributeError):
        real.redaction_version = "r9"
    with pytest.raises((TypeError, AttributeError)):
        real._bindings["love"] = real.binding_for("career")
    with pytest.raises(Exception):
        real.binding_for("career").namespace = "love-v1"


def test_an_object_that_only_looks_like_a_validated_policy_is_refused():
    class Imposter:
        redaction_version, redactor = "r1", Redactor()

        def binding_for(self, pid):
            return validated("career").binding_for("career")

    with pytest.raises(TypeError):
        PersonaKnowledgeRetriever(FakeIndex(), FakeEmbedder(), policy=Imposter())


def test_a_hollow_validated_policy_fails_closed_instead_of_raising():
    hollow = object.__new__(ValidatedPolicy)                              # deliberate tampering: no state at all
    index, emb = FakeIndex(full_corpus()), embedder()
    result = PersonaKnowledgeRetriever(index, emb, policy=hollow).retrieve(CAREER, Q)
    assert result.failed and index.calls == [] and emb.calls == []


def test_mutating_the_injected_inputs_after_validation_changes_nothing():
    eligibility = {"career": frozenset({PROVIDER})}
    pol = policy("career", eligibility=eligibility)
    checked = run(pol, "career").raise_if_failed()
    eligibility.clear()
    assert checked.binding_for("career").profile.model_ref == MODEL_REF
    retriever, index, emb = configured(checked)
    assert retriever.retrieve(CAREER, Q).status == "ok"


@pytest.mark.parametrize("name", ["career", "love", "health", "astrology"])
def test_a_failed_startup_never_leaves_a_usable_policy(name):
    report = run(policy(name, eligibility={}), name)
    assert report.policy is None and not report.ok
    with pytest.raises(ConfigurationError):
        report.raise_if_failed()


# ══ 4. configuration integrity: every accidental misconfiguration fails closed ══════════════════════════════════
def other(pid: str) -> str:
    return "love" if pid != "love" else "career"


MISCONFIGURATIONS = {
    "binding names a persona that does not exist": dict(bindings=(binding("career", persona_id="ghost"),)),
    "binding uses another persona's namespace": dict(bindings=(binding("career", namespace="love-v1"),)),
    "binding points at a missing profile": dict(bindings=(binding("career", profile_id="no-such-profile"),)),
    "corpus embedded with another model": dict(bindings=(binding("career", corpus_model_ref="fakeprov/other@1"),)),
    "profile dimension the model cannot produce": dict(profiles=(profile(dimension=8),)),
    "profile metric the model cannot use": dict(profiles=(profile(metric="dotproduct"),)),
    "profile input limit above the model's": dict(profiles=(profile(max_input_chars=501),)),
    "profile targets an unknown index": dict(profiles=(profile(index_name="not-described"),)),
    "provider not in the registry": dict(profiles=(profile(provider_id="ghost_provider"),)),
    "model not approved for the persona": dict(registry=registry(allowed_personas=["astrology"])),
    "persona not eligible for the provider": dict(eligibility={}),
    "eligibility granted to a different persona": dict(eligibility={"love": frozenset({PROVIDER})}),
    "eligibility value is a bare string": dict(eligibility={"career": f"x{PROVIDER}x"}),
    "eligibility table is not a mapping": dict(eligibility=[("career", PROVIDER)]),
    "redactor without a valid version": dict(redactor=Redactor(version="latest")),
    "redactor that does not redact": dict(redactor=Redactor(fn=lambda t: t)),
}


@pytest.mark.parametrize("label", sorted(MISCONFIGURATIONS))
def test_every_misconfiguration_fails_startup_with_no_policy(label):
    report = run(policy("career", **MISCONFIGURATIONS[label]), "career")
    assert not report.ok and report.policy is None and any(i.severity == "error" for i in report.issues)


@pytest.mark.parametrize("namespace", ["career", "career_v1", "Career-v1", "career-v", "-v1", "", "career-v1\n", "a b-v1"])
def test_a_malformed_namespace_cannot_even_be_bound(namespace):
    with pytest.raises(ValidationError):
        binding("career", namespace=namespace)


@pytest.mark.parametrize("bad", [
    dict(name="idx", dimension=0, metric="cosine"), dict(name="idx", dimension=-1, metric="cosine"),
    dict(name="idx", dimension=99999, metric="cosine"), dict(name="idx", dimension=4, metric="manhattan"),
    dict(name="Bad Name", dimension=4, metric="cosine"), dict(name="idx", dimension=True, metric="cosine"),
    dict(name="idx", dimension="4", metric="cosine"), dict(name="idx", dimension=4, metric="cosine", extra="x"),
])
def test_an_invalid_index_description_cannot_be_constructed(bad):
    with pytest.raises(ValidationError):
        IndexDescription(**bad)


@pytest.mark.parametrize("descriptions", [
    (IndexDescription(name=INDEX, dimension=DIM, metric="cosine"), IndexDescription(name=INDEX, dimension=8, metric="cosine")),
    (IndexDescription(name=INDEX, dimension=8, metric="cosine"), IndexDescription(name=INDEX, dimension=DIM, metric="cosine")),
    (IndexDescription(name=INDEX, dimension=DIM, metric="cosine"), IndexDescription(name=INDEX, dimension=DIM, metric="euclidean")),
])
def test_two_disagreeing_descriptions_of_one_index_fail_in_either_order(descriptions):
    report = run(policy("career"), "career", idx=descriptions)
    assert not report.ok and "index_description_conflict" in report.codes() and report.policy is None


def test_an_identical_description_supplied_twice_is_harmless():
    twice = indexes() + indexes()
    assert run(policy("career"), "career", idx=twice).ok


def test_a_persona_with_id_health_is_gated_whatever_its_tier_says():
    health = CATALOG.get("health")
    relaxed = health.model_copy(update={"safety_policy": health.safety_policy.model_copy(update={"tier": "standard"})})
    assert relaxed.safety_policy.tier == "standard"
    pol = policy("health", authorize=["health"])
    report = validate_startup(pol, [with_namespace("health").model_copy(
        update={"safety_policy": relaxed.safety_policy})], indexes())
    assert not report.ok and "health_not_permitted" in report.codes()
    retriever = unconfigured(FakeIndex(full_corpus()), FakeEmbedder(), config=RetrievalConfig(timeout_seconds=2.0))
    result = retriever.retrieve(with_namespace("health").model_copy(update={"safety_policy": relaxed.safety_policy}), Q)
    assert result.failed and result.reason == "strict_tier_not_enabled"


# ── stale configuration at run time ───────────────────────────────────
def test_a_redaction_policy_that_changes_version_after_validation_is_refused():
    redactor = Redactor("r1")
    retriever, index, emb = configured(validated("career", redactor=redactor))
    assert retriever.retrieve(CAREER, Q).status == "ok"
    redactor.version = "r2"                                               # the cache keys still say r1
    result = retriever.retrieve(CAREER, Q + " today")
    assert result.failed and result.reason == "redaction_failed"
    assert len(emb.calls) == 1 and len(index.calls) == 1


def test_an_index_that_cannot_name_itself_is_refused_not_trusted():
    index = FakeIndex(full_corpus())
    retriever = PersonaKnowledgeRetriever(index, embedder(), policy=validated("career"),
                                          config=RetrievalConfig(timeout_seconds=2.0))
    result = retriever.retrieve(CAREER, Q)
    assert result.failed and result.reason == "index_mismatch" and index.calls == []
    index.index_name = INDEX
    assert retriever.retrieve(CAREER, Q).status == "ok"


@pytest.mark.parametrize("name", [None, 7, ["fake-index"], b"fake-index"])
def test_an_index_name_that_is_not_a_string_is_refused(name):
    index, emb = FakeIndex(full_corpus()), embedder()
    index.index_name = name
    retriever = PersonaKnowledgeRetriever(index, emb, policy=validated("career"),
                                          config=RetrievalConfig(timeout_seconds=2.0))
    assert retriever.retrieve(CAREER, Q).reason == "index_mismatch" and index.calls == [] and emb.calls == []


def test_a_persona_whose_namespace_drifted_since_validation_is_refused():
    retriever, index, emb = configured(validated("career"))
    result = retriever.retrieve(with_namespace("career", "career-v2"), Q)
    assert result.reason == "invalid_namespace" and index.calls == [] and emb.calls == []


@pytest.mark.parametrize("ref", ["fakeprov/fakemodel@2", "fakeprov/other@1", "otherprov/fakemodel@1", MODEL, ""])
def test_an_embedder_that_is_not_the_configured_model_never_receives_text(ref):
    emb = FakeEmbedder(ref, dim=DIM)
    retriever, index, _ = configured(validated("career"), emb=emb)
    result = retriever.retrieve(CAREER, Q)
    assert result.failed and result.reason in {"model_mismatch", "embedding_error"} and emb.calls == [] and index.calls == []


@pytest.mark.parametrize("dim", [1, DIM - 1, DIM + 1, 32])
def test_a_vector_of_the_wrong_dimension_never_reaches_the_index(dim):
    retriever, index, _ = configured(validated("career"), emb=embedder(dim=dim))
    result = retriever.retrieve(CAREER, Q)
    assert result.reason == "dimension_mismatch" and index.calls == []


# ══ 5. privacy authorisation: default deny, honest claims ═════════════
@pytest.mark.parametrize("pid,persona", [("love", LOVE), ("career", CAREER)])
def test_nothing_is_eligible_by_default(pid, persona):
    report = run(policy(pid, eligibility={}, authorize=[pid]), pid)
    assert not report.ok and "provider_not_eligible" in report.codes()


def test_love_cannot_use_a_third_party_provider_without_an_authorisation():
    report = run(policy("love"), "love")
    assert not report.ok and report.codes() == {"missing_privacy_authorization"}


@pytest.mark.parametrize("auth", [
    authorization("career"),                                              # another persona's record
    authorization("love", provider="otherprov"),                          # another provider's record
])
def test_an_authorisation_for_someone_else_does_not_help_love(auth):
    report = run(policy("love", authorizations=(auth,)), "love")
    assert "missing_privacy_authorization" in report.codes() and report.policy is None


def test_a_stale_redaction_version_authorisation_is_rejected_and_a_current_one_accepted():
    stale = run(policy("love", authorizations=(authorization("love", version="r0"),)), "love")
    assert not stale.ok and "authorization_stale" in stale.codes()
    assert run(policy("love", authorize=["love"]), "love").ok


def test_love_on_a_provider_we_operate_needs_eligibility_but_no_third_party_authorisation():
    assert run(policy("love", boundary="self_hosted"), "love").ok
    assert not run(policy("love", boundary="self_hosted", eligible=False), "love").ok


def test_health_stays_unavailable_even_when_authorised_and_eligible():
    pol = policy("health", authorize=["health"])
    assert "health_not_permitted" in run(pol, "health").codes()
    permitted = run(pol, "health", permit_strict_tier=True)
    assert permitted.ok                                                   # startup may be told to allow it ...
    retriever, index, emb = configured(permitted.policy)
    result = retriever.retrieve(with_namespace("health"), Q)              # ... the retriever still refuses by default
    assert result.failed and result.reason == "strict_tier_not_enabled" and index.calls == [] and emb.calls == []


def test_redaction_that_fails_prevents_every_embedding_call():
    real = RegexRedactorV1()

    def leaky(text):                       # passes the startup self-test, then lets everything through
        return real.redact(text) if "probe.user" in text else text

    def broken(text):                      # passes the self-test, then raises with the query in its message
        if "probe.user" in text:
            return real.redact(text)
        raise RuntimeError("secret detail the query contained: " + text)

    for fn in (leaky, broken):
        retriever, index, emb = configured(validated("career", redactor=Redactor(fn=fn)))
        assert retriever.retrieve(CAREER, "mail me at a.b@example.com about " + Q).reason == "redaction_failed"
        assert emb.calls == [] and index.calls == []
    assert run(policy("career", redactor=Redactor(fn=lambda t: 1 / 0)), "career").codes() == {"redaction_policy_invalid"}


def test_nothing_a_user_typed_reaches_a_log_even_when_a_provider_echoes_it(caplog):
    caplog.set_level(logging.DEBUG)
    secret = "zzsecretqueryzz priya.sharma@example.com 9876543210"
    echo = RuntimeError(f"upstream said: could not embed {secret}")
    for emb, idx in ((embedder(raises=echo), FakeIndex(full_corpus())),
                     (embedder(), FakeIndex(full_corpus(), raises=echo))):
        idx.index_name = INDEX
        retriever, _, _ = configured(validated("career"), index=idx, emb=emb)
        retriever.retrieve(CAREER, f"tell me about {secret}")
    real = RegexRedactorV1()

    def broken(text):
        if "probe.user" in text:
            return real.redact(text)
        raise RuntimeError(text)

    retriever, _, _ = configured(validated("career", redactor=Redactor(fn=broken)))
    retriever.retrieve(CAREER, f"tell me about {secret}")
    logged = "\n".join(r.getMessage() + str(r.exc_info) + str(r.args) for r in caplog.records)
    assert caplog.records and "zzsecretqueryzz" not in logged and "9876543210" not in logged and "example.com" not in logged


# ── the claims stay honest ─────────────────────────────────────────────
def test_the_privacy_module_states_what_pattern_redaction_cannot_do():
    doc = " ".join((privacy_module.__doc__ or "").split())
    assert "mitigation, not a guarantee" in doc and "cannot recognise a name" in doc
    assert "makes any claim about a provider's privacy practices" in doc


def test_no_knowledge_module_claims_compliance_or_provider_privacy():
    claims = re.compile(r"gdpr|hipaa|dpdp|soc ?2|iso ?27001|compliant|certified|privacy[- ]safe|anonymi[sz]ed", re.I)
    hits = {p.name: claims.findall(p.read_text(encoding="utf-8"))
            for p in (ROOT / "app/persona/knowledge").glob("*.py") if claims.search(p.read_text(encoding="utf-8"))}
    assert hits == {}


def test_the_known_limits_of_pattern_redaction_are_pinned_so_nobody_mistakes_it_for_a_guarantee():
    survives = [
        "My name is Priya Sharma and I live in Pune", "I have diabetes and my husband hits me",
        "born March 1990", "my number is nine eight seven six five four three two one zero",
        "write to priya at example dot com",
    ]
    for text in survives:
        assert privacy_module.redact_query(text, privacy_module.RegexRedactorV1()).text == text


def _rule_fingerprint() -> str:
    blob = "\n".join(f"{n}|{r.pattern}|{r.flags}|{t}" for n, r, t in privacy_module._RULES)
    blob += "\n" + repr(sorted(privacy_module._DEVANAGARI_DIGITS.items()))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def test_editing_a_redaction_rule_requires_a_new_policy_version():
    """The cache keys carry the redaction version; a rule edit under the same version would serve stale entries."""
    pinned = {"r1": "5eea82ea156f2381"}
    assert privacy_module.REDACTION_VERSION in pinned, "a new redaction version needs its fingerprint pinned here"
    assert _rule_fingerprint() == pinned[privacy_module.REDACTION_VERSION]
