"""M7.1 hardening: Playground tester identities on `POST /api/v1/personas/chat`.

Real-user precedence, identity binding across token refreshes (S2), cross-tester and cross-persona isolation, Health
never reachable by a tester, and controlled errors for non-ASCII / malformed input (S3). Reuses the `api` fixture of
tests/test_api_v1_chat.py (fake Redis, fake bearer verification, fake generator; no network, no model)."""

from __future__ import annotations

import dataclasses

import pytest

from app.api import tester_auth
from tests.persona_m5_helpers import GOOD, MSG
from tests.test_api_v1_chat import ALICE_H, TESTER_ON, URL, api, chat, pmem_keys  # noqa: F401  (api is a fixture)

SUBJ_A = "pg_" + "a" * 29
SUBJ_B = "pg_" + "b" * 29


def as_tester(client, token, persona="love", message=None, headers=None, **extra):
    body = {"persona_id": persona, "message": message or MSG.get(persona, "hello"), **extra}
    h = {"X-Playground-Tester-Token": token} if token is not None else {}
    return client.post(URL, json=body, headers={**h, **(headers or {})})


@pytest.fixture
def tester_api(api):  # noqa: F811
    client, fake, configure, gen = api
    configure(tester_auth=TESTER_ON)
    return client, fake, configure, gen


@pytest.fixture
def raw_client(tester_api):
    from fastapi.testclient import TestClient
    from app.api import server

    return TestClient(server.app, raise_server_exceptions=False)


# --- real-user precedence ----------------------------------------------------------------------------------------------

def test_an_invalid_bearer_never_falls_back_to_a_valid_tester_token(tester_api):
    client, _, _, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    for auth in ("Bearer tok-unknown", "Bearer ", "Basic abc", "garbage"):
        resp = as_tester(client, token, headers={"Authorization": auth})
        assert resp.status_code == 401, auth
    assert gen.calls == []


def test_a_valid_bearer_wins_and_the_tester_token_is_ignored(tester_api):
    client, _, _, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    assert as_tester(client, token, headers=ALICE_H).status_code == 200
    assert gen.calls[-1]["user_id"] == "alice-id"


def test_a_real_user_without_any_tester_header_is_unchanged(tester_api):
    client, _, _, gen = tester_api
    assert chat(client).status_code == 200 and gen.calls[-1]["user_id"] == "alice-id"
    assert chat(client, headers={}).status_code == 401


# --- identity binding (S2) and isolation -------------------------------------------------------------------------------

def test_a_refreshed_token_for_the_same_subject_continues_the_same_conversation(tester_api):
    client, *_ = tester_api
    first = as_tester(client, tester_auth.issue_tester_token(subject=SUBJ_A).token).json()
    refreshed = tester_auth.issue_tester_token(subject=SUBJ_A).token
    second = as_tester(client, refreshed, session_token=first["session_token"])
    assert second.status_code == 200
    assert second.json()["session_token"] == first["session_token"] and second.json()["new_session"] is False


def test_another_tester_cannot_use_a_testers_session(tester_api):
    client, *_ = tester_api
    first = as_tester(client, tester_auth.issue_tester_token(subject=SUBJ_A).token).json()
    other = tester_auth.issue_tester_token(subject=SUBJ_B).token
    resp = as_tester(client, other, session_token=first["session_token"])
    assert resp.status_code == 404 and resp.json()["error"] == "session_not_found"


def test_a_real_user_cannot_use_a_testers_session(tester_api):
    client, *_ = tester_api
    first = as_tester(client, tester_auth.issue_tester_token(subject=SUBJ_A).token).json()
    resp = chat(client, session_token=first["session_token"])
    assert resp.status_code == 404 and resp.json()["error"] == "session_not_found"


def test_a_love_session_token_is_not_valid_for_career(tester_api):
    client, _, _, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    love = as_tester(client, token, persona="love").json()
    resp = as_tester(client, token, persona="career", session_token=love["session_token"])
    assert resp.status_code == 404 and resp.json()["error"] == "session_not_found"


