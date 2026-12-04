"""Redis resilience: the circuit breaker, quota detection, and short timeout
added to `app.memory.redis_memory`, plus proof that a fully-unavailable Redis
never stops the chatbot from generating a real, correct answer.

No live Upstash connection is used anywhere in this file: Redis is faked by
patching `upstash_redis.Redis` (the class `RedisMemory._connect()` imports
and constructs) with objects that raise on demand, so the REAL `_connect()`
code path — circuit gate, timeout-setting attempt, `_GuardedClient` wrap —
runs exactly as it does in production.
"""

from __future__ import annotations

import dataclasses
import time

import pytest

from app.memory.redis_memory import (
    RedisMemory,
    _Circuit,
    _GuardedClient,
    _is_quota_error,
    _QUOTA_COOLDOWN_SECONDS,
    _COOLDOWN_SECONDS,
    _FAILURE_THRESHOLD,
)
from tests.llm_fakes import reply, use_nvidia
from tests.test_chatbot_mvp import FakeRedis


# ── a clock the tests move by hand, like the LLM gateway's own breaker tests ──
class VirtualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ConnectionRefused(Exception):
    pass


class OperationTimeout(Exception):
    pass


class QuotaExceeded(Exception):
    def __str__(self) -> str:  # Upstash's own wording
        return "ERR max requests limit exceeded. Limit: 500000, Usage: 500000"


class FailingRedis:
    """Stands in for `upstash_redis.Redis`: every call raises the given
    exception until `healthy` is set, then behaves like a normal in-memory
    fake. No `_http` attribute on purpose — exercises the "could not set an
    explicit timeout" fallback path, which must not raise either."""

    def __init__(self, exc: Exception | None, calls: list[str] | None = None) -> None:
        self._exc = exc
        self._backing = FakeRedis()
        self.calls = calls if calls is not None else []

    def heal(self) -> None:
        self._exc = None

    def pipeline(self):
        """`FakeRedis` has no real pipeline; a minimal stand-in is enough to
        prove `_GuardedClient` wraps whatever `.pipeline()` returns."""
        queued: list[tuple[str, tuple, dict]] = []
        outer = self

        class _FakePipe:
            def __getattr__(_self, name):
                def queue(*args, **kwargs):
                    queued.append((name, args, kwargs))
                    return _self
                return queue

            def exec(_self):
                outer.calls.append("pipeline.exec")
                if outer._exc is not None:
                    raise outer._exc
                return [getattr(outer._backing, name)(*args, **kwargs) for name, args, kwargs in queued]

        return _FakePipe()

    def __getattr__(self, name):
        backing_attr = getattr(self._backing, name)

        def call(*args, **kwargs):
            self.calls.append(name)
            if self._exc is not None:
                raise self._exc
            return backing_attr(*args, **kwargs)

        return call


@pytest.fixture
def clock() -> VirtualClock:
    return VirtualClock()


@pytest.fixture
def redis_cls(monkeypatch):
    """Patches `upstash_redis.Redis` to `factory()` so `_connect()` builds a
    `FailingRedis` instead of a real connection."""

    def patch(factory):
        import upstash_redis

        monkeypatch.setattr(upstash_redis, "Redis", lambda url, token: factory())

    return patch


@pytest.fixture
def configured_memory(monkeypatch, clock) -> RedisMemory:
    mem = RedisMemory(clock=clock)
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    return mem


# ── 1. the circuit breaker itself ─────────────────────────────────────────
def test_circuit_starts_closed_and_allows_a_call(clock) -> None:
    c = _Circuit()
    assert c.allow(clock) is True


def test_circuit_opens_after_the_failure_threshold(clock) -> None:
    c = _Circuit()
    for _ in range(_FAILURE_THRESHOLD - 1):
        c.record_failure(ConnectionRefused("refused"), clock)
        assert c.allow(clock) is True, "must not open before the threshold"
    c.record_failure(ConnectionRefused("refused"), clock)
    assert c.allow(clock) is False


def test_circuit_closes_after_the_cooldown_and_a_successful_trial(clock) -> None:
    c = _Circuit()
    for _ in range(_FAILURE_THRESHOLD):
        c.record_failure(ConnectionRefused("refused"), clock)
    assert c.allow(clock) is False
    clock.advance(_COOLDOWN_SECONDS + 1)
    assert c.allow(clock) is True, "half-open: exactly one trial must be let through"
    assert c.allow(clock) is False, "a second caller must not get a trial at the same time"
    c.record_success()
    assert c.allow(clock) is True


def test_a_reopened_trial_failure_restarts_the_cooldown(clock) -> None:
    c = _Circuit()
    for _ in range(_FAILURE_THRESHOLD):
        c.record_failure(ConnectionRefused("refused"), clock)
    clock.advance(_COOLDOWN_SECONDS + 1)
    assert c.allow(clock) is True
    c.record_failure(ConnectionRefused("still down"), clock)
    assert c.allow(clock) is False
    clock.advance(_COOLDOWN_SECONDS - 1)
    assert c.allow(clock) is False, "the cooldown must restart from the trial failure, not the first one"


