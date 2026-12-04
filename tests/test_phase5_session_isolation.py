"""Phase 5C — Same-User Session Isolation Investigation (2026-12-04).

The SES5-001..014 matrix required by the Phase 5 brief. Exercises the real, unmodified
`app.api.auth.scoped_session`/`resolve_identity` and `app.api.schemas.ChatRequest.resolved_session_id`
directly, plus the real `RedisMemory` against an isolated `FakeRedis`. No network call, no real Redis.

**Investigation finding, confirmed by this file (see PHASE5_SESSION_ISOLATION_INVESTIGATION.md for the
full trace and reasoning):**

1. Cross-user leakage: impossible by construction. `scoped_session` always prefixes the key with
   `identity.key`, which `resolve_identity` derives ONLY from a server-verified source (a verified
   bearer token's user id, or a server-issued signed anonymous token) — never from client input. No
   session_id value, however chosen, can make two different identities collide (SES5-001/002/003/009/
   010/011/012/013).
2. Same-user, cross-conversation collision when `session_id` is OMITTED: confirmed PRESENT, UNCHANGED,
   and **not fixed in Phase 5** (SES5-004/005/006). `ChatRequest.resolved_session_id()` falls back to
   `f"user-{user_id}"` when the client sends no `session_id` — two different conversations from the
   SAME identity that both omit it collapse into one shared history. This is a deliberate, DOCUMENTED
   design default (the field's own comment: "so a caller that does not manage sessions still gets a
   coherent per-user conversation"), not an accidental bug, and Phase 2 already investigated and
   explicitly deferred changing it (PHASE2_LIMITATIONS.md §3) for the same reason repeated here: it is
   an existing API contract that an unknown caller may depend on, and changing it without approval
   would be an unauthorized breaking change.
3. The real, only production caller (`web/frontend/src/sections/KundliSection/KundliChatWidget.tsx`)
   never exercises this fallback: it always sends a stable, unique `session_id` of the form
   `kundli-${chartKey}` (derived from the birth scalars, never from `user_id`) on every single request,
   confirmed by reading that file — see PHASE5_SESSION_ISOLATION_INVESTIGATION.md §"Frontend contract
   already traced". The collision is a real but currently-unreached defensive gap in the API contract
   for a hypothetical caller that omits `session_id`, not a live production bug.

No code change was made for Phase 5C. See PHASE5_SESSION_ISOLATION_IMPLEMENTATION.md for why, and the
exact, explicit API contract change that would be required to close the gap, left for a separate
product/approval decision.
"""

from __future__ import annotations

from app.api.auth import Identity, scoped_session
from app.api.schemas import ChatRequest


def test_ses5_001_user_a_conversation_1_retrieves_only_its_own_history(monkeypatch) -> None:
    from app.memory.redis_memory import RedisMemory
    from tests.test_chatbot_mvp import FakeRedis

    mem = RedisMemory()
    mem._client = FakeRedis()
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    key = scoped_session(Identity("user", "alice-id", "user:alice-id"), "conversation-1")
    mem.save_message(key, "user", "alice conversation 1 message")
    assert [m.content for m in mem.get_history(key)] == ["alice conversation 1 message"]


def test_ses5_002_user_a_conversation_2_does_not_see_conversation_1(monkeypatch) -> None:
    from app.memory.redis_memory import RedisMemory
    from tests.test_chatbot_mvp import FakeRedis

    mem = RedisMemory()
    mem._client = FakeRedis()
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    alice = Identity("user", "alice-id", "user:alice-id")
    key1 = scoped_session(alice, "conversation-1")
    key2 = scoped_session(alice, "conversation-2")
    mem.save_message(key1, "user", "alice conversation 1 message")
    assert mem.get_history(key2) == []
    assert key1 != key2


def test_ses5_003_user_b_with_the_same_conversation_id_as_user_a_cannot_access_it() -> None:
    alice_key = scoped_session(Identity("user", "alice-id", "user:alice-id"), "conversation-1")
    bob_key = scoped_session(Identity("user", "bob-id", "user:bob-id"), "conversation-1")
    assert alice_key != bob_key


def test_ses5_004_same_user_repeated_request_in_the_same_conversation_has_correct_continuity() -> None:
    alice = Identity("user", "alice-id", "user:alice-id")
    turn1 = scoped_session(alice, "conversation-1")
    turn2 = scoped_session(alice, "conversation-1")
    assert turn1 == turn2


