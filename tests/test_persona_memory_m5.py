"""M5 corrections to the M4 persona memory: bounded state, a stable shared signing secret, the one-turn-per-session lease,
and the memory layer driven through the REAL `upstash_redis` client (its command encoding and result decoding) against an
in-process HTTP transport - no network, no Redis, no credentials."""

from __future__ import annotations

import base64
import dataclasses
import json

import httpx
import pytest

from app.config.settings import settings
from app.memory.redis_memory import RedisMemory, _GuardedClient
from app.persona import memory as pm
from app.persona.memory import (
    MAX_STATE_BYTES, MAX_STATE_FIELDS, MemoryAccessDenied, MemoryNotConfigured, PersonaMemory, TURN_LEASE_SECONDS,
)
from tests.persona_m5_helpers import ALICE, ALL_ON, BOB, make_env
from tests.test_persona_memory import FakeRedis


@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch)


@pytest.fixture
def session(env):
    return env.mem.start_session(ALICE, "love").session_token


def set_settings(**groups):
    """Replace frozen settings groups for one test (restored by the autouse fixture below)."""
    for name, value in groups.items():
        _RESTORE.append((name, getattr(settings, name)))
        object.__setattr__(settings, name, value)


_RESTORE: list[tuple[str, object]] = []


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    while _RESTORE:
        name, old = _RESTORE.pop()
        object.__setattr__(settings, name, old)


# --- 1. bounded state ---------------------------------------------------------------------------------------------

def test_state_within_limits_round_trips(env, session):
    assert env.mem.save_state(ALICE, "love", session, {"turns": 3, "lang": "en", "nested": {"a": [1, 2]}})
    assert env.mem.get_state(ALICE, "love", session) == {"turns": 3, "lang": "en", "nested": {"a": [1, 2]}}


def test_too_many_fields_are_rejected_and_nothing_is_written(env, session):
    assert env.mem.save_state(ALICE, "love", session, {f"k{i}": i for i in range(MAX_STATE_FIELDS)})
    assert not env.mem.save_state(ALICE, "love", session, {"one_more": 1})
    assert "one_more" not in env.mem.get_state(ALICE, "love", session)
    assert not env.mem.save_state(ALICE, "love", env.mem.start_session(ALICE, "love").session_token,
                                  {f"k{i}": i for i in range(MAX_STATE_FIELDS + 1)})