def test_a_quota_error_opens_the_circuit_on_the_first_failure(clock) -> None:
    c = _Circuit()
    c.record_failure(QuotaExceeded(), clock)
    assert c.allow(clock) is False, "a quota error must not wait for the normal failure threshold"
    clock.advance(_COOLDOWN_SECONDS + 1)
    assert c.allow(clock) is False, "the quota cooldown is much longer than the normal one"
    clock.advance(_QUOTA_COOLDOWN_SECONDS)
    assert c.allow(clock) is True


def test_quota_detection_matches_upstashs_own_wording() -> None:
    assert _is_quota_error(QuotaExceeded())
    assert not _is_quota_error(ConnectionRefused("connection refused"))
    assert not _is_quota_error(OperationTimeout("timed out"))


def test_a_success_fully_resets_the_circuit(clock) -> None:
    c = _Circuit()
    c.record_failure(QuotaExceeded(), clock)
    c.record_success()
    assert c.allow(clock) is True
    snap = c.snapshot(clock)
    assert snap["state"] == "closed" and snap["failures"] == 0


# ── 2. the guarded client proxy ───────────────────────────────────────────
def test_guarded_client_records_success_and_forwards_the_result(clock) -> None:
    c = _Circuit()
    inner = FailingRedis(None)
    guarded = _GuardedClient(inner, c, clock)
    assert guarded.set("k", "v") == "OK"
    assert guarded.get("k") == "v"
    assert c.snapshot(clock)["failures"] == 0


def test_guarded_client_records_failure_and_still_raises(clock) -> None:
    c = _Circuit()
    inner = FailingRedis(ConnectionRefused("refused"))
    guarded = _GuardedClient(inner, c, clock)
    with pytest.raises(ConnectionRefused):
        guarded.get("k")
    assert c.snapshot(clock)["failures"] == 1


def test_guarded_client_wraps_a_pipeline_too(clock) -> None:
    c = _Circuit()
    inner = FailingRedis(None)
    guarded = _GuardedClient(inner, c, clock)
    pipe = guarded.pipeline()
    assert isinstance(pipe, _GuardedClient)
    pipe.rpush("k", "v")
    assert pipe.exec() is not None


# ── 3. RedisMemory through the real _connect() path (scenarios 2-6) ──────
def test_scenario_quota_exhausted_every_method_degrades_safely(configured_memory, redis_cls) -> None:
    redis_cls(lambda: FailingRedis(QuotaExceeded()))
    mem = configured_memory
    assert mem.get_chart_facts("u1") is None
    assert mem.save_chart_facts("u1", {"lagna": "Pisces"}) is False
    assert mem.get_history("s1") == []
    assert mem.save_message("s1", "user", "hi") is False
    assert mem.check_rate_limit("ip:1", 10, 60) == (True, 10), "rate limiting must fail OPEN"
    ok, detail = mem.ping()
    assert ok is False and "quota" in detail.lower()


def test_scenario_connection_refused(configured_memory, redis_cls) -> None:
    redis_cls(lambda: FailingRedis(ConnectionRefused("Connection refused")))
    mem = configured_memory
    assert mem.get_history("s1") == []
    assert mem.save_turn("s1", "q", "a", {}) is False


def test_scenario_operation_timeout(configured_memory, redis_cls) -> None:
    redis_cls(lambda: FailingRedis(OperationTimeout("timed out")))
    mem = configured_memory
    assert mem.get_session_state("s1") == {}
    assert mem.save_session_state("s1", {"k": "v"}) is False


class _ReadOnlyFailingRedis(FailingRedis):
    """Fails `get` specifically; every other command behaves normally — proves
    one bad READ is not conflated with an unrelated WRITE's own outcome."""

    def __init__(self) -> None:
        super().__init__(None)

    def get(self, *args, **kwargs):
        self.calls.append("get")
        raise ConnectionRefused("read side down")


def test_scenario_read_failure_does_not_block_an_unrelated_write(configured_memory, redis_cls) -> None:
    redis_cls(_ReadOnlyFailingRedis)
    mem = configured_memory
    assert mem.get_chart_facts("u1") is None
    assert mem.save_chart_facts("u2", {"lagna": "Pisces"}) is True, \
        "a failing read must not stop an independent write from succeeding"


def test_scenario_unavailable_for_many_consecutive_requests_does_not_hammer_upstash(
    configured_memory, redis_cls,
) -> None:
    """Do not implement an unlimited retry mechanism: after the circuit opens,
    further calls must be skipped locally (no real attempt), not keep hitting
    a dead Upstash on every one of many consecutive requests."""
    calls: list[str] = []
    redis_cls(lambda: FailingRedis(ConnectionRefused("down"), calls=calls))
    mem = configured_memory
    for _ in range(20):
        mem.get_history("s1")
    # Only `_FAILURE_THRESHOLD` real attempts should have reached Upstash;
    # the rest were skipped by the open circuit.
    assert len(calls) == _FAILURE_THRESHOLD, calls


