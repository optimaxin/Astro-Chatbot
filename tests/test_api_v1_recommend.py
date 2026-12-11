"""POST /api/v1/personas/recommend (multi-persona M2): gating, auth, validation, advisory-only behaviour, and proof that the
legacy endpoints are unchanged."""

from __future__ import annotations

import dataclasses
import logging

import pytest

from app.api import auth
from app.config import settings as settings_module
from app.config.settings import PersonaFlags
from tests.test_chatbot_mvp import FakeRedis

TOKENS = {"tok-alice": "alice-id", "tok-bob": "bob-id"}
URL = "/api/v1/personas/recommend"
ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
HDR = {"Authorization": "Bearer tok-alice"}


@pytest.fixture
def api(monkeypatch):
    from app.api import server
    from app.memory.redis_memory import RedisMemory, memory

    monkeypatch.setattr(auth, "_verify_with_backend", lambda token: TOKENS.get(token))
    auth.clear_cache()
    fake = FakeRedis()
    monkeypatch.setattr(memory, "_client", fake)
    monkeypatch.setattr(RedisMemory, "configured", property(lambda self: True))
    s = settings_module.settings
    saved = {name: getattr(s, name) for name in ("persona", "auth", "api")}

    def configure(*, persona=None, auth_mode=None, **api_changes):
        if persona is not None:
            object.__setattr__(s, "persona", persona)
        if auth_mode is not None:
            object.__setattr__(s, "auth", dataclasses.replace(s.auth, mode=auth_mode))
        if api_changes:
            object.__setattr__(s, "api", dataclasses.replace(s.api, **api_changes))

    configure(persona=ALL_ON, auth_mode="optional")
    testclient = pytest.importorskip("fastapi.testclient")
    try:
        yield testclient.TestClient(server.app), fake, configure, server
    finally:
        for name, value in saved.items():
            object.__setattr__(s, name, value)


def post(client, body, headers=HDR):
    return client.post(URL, json=body, headers=headers)


# --- gating ----------------------------------------------------------------------------------------------------

def test_flag_off_the_route_behaves_like_a_path_that_does_not_exist(api):
    client, fake, configure, _ = api
    configure(persona=PersonaFlags())
    r = post(client, {"message": "interview tips"})
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    assert client.post("/api/v1/does-not-exist", json={}).json() == r.json()
    assert fake.strings == {} and fake.hashes == {} and fake.lists == {}       # no work, not even a rate-limit counter
    # no credentials needed to learn nothing: an unauthenticated probe gets the same 404
    assert post(client, {"message": "x"}, headers={}).status_code == 404


def test_individual_persona_flags_alone_do_not_open_the_route(api):
    client, _, configure, _ = api
    configure(persona=PersonaFlags(love_enabled=True, career_enabled=True, health_enabled=True))
    assert post(client, {"message": "interview tips"}).status_code == 404


# --- auth ------------------------------------------------------------------------------------------------------

def test_requires_a_signed_in_user(api):
    client, _, configure, _ = api
    assert post(client, {"message": "interview tips"}, headers={}).status_code == 401
    assert post(client, {"message": "x"}, headers={"Authorization": "Bearer nope"}).status_code in (401,)
    configure(auth_mode="required")
    assert post(client, {"message": "x"}, headers={}).status_code == 401


def test_no_anonymous_path_for_the_new_personas(api):
    client, _, _, _ = api
    token, _ = auth.issue_anon_token()[1], None
    r = client.post(URL, json={"message": "interview tips"}, headers={"X-Chat-Session-Token": token})
    assert r.status_code == 401 and r.json()["error"] == "auth_required"


def test_refuses_to_run_with_authentication_switched_off(api):
    client, _, configure, _ = api
    configure(auth_mode="off")
    r = post(client, {"message": "interview tips"}, headers={})
    assert r.status_code == 403 and r.json()["error"] == "forbidden"


def test_auth_backend_down_fails_closed(api, monkeypatch):
    client, _, _, _ = api

    def down(token):
        raise auth.AuthUnavailable("down")

    monkeypatch.setattr(auth, "_verify_with_backend", down)
    auth.clear_cache()
    r = post(client, {"message": "interview tips"})
    assert r.status_code == 503 and r.json()["error"] == "auth_unavailable"


# --- happy paths and contract --------------------------------------------------------------------------------------

def test_recommended_response_contract(api):
    client, _, _, _ = api
    r = post(client, {"message": "I want help preparing for a software engineering interview",
                      "active_persona_id": None, "language": "auto"})
    body = r.json()
    assert r.status_code == 200
    assert set(body) == {"status", "recommended_persona_id", "active_persona_id", "confidence", "reason",
                         "clarification", "options", "switch_suggestion", "language", "method", "degraded",
                         "requires_confirmation"}
    assert body["status"] == "recommended" and body["recommended_persona_id"] == "career"
    assert body["language"] == "en" and body["method"] == "lexicon" and body["degraded"] is False
    assert body["requires_confirmation"] is True and 0 < body["confidence"] <= 1 and body["reason"]
    assert body["options"] == [] and body["clarification"] is None and body["switch_suggestion"] is None


def test_needs_clarification_response(api):
    client, _, _, _ = api
    body = post(client, {"message": "Mujhe future ke baare mein jaana hai."}).json()
    assert body["status"] == "needs_clarification" and body["recommended_persona_id"] is None
    assert body["clarification"] and set(body["options"]) == {"astrology", "career"}
    assert body["requires_confirmation"] is True and body["language"] == "hinglish"


