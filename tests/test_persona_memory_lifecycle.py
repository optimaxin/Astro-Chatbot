"""M4: persona memory lifecycle - concurrency, TTL and expiry, degraded Redis, legacy Astrology compatibility and
logging. Companion to test_persona_memory.py (which holds the fake Redis and the isolation tests)."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.api.auth import Identity, scoped_session
from app.config.settings import settings
from app.memory.redis_memory import RedisMemory
from app.persona import memory as pm
from app.persona.memory import MemoryAccessDenied, PersonaMemory
from tests.test_persona_memory import (ALICE, ALL_ON, BOB, PERSONAS, FakeRedis, chat, fixed_secret, pmem, redis,  # noqa: F401
                                       texts)


# --- 9. concurrency ----------------------------------------------------------------------------------------------------

def test_concurrent_conversations_across_personas_do_not_collide(pmem):
    sessions = {p: pmem.start_session(ALICE, p) for p in PERSONAS}

    def work(persona):
        for i in range(25):
            assert pmem.append_turn(ALICE, persona, sessions[persona].session_token, f"{persona}-u{i}", f"{persona}-a{i}")
            pmem.save_state(ALICE, persona, sessions[persona].session_token, {"n": i})
        return persona

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(work, PERSONAS * 2))        # two writers per persona, same session
    for persona in PERSONAS:
        got = pmem.get_history(ALICE, persona, sessions[persona].session_token, limit=1000)
        assert len(got) == settings.redis.max_messages
        assert all(m.content.startswith(persona + "-") for m in got)


def test_concurrent_conversations_across_users_do_not_collide(pmem):
    users = [Identity("user", f"u{i}", f"user:u{i}") for i in range(12)]
    sessions = {u.key: pmem.start_session(u, "love") for u in users}

    def work(u):
        for i in range(15):
            pmem.append_turn(u, "love", sessions[u.key].session_token, f"{u.key}-q{i}", f"{u.key}-a{i}")

    with ThreadPoolExecutor(12) as pool:
        list(pool.map(work, users))
    for u in users:
        got = pmem.get_history(u, "love", sessions[u.key].session_token, limit=1000)
        assert len(got) == 30 and all(m.content.startswith(u.key + "-") for m in got), u.key


def test_concurrent_session_creation_yields_distinct_sessions(pmem, redis):
    with ThreadPoolExecutor(16) as pool:
        tokens = list(pool.map(lambda _: pmem.start_session(ALICE, "love").session_token, range(200)))
    assert len(set(tokens)) == 200
    assert len([k for k in redis.keys() if k.endswith(":meta")]) == 200


def test_a_user_pair_is_appended_atomically_even_under_contention(pmem):
    s = pmem.start_session(ALICE, "career")
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda i: pmem.append_turn(ALICE, "career", s.session_token, f"u{i}", f"a{i}"), range(15)))
    got = [m.content for m in pmem.get_history(ALICE, "career", s.session_token, limit=1000)]
    pairs = list(zip(got[0::2], got[1::2]))
    assert len(pairs) == 15 and all(u[1:] == a[1:] and u[0] == "u" and a[0] == "a" for u, a in pairs)


# --- 10. TTL, expiry, summaries ----------------------------------------------------------------------------------------

def test_every_artifact_gets_the_same_ttl(pmem, redis):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    pmem.save_state(ALICE, "love", s.session_token, {"a": 1})
    pmem.save_summary(ALICE, "love", s.session_token, "sum")
    ttls = {k.rsplit(":", 1)[1]: redis.ttl(k) for k in redis.keys()}
    assert set(ttls) == {"messages", "state", "summary", "meta"}
    assert set(ttls.values()) == {settings.redis.ttl_seconds}


def test_activity_refreshes_every_artifact_together(pmem, redis):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    pmem.save_state(ALICE, "love", s.session_token, {"a": 1})
    pmem.save_summary(ALICE, "love", s.session_token, "sum")
    redis.clock.now += settings.redis.ttl_seconds - 10
    pmem.append_turn(ALICE, "love", s.session_token, "q2", "a2")
    redis.clock.now += 100                              # past the ORIGINAL deadline
    assert len(redis.keys()) == 4 and texts(pmem, ALICE, "love", s.session_token)[-1] == "a2"


def test_an_idle_session_expires_as_a_unit_and_stays_isolated_afterwards(pmem, redis):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    pmem.save_state(ALICE, "love", s.session_token, {"a": 1})
    pmem.save_summary(ALICE, "love", s.session_token, "sum")
    redis.clock.now += settings.redis.ttl_seconds + 1
    assert redis.keys() == set()
    for call in (lambda: pmem.get_history(ALICE, "love", s.session_token),
                 lambda: pmem.append_turn(ALICE, "love", s.session_token, "late", "late")):
        with pytest.raises(MemoryAccessDenied):
            call()
    assert redis.keys() == set()                        # the expired token could not recreate anything


def test_a_session_survives_expiry_of_other_sessions(pmem, redis):
    old = chat(pmem, ALICE, "love", ("old", "old"))
    redis.clock.now += settings.redis.ttl_seconds - 50
    fresh = chat(pmem, BOB, "love", ("new", "new"))
    redis.clock.now += 100
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(ALICE, "love", old.session_token)
    assert texts(pmem, BOB, "love", fresh.session_token) == ["new", "new"]


def test_summary_and_state_are_bounded_and_isolated(pmem):
    a = pmem.start_session(ALICE, "health")
    b = pmem.start_session(BOB, "health")
    assert pmem.save_summary(ALICE, "health", a.session_token, "x" * pm.MAX_SUMMARY_CHARS)
    assert not pmem.save_summary(ALICE, "health", a.session_token, "x" * (pm.MAX_SUMMARY_CHARS + 1))
    pmem.save_state(ALICE, "health", a.session_token, {"allergy": "none"})
    assert pmem.get_summary(BOB, "health", b.session_token) is None and pmem.get_state(BOB, "health", b.session_token) == {}


def test_history_is_capped_like_the_legacy_path(pmem):
    s = pmem.start_session(ALICE, "love")
    for i in range(30):
        pmem.append_turn(ALICE, "love", s.session_token, f"u{i}", f"a{i}")
    got = pmem.get_history(ALICE, "love", s.session_token, limit=1000)
    assert len(got) == settings.redis.max_messages and got[-1].content == "a29"


@pytest.mark.parametrize("limit", [0, -1, None])
def test_history_window_edge_cases(pmem, limit):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    assert isinstance(pmem.get_history(ALICE, "love", s.session_token, limit=limit), list)


# --- 11. an unavailable Redis degrades, and never opens a door -----------------------------------------------------

def test_redis_down_degrades_without_bypassing_ownership(pmem, redis):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    redis.fail = True
    assert pmem.get_history(ALICE, "love", s.session_token) == []
    assert pmem.append_turn(ALICE, "love", s.session_token, "u", "a") is False
    assert pmem.get_state(ALICE, "love", s.session_token) == {} and pmem.get_summary(ALICE, "love", s.session_token) is None
    with pytest.raises(MemoryAccessDenied):             # a forged or foreign token is still rejected
        pmem.get_history(BOB, "love", s.session_token)
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(ALICE, "career", s.session_token)


def test_start_session_reports_when_it_could_not_persist(pmem, redis):
    redis.fail = True
    s = pmem.start_session(ALICE, "love")
    assert s.persisted is False and s.session_token.startswith("p1.")


def test_no_redis_configured_means_empty_reads_and_false_writes(monkeypatch):
    mem = RedisMemory()
    monkeypatch.setattr(type(mem), "configured", property(lambda self: False))
    pm_ = PersonaMemory(mem, flags=ALL_ON)
    s = pm_.start_session(ALICE, "love")
    assert pm_.get_history(ALICE, "love", s.session_token) == []
    assert pm_.append_turn(ALICE, "love", s.session_token, "u", "a") is False


# --- 12. legacy Astrology compatibility ---------------------------------------------------------------------------

def test_legacy_scoped_session_contract_is_unchanged():
    assert scoped_session(Identity("user", "u1", "user:u1"), "s1") == "user:u1|s1"
    assert scoped_session(Identity("anon", "anon:x", "anon:x"), "s1") == "anon:x|s1"
    assert scoped_session(Identity("legacy", "u1", "legacy:u1"), "s1") == "s1"


@pytest.mark.parametrize("session_id", ["pmem:v1:abc:love:xyz", "x:messages", "pmem", "../pmem:v1", "\n", "*"])
@pytest.mark.parametrize("identity", [ALICE, Identity("anon", "anon:x", "anon:x"), Identity("legacy", "u", "legacy:u")])
def test_no_legacy_session_id_can_name_a_new_namespace_key(redis, session_id, identity):
    legacy_key = redis.mem._messages_key(scoped_session(identity, session_id))
    assert legacy_key.startswith("chat:") and not legacy_key.startswith("pmem:")
    assert redis.mem._state_key(scoped_session(identity, session_id)).startswith("chat:")


def test_legacy_and_persona_memory_coexist_without_touching_each_other(pmem, redis):
    legacy_id = scoped_session(ALICE, "kundli-abc")
    redis.mem.save_message(legacy_id, "user", "legacy question")
    redis.mem.save_session_state(legacy_id, {"last_intent": "career"})
    s = chat(pmem, ALICE, "astrology", ("new question", "new answer"))
    assert [m.content for m in redis.mem.get_history(legacy_id)] == ["legacy question"]
    assert texts(pmem, ALICE, "astrology", s.session_token) == ["new question", "new answer"]
    redis.mem.clear_session(legacy_id)                       # legacy deletion leaves the new session alone
    assert texts(pmem, ALICE, "astrology", s.session_token) == ["new question", "new answer"]
    pmem.delete_session(ALICE, "astrology", s.session_token)  # and the reverse
    redis.mem.save_message(legacy_id, "user", "again")
    assert [m.content for m in redis.mem.get_history(legacy_id)] == ["again"]


def test_persona_memory_only_ever_writes_pmem_keys_and_never_legacy_ones(pmem, redis):
    redis.mem.save_message("chat-legacy", "user", "x")
    legacy = redis.keys()
    for persona in PERSONAS:
        s = chat(pmem, ALICE, persona, ("q", "a"))
        pmem.save_state(ALICE, persona, s.session_token, {"a": 1})
        pmem.save_summary(ALICE, persona, s.session_token, "s")
        pmem.delete_session(ALICE, persona, s.session_token)
    assert redis.keys() == legacy
    chat(pmem, ALICE, "love", ("q", "a"))
    assert all(k.startswith("pmem:v1:") for k in redis.keys() - legacy)


def test_persona_memory_never_touches_the_astrology_chart_cache_or_request_owner_keys(pmem, redis):
    redis.mem.save_chart_facts("alice-id", {"lagna": "Aries"})
    redis.mem.set_request_owner("req-1", "user:alice-id")
    before = {k: redis.strings[k] for k in redis.strings}
    s = chat(pmem, ALICE, "love", ("q", "a"))
    pmem.delete_session(ALICE, "love", s.session_token)
    assert {k: redis.strings[k] for k in redis.strings} == before


def test_the_new_module_has_no_http_surface_and_the_legacy_routes_are_unchanged():
    from app.api.server import app

    paths = {getattr(r, "path", "") for r in app.routes}
    assert not any("session" in p and "api/v1" in p for p in paths)
    assert {"/chat", "/chat/history", "/personas", "/feedback", "/health"} <= paths


# --- 13. logging ---------------------------------------------------------------------------------------------------------

def test_logs_never_contain_user_ids_tokens_or_message_text(pmem, redis, caplog):
    with caplog.at_level(logging.DEBUG):
        s = pmem.start_session(ALICE, "love")
        pmem.append_turn(ALICE, "love", s.session_token, "zorblax confidential message", "zorblax reply")
        pmem.save_summary(ALICE, "love", s.session_token, "zorblax summary")
        with pytest.raises(MemoryAccessDenied):
            pmem.get_history(BOB, "love", s.session_token)
        redis.fail = True
        pmem.append_turn(ALICE, "love", s.session_token, "zorblax again", "zorblax again")
        pmem.get_history(ALICE, "love", s.session_token)
        redis.fail = False
        pmem.delete_session(ALICE, "love", s.session_token)
    blob = " ".join(r.getMessage() + " " + str(r.__dict__) for r in caplog.records)
    assert "zorblax" not in blob and "alice" not in blob.lower() and s.session_token not in blob
    assert any(r.name.endswith("persona.memory") for r in caplog.records)