def test_scenario_redis_recovers_after_being_unavailable(configured_memory, redis_cls) -> None:
    holder: dict[str, FailingRedis] = {}

    def factory():
        inst = FailingRedis(ConnectionRefused("down"))
        holder["instance"] = inst
        return inst

    redis_cls(factory)
    mem = configured_memory
    for _ in range(_FAILURE_THRESHOLD):
        mem.get_history("s1")
    assert mem.get_history("s1") == [], "circuit now open"

    holder["instance"].heal()
    mem._clock.advance(_COOLDOWN_SECONDS + 1)  # type: ignore[attr-defined]
    mem.save_message("s1", "user", "back online")
    assert [m.content for m in mem.get_history("s1")] == ["back online"], \
        "normal operation must resume automatically once Upstash heals"


# ── 4. end-to-end: the chatbot still answers with Redis fully unavailable ──
GOOD_EN = "Your 7th lord Jupiter sits in your 3rd house, which traditionally favours meeting someone through your circle."
GOOD_HI = "आपकी कुंडली में सप्तम भाव का स्वामी बृहस्पति तृतीय भाव में बैठा है।"
GOOD_HL = "Aapke 7th lord Jupiter 3rd house mein baitha hai, jo rishton ke liye accha hai."


@pytest.fixture
def unavailable_redis(monkeypatch):
    """Simulates "Redis unavailable for the entire request" at the API layer:
    every method call raises, exactly like scenario 7/8 in the brief."""
    import upstash_redis
    from app.memory.redis_memory import memory as singleton

    monkeypatch.setattr(upstash_redis, "Redis", lambda url, token: FailingRedis(ConnectionRefused("down")))
    monkeypatch.setattr(type(singleton), "configured", property(lambda self: True))
    monkeypatch.setattr(singleton, "_client", None)
    monkeypatch.setattr(singleton, "_circuit", _Circuit())


@pytest.mark.parametrize("question,style,script_reply", [
    ("What is my current dasha about?", "english", GOOD_EN),
    ("मेरी वर्तमान दशा के बारे में बताएं?", "hindi", GOOD_HI),
    ("mera love life ke baare mae btaa", "whatsapp_hinglish", GOOD_HL),
])
def test_a_turn_completes_and_calls_the_llm_with_redis_fully_down(
    monkeypatch, kundli, retrieval, unavailable_redis, question, style, script_reply,
) -> None:
    from app.graph import chatbot_graph
    from app.nodes import context as context_node, rag as rag_node
    from app.graph.chatbot_graph import run_turn

    monkeypatch.setattr(context_node, "get_kundli", lambda user_id: kundli)
    monkeypatch.setattr(rag_node, "retrieve", lambda *a, **k: retrieval)
    monkeypatch.setattr(chatbot_graph, "settings",
                        dataclasses.replace(chatbot_graph.settings, enable_evaluation=False))

    # Two scripted replies: the hybrid classifier resolves most of these
    # questions by keyword alone (no LLM call), but a script with a spare
    # intent-classification reply first means the test passes either way.
    _, client = use_nvidia(monkeypatch, [reply('{"intent": "general_astrology", "confidence": 0.9}'),
                                         reply(script_reply)])
    state = run_turn(question, "redis-down-session", "redis-down-user", response_style=style)

    assert state.get("generation_failed") is not True, state.get("errors")
    assert state["response"].strip(), "a real answer must ship, not an empty one"
    assert state["response"] != (
        "I'm having trouble reaching my astrology model right now, so I'd rather not "
        "guess at an answer. Could you try again in a moment?"
    ), "a Redis outage must never masquerade as an LLM outage"
    assert len(client.requests) > 0, "the LLM must actually have been called"


def test_a_follow_up_turn_also_survives_with_redis_down(
    monkeypatch, kundli, retrieval, unavailable_redis,
) -> None:
    """Conversation history is unavailable (Redis is down), so there is
    nothing to retrieve — the turn must still proceed statelessly rather
    than crash looking for it."""
    from app.graph import chatbot_graph
    from app.nodes import context as context_node, rag as rag_node
    from app.graph.chatbot_graph import run_turn

    monkeypatch.setattr(context_node, "get_kundli", lambda user_id: kundli)
    monkeypatch.setattr(rag_node, "retrieve", lambda *a, **k: retrieval)
    monkeypatch.setattr(chatbot_graph, "settings",
                        dataclasses.replace(chatbot_graph.settings, enable_evaluation=False))

    _, client = use_nvidia(monkeypatch, [reply('{"intent": "career", "confidence": 0.9}'), reply(GOOD_EN)])
    state = run_turn("And what about my career?", "redis-down-followup", "redis-down-user2",
                     response_style="english")
    assert state.get("generation_failed") is not True
    assert state["response"].strip()
    assert len(client.requests) > 0
