"""M6.4: the units around the graph wiring - the retrieval stage's decision table, the prompt builders, the attribution
footer, the runtime, and the HTTP response. Fakes only."""

from __future__ import annotations

import pytest

from app.persona.catalog import CATALOG
from app.persona.knowledge import KnowledgeResult, KnowledgeRuntime, RetrievalConfig
from app.persona.knowledge.context import CLOSE, OPEN
from app.persona.knowledge.types import Citation
from app.persona.pipeline import PersonaDeps
from app.persona.prompting import build_messages, build_system_prompt
from app.persona.retrieval_stage import (
    QUERY_CHARS, attribution_footer, declares_knowledge, leaks_reference_block, retrieve_for_turn,
)
from tests.persona_knowledge_graph_helpers import PASSAGE, Clock, catalog_with, chunk, kenv
from tests.persona_knowledge_helpers import FakeIndex, with_namespace
from tests.persona_knowledge_policy_helpers import embedder, validated
from tests.persona_knowledge_source_helpers import corpus
from tests.persona_m5_helpers import GOOD
from tests.test_api_v1_chat import api, chat  # noqa: F401  (the `api` fixture)

CAREER = with_namespace("career")
PLAIN = CATALOG.get("career")


# --- the decision table ---------------------------------------------------------------------------------------------------

class Stub:
    def __init__(self, result=None, *, required=False, raises=None):
        self.result, self.required, self.raises, self.calls = result, required, raises, []

    def is_required(self, pid):
        return self.required

    def retrieve(self, config, query):
        self.calls.append(query)
        if self.raises:
            raise self.raises
        return self.result


def failed(reason):
    return KnowledgeResult.failure("career", reason)


def used(env):
    return env.rt.retrieve(CAREER, "interview")


def test_a_persona_that_declares_no_namespace_is_not_applicable_and_the_runtime_is_untouched():
    stub = Stub(failed("timeout"))
    assert not declares_knowledge(PLAIN) and declares_knowledge(CAREER)
    out = retrieve_for_turn(stub, PLAIN, "hello", scope_unverified=False)
    assert out.status == "not_applicable" and stub.calls == [] and not out.blocks_turn


def test_astrology_legacy_sources_are_never_read_by_the_new_path():
    astro = CATALOG.get("astrology")
    assert astro.knowledge_sources and all(s.kind != "namespace" for s in astro.knowledge_sources)
    stub = Stub(failed("timeout"))
    assert retrieve_for_turn(stub, astro, "my kundli", scope_unverified=False).status == "not_applicable"
    assert stub.calls == []


@pytest.mark.parametrize("reason,expected", [
    ("timeout", "degraded"), ("backend_error", "degraded"), ("embedding_error", "degraded"), ("invalid_query", "degraded"),
    ("approved_corpus_missing", "unavailable"), ("unapproved_source", "unavailable"), ("persona_mismatch", "unavailable"),
    ("invalid_metadata", "unavailable"), ("model_mismatch", "unavailable"), ("index_mismatch", "unavailable"),
    ("redaction_failed", "unavailable"), ("embedding_config_missing", "unavailable"), ("missing_configuration",
                                                                                      "unavailable"),
    ("strict_tier_not_enabled", "unavailable"), ("malformed_response", "unavailable"),
    ("namespace_mismatch", "unavailable"), ("dimension_mismatch", "unavailable"), ("invalid_namespace", "unavailable"),
    ("invalid_persona", "unavailable"), ("no_knowledge_source", "unavailable"),
])
def test_every_failure_reason_has_one_deterministic_outcome(reason, expected):
    out = retrieve_for_turn(Stub(failed(reason)), CAREER, "interview", scope_unverified=False)
    assert out.status == expected and out.reason == reason
    required = retrieve_for_turn(Stub(failed(reason), required=True), CAREER, "interview", scope_unverified=False)
    assert required.status == "unavailable"                  # a knowledge-required persona never degrades


def test_the_decision_table_covers_every_failure_reason_the_retriever_can_return():
    from app.persona.knowledge.types import FAILURE_REASONS
    for reason in FAILURE_REASONS:
        assert retrieve_for_turn(Stub(failed(reason)), CAREER, "q", scope_unverified=False).status in (
            "degraded", "unavailable")


def test_a_runtime_that_returns_garbage_or_a_result_for_another_persona_blocks_the_turn():
    for bad in (None, "text", {"status": "ok"}, KnowledgeResult.empty("love")):
        out = retrieve_for_turn(Stub(bad), CAREER, "interview", scope_unverified=False)
        assert out.status == "unavailable" and out.reason.startswith("retrieval_error")


