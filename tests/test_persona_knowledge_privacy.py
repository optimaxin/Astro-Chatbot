"""M6.2: redaction before embedding, provider eligibility at run time, cache compatibility, fail-closed behaviour.
Fakes only: nothing here reaches an embedding provider or Pinecone."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.persona.knowledge import BoundedTTLCache
from app.persona.knowledge.privacy import (
    REDACTION_VERSION, RedactionError, RegexRedactorV1, apply_rules, contains_sensitive, redact_query,
)
from tests.persona_knowledge_helpers import FakeIndex, full_corpus, rec, with_namespace
from tests.persona_knowledge_policy_helpers import (
    MODEL_REF, Redactor, binding, configured, embedder, profile, registry, validated,
)

CAREER = with_namespace("career")
Q = "how do I prepare for a software engineering interview"
PII = {
    "email": "reach me at priya.sharma+jobs@example.co.in",
    "phone": "my number is +91 98765 43210",
    "phone_devanagari": "मेरा नंबर ९८७६५४३२१० है",
    "aadhaar": "aadhaar 1234 5678 9012",
    "pan": "my PAN is ABCDE1234F",
    "card": "card 4111 1111 1111 1111",
    "url": "see https://example.com/me?id=1 for my resume",
    "date": "I was born on 14/03/1992",
    "date_text": "interview on 5th March 2027",
    "time": "at 6:45 pm",
    "ip": "from 192.168.10.20",
    "handle": "dm me @priya_s",
    "long_number": "ticket 884412907",
}


# ══ redaction ═════════════════════════════════════════════════════════
@pytest.mark.parametrize("kind,text", PII.items(), ids=list(PII))
def test_every_category_is_redacted_and_nothing_detectable_survives(kind, text):
    out, counts = apply_rules(text)
    assert counts and not contains_sensitive(out)
    redacted = redact_query(f"{Q} {text}", RegexRedactorV1())
    assert not contains_sensitive(redacted.text) and redacted.policy_version == REDACTION_VERSION
    for secret in ("priya", "98765", "९८७६५", "1234 5678", "ABCDE1234F", "4111", "example.com", "14/03/1992",
                   "192.168", "884412907", "6:45"):
        assert secret not in redacted.text


def test_ordinary_queries_pass_through_unchanged():
    assert redact_query(Q, RegexRedactorV1()).text == Q
    assert redact_query("Mujhe job interview ki preparation karni hai", RegexRedactorV1()).text.startswith("Mujhe job")


def test_redaction_is_idempotent_and_placeholders_are_not_redacted_again():
    once = redact_query(f"{Q} {PII['email']} {PII['phone']}", RegexRedactorV1()).text
    assert redact_query(once, RegexRedactorV1()).text == once and "[email]" in once and "[phone]" in once


def test_redacted_text_is_not_shown_in_the_repr():
    redacted = redact_query(f"{Q} secret-topic", RegexRedactorV1())
    assert "secret-topic" not in repr(redacted)


@pytest.mark.parametrize("redactor", [
    Redactor(fn=lambda t: t),                       # leaves the data in
    Redactor(fn=lambda t: (_ for _ in ()).throw(ValueError("boom: " + t))),
    Redactor(fn=lambda t: None),
    Redactor(fn=lambda t: "[email]"),
    Redactor(version="v1"),
])
def test_an_unsafe_redactor_result_is_an_error_that_does_not_carry_the_text(redactor):
    with pytest.raises(RedactionError) as err:
        redact_query(f"{Q} {PII['email']}", redactor)
    assert "priya" not in str(err.value) and "example" not in str(err.value)


# ══ redaction happens before the embedder; unauthorised data never leaves ═══════
def test_the_embedding_provider_only_ever_receives_redacted_text():
    retriever, index, emb = configured(validated("career"))
    result = retriever.retrieve(CAREER, f"{Q}. {PII['email']} and {PII['phone']}, born {PII['date'][-10:]}")
    assert result.status == "ok"
    (sent,) = emb.calls
    assert "@" not in sent and "98765" not in sent and "1992" not in sent
    assert "[email]" in sent and "[phone]" in sent and "[date]" in sent
    assert len(index.calls) == 1


def test_the_unredacted_query_never_reaches_the_embedder_or_the_store_in_any_form():
    secret = "priya.sharma+jobs@example.co.in"
    retriever, index, emb = configured(validated("career"))
    retriever.retrieve(CAREER, f"{Q} {secret}")
    assert all(secret not in c and "priya" not in c for c in emb.calls)
    assert secret not in repr(index.calls) and "priya" not in repr(index.calls)


def test_a_persona_without_a_validated_binding_never_reaches_a_provider():
    retriever, index, emb = configured(validated("career"))
    sensitive_text = f"{Q} {PII['email']}"
    for pid in ("love", "astrology"):
        result = retriever.retrieve(with_namespace(pid), sensitive_text)
        assert result.failed and result.reason == "embedding_config_missing"
    assert emb.calls == []
    assert index.calls == []


def test_a_sensitive_persona_with_an_authorised_third_party_provider_still_sends_only_redacted_text():
    retriever, _, emb = configured(validated("love", authorize=["love"]))
    result = retriever.retrieve(with_namespace("love"), f"how to rebuild trust, call me {PII['phone']}")
    assert result.status == "ok" and "98765" not in emb.calls[0] and "[phone]" in emb.calls[0]


def test_health_cannot_retrieve_even_with_a_validated_policy_for_it():
    pol = validated("health", authorize=["health"], permit_strict_tier=True)
    retriever, index, emb = configured(pol)           # allow_strict_tier is not switched on
    result = retriever.retrieve(with_namespace("health"), Q)
    assert result.failed and result.reason == "strict_tier_not_enabled"
    assert emb.calls == [] and index.calls == []


def test_a_redaction_that_fails_at_run_time_stops_everything_before_the_embedder():
    def flaky(text: str) -> str:
        return text if "TRIGGER" in text else RegexRedactorV1().redact(text)        # passes the startup probe only

    retriever, index, emb = configured(validated("career", redactor=Redactor(fn=flaky)))
    result = retriever.retrieve(CAREER, f"{Q} TRIGGER {PII['email']}")
    assert result.failed and result.reason == "redaction_failed" and result.chunks == ()
    assert emb.calls == [] and index.calls == []


def test_a_query_that_is_nothing_but_personal_data_fails_closed():
    retriever, index, emb = configured(validated("career"))
    result = retriever.retrieve(CAREER, PII["email"].split(" ")[-1] + " 9876543210")
    assert result.failed and result.reason == "redaction_failed" and emb.calls == [] and index.calls == []


def test_the_redacted_length_must_fit_the_profiles_input_limit():
    pol = validated("career", profiles=(profile(max_input_chars=30),))
    retriever, _, emb = configured(pol)
    assert retriever.retrieve(CAREER, "x" * 31 + " and more words").reason == "invalid_query" and emb.calls == []


# ══ compatibility is re-checked at run time ═══════════════════════════
def test_an_embedder_that_is_not_the_configured_model_is_refused():
    retriever, index, emb = configured(validated("career"), emb=embedder("fakeprov/fakemodel@2"))
    result = retriever.retrieve(CAREER, Q)
    assert result.failed and result.reason == "model_mismatch" and emb.calls == [] and index.calls == []


def test_embedders_can_be_supplied_per_profile_and_a_missing_one_fails_closed():
    good = embedder()
    retriever, _, _ = configured(validated("career"), emb={"main-profile": good})
    assert retriever.retrieve(CAREER, Q).status == "ok" and len(good.calls) == 1
    missing, index, _ = configured(validated("career"), emb={"other-profile": good})
    assert missing.retrieve(CAREER, Q + " again").reason == "missing_configuration"


def test_a_vector_of_the_wrong_dimension_is_refused_before_the_search():
    retriever, index, _ = configured(validated("career"), emb=embedder(dim=8))
    result = retriever.retrieve(CAREER, Q)
    assert result.failed and result.reason == "dimension_mismatch" and index.calls == []


def test_an_index_that_declares_a_different_index_is_refused():
    index = FakeIndex(full_corpus())
    index.index_name = "some-other-index"
    retriever, _, emb = configured(validated("career"), index=index)
    assert retriever.retrieve(CAREER, Q).reason == "index_mismatch" and index.calls == [] and emb.calls == []
    index.index_name = "fake-index"
    assert retriever.retrieve(CAREER, Q).status == "ok"


def test_a_persona_config_that_differs_from_the_validated_namespace_is_refused():
    retriever, index, emb = configured(validated("career"))
    drifted = with_namespace("career", "career-v2")
    result = retriever.retrieve(drifted, Q)
    assert result.failed and result.reason == "invalid_namespace" and emb.calls == [] and index.calls == []


@pytest.mark.parametrize("reason,build", [
    ("embedding_config_missing", lambda: configured(validated("career"))[0].retrieve(with_namespace("love"), Q)),
    ("model_mismatch", lambda: configured(validated("career"), emb=embedder("x/y@1"))[0].retrieve(CAREER, Q)),
    ("dimension_mismatch", lambda: configured(validated("career"), emb=embedder(dim=2))[0].retrieve(CAREER, Q)),
    ("redaction_failed", lambda: configured(validated("career"))[0].retrieve(CAREER, "a@b.co")),
    ("invalid_query", lambda: configured(validated("career"))[0].retrieve(CAREER, "   ")),
])
def test_every_configuration_or_privacy_failure_is_an_empty_failure_with_a_reason(reason, build):
    result = build()
    assert result.failed and result.reason == reason and result.chunks == ()


# ══ no raw queries in logs ════════════════════════════════════════════
def test_raw_queries_never_appear_in_logs_on_any_path(caplog):
    caplog.set_level(logging.DEBUG)
    secret_text = f"{Q} priya.sharma@example.co.in 9876543210 SECRETWORD"
    for factory in (
        lambda: configured(validated("career")),
        lambda: configured(validated("career"), emb=embedder("x/y@1")),
        lambda: configured(validated("career"), emb=embedder(dim=9)),
        lambda: configured(validated("career"), emb=embedder(raises=RuntimeError("provider said: " + secret_text))),
        lambda: configured(validated("career", redactor=Redactor(fn=lambda t: t if "SECRETWORD" in t
                                                                   else RegexRedactorV1().redact(t)))),
    ):
        retriever, _, _ = factory()
        retriever.retrieve(CAREER, secret_text)
        retriever.retrieve(with_namespace("love"), secret_text)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert logged
    for needle in ("priya", "9876543210", "SECRETWORD", "example.co.in"):
        assert needle not in logged


# ══ cache compatibility ═══════════════════════════════════════════════
def test_cache_identity_changes_with_every_part_of_the_embedding_configuration():
    base = profile()
    variants = [profile(dimension=8), profile(model_version="2"), profile(metric="dotproduct"),
                profile(index_name="other-index"), profile(max_input_chars=399), profile(provider_id="other"),
                profile(model_id="other")]
    identities = {base.cache_identity, *(v.cache_identity for v in variants)}
    assert len(identities) == 1 + len(variants) and base.cache_identity == profile().cache_identity


def test_the_same_question_under_two_model_configurations_is_cached_separately():
    shared = BoundedTTLCache()
    index = FakeIndex(full_corpus())
    one = configured(validated("career"), index=index, cache=shared)
    two = configured(validated("career", registry=registry(versions=("1", "2")), profiles=(profile(model_version="2"),),
                               bindings=(binding("career", corpus_model_ref="fakeprov/fakemodel@2"),)),
                     index=index, emb=embedder("fakeprov/fakemodel@2"), cache=shared)
    one[0].retrieve(CAREER, Q)
    two[0].retrieve(CAREER, Q)
    assert len(one[2].calls) == 1 and len(two[2].calls) == 1 and len(index.calls) == 2


def test_the_same_question_under_two_redaction_versions_is_cached_separately():
    shared, index = BoundedTTLCache(), FakeIndex(full_corpus())
    r1 = configured(validated("career", redactor=Redactor("r1")), index=index, cache=shared)
    r2 = configured(validated("career", redactor=Redactor("r2")), index=index, cache=shared)
    r1[0].retrieve(CAREER, Q)
    r2[0].retrieve(CAREER, Q)
    assert len(r1[2].calls) == 1 and len(r2[2].calls) == 1 and len(index.calls) == 2
    keys = {k[4] for k in shared._data}
    assert keys == {"r1", "r2"}


def test_a_repeat_under_one_configuration_is_a_hit_and_the_cache_holds_no_raw_query():
    shared = BoundedTTLCache()
    retriever, index, emb = configured(validated("career"), cache=shared)
    raw = f"{Q} reach me at priya.sharma@example.co.in"
    first = retriever.retrieve(CAREER, raw)
    second = retriever.retrieve(CAREER, raw)
    assert not first.cached and second.cached and len(emb.calls) == 1 and len(index.calls) == 1
    assert all("priya" not in str(key) and "example" not in str(key) for key in shared._data)


def test_two_raw_queries_that_redact_to_the_same_text_share_one_entry():
    retriever, index, emb = configured(validated("career"))
    retriever.retrieve(CAREER, f"{Q} call 9876543210")
    again = retriever.retrieve(CAREER, f"{Q} call 9123456780")
    assert again.cached and len(emb.calls) == 1 and len(index.calls) == 1


def test_the_unconfigured_mode_cache_keys_say_so():
    from tests.persona_knowledge_helpers import make
    retriever, _, _ = make()
    retriever.retrieve(CAREER, Q)
    assert {k[4] for k in retriever._cache._data} == {"none"}


# ══ concurrency and isolation under load ══════════════════════════════
def test_concurrent_requests_across_personas_keep_redaction_and_isolation():
    pol = validated("career", "astrology", "love", authorize=["love"])
    index = FakeIndex(full_corpus(), delay=0.001)
    retriever, _, emb = configured(pol, index=index)
    targets = {pid: with_namespace(pid) for pid in ("career", "astrology", "love")}
    ids = tuple(targets)

    def work(i):
        pid = ids[i % 3]
        return pid, retriever.retrieve(targets[pid], f"{Q} {i % 6} mail me u{i}@example.com")

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(work, range(120)))
    assert all(r.status == "ok" and r.persona_id == pid and {c.persona_id for c in r.chunks} == {pid}
               for pid, r in outcomes)
    assert emb.calls and all("@" not in c and "example" not in c for c in emb.calls)
    assert all(call["namespace"] == f"{call['filter']['persona']['$eq']}-v1" for call in index.calls)
    retriever.close()


# ══ the rest of the system is unchanged ═══════════════════════════════
def test_legacy_astrology_caches_and_settings_are_untouched_by_the_new_modules():
    from app.config.settings import settings
    from app.rag import embeddings, premium_knowledge
    before = (embeddings._embed_query_cached.cache_info(), dict(premium_knowledge._CACHE),
              settings.pinecone.embedding_model, settings.pinecone.embedding_dimension, settings.pinecone.namespace)
    retriever, _, _ = configured(validated("career"))
    retriever.retrieve(CAREER, Q)
    after = (embeddings._embed_query_cached.cache_info(), dict(premium_knowledge._CACHE),
             settings.pinecone.embedding_model, settings.pinecone.embedding_dimension, settings.pinecone.namespace)
    assert before == after and MODEL_REF not in str(after)


def test_a_rejected_chunk_still_cannot_get_through_a_configured_retriever():
    index = FakeIndex({"career-v1": [rec("love", 1), rec("career", 2, 0.6)]}, honor_filter=False)
    result = configured(validated("career"), index=index)[0].retrieve(CAREER, Q)
    assert result.status == "ok" and {c.persona_id for c in result.chunks} == {"career"} and result.rejected == 1