def test_disabled_persona_is_reported_unavailable_and_never_named(api):
    client, _, configure, _ = api
    configure(persona=PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True))
    body = post(client, {"message": "How can I improve my sleep schedule?"}).json()
    assert body["status"] == "unavailable" and body["recommended_persona_id"] is None
    assert "health" not in str(body).lower()
    body = post(client, {"message": "hello", "active_persona_id": "health"}).json()
    assert body["status"] == "unavailable" and body["reason"] == "This persona is currently unavailable."


def test_active_persona_stays_and_a_switch_is_only_suggested(api):
    client, _, _, _ = api
    body = post(client, {"message": "Meri kundli mein shani kis house mein hai?", "active_persona_id": "career"}).json()
    assert body["status"] == "active_persona" and body["active_persona_id"] == "career"
    assert body["recommended_persona_id"] == "career"
    assert body["switch_suggestion"]["persona_id"] == "astrology" and body["requires_confirmation"] is True


def test_astrology_lens_alias_is_canonicalised(api):
    client, _, _, _ = api
    body = post(client, {"message": "interview tips", "active_persona_id": "career_finance"}).json()
    assert body["active_persona_id"] == "astrology" and body["status"] == "active_persona"


def test_emergency_gets_a_safety_status_and_no_recommendation(api):
    client, _, _, _ = api
    body = post(client, {"message": "I want to kill myself"}).json()
    assert body["status"] == "safety_priority" and body["recommended_persona_id"] is None and "112" in body["reason"]


# --- validation --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {}, {"message": ""}, {"message": "   "}, {"message": "x" * 2001}, {"message": 5}, {"message": ["a"]},
    {"message": "ok", "language": "klingon"}, {"message": "ok", "unexpected": 1}, {"message": "ok", "active_persona_id": "a" * 65},
    {"message": "ok", "active_persona_id": 7},
])
def test_invalid_requests_are_rejected_before_any_routing(api, body):
    client, fake, _, _ = api
    assert post(client, body).status_code == 422


@pytest.mark.parametrize("bad", ["admin", "love_guru", "../etc/passwd", "love|x", "ASTRO LOGY", "__proto__", "null"])
def test_unknown_active_persona_is_a_404_with_the_standard_envelope(api, bad):
    client, _, _, _ = api
    r = post(client, {"message": "hello there", "active_persona_id": bad})
    assert r.status_code == 404
    assert r.json() == {"error": "persona_not_found", "detail": "That persona does not exist."}
    assert bad not in r.text                      # the input is not echoed


# --- advisory only -----------------------------------------------------------------------------------------------

def test_recommendation_creates_no_conversation_and_writes_no_memory(api):
    client, fake, _, _ = api
    for m in ("interview tips", "kundli", "breakup", "diet plan", "future"):
        post(client, {"message": m})
        post(client, {"message": m, "active_persona_id": "career"})
    keys = [*fake.strings, *fake.lists, *fake.hashes]
    assert keys and all(k.startswith("ratelimit:") for k in keys), keys


def test_per_identity_rate_limit(api):
    client, _, configure, _ = api
    configure(rate_limit_per_minute=3, rate_limit_enabled=True)
    codes = [post(client, {"message": "interview tips"}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    assert post(client, {"message": "interview tips"}).json()["error"] == "rate_limited"
    # another identity is not affected
    assert post(client, {"message": "interview tips"}, headers={"Authorization": "Bearer tok-bob"}).status_code == 200


def test_message_text_is_never_logged(api, caplog):
    client, _, _, _ = api
    marker = "zzq-unique-marker-4821"
    with caplog.at_level(logging.DEBUG):
        post(client, {"message": f"interview tips {marker} a@b.com"})
        post(client, {"message": f"hello {marker}", "active_persona_id": "nope"})
    blob = " ".join(f"{r.getMessage()} {sorted(r.__dict__.items(), key=str)}" for r in caplog.records)
    assert marker not in blob and "a@b.com" not in blob


# --- legacy behaviour is unchanged ---------------------------------------------------------------------------------

def test_legacy_routes_are_all_still_mounted(api):
    _, _, _, server = api
    paths = set(server.app.openapi()["paths"])
    assert {"/chat", "/chat/stream", "/chat/history", "/personas", "/feedback", "/response-styles",
            "/chart/{user_id}", "/health"} <= paths
    assert not {p for p in paths if p.startswith("/api/v1")}          # reachable, but not advertised in /docs


def test_legacy_personas_endpoint_still_lists_only_the_astrologer_lenses(api):
    client, _, _, _ = api
    ids = [p["id"] for p in client.get("/personas").json()]
    assert ids == ["vedic_general", "love_relationships", "career_finance", "marriage_compatibility"]


def test_legacy_chat_still_falls_back_to_the_default_lens_for_a_new_persona_id(api, monkeypatch):
    client, _, _, server = api
    seen = {}

    def fake_run_turn(question, session_id, user_id, persona_id, **kwargs):
        seen["persona"] = persona_id
        return {"response": "ok", "metrics": {"request_id": "req-1", "generation_failed": False, "errors": []}}

    monkeypatch.setattr(server, "run_turn", fake_run_turn)
    r = client.post("/chat", json={"user_id": "x", "session_id": "s1", "question": "Career?", "persona_id": "love"},
                    headers=HDR)
    assert r.status_code == 200 and seen["persona"] == "vedic_general"


def test_legacy_endpoints_work_with_the_multi_persona_flags_off(api):
    client, _, configure, _ = api
    configure(persona=PersonaFlags())
    assert client.get("/personas").status_code == 200
    assert client.get("/health").status_code == 200