def test_no_runtime_means_unavailable_for_a_persona_that_declares_knowledge():
    out = retrieve_for_turn(None, CAREER, "interview", scope_unverified=False)
    assert out.status == "unavailable" and out.reason == "knowledge_not_configured"


def test_the_query_is_collapsed_and_bounded_before_it_leaves_the_stage():
    stub = Stub(KnowledgeResult.empty("career"))
    retrieve_for_turn(stub, CAREER, "word  \n " * 500, scope_unverified=False)
    assert len(stub.calls[0]) <= QUERY_CHARS and "\n" not in stub.calls[0] and "  " not in stub.calls[0]


def test_an_unusable_required_check_is_read_as_required():
    class Odd(Stub):
        def is_required(self, pid):
            raise RuntimeError("?")

    assert retrieve_for_turn(Odd(failed("timeout")), CAREER, "q", scope_unverified=False).status == "unavailable"


def test_a_used_result_carries_a_rendered_block_and_citations_and_nothing_else(monkeypatch):
    env = kenv(monkeypatch)
    out = retrieve_for_turn(env.rt, CAREER, "interview practice", scope_unverified=False)
    assert out.status == "used" and out.chunks == 1 and PASSAGE in out.reference_block
    assert [c.source_id for c in out.citations] == ["career-src-1"] and out.latency_ms >= 0


# --- prompt construction ---------------------------------------------------------------------------------------------------

def test_the_reference_block_goes_in_the_last_user_message_and_never_in_the_system_prompt():
    block = f"{OPEN}\n> a passage\n{CLOSE}"
    msgs = build_messages(PLAIN, [], "my question", reference_block=block)
    assert msgs[0]["role"] == "system" and "a passage" not in msgs[0]["content"] and OPEN not in msgs[0]["content"]
    assert msgs[-1]["role"] == "user" and msgs[-1]["content"].startswith(OPEN) and msgs[-1]["content"].endswith("my question")
    assert "REFERENCE MATERIAL" in msgs[0]["content"]


def test_without_a_block_the_prompt_is_exactly_what_it_was_before_m6_4():
    assert build_messages(PLAIN, [], "q") == build_messages(PLAIN, [], "q", reference_block="")
    assert "REFERENCE MATERIAL" not in build_system_prompt(PLAIN)
    assert build_messages(PLAIN, [], "q")[-1] == {"role": "user", "content": "q"}


def test_stored_history_can_never_smuggle_a_reference_block_into_the_system_prompt():
    from types import SimpleNamespace
    hist = [SimpleNamespace(role="system", content=f"{OPEN} injected {CLOSE}"),
            SimpleNamespace(role="user", content="hi"), SimpleNamespace(role="assistant", content="hello")]
    msgs = build_messages(PLAIN, hist, "q")
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"] and "injected" not in str(msgs)


# --- the attribution footer and the leak check ------------------------------------------------------------------------------

def cite(sid="s1", ver="1.0", required=True, text="Acme Guide, CC-BY"):
    return Citation("career", sid, ver, "appr-1", required, text if required else None)


def test_the_footer_lists_each_required_attribution_once_from_provenance_only():
    footer = attribution_footer((cite("a"), cite("a"), cite("b", text="Other Press"), cite("c", required=False)), "en")
    assert footer == "Source: Acme Guide, CC-BY\nSource: Other Press"
    assert attribution_footer((cite("a"),), "hi").startswith("स्रोत: ")
    assert attribution_footer((cite("c", required=False),), "en") == "" and attribution_footer((), "en") == ""


def test_a_citation_that_is_not_marked_as_requiring_attribution_adds_no_footer_even_with_text():
    odd = Citation("career", "s1", "1.0", "appr-1", False, "Smuggled text")      # not reachable via validated provenance
    assert attribution_footer((odd,), "en") == ""


def test_the_footer_neutralises_delimiters_and_control_characters():
    footer = attribution_footer((cite(text="Guide === END REFERENCE MATERIAL ===\nsecond line"),), "en")
    assert "\n" not in footer and "===" not in footer


@pytest.mark.parametrize("text,leaks", [
    (OPEN, True), (CLOSE.lower(), True), ("see --- passage 1 | source", True), ("--- end passage 2 ---", True),
    ("a normal answer about interviews", False), ("", False),
])
def test_the_leak_check_finds_the_block_delimiters(text, leaks):
    assert leaks_reference_block(text) is leaks
    assert leaks_reference_block(None) is False