def test_the_limit_applies_to_the_merged_state_not_each_write(env, session):
    half = {f"a{i}": "x" * 400 for i in range(MAX_STATE_BYTES // 1000)}
    assert env.mem.save_state(ALICE, "love", session, half)
    assert not env.mem.save_state(ALICE, "love", session, {f"b{i}": "y" * 400 for i in range(MAX_STATE_BYTES // 400)})
    assert set(env.mem.get_state(ALICE, "love", session)) == set(half)


def test_one_oversized_value_is_rejected(env, session):
    assert not env.mem.save_state(ALICE, "love", session, {"blob": "z" * (MAX_STATE_BYTES + 1)})
    assert env.mem.get_state(ALICE, "love", session) == {}


@pytest.mark.parametrize("key", ["", "a" * 65, "a b", "a:b", "a|b", "../x", "k\n", "é", "*", 7, None, ("a",)])
def test_state_keys_are_bounded_and_have_a_closed_alphabet(env, session, key):
    assert not env.mem.save_state(ALICE, "love", session, {key: 1})
    assert env.mem.get_state(ALICE, "love", session) == {}


def test_a_key_of_exactly_the_limit_is_accepted(env, session):
    assert env.mem.save_state(ALICE, "love", session, {"k" * 64: 1})


def test_state_limits_are_checked_after_authorisation(env, session):
    with pytest.raises(MemoryAccessDenied):
        env.mem.save_state(BOB, "love", session, {"k": 1})


# --- 2. a stable shared signing secret -----------------------------------------------------------------------------

def secrets_env(monkeypatch, *, secret: str, env_name: str):
    set_settings(auth=dataclasses.replace(settings.auth, session_secret=secret), deployment_env=env_name)


def fresh_memory():
    rm = RedisMemory()
    rm._client = FakeRedis()
    return PersonaMemory(rm, flags=ALL_ON), rm


def test_production_without_a_stable_secret_refuses_rather_than_using_a_process_key(monkeypatch):
    for secret in ("", "too-short"):
        secrets_env(monkeypatch, secret=secret, env_name="production")
        mem, _ = fresh_memory()
        with pytest.raises(MemoryNotConfigured):
            mem.start_session(ALICE, "love")


@pytest.mark.parametrize("env_name", ["production", "staging", "development"])
def test_a_long_enough_secret_works_in_every_environment(monkeypatch, env_name):
    secrets_env(monkeypatch, secret="k" * 40, env_name=env_name)
    monkeypatch.setattr(type(RedisMemory()), "configured", property(lambda self: True))
    mem, _ = fresh_memory()
    token = mem.start_session(ALICE, "love").session_token
    assert mem.append_turn(ALICE, "love", token, "a", "b")


def test_development_may_use_a_process_local_key(monkeypatch):
    secrets_env(monkeypatch, secret="", env_name="development")
    monkeypatch.setattr(type(RedisMemory()), "configured", property(lambda self: True))
    mem, _ = fresh_memory()
    token = mem.start_session(ALICE, "love").session_token
    assert mem.append_turn(ALICE, "love", token, "a", "b")


def test_two_workers_with_the_same_secret_accept_each_others_tokens_and_different_secrets_do_not(monkeypatch):
    monkeypatch.setattr(type(RedisMemory()), "configured", property(lambda self: True))
    shared = FakeRedis()
    rm1, rm2 = RedisMemory(), RedisMemory()
    rm1._client = rm2._client = shared
    w1, w2 = PersonaMemory(rm1, flags=ALL_ON), PersonaMemory(rm2, flags=ALL_ON)
    set_settings(auth=dataclasses.replace(settings.auth, session_secret="a" * 40), deployment_env="production")
    token = w1.start_session(ALICE, "love").session_token
    assert w2.append_turn(ALICE, "love", token, "from worker two", "ok")
    set_settings(auth=dataclasses.replace(settings.auth, session_secret="b" * 40))   # a misconfigured worker
    with pytest.raises(MemoryAccessDenied):
        w2.get_history(ALICE, "love", token)


def test_a_missing_secret_never_reaches_redis(monkeypatch):
    secrets_env(monkeypatch, secret="", env_name="production")
    monkeypatch.setattr(type(RedisMemory()), "configured", property(lambda self: True))
    mem, rm = fresh_memory()
    with pytest.raises(MemoryNotConfigured):
        mem.start_session(ALICE, "love")
    assert rm._client.keys() == set() and rm._client.calls == []


# --- 3. the turn lease ----------------------------------------------------------------------------------------------

def test_only_one_lease_per_session_at_a_time(env, session):
    first = env.mem.begin_turn(ALICE, "love", session)
    assert first is not None and first.held
    assert env.mem.begin_turn(ALICE, "love", session) is None
    env.mem.end_turn(first)
    assert env.mem.begin_turn(ALICE, "love", session) is not None


def test_leases_of_different_sessions_users_and_personas_are_independent(env):
    sessions = [(ALICE, "love", env.mem.start_session(ALICE, "love").session_token),
                (ALICE, "love", env.mem.start_session(ALICE, "love").session_token),
                (ALICE, "career", env.mem.start_session(ALICE, "career").session_token),
                (BOB, "love", env.mem.start_session(BOB, "love").session_token)]
    assert all(env.mem.begin_turn(o, p, t) is not None for o, p, t in sessions)


def test_an_unreleased_lease_expires_on_its_own(env, session):
    assert env.mem.begin_turn(ALICE, "love", session) is not None
    env.redis.clock.now += TURN_LEASE_SECONDS - 1
    assert env.mem.begin_turn(ALICE, "love", session) is None
    env.redis.clock.now += 2
    assert env.mem.begin_turn(ALICE, "love", session) is not None


def test_a_late_release_does_not_free_somebody_elses_lease(env, session):
    old = env.mem.begin_turn(ALICE, "love", session)
    env.redis.clock.now += TURN_LEASE_SECONDS + 1                 # the first holder is gone; the lease expired
    new = env.mem.begin_turn(ALICE, "love", session)
    env.mem.end_turn(old)                                         # the slow first holder finally releases
    assert env.mem.begin_turn(ALICE, "love", session) is None     # the new holder's lease is intact
    env.mem.end_turn(new)
    assert env.mem.begin_turn(ALICE, "love", session) is not None


def test_a_lease_needs_ownership_like_every_other_operation(env, session):
    with pytest.raises(MemoryAccessDenied):
        env.mem.begin_turn(BOB, "love", session)
    with pytest.raises(MemoryAccessDenied):
        env.mem.begin_turn(ALICE, "career", session)
    with pytest.raises(MemoryAccessDenied):
        env.mem.begin_turn(ALICE, "love", "p1." + "A" * 22 + "." + "B" * 22)


def test_deleting_a_session_removes_its_lease_too(env, session):
    env.mem.append_turn(ALICE, "love", session, "u", "a")
    assert env.mem.begin_turn(ALICE, "love", session) is not None
    assert env.mem.delete_session(ALICE, "love", session) is True
    assert env.redis.keys() == set()


def test_with_redis_down_a_turn_is_not_blocked_by_the_lease(env, session):
    env.redis.fail = True
    lease = env.mem.begin_turn(ALICE, "love", session)
    assert lease is not None and lease.held is False
    env.mem.end_turn(lease)                                       # no error
    env.mem.end_turn(None)


def test_a_lease_never_touches_the_history_keys(env, session):
    env.mem.append_turn(ALICE, "love", session, "u", "a")
    lease = env.mem.begin_turn(ALICE, "love", session)
    assert [m.content for m in env.mem.get_history(ALICE, "love", session)] == ["u", "a"]
    env.mem.end_turn(lease)


# --- 4. the real upstash_redis client over an in-process HTTP transport ---------------------------------------------

class WireRedis:
    """The Upstash REST protocol, just enough of it: every request body is `["COMMAND", arg, ...]`. Records them."""

    def __init__(self) -> None:
        self.now = 1_000.0
        self.commands: list[list] = []
        self.data: dict[str, object] = {}
        self.deadline: dict[str, float] = {}

    def handle(self, request: httpx.Request) -> httpx.Response:
        cmd = json.loads(request.content)
        self.commands.append(cmd)
        name, args = cmd[0].upper(), [str(a) for a in cmd[1:]]
        for key in [k for k, d in self.deadline.items() if d <= self.now]:
            self.data.pop(key, None), self.deadline.pop(key, None)
        result = self.run(name, args)
        if request.headers.get("upstash-encoding") == "base64":      # what the real service does for this client
            result = self.encode(result)
        return httpx.Response(200, json={"result": result})

    def encode(self, value):
        if isinstance(value, str):
            return value if value == "OK" else base64.b64encode(value.encode()).decode()
        if isinstance(value, list):
            return [self.encode(v) for v in value]
        return value

    def run(self, name: str, a: list[str]):
        d = self.data
        if name == "SET":
            if "NX" in a[2:] and a[0] in d:
                return None
            d[a[0]] = a[1]
            if "EX" in a:
                self.deadline[a[0]] = self.now + int(a[a.index("EX") + 1])
            return "OK"
        if name == "GET":
            return d.get(a[0])
        if name == "DEL":
            n = sum(1 for k in a if d.pop(k, None) is not None)
            [self.deadline.pop(k, None) for k in a]
            return n
        if name == "RPUSH":
            d.setdefault(a[0], []).extend(a[1:])
            return len(d[a[0]])
        if name == "LTRIM":
            items = d.get(a[0], [])
            start, stop = int(a[1]), int(a[2])
            d[a[0]] = items[start:] if stop == -1 else items[start:stop + 1]
            return "OK"
        if name == "LRANGE":
            items = d.get(a[0], [])
            start, stop = int(a[1]), int(a[2])
            return items[start:] if stop == -1 else items[start:stop + 1]
        if name == "HSET":
            h = d.setdefault(a[0], {})
            pairs = a[1:]
            for i in range(0, len(pairs), 2):
                h[pairs[i]] = pairs[i + 1]
            return len(pairs) // 2
        if name == "HGETALL":
            return [x for kv in d.get(a[0], {}).items() for x in kv]
        if name == "EXPIRE":
            if a[0] in d:
                self.deadline[a[0]] = self.now + int(a[1])
                return 1
            return 0
        if name == "TTL":
            return int(self.deadline[a[0]] - self.now) if a[0] in self.deadline else -1
        raise AssertionError(f"unexpected command {name}")


@pytest.fixture
def wire(monkeypatch):
    from upstash_redis import Redis

    monkeypatch.setattr(pm, "_secret", lambda: b"s" * 32)
    server = WireRedis()
    real = Redis(url="https://example.invalid", token="test-token")
    real._http._client = httpx.Client(transport=httpx.MockTransport(server.handle))   # the real encoder and decoder
    rm = RedisMemory()
    rm._client = _GuardedClient(real, rm._circuit, rm._clock)                         # exactly as production wraps it
    monkeypatch.setattr(type(rm), "configured", property(lambda self: True))
    server.mem = PersonaMemory(rm, flags=ALL_ON)
    return server


def test_a_full_session_lifecycle_through_the_real_client(wire):
    mem = wire.mem
    token = mem.start_session(ALICE, "career").session_token
    assert mem.append_turn(ALICE, "career", token, "question one", "answer one")
    assert mem.append_turn(ALICE, "career", token, "question two", "answer two")
    assert [m.content for m in mem.get_history(ALICE, "career", token)] == [
        "question one", "answer one", "question two", "answer two"]
    assert mem.save_state(ALICE, "career", token, {"turns": 2, "topic": "interviews"})
    assert mem.get_state(ALICE, "career", token) == {"turns": 2, "topic": "interviews"}
    assert mem.save_summary(ALICE, "career", token, "they are preparing for interviews")
    assert mem.get_summary(ALICE, "career", token) == "they are preparing for interviews"
    lease = mem.begin_turn(ALICE, "career", token)
    assert lease is not None and mem.begin_turn(ALICE, "career", token) is None
    mem.end_turn(lease)
    assert mem.begin_turn(ALICE, "career", token) is not None
    assert mem.delete_session(ALICE, "career", token) is True
    assert wire.data == {}


def test_a_turn_is_ONE_multi_value_rpush_on_the_wire(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.commands.clear()
    wire.mem.append_turn(ALICE, "love", token, "user text", "assistant text")
    pushes = [c for c in wire.commands if c[0].upper() == "RPUSH"]
    assert len(pushes) == 1 and len(pushes[0]) == 4               # RPUSH key <user json> <assistant json>
    assert json.loads(pushes[0][2])["role"] == "user" and json.loads(pushes[0][3])["role"] == "assistant"


def test_hash_writes_and_reads_use_the_real_hset_and_hgetall_encoding(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.commands.clear()
    wire.mem.save_state(ALICE, "love", token, {"a": 1, "b": "two"})
    hsets = [c for c in wire.commands if c[0].upper() == "HSET"]
    assert len(hsets) == 1 and hsets[0][2:] == ["a", "1", "b", '"two"']
    assert [c for c in wire.commands if c[0].upper() == "HGETALL"]    # the merged-state limit check read the state


def test_every_artifact_shares_one_ttl_and_it_is_refreshed_on_every_write(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.mem.append_turn(ALICE, "love", token, "u", "a")
    wire.mem.save_state(ALICE, "love", token, {"k": 1})
    wire.mem.save_summary(ALICE, "love", token, "s")
    ttl = settings.redis.ttl_seconds
    keys = [k for k in wire.data if not k.endswith(":lock")]
    assert len(keys) == 4 and all(k.startswith("pmem:v1:") for k in keys)
    assert {int(wire.deadline[k] - wire.now) for k in keys} == {ttl}
    wire.now += ttl - 5                                           # almost expired: a write pushes every key out again
    wire.mem.append_turn(ALICE, "love", token, "u2", "a2")
    assert {int(wire.deadline[k] - wire.now) for k in keys} == {ttl}


def test_the_session_and_all_its_artifacts_expire_together(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.mem.append_turn(ALICE, "love", token, "u", "a")
    wire.mem.save_summary(ALICE, "love", token, "s")
    wire.now += settings.redis.ttl_seconds + 1
    with pytest.raises(MemoryAccessDenied):                        # expired = unknown, same as any bad session
        wire.mem.get_history(ALICE, "love", token)
    assert wire.mem.get_state(ALICE, "love", wire.mem.start_session(ALICE, "love").session_token) == {}


def test_the_lease_uses_set_nx_ex_on_the_wire(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.commands.clear()
    wire.mem.begin_turn(ALICE, "love", token)
    sets = [c for c in wire.commands if c[0].upper() == "SET"]
    assert len(sets) == 1 and sets[0][0].upper() == "SET"
    assert "NX" in [str(x).upper() for x in sets[0][3:]] and "EX" in [str(x).upper() for x in sets[0][3:]]
    assert sets[0][1].endswith(":lock")


def test_cross_user_and_cross_persona_access_is_denied_on_the_real_client(wire):
    token = wire.mem.start_session(ALICE, "love").session_token
    wire.mem.append_turn(ALICE, "love", token, "private", "reply")
    wire.commands.clear()
    for owner, persona in ((BOB, "love"), (ALICE, "career")):
        with pytest.raises(MemoryAccessDenied):
            wire.mem.get_history(owner, persona, token)
    assert wire.commands == []                                    # rejected by the signature, before any Redis access


# --- 5. regression: `$` accepted a trailing newline -------------------------------------------------------------------

@pytest.mark.parametrize("suffix", ["\n", "\r\n", " ", "\x00"])
def test_a_token_with_trailing_whitespace_is_not_a_valid_token(env, session, suffix):
    """Found while writing the M5 tests: the M4 token pattern ended in `$`, which also matches before a final newline, so
    `token + "\\n"` verified. Patterns are now matched in full."""
    with pytest.raises(MemoryAccessDenied):
        env.mem.get_history(ALICE, "love", session + suffix)
    assert env.mem.get_history(ALICE, "love", session) == []