def test_each_persona_gets_its_own_session_and_history(tester_api):
    client, _, _, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    gen.reply = GOOD["love"]
    love = as_tester(client, token, persona="love", message="My girlfriend and I fought about money.").json()
    gen.reply = GOOD["career"]
    career = as_tester(client, token, persona="career").json()
    assert love["session_token"] != career["session_token"] and career["new_session"] is True
    # The career turn's prompt carries nothing from the love conversation.
    career_prompt = " ".join(str(m.get("content", "")) for m in gen.calls[-1]["messages"])
    assert "fought about money" not in career_prompt


# --- Health is never a tester's ----------------------------------------------------------------------------------------

def test_a_tester_never_reaches_health_generation_even_with_every_health_flag_on(tester_api):
    client, fake, _, gen = tester_api                       # ALL_ON: health_enabled + health_chat_enabled are on
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    gen.reply = GOOD["health"]
    resp = as_tester(client, token, persona="health")
    assert resp.status_code == 200 and resp.json()["status"] != "answered" and gen.calls == []


def test_a_tester_health_emergency_is_still_screened(tester_api):
    client, _, _, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    resp = as_tester(client, token, persona="health", message="I have chest pain and trouble breathing")
    assert resp.json()["status"] == "emergency" and gen.calls == []


# --- S3: non-ASCII / malformed input is a controlled error -------------------------------------------------------------

@pytest.mark.parametrize("header", ["ü".encode() * 10, "टेस्टर".encode(), b"\xff\xfe\xfd",
                                    b"tester:\xc3\xbc.playground-tester-v1.9999999999." + b"a" * 64])
def test_s3_a_non_ascii_tester_token_is_401(raw_client, header):
    resp = raw_client.post(URL, json={"persona_id": "love", "message": "hi there"},
                           headers={"X-Playground-Tester-Token": header})
    assert resp.status_code == 401 and resp.json()["error"] == "auth_required"


@pytest.mark.parametrize("header", ["Bearer ü".encode(), "Bearer टोकन".encode(), b"Bearer \xff\xfe"])
def test_s3_a_non_ascii_authorization_header_is_401_not_500(raw_client, header):
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    resp = raw_client.post(URL, json={"persona_id": "love", "message": "hi there"},
                           headers={"Authorization": header, "X-Playground-Tester-Token": token})
    assert resp.status_code == 401


@pytest.mark.parametrize("session_token", ["ü" * 30, "v1." + "ü" * 22 + "." + "a" * 20, "\x00" * 10, "a" * 81])
def test_s3_a_non_ascii_or_oversized_session_token_is_controlled(raw_client, session_token):
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    resp = as_tester(raw_client, token, session_token=session_token)
    assert resp.status_code in (404, 422)


@pytest.mark.parametrize("body", [b"not json", b"{", b"[]", b"null", b'{"persona_id": "love"}',
                                  b'{"persona_id": "love", "message": "hi", "user_id": "tester:mine"}',
                                  b'{"persona_id": "love", "message": "   "}',
                                  b'{"persona_id": "\\u00fc\\u00fc", "message": "hi"}'])
def test_s3_a_malformed_chat_body_is_controlled(raw_client, body):
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    resp = raw_client.post(URL, content=body, headers={"X-Playground-Tester-Token": token,
                                                       "Content-Type": "application/json"})
    assert resp.status_code in (404, 422)


def test_s3_hindi_and_hinglish_messages_are_ordinary_input(tester_api):
    client, *_ = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    for message in ("मेरी शादी में बहुत झगड़े हो रहे हैं", "Mera boyfriend mujhse baat nahi kar raha"):
        assert as_tester(client, token, message=message).status_code == 200


def test_with_tester_auth_off_a_valid_token_is_401(tester_api):
    client, _, configure, gen = tester_api
    token = tester_auth.issue_tester_token(subject=SUBJ_A).token
    configure(tester_auth=dataclasses.replace(TESTER_ON, enabled=False))
    assert as_tester(client, token).status_code == 401 and gen.calls == []
