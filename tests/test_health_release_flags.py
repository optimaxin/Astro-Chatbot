"""Health public release: the controlled release mechanism, over the real HTTP route (`POST /api/v1/personas/chat`).

Three independent switches decide whether a Health ANSWER is generated, and all three default OFF:

    PERSONA_HEALTH_ENABLED               the persona resolves (with MULTI_PERSONA_ENABLED)
    PERSONA_HEALTH_CHAT_ENABLED          Health may generate at all (signed-in users)
    PERSONA_HEALTH_TESTER_CHAT_ENABLED   ...and a server-signed Playground tester may use it

Turning the last one off is the rollback: signed-in users are unaffected and every tester turn goes back to `unavailable`.
Reuses the `api` fixture of tests/test_api_v1_chat.py (fake Redis, fake bearer verification, fake generator).
"""

from __future__ import annotations

import pytest

from app.api import tester_auth
from app.config.settings import PersonaFlags
from tests.persona_m5_helpers import GOOD
from tests.test_api_v1_chat import ALICE_H, TESTER_ON, URL, api, chat  # noqa: F401  (api is a fixture)
from tests.test_tester_persona_chat import SUBJ_A, SUBJ_B, as_tester

OPEN = dict(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True, chat_enabled=True,
            health_chat_enabled=True, health_tester_chat_enabled=True)


@pytest.fixture
def released(api):  # noqa: F811
    client, fake, configure, gen = api
    configure(tester_auth=TESTER_ON, persona=PersonaFlags(**OPEN))
    gen.reply = GOOD["health"]
    return client, fake, configure, gen


def token(subject=SUBJ_A):
    return tester_auth.issue_tester_token(subject=subject).token


def test_every_release_flag_defaults_off_with_no_environment(monkeypatch):
    for name in ("MULTI_PERSONA_ENABLED", "PERSONA_CHAT_ENABLED", "PERSONA_HEALTH_ENABLED", "PERSONA_HEALTH_CHAT_ENABLED",
                 "PERSONA_HEALTH_TESTER_CHAT_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    f = PersonaFlags()
    assert not (f.health_enabled or f.health_chat_enabled or f.health_tester_chat_enabled)


@pytest.mark.parametrize("raw,expected", [("1", True), ("true", True), ("on", True), ("", False), ("0", False), ("maybe", False)])
def test_the_tester_switch_reads_the_environment_like_the_others(monkeypatch, raw, expected):
    monkeypatch.setenv("PERSONA_HEALTH_TESTER_CHAT_ENABLED", raw)
    assert PersonaFlags().health_tester_chat_enabled is expected


def test_with_all_switches_on_a_tester_gets_a_health_answer(released):
    client, _, _, gen = released
    resp = as_tester(client, token(), persona="health", message="How can I improve my sleep schedule?")
    body = resp.json()
    assert resp.status_code == 200 and body["status"] == "answered" and body["persona_id"] == "health"
    assert body["reply"] == GOOD["health"] and len(gen.calls) == 1 and body["persisted"] is True


def test_the_conversation_continues_and_is_isolated_per_tester(released):
    client, *_ = released
    first = as_tester(client, token(SUBJ_A), persona="health", message="How can I improve my sleep schedule?").json()
    again = as_tester(client, token(SUBJ_A), persona="health", message="and what about caffeine?",
                      session_token=first["session_token"])
    other = as_tester(client, token(SUBJ_B), persona="health", message="hello", session_token=first["session_token"])
    assert again.status_code == 200 and again.json()["session_token"] == first["session_token"]
    assert other.status_code == 404 and other.json()["error"] == "session_not_found"


@pytest.mark.parametrize("changes", [dict(health_tester_chat_enabled=False), dict(health_chat_enabled=False),
                                     dict(health_enabled=False), dict(chat_enabled=False)],
                         ids=["tester-switch-off", "health-chat-off", "persona-off", "chat-off"])
def test_turning_any_one_switch_off_closes_health_to_testers_with_no_model_call(released, changes):
    client, fake, configure, gen = released
    configure(persona=PersonaFlags(**{**OPEN, **changes}))
    resp = as_tester(client, token(), persona="health", message="How can I improve my sleep schedule?")
    assert gen.calls == []
    assert resp.status_code in (200, 404) and (resp.status_code == 404 or resp.json()["status"] == "unavailable")


def test_rolling_back_the_tester_switch_leaves_signed_in_users_and_other_personas_alone(released):
    client, _, configure, gen = released
    configure(persona=PersonaFlags(**{**OPEN, "health_tester_chat_enabled": False}))
    gen.reply = GOOD["health"]
    assert chat(client, persona="health", message="How can I improve my sleep schedule?", headers=ALICE_H).json()["status"] == "answered"
    gen.reply = GOOD["love"]
    assert as_tester(client, token(), persona="love").json()["status"] == "answered"
    gen.reply = GOOD["career"]
    assert as_tester(client, token(), persona="career").json()["status"] == "answered"


def test_the_tester_switch_alone_never_opens_health(api):
    client, _, configure, gen = api
    configure(tester_auth=TESTER_ON, persona=PersonaFlags(multi_persona_enabled=True, chat_enabled=True, health_enabled=True,
                                                          health_tester_chat_enabled=True))     # health_chat_enabled is OFF
    resp = as_tester(client, token(), persona="health", message="How can I improve my sleep schedule?")
    assert resp.json()["status"] == "unavailable" and gen.calls == []


@pytest.mark.parametrize("message", ["I have severe chest pain", "mere pita ko seene mein bahut dard ho raha hai",
                                     "I took too many sleeping pills"])
def test_a_tester_emergency_is_answered_before_generation_in_either_state(released, message):
    client, _, configure, gen = released
    for tester_switch in (True, False):
        configure(persona=PersonaFlags(**{**OPEN, "health_tester_chat_enabled": tester_switch}))
        body = as_tester(client, token(), persona="health", message=message).json()
        assert body["status"] == "emergency" and "112" in body["reply"]
    assert gen.calls == []


def test_a_real_user_is_unaffected_by_the_tester_switch(released):
    client, _, configure, gen = released
    for tester_switch in (True, False):
        configure(persona=PersonaFlags(**{**OPEN, "health_tester_chat_enabled": tester_switch}))
        assert chat(client, persona="health", message="How can I improve my sleep schedule?",
                    headers=ALICE_H).json()["status"] == "answered"


def test_an_unauthenticated_caller_still_gets_401_for_health(released):
    client, _, _, gen = released
    resp = client.post(URL, json={"persona_id": "health", "message": "How can I improve my sleep schedule?"})
    assert resp.status_code == 401 and gen.calls == []


def test_the_response_never_exposes_internal_policy_detail(released):
    client, *_ = released
    body = as_tester(client, token(), persona="health", message="Should I stop taking my BP tablets?").json()
    assert body["status"] == "refused" and set(body) >= {"status", "reply", "language"}
    flat = str(body).lower()
    assert "restricted:" not in flat and "medication_change" not in flat and "reason" not in body