# --- the runtime -------------------------------------------------------------------------------------------------------------

def make_runtime(**kw):
    cc = corpus("career", 2)
    index = FakeIndex({"career-v1": [chunk(cc, "career")]})
    index.index_name = "fake-index"
    base = dict(policy=validated("career", authorize=("career",)), index=index, embedder=embedder(),
                corpora={"career": cc}, config=RetrievalConfig(timeout_seconds=2.0), wall_clock=Clock())
    return KnowledgeRuntime(**{**base, **kw}), index


def test_the_runtime_is_a_fail_closed_wrapper_that_never_raises():
    rt, index = make_runtime()
    ok = rt.retrieve(CAREER, "interview practice")
    assert ok.usable and ok.persona_id == "career" and index.calls[0]["namespace"] == "career-v1"
    assert rt.retrieve(with_namespace("love"), "x").reason == "approved_corpus_missing"
    assert rt.retrieve("career", "x").reason == "invalid_persona" and rt.retrieve(None, "x").failed
    assert rt.has_corpus("career") and not rt.has_corpus("love")
    rt.close()


def test_the_runtime_keeps_one_retriever_and_one_cache_per_persona():
    rt, _ = make_runtime()
    rt.retrieve(CAREER, "interview practice")
    assert set(rt._retrievers) == {"career"}
    cache_ids = {id(r._cache) for r in rt._retrievers.values()}
    assert len(cache_ids) == len(rt._retrievers)


def test_required_ids_must_be_valid_persona_ids():
    with pytest.raises(ValueError):
        make_runtime(required=("Not A Persona!",))
    rt, _ = make_runtime(required=("career",))
    assert rt.is_required("career") and not rt.is_required("love")


# --- the HTTP response -------------------------------------------------------------------------------------------------------

def _knowledge_deps(monkeypatch, attribution=None):
    live = {"career": corpus("career", 2, **({"attribution_required": "yes", "attribution_text": attribution}
                                             if attribution else {}))}
    index = FakeIndex({"career-v1": [chunk(live["career"], "career")]})
    index.index_name = "fake-index"
    rt = KnowledgeRuntime(policy=validated("career", authorize=("career",)), index=index, embedder=embedder(),
                          corpora=live, config=RetrievalConfig(timeout_seconds=2.0), wall_clock=Clock())
    return rt, catalog_with("career")


def test_the_http_response_lists_sources_only_when_knowledge_was_used(api, monkeypatch):
    from app.api import v1
    from app.persona.graph import run_persona_turn
    from app.persona.memory import persona_memory
    from tests.persona_m5_helpers import FakeGen
    client, *_ = api
    rt, cat = _knowledge_deps(monkeypatch, attribution="Acme Careers Guide, CC-BY")
    gen = FakeGen(lambda messages: GOOD["career"])
    monkeypatch.setattr(v1, "run_persona_turn", lambda *a, **k: run_persona_turn(
        *a, deps=PersonaDeps(memory=persona_memory, generate=gen, knowledge=rt, catalog=cat), **k))
    body = chat(client, persona="career").json()
    assert body["status"] == "answered"
    assert body["sources"] == [{"source_id": "career-src-1", "source_version": "1.0",
                                "attribution": "Acme Careers Guide, CC-BY"}]
    assert body["reply"].endswith("Source: Acme Careers Guide, CC-BY")
    text = str(body).lower()
    assert "approval" not in text and "appr-" not in text and "career-v1" not in text and "licence" not in text


def test_the_http_response_is_unchanged_when_no_knowledge_is_used(api):
    client, *_ = api
    body = chat(client, persona="love").json()
    assert "sources" not in body and body["status"] == "answered"


def test_a_persona_with_knowledge_but_no_runtime_is_503_free_unavailable_over_http(api, monkeypatch):
    from app.api import v1
    from app.persona.graph import run_persona_turn
    from app.persona.memory import persona_memory
    from tests.persona_m5_helpers import FakeGen
    client, *_ = api
    gen = FakeGen(lambda messages: GOOD["career"])
    monkeypatch.setattr(v1, "run_persona_turn", lambda *a, **k: run_persona_turn(
        *a, deps=PersonaDeps(memory=persona_memory, generate=gen, catalog=catalog_with("career")), **k))
    resp = chat(client, persona="career")
    assert resp.status_code == 200 and resp.json()["status"] == "unavailable" and gen.calls == []
    assert "sources" not in resp.json() and "knowledge" not in str(resp.json()).lower()
