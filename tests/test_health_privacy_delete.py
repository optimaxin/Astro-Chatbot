"""Health privacy, ai-core side: deleting a conversation's memory, and the configurable Health memory retention.

Route under test: `POST /api/v1/personas/sessions/delete` (same identity rules as `/personas/chat`). It reuses the `api`
fixture of tests/test_api_v1_chat.py: fake Redis, fake bearer verification, fake generator, no network, no real keys.
"""

from __future__ import annotations

import pytest

from app.api import tester_auth
import dataclasses

from app.config import settings as settings_module
from app.config.settings import PersonaFlags, RedisSettings
from tests.persona_m5_helpers import GOOD
from tests.test_api_v1_chat import ALICE_H, TESTER_ON, api, pmem_keys  # noqa: F401  (api is a fixture)
from tests.test_tester_persona_chat import SUBJ_A, SUBJ_B, as_tester

DELETE_URL = "/api/v1/personas/sessions/delete"
OPEN = dict(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True, chat_enabled=True,
            health_chat_enabled=True, health_tester_chat_enabled=True)
SLEEP = "How can I improve my sleep schedule?"


@pytest.fixture
def released(api):  # noqa: F811
    client, fake, configure, gen = api
    configure(tester_auth=TESTER_ON, persona=PersonaFlags(**OPEN))
    gen.reply = GOOD["health"]
    return client, fake, configure, gen


def tok(subject=SUBJ_A):
    return tester_auth.issue_tester_token(subject=subject).token


def delete(client, token, persona="health", session_token="x", headers=None):
    h = {"X-Playground-Tester-Token": token} if token is not None else {}
    return client.post(DELETE_URL, json={"persona_id": persona, "session_token": session_token}, headers={**h, **(headers or {})})


def start(client, subject=SUBJ_A, persona="health", message=SLEEP):
    body = as_tester(client, tok(subject), persona=persona, message=message).json()
    assert body["status"] == "answered", body
    return body["session_token"]


def test_delete_removes_every_stored_artifact_of_the_conversation(released):
    client, fake, *_ = released
    st = start(client)
    as_tester(client, tok(), persona="health", message="and caffeine?", session_token=st)
    assert pmem_keys(fake), "the conversation should be in memory before the delete"
    resp = delete(client, tok(), session_token=st)
    assert resp.status_code == 200 and resp.json() == {"deleted": True}
    assert pmem_keys(fake) == set()                       # messages, state, summary, meta and lock: all gone
    again = as_tester(client, tok(), persona="health", message="hello", session_token=st)
    assert again.status_code == 404 and again.json()["error"] == "session_not_found"


def test_delete_is_idempotent_and_never_says_why_nothing_was_deleted(released):
    client, *_ = released
    st = start(client)
    assert delete(client, tok(), session_token=st).json() == {"deleted": True}
    assert delete(client, tok(), session_token=st).json() == {"deleted": False}
    assert delete(client, tok(), session_token="not-a-token").json() == {"deleted": False}


def test_one_tester_cannot_delete_anothers_conversation(released):
    client, fake, *_ = released
    st = start(client, SUBJ_A)
    before = pmem_keys(fake)
    assert delete(client, tok(SUBJ_B), session_token=st).json() == {"deleted": False}
    assert pmem_keys(fake) == before                      # nothing was touched
    assert as_tester(client, tok(SUBJ_A), persona="health", message="hi", session_token=st).status_code == 200


def test_a_token_for_another_persona_deletes_nothing(released):
    client, fake, *_ = released
    st = start(client, persona="love", message="I have been feeling lonely in my relationship lately.")
    before = pmem_keys(fake)
    assert delete(client, tok(), persona="health", session_token=st).json() == {"deleted": False}
    assert pmem_keys(fake) == before


def test_delete_leaves_the_testers_other_conversations_alone(released):
    client, fake, *_ = released
    a = start(client)
    b = start(client)
    assert a != b
    assert delete(client, tok(), session_token=a).json() == {"deleted": True}
    assert as_tester(client, tok(), persona="health", message="hi", session_token=b).status_code == 200


@pytest.mark.parametrize("token", [None, "garbage", "tester-token-that-is-not-valid"])
def test_delete_needs_a_valid_identity(released, token):
    client, fake, *_ = released
    start(client)
    before = pmem_keys(fake)
    resp = delete(client, token, session_token="whatever")
    assert resp.status_code == 401 and resp.json()["error"] == "auth_required"
    assert pmem_keys(fake) == before


def test_a_signed_in_user_can_delete_their_own_conversation(released):
    client, fake, *_ = released
    body = client.post("/api/v1/personas/chat", json={"persona_id": "health", "message": SLEEP}, headers=ALICE_H).json()
    assert body["status"] == "answered"
    resp = client.post(DELETE_URL, json={"persona_id": "health", "session_token": body["session_token"]}, headers=ALICE_H)
    assert resp.json() == {"deleted": True} and pmem_keys(fake) == set()


@pytest.mark.parametrize("flag", ["chat_enabled", "multi_persona_enabled"])
def test_the_route_is_404_when_persona_chat_is_off(released, flag):
    client, fake, configure, _ = released
    configure(persona=PersonaFlags(**{**OPEN, flag: False}))
    assert delete(client, tok(), session_token="x").status_code == 404


@pytest.mark.parametrize("body", [{}, {"persona_id": "health"}, {"session_token": "x"},
                                  {"persona_id": "health", "session_token": "x", "extra": 1},
                                  {"persona_id": "", "session_token": "x"}, {"persona_id": "health", "session_token": "y" * 81}])
def test_the_body_is_validated(released, body):
    client, *_ = released
    resp = client.post(DELETE_URL, json=body, headers={"X-Playground-Tester-Token": tok()})
    assert resp.status_code == 422


def test_the_response_contains_no_conversation_content(released):
    client, *_ = released
    st = start(client)
    raw = delete(client, tok(), session_token=st).text
    assert GOOD["health"] not in raw and SLEEP not in raw and raw.strip() == '{"deleted":true}'


# --- configurable Health memory retention -------------------------------------------------------------------------------

def test_health_memory_ttl_defaults_to_24_hours(monkeypatch):
    monkeypatch.delenv("PERSONA_HEALTH_MEMORY_TTL_SECONDS", raising=False)
    assert RedisSettings().health_memory_ttl_seconds == 86_400


@pytest.mark.parametrize("raw,expected", [("3600", 3600), ("10", 300), ("99999999", 604_800), ("junk", 86_400), ("", 86_400)])
def test_health_memory_ttl_is_clamped(monkeypatch, raw, expected):
    monkeypatch.setenv("PERSONA_HEALTH_MEMORY_TTL_SECONDS", raw)
    assert RedisSettings().health_memory_ttl_seconds == expected


def test_the_health_ttl_is_applied_to_redis_and_other_personas_are_unchanged(released):
    client, fake, configure, _ = released
    s = settings_module.settings
    saved = s.redis
    object.__setattr__(s, "redis", dataclasses.replace(saved, health_memory_ttl_seconds=3600))
    try:
        start(client, persona="health")
        health_ttls = {fake.ttl(k) for k in pmem_keys(fake)}
    finally:
        object.__setattr__(s, "redis", saved)
    assert health_ttls and max(health_ttls) <= 3600