def test_ses5_005_missing_session_id_is_explicit_documented_and_safe_not_cross_user() -> None:
    """SAME user, BOTH conversations omit session_id -> the known, documented, unchanged collision:
    both resolve to the identical scoped key. This is the defensive gap confirmed present (module
    docstring point 2) and is asserted here explicitly so a future change is a conscious decision,
    never a silent regression in either direction."""
    alice = Identity("user", "alice-id", "user:alice-id")
    req1 = ChatRequest(user_id="alice-id", question="first unrelated conversation")
    req2 = ChatRequest(user_id="alice-id", question="second unrelated conversation")
    key1 = scoped_session(alice, req1.resolved_session_id())
    key2 = scoped_session(alice, req2.resolved_session_id())
    assert key1 == key2 == "user:alice-id|user-alice-id"   # confirmed collision, not a cross-user leak


def test_ses5_006_empty_session_id_does_not_collapse_conversations_across_different_users() -> None:
    """Re-confirms SEC2-004 at this file's own level: the missing-session_id fallback is scoped to
    USER identity, so even though it collides within one user's conversations (SES5-005), it still
    never crosses from one user to another."""
    req = ChatRequest(user_id="alice-id", question="hi")
    alice_key = scoped_session(Identity("user", "alice-id", "user:alice-id"), req.resolved_session_id())
    bob_req = ChatRequest(user_id="bob-id", question="hi")
    bob_key = scoped_session(Identity("user", "bob-id", "user:bob-id"), bob_req.resolved_session_id())
    assert alice_key != bob_key


def test_ses5_007_a_session_id_containing_the_key_separator_cannot_forge_another_identity() -> None:
    """A malformed/adversarial session_id (containing the '|' scoped_session itself uses as a
    separator) still cannot make an attacker's key collide with or resemble a victim's, because the
    attacker's own server-verified identity.key is always the key's first, non-attacker-controlled
    segment."""
    attacker = Identity("user", "mallory-id", "user:mallory-id")
    forged = scoped_session(attacker, "x|user:alice-id|real-session")
    victim = scoped_session(Identity("user", "alice-id", "user:alice-id"), "real-session")
    assert forged != victim
    assert forged.startswith("user:mallory-id|")


def test_ses5_008_an_overlong_session_id_is_rejected_by_schema_validation() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ChatRequest(user_id="alice-id", question="hi", session_id="x" * 129)   # max_length=128


def test_ses5_009_authenticated_request_is_identity_scoped() -> None:
    key = scoped_session(Identity("user", "alice-id", "user:alice-id"), "conversation-1")
    assert key.startswith("user:alice-id|")


def test_ses5_010_anonymous_request_cannot_collide_with_authenticated_history() -> None:
    anon_key = scoped_session(Identity("anon", "anon:xyz", "anon:xyz"), "conversation-1")
    user_key = scoped_session(Identity("user", "xyz", "user:xyz"), "conversation-1")
    assert anon_key != user_key


def test_ses5_011_guessed_client_supplied_session_id_reused_by_another_user_does_not_grant_access() -> None:
    victim_key = scoped_session(Identity("user", "alice-id", "user:alice-id"), "kundli-known-chart-key")
    attacker_key = scoped_session(Identity("user", "mallory-id", "user:mallory-id"), "kundli-known-chart-key")
    assert victim_key != attacker_key


def test_ses5_012_concurrent_independent_conversations_do_not_mix(monkeypatch) -> None:
    from app.memory.redis_memory import RedisMemory
    from tests.test_chatbot_mvp import FakeRedis

    mem = RedisMemory()
    mem._client = FakeRedis()
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    alice = Identity("user", "alice-id", "user:alice-id")
    key_a = scoped_session(alice, "chart-a")
    key_b = scoped_session(alice, "chart-b")
    mem.save_message(key_a, "user", "about chart A")
    mem.save_message(key_b, "user", "about chart B")
    assert [m.content for m in mem.get_history(key_a)] == ["about chart A"]
    assert [m.content for m in mem.get_history(key_b)] == ["about chart B"]


def test_ses5_013_legacy_auth_mode_off_key_is_unchanged_and_unprefixed() -> None:
    """Re-confirms the deliberately-preserved rollback contract (tests/test_auth.py::
    test_off_mode_restores_the_legacy_contract) is not touched by anything in Phase 5."""
    legacy = Identity("legacy", "whoever-the-body-says", "legacy:whoever-the-body-says")
    assert scoped_session(legacy, "some-session") == "some-session"


def test_ses5_014_existing_frontend_request_contract_continues_working() -> None:
    """The real, only production caller always sends a distinct, stable per-conversation session_id
    ('kundli-<chartKey>', never omitted) — the documented fallback this file's other cases exercise is
    never reached by it. Re-confirms normal single-session behaviour end to end, unchanged."""
    user = Identity("user", "u1", "user:u1")
    assert scoped_session(user, "kundli-2000-01-01T00:00@12.9700,77.5900") == \
        "user:u1|kundli-2000-01-01T00:00@12.9700,77.5900"
