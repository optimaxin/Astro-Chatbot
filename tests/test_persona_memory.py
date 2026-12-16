"""M4: persona memory isolation (`app.persona.memory`). Everything runs against an in-process fake of the Upstash surface:
no network, no Redis, no database. The fake has real TTL semantics (driven by a clock the test advances), atomic
multi-value RPUSH, and a lock so threads behave like Redis' single-threaded command loop."""

from __future__ import annotations

import threading

import pytest

from app.api.auth import Identity, scoped_session
from app.config.settings import PersonaFlags
from app.memory.redis_memory import RedisMemory
from app.persona import memory as pm
from app.persona.memory import MemoryAccessDenied, PersonaMemory, namespace, user_hash
from app.persona.resolver import PersonaDisabled, PersonaNotFound

PERSONAS = ("astrology", "love", "career", "health")
ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
ALICE = Identity("user", "alice-id", "user:alice-id")
BOB = Identity("user", "bob-id", "user:bob-id")


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class FakeRedis:
    """Enough of Upstash for the memory layer, with TTLs, atomic multi-RPUSH and a command lock."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock = clock or Clock()
        self.lock = threading.RLock()
        self.strings: dict[str, str] = {}
        self.lists: dict[str, list[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.deadlines: dict[str, float] = {}
        self.calls: list[str] = []
        self.fail = False

    def _sweep(self) -> None:
        for key in [k for k, d in self.deadlines.items() if d <= self.clock.now]:
            self.deadlines.pop(key)
            self.strings.pop(key, None)
            self.lists.pop(key, None)
            self.hashes.pop(key, None)

    def _op(self, name: str) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.calls.append(name)
        self._sweep()

    def keys(self) -> set[str]:
        with self.lock:
            self._sweep()
            return set(self.strings) | set(self.lists) | set(self.hashes)

    def ttl(self, key: str) -> float | None:
        with self.lock:
            return self.deadlines[key] - self.clock.now if key in self.deadlines else None

    def set(self, key, value, ex=None, nx=False):
        with self.lock:
            self._op("set")
            if nx and key in self.strings:
                return None                                   # SET NX on an existing key: not set
            self.strings[key] = value
            if ex:
                self.deadlines[key] = self.clock.now + ex
            return "OK"

    def get(self, key):
        with self.lock:
            self._op("get")
            return self.strings.get(key)

    def rpush(self, key, *values):
        with self.lock:
            self._op("rpush")
            self.lists.setdefault(key, []).extend(values)
            return len(self.lists[key])

    def ltrim(self, key, start, end):
        with self.lock:
            self._op("ltrim")
            items = self.lists.get(key, [])
            self.lists[key] = items[start:] if end == -1 else items[start:end + 1]
            return "OK"

    def lrange(self, key, start, end):
        with self.lock:
            self._op("lrange")
            items = self.lists.get(key, [])
            return items[start:] if end == -1 else items[start:end + 1]

    def llen(self, key):
        with self.lock:
            self._op("llen")
            return len(self.lists.get(key, []))

    def expire(self, key, ttl):
        with self.lock:
            self._op("expire")
            if key in self.strings or key in self.lists or key in self.hashes:
                self.deadlines[key] = self.clock.now + ttl
                return 1
            return 0

    def delete(self, *keys):
        with self.lock:
            self._op("delete")
            for key in keys:
                self.strings.pop(key, None)
                self.lists.pop(key, None)
                self.hashes.pop(key, None)
                self.deadlines.pop(key, None)
            return len(keys)

    def hset(self, key, values=None):
        with self.lock:
            self._op("hset")
            self.hashes.setdefault(key, {}).update(values or {})
            return len(values or {})

    def hgetall(self, key):
        with self.lock:
            self._op("hgetall")
            return dict(self.hashes.get(key, {}))

    def incr(self, key):
        with self.lock:
            self._op("incr")
            value = int(self.strings.get(key, "0")) + 1
            self.strings[key] = str(value)
            return value


@pytest.fixture(autouse=True)
def fixed_secret(monkeypatch):
    monkeypatch.setattr(pm, "_secret", lambda: b"s" * 32)


@pytest.fixture
def redis(monkeypatch) -> FakeRedis:
    fake = FakeRedis()
    mem = RedisMemory()
    mem._client = fake
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    fake.mem = mem
    return fake


@pytest.fixture
def pmem(redis) -> PersonaMemory:
    return PersonaMemory(redis.mem, flags=ALL_ON)


def chat(pmem, owner, persona, *turns):
    s = pmem.start_session(owner, persona)
    for u, a in turns:
        assert pmem.append_turn(owner, persona, s.session_token, u, a)
    return s


def texts(pmem, owner, persona, token):
    return [m.content for m in pmem.get_history(owner, persona, token)]


# --- 1. key and token construction --------------------------------------------------------------------------------

def test_namespace_shape_with_synthetic_identifiers(pmem, redis):
    s = chat(pmem, ALICE, "love", ("hi", "hello"))
    ns = namespace(user_hash("user:alice-id"), "love", s.session_token.split(".")[1])
    assert ns.startswith("pmem:v1:") and ns.count(":") == 4
    assert redis.keys() == {f"{ns}:messages", f"{ns}:meta"}


def test_keys_never_contain_the_raw_user_id_or_token(pmem, redis):
    s = chat(pmem, ALICE, "career", ("q", "a"))
    pmem.save_state(ALICE, "career", s.session_token, {"k": 1})
    pmem.save_summary(ALICE, "career", s.session_token, "sum")
    assert redis.keys() and all("alice" not in k and s.session_token not in k for k in redis.keys())


@pytest.mark.parametrize("hostile", ["a:b", "a|b", "../x", "x:love:y", "user:alice-id:love", "a\nb", "*", "%00", "é"])
def test_hostile_user_ids_cannot_shift_or_forge_namespace_components(pmem, redis, hostile):
    owner = Identity("user", hostile, "user:" + hostile)
    s = pmem.start_session(owner, "love")
    parts = namespace(user_hash(owner.key), "love", s.session_token.split(".")[1]).split(":")
    assert len(parts) == 5 and all(parts) and parts[3] == "love"
    assert set(parts[2]) <= set("0123456789abcdef") and len(parts[2]) == 32


def test_delimiter_confusable_owners_get_distinct_namespaces():
    # the legacy `identity|session` join cannot tell these apart; the new key space can
    a = user_hash("user:a|b")
    b = user_hash("user:a")
    assert a != b
    assert namespace(a, "love", "N") != namespace(b, "love", "N")


def test_tokens_are_server_generated_unique_and_well_formed(pmem):
    tokens = {pmem.start_session(ALICE, "love").session_token for _ in range(200)}
    assert len(tokens) == 200
    assert all(t.startswith("p1.") and len(t) == 3 + 22 + 1 + 22 for t in tokens)


# --- 2. same user, different personas ------------------------------------------------------------------------------

@pytest.mark.parametrize("a,b", [(x, y) for x in PERSONAS for y in PERSONAS if x != y])
def test_same_user_different_personas_share_nothing(pmem, a, b):
    sa = chat(pmem, ALICE, a, (f"{a} question", f"{a} answer"))
    pmem.save_state(ALICE, a, sa.session_token, {"topic": a})
    pmem.save_summary(ALICE, a, sa.session_token, f"{a} summary")
    sb = pmem.start_session(ALICE, b)
    assert texts(pmem, ALICE, b, sb.session_token) == []
    assert pmem.get_state(ALICE, b, sb.session_token) == {}
    assert pmem.get_summary(ALICE, b, sb.session_token) is None
    # and the other persona's token does not open this persona's data
    for op in (lambda: pmem.get_history(ALICE, b, sa.session_token), lambda: pmem.get_state(ALICE, b, sa.session_token),
               lambda: pmem.get_summary(ALICE, b, sa.session_token)):
        with pytest.raises(MemoryAccessDenied):
            op()


# --- 3. different users, same persona ------------------------------------------------------------------------------

@pytest.mark.parametrize("persona", PERSONAS)
def test_different_users_same_persona_share_nothing(pmem, persona):
    sa = chat(pmem, ALICE, persona, ("alice secret", "alice reply"))
    pmem.save_summary(ALICE, persona, sa.session_token, "alice summary")
    sb = chat(pmem, BOB, persona, ("bob secret", "bob reply"))
    assert texts(pmem, ALICE, persona, sa.session_token) == ["alice secret", "alice reply"]
    assert texts(pmem, BOB, persona, sb.session_token) == ["bob secret", "bob reply"]
    for fn in (pmem.get_history, pmem.get_state, pmem.get_summary):
        with pytest.raises(MemoryAccessDenied):
            fn(BOB, persona, sa.session_token)         # bob replays alice's token
        with pytest.raises(MemoryAccessDenied):
            fn(ALICE, persona, sb.session_token)


# --- 4. guessed, modified and malformed session ids -----------------------------------------------------------------

def test_every_single_character_edit_of_a_token_is_rejected(pmem):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    token = s.session_token
    for i in range(len(token)):
        if token[i] == ".":
            continue
        edited = token[:i] + ("A" if token[i] != "A" else "B") + token[i + 1:]
        with pytest.raises(MemoryAccessDenied):
            pmem.get_history(ALICE, "love", edited)


BAD_TOKENS = [None, 0, 12, b"p1.x.y", [], {}, "", " ", "p1", "p1..", "p1.a.b", "x" * 5000,
              "pmem:v1:abc:love:def", "p1.%s.%s" % ("a" * 22, "b" * 22), "*", "..", "p1.\n.\n",
              "p1.{}.{}".format("A" * 22, "A" * 21 + ":")]


@pytest.mark.parametrize("bad", [pytest.param(v, id=f"bad{i}") for i, v in enumerate(BAD_TOKENS)])
def test_guessed_or_malformed_tokens_are_rejected_before_redis(pmem, redis, bad):
    redis.calls.clear()
    for fn in (pmem.get_history, pmem.get_state, pmem.get_summary, pmem.delete_session):
        with pytest.raises(MemoryAccessDenied):
            fn(ALICE, "love", bad)
    for fn in (lambda: pmem.append_turn(ALICE, "love", bad, "u", "a"), lambda: pmem.save_state(ALICE, "love", bad, {"a": 1}),
               lambda: pmem.save_summary(ALICE, "love", bad, "s")):
        with pytest.raises(MemoryAccessDenied):
            fn()
    assert redis.calls == []                         # nothing was read or written on a rejected token


def test_a_well_formed_but_unissued_token_cannot_create_or_reach_anything(pmem, redis):
    forged = "p1." + "A" * 22 + "." + "B" * 22
    with pytest.raises(MemoryAccessDenied):
        pmem.append_turn(ALICE, "love", forged, "u", "a")
    assert redis.keys() == set()


def test_a_token_signed_with_another_secret_is_rejected(pmem, monkeypatch):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    monkeypatch.setattr(pm, "_secret", lambda: b"x" * 32)           # a rotated or different-worker secret
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(ALICE, "love", s.session_token)


# --- 5. a session id submitted with a different persona -------------------------------------------------------------

@pytest.mark.parametrize("a,b", [("love", "career"), ("career", "health"), ("health", "astrology"), ("astrology", "love")])
def test_a_token_cannot_be_replayed_for_another_persona(pmem, redis, a, b):
    s = chat(pmem, ALICE, a, ("secret", "reply"))
    before = redis.keys()
    redis.calls.clear()
    for call in (lambda: pmem.get_history(ALICE, b, s.session_token),
                 lambda: pmem.append_turn(ALICE, b, s.session_token, "injected", "x"),
                 lambda: pmem.save_state(ALICE, b, s.session_token, {"x": 1}),
                 lambda: pmem.save_summary(ALICE, b, s.session_token, "x"),
                 lambda: pmem.delete_session(ALICE, b, s.session_token)):
        with pytest.raises(MemoryAccessDenied):
            call()
    assert redis.calls == [] and redis.keys() == before
    assert texts(pmem, ALICE, a, s.session_token) == ["secret", "reply"]


# --- 6. unauthorised read / write / update / delete ------------------------------------------------------------------

def test_other_users_cannot_read_write_update_or_delete(pmem, redis):
    s = chat(pmem, ALICE, "health", ("my symptoms", "general info"))
    pmem.save_state(ALICE, "health", s.session_token, {"a": 1})
    pmem.save_summary(ALICE, "health", s.session_token, "alice summary")
    snapshot = (dict(redis.lists), dict(redis.hashes), dict(redis.strings))
    t = s.session_token
    for call in (lambda: pmem.get_history(BOB, "health", t), lambda: pmem.append_turn(BOB, "health", t, "x", "y"),
                 lambda: pmem.save_state(BOB, "health", t, {"a": 2}), lambda: pmem.save_summary(BOB, "health", t, "bob"),
                 lambda: pmem.get_summary(BOB, "health", t), lambda: pmem.delete_session(BOB, "health", t)):
        with pytest.raises(MemoryAccessDenied):
            call()
    assert (dict(redis.lists), dict(redis.hashes), dict(redis.strings)) == snapshot
    assert pmem.get_state(ALICE, "health", t) == {"a": 1} and pmem.get_summary(ALICE, "health", t) == "alice summary"


def test_owner_can_delete_and_everything_goes_together(pmem, redis):
    s = chat(pmem, ALICE, "career", ("q", "a"))
    pmem.save_state(ALICE, "career", s.session_token, {"a": 1})
    pmem.save_summary(ALICE, "career", s.session_token, "s")
    assert len(redis.keys()) == 4
    assert pmem.delete_session(ALICE, "career", s.session_token) is True
    assert redis.keys() == set()
    with pytest.raises(MemoryAccessDenied):          # a deleted session is gone for good
        pmem.get_history(ALICE, "career", s.session_token)


def test_deleting_one_session_leaves_the_users_other_sessions(pmem):
    s1 = chat(pmem, ALICE, "love", ("one", "1"))
    s2 = chat(pmem, ALICE, "love", ("two", "2"))
    s3 = chat(pmem, ALICE, "career", ("three", "3"))
    pmem.delete_session(ALICE, "love", s1.session_token)
    assert texts(pmem, ALICE, "love", s2.session_token) == ["two", "2"]
    assert texts(pmem, ALICE, "career", s3.session_token) == ["three", "3"]


BAD_OWNERS = [Identity("anon", "anon:x", "anon:x"), Identity("legacy", "u", "legacy:u"), None, "user:alice-id",
              Identity("user", "", "user:"), Identity("user", "a", "alice"), object(), {"kind": "user"},
              Identity("user", "x", "user:" + "x" * 600), Identity("anon", "x", "user:x"), Identity("legacy", "x", "user:x"),
              Identity("user", "alice-id", "alice-id"), Identity("user", "x", "anon:alice-id"),
              # M7.1: a malformed or mismatched "tester" identity must be refused exactly like a malformed "user" one.
              Identity("tester", "", "tester:"), Identity("tester", "a", "tester"),
              Identity("tester", "x", "tester:" + "x" * 600), Identity("tester", "x", "user:x"),
              Identity("tester", "x", "anon:x"), Identity("anon", "x", "tester:x"), Identity("user", "x", "tester:x")]


@pytest.mark.parametrize("owner", [pytest.param(o, id=f"owner{i}") for i, o in enumerate(BAD_OWNERS)])
def test_only_a_signed_in_user_or_tester_can_own_persona_memory(pmem, owner):
    with pytest.raises(MemoryAccessDenied):
        pmem.start_session(owner, "love")
    s = pmem.start_session(ALICE, "love")
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(owner, "love", s.session_token)


# M7.1: a well-formed Playground tester identity (as `app.api.tester_auth.resolve_tester_identity` builds it —
# `kind="tester"`, `key` == the same `tester:<random>` string as `user_id`) owns persona memory exactly like a real
# user, in its own, separate namespace.
TESTER_A = Identity("tester", "tester:aaaa", "tester:aaaa")
TESTER_B = Identity("tester", "tester:bbbb", "tester:bbbb")


def test_a_well_formed_tester_identity_can_own_persona_memory(pmem):
    s = chat(pmem, TESTER_A, "love", ("hello from a tester", "hi there"))
    assert texts(pmem, TESTER_A, "love", s.session_token) == ["hello from a tester", "hi there"]


def test_different_tester_identities_share_nothing(pmem):
    sa = chat(pmem, TESTER_A, "love", ("tester a secret", "a reply"))
    sb = pmem.start_session(TESTER_B, "love")
    assert texts(pmem, TESTER_B, "love", sb.session_token) == []
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(TESTER_B, "love", sa.session_token)


def test_a_tester_cannot_reach_a_real_users_session_or_vice_versa(pmem):
    s_alice = chat(pmem, ALICE, "love", ("alice secret", "alice reply"))
    s_tester = pmem.start_session(TESTER_A, "love")
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(TESTER_A, "love", s_alice.session_token)
    with pytest.raises(MemoryAccessDenied):
        pmem.get_history(ALICE, "love", s_tester.session_token)


def test_tester_memory_keys_never_contain_the_raw_tester_id(pmem, redis):
    s = chat(pmem, TESTER_A, "career", ("q", "a"))
    pmem.save_summary(TESTER_A, "career", s.session_token, "sum")
    assert not any("aaaa" in k for k in redis.keys())


@pytest.mark.parametrize("field,value", [("o", user_hash("user:someone-else")), ("p", "career")])
def test_the_stored_session_record_must_name_this_user_and_persona(pmem, redis, field, value):
    # defence in depth: even a validly signed token is refused if the stored record disagrees (corruption, a bug)
    s = chat(pmem, ALICE, "love", ("secret", "reply"))
    meta_key = next(k for k in redis.keys() if k.endswith(":meta"))
    redis.hashes[meta_key][field] = value
    with pytest.raises(MemoryAccessDenied) as exc:
        pmem.get_history(ALICE, "love", s.session_token)
    assert exc.value.reason == "binding_mismatch"


def test_an_unknown_or_expired_session_is_denied_with_its_own_internal_reason(pmem, redis):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    meta_key = next(k for k in redis.keys() if k.endswith(":meta"))
    del redis.hashes[meta_key]
    with pytest.raises(MemoryAccessDenied) as exc:
        pmem.get_history(ALICE, "love", s.session_token)
    assert exc.value.reason == "expired_or_unknown" and str(exc.value) == "session not found"


def test_all_session_failures_are_indistinguishable_to_the_caller(pmem):
    s = chat(pmem, ALICE, "love", ("q", "a"))
    errors = []
    for owner, persona, token in [(BOB, "love", s.session_token), (ALICE, "career", s.session_token),
                                  (ALICE, "love", "p1." + "A" * 22 + "." + "B" * 22), (ALICE, "love", "garbage"),
                                  (ALICE, "love", None), (Identity("anon", "a", "anon:a"), "love", s.session_token)]:
        with pytest.raises(MemoryAccessDenied) as exc:
            pmem.get_history(owner, persona, token)
        errors.append(str(exc.value))
    assert len(set(errors)) == 1 and errors[0] == "session not found"


# --- 7. persona resolution is the backend's ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["admin", "", None, 5, "Love; astrology", "../love"])
def test_unknown_personas_are_rejected_not_defaulted(pmem, bad):
    with pytest.raises(PersonaNotFound):
        pmem.start_session(ALICE, bad)


def test_disabled_personas_cannot_start_or_use_sessions(redis):
    on = PersonaMemory(redis.mem, flags=ALL_ON)
    s = chat(on, ALICE, "health", ("q", "a"))
    off = PersonaMemory(redis.mem, flags=PersonaFlags())
    with pytest.raises(PersonaDisabled):
        off.start_session(ALICE, "health")
    with pytest.raises(PersonaDisabled):
        off.get_history(ALICE, "health", s.session_token)


def test_a_legacy_lens_id_resolves_to_astrology_and_never_to_another_persona(pmem):
    s = pmem.start_session(ALICE, "vedic_general")
    assert s.persona_id == "astrology"
    pmem.append_turn(ALICE, "astrology", s.session_token, "q", "a")
    assert texts(pmem, ALICE, "marriage_compatibility", s.session_token) == ["q", "a"]      # same canonical persona
    for other in ("love", "career", "health"):
        with pytest.raises(MemoryAccessDenied):
            pmem.get_history(ALICE, other, s.session_token)


# --- 8. switching persona creates a fresh context ---------------------------------------------------------------------

def test_switching_persona_starts_empty_and_copies_nothing(pmem):
    love = chat(pmem, ALICE, "love", ("my girlfriend is upset", "that sounds hard"))
    pmem.save_state(ALICE, "love", love.session_token, {"mood": "sad"})
    pmem.save_summary(ALICE, "love", love.session_token, "user is upset about a relationship")
    career = pmem.start_session(ALICE, "career")
    assert career.session_token != love.session_token
    assert texts(pmem, ALICE, "career", career.session_token) == []
    assert pmem.get_state(ALICE, "career", career.session_token) == {}
    assert pmem.get_summary(ALICE, "career", career.session_token) is None
    pmem.append_turn(ALICE, "career", career.session_token, "resume help", "sure")
    assert texts(pmem, ALICE, "love", love.session_token) == ["my girlfriend is upset", "that sounds hard"]


def test_switching_back_does_not_resume_by_persona_only(pmem):
    # sessions are addressed by token, never by (user, persona): a new start is a new, empty conversation
    first = chat(pmem, ALICE, "love", ("old", "old"))
    again = pmem.start_session(ALICE, "love")
    assert texts(pmem, ALICE, "love", again.session_token) == []
    assert texts(pmem, ALICE, "love", first.session_token) == ["old", "old"]


def test_there_is_no_cross_session_copy_api():
    public = {n for n in dir(PersonaMemory) if not n.startswith("_")}
    # M5 added the per-session turn lease and an availability probe: neither reads or moves any conversation data.
    assert public == {"start_session", "delete_session", "append_turn", "get_history", "save_state", "get_state",
                      "save_summary", "get_summary", "begin_turn", "end_turn", "is_available"}
