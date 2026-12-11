"""M6.1: cache isolation, concurrency and log hygiene of the persona retriever. Fake index and embedder only."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.persona.knowledge import BoundedTTLCache, PersonaKnowledgeRetriever, RetrievalConfig
from app.persona.knowledge.cache import embedding_key, result_key
from tests.persona_knowledge_helpers import PERSONAS, FakeEmbedder, FakeIndex, full_corpus, make, rec, with_namespace

Q = "how do I handle this situation"


# ══ 6. cache isolation ════════════════════════════════════════════════
def test_cache_keys_differ_for_every_dimension_and_fields_cannot_bleed():
    base = ("love", "love-v1", "m1", "text")
    keys = {
        embedding_key(*base), embedding_key("career", *base[1:]), embedding_key(base[0], "love-v2", *base[2:]),
        embedding_key(*base[:2], "m2", "text"), embedding_key(*base[:3], "other"),
        result_key(*base, 4, 0.1), result_key(*base, 3, 0.1), result_key(*base, 4, 0.2),
        result_key("career", *base[1:], 4, 0.1), result_key(base[0], "love-v2", *base[2:], 4, 0.1),
        result_key(*base[:2], "m2", "text", 4, 0.1), result_key(*base[:3], "other", 4, 0.1),
    }
    assert len(keys) == 12
    assert embedding_key("ab", "c", "m", "t") != embedding_key("a", "bc", "m", "t")


def test_the_same_question_for_two_personas_is_never_served_from_one_cache_entry():
    retriever, index, emb = make()
    love = retriever.retrieve(with_namespace("love"), Q)
    career = retriever.retrieve(with_namespace("career"), Q)
    assert len(index.calls) == 2 and len(emb.calls) == 2
    assert {c.persona_id for c in love.chunks} == {"love"} and {c.persona_id for c in career.chunks} == {"career"}
    assert not love.cached and not career.cached


def test_the_same_question_under_two_embedding_models_is_cached_separately():
    shared, index = BoundedTTLCache(), FakeIndex(full_corpus())
    one, two = FakeEmbedder("provider/model@1"), FakeEmbedder("provider/model@2")
    persona = with_namespace("love")
    PersonaKnowledgeRetriever(index, one, cache=shared).retrieve(persona, Q)
    PersonaKnowledgeRetriever(index, two, cache=shared).retrieve(persona, Q)
    assert len(one.calls) == 1 and len(two.calls) == 1 and len(index.calls) == 2


def test_a_repeat_by_the_same_persona_is_a_cache_hit_and_is_marked_so():
    retriever, index, emb = make()
    first = retriever.retrieve(with_namespace("love"), Q)
    second = retriever.retrieve(with_namespace("love"), "  how  do I handle this\nsituation  ")
    assert not first.cached and second.cached and first.chunks == second.chunks
    assert len(index.calls) == 1 and len(emb.calls) == 1


def test_a_changed_top_k_or_namespace_version_is_not_a_cache_hit():
    retriever, index, _ = make({**full_corpus(), "love-v2": [rec("love", 9, 0.95)]})
    retriever.retrieve(with_namespace("love", top_k=4), Q)
    retriever.retrieve(with_namespace("love", top_k=4), Q, top_k=2)
    retriever.retrieve(with_namespace("love", "love-v2"), Q)
    assert len(index.calls) == 3


def test_failures_are_never_cached():
    index = FakeIndex(full_corpus(), raises=RuntimeError("down"))
    retriever = PersonaKnowledgeRetriever(index, FakeEmbedder())
    persona = with_namespace("love")
    assert retriever.retrieve(persona, Q).failed
    index.raises = None
    assert retriever.retrieve(persona, Q).status == "ok"


def test_a_result_with_rejected_chunks_is_not_cached_so_the_signal_keeps_firing():
    retriever, index, _ = make({"love-v1": [rec("love", 1), rec("career", 2)]}, honor_filter=False)
    persona = with_namespace("love")
    assert retriever.retrieve(persona, Q).rejected == 1
    assert retriever.retrieve(persona, Q).rejected == 1 and len(index.calls) == 2


def test_a_cached_entry_for_another_persona_is_never_served():
    cache = BoundedTTLCache()
    index, emb = FakeIndex(full_corpus()), FakeEmbedder()
    retriever = PersonaKnowledgeRetriever(index, emb, cache=cache)
    love = retriever.retrieve(with_namespace("love"), Q)
    cache.clear()
    cache.put(result_key("career", "career-v1", "fake/embed@1", Q, 4, 0.10), love)   # poisoned under career's key
    result = retriever.retrieve(with_namespace("career"), Q)
    assert result.persona_id == "career" and {c.persona_id for c in result.chunks} == {"career"}
    assert not result.cached


def test_cache_entries_expire_and_the_cache_is_bounded():
    now = [0.0]
    cache = BoundedTTLCache(max_entries=2, ttl_seconds=10, clock=lambda: now[0])
    cache.put(("a",), 1)
    cache.put(("b",), 2)
    cache.put(("c",), 3)
    assert len(cache) == 2 and cache.get(("a",)) is None and cache.get(("c",)) == 3
    now[0] = 11
    assert cache.get(("c",)) is None
    with pytest.raises(ValueError):
        BoundedTTLCache(max_entries=0)


def test_the_legacy_global_caches_are_not_touched():
    from app.rag import embeddings, premium_knowledge
    before = (embeddings._embed_query_cached.cache_info(), dict(premium_knowledge._CACHE))
    make()[0].retrieve(with_namespace("love"), Q)
    assert (embeddings._embed_query_cached.cache_info(), dict(premium_knowledge._CACHE)) == before


# ══ 7. concurrency ════════════════════════════════════════════════════
def test_concurrent_requests_for_different_personas_never_share_content():
    index = FakeIndex(full_corpus(), delay=0.002)
    retriever = PersonaKnowledgeRetriever(index, FakeEmbedder(),
                                          config=RetrievalConfig(timeout_seconds=5, max_workers=16),
                                          allow_strict_tier=True)
    personas = {p: with_namespace(p) for p in PERSONAS}

    def work(i):
        pid = PERSONAS[i % 4]
        return pid, retriever.retrieve(personas[pid], f"{Q} {i % 5}")

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(work, range(160)))
    assert all(r.status == "ok" and r.persona_id == pid and {c.persona_id for c in r.chunks} == {pid}
               for pid, r in outcomes)
    assert index.calls
    for call in index.calls:
        persona = call["filter"]["persona"]["$eq"]
        assert call["namespace"] == f"{persona}-v1"
    retriever.close()


def test_concurrent_requests_for_one_persona_are_independent():
    retriever, _, _ = make()
    persona = with_namespace("career")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda i: retriever.retrieve(persona, f"question {i}"), range(40)))
    assert all(r.status == "ok" and {c.persona_id for c in r.chunks} == {"career"} for r in results)


# ══ 8. logging and privacy ════════════════════════════════════════════
def test_failures_never_log_the_query_the_error_text_or_chunk_content(caplog):
    secret = "MY-SECRET-QUERY-8841"
    caplog.set_level(logging.DEBUG, logger="app.persona.knowledge")
    for kw in ({"raises": RuntimeError("leaky-error-text " + secret)},
               {"corpus": {"love-v1": [rec("career", 1, text="leaky-chunk-text")]}, "honor_filter": False},
               {"response": {"matches": "bad"}}):
        retriever, _, _ = make(**kw)
        retriever.retrieve(with_namespace("love"), f"please help with {secret}")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert logged and secret not in logged and "leaky" not in logged


def test_an_injected_empty_cache_is_the_one_that_is_used():
    """Regression: `cache or default` replaced an injected cache that was merely empty (len 0 is falsy)."""
    shared = BoundedTTLCache()
    assert len(shared) == 0
    retriever = PersonaKnowledgeRetriever(FakeIndex(full_corpus()), FakeEmbedder(), cache=shared)
    retriever.retrieve(with_namespace("love"), Q)
    assert len(shared) == 2          # the query embedding and the result
    assert {key[0] for key in shared._data} == {"emb", "res"}
    assert all(key[1] == "love" and key[2] == "love-v1" for key in shared._data)
