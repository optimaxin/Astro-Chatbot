"""Playground tester authentication (M7.1): token issuance, verification, the feature flag, the dedicated
secret's startup check, and the `/api/v1/testers/token` endpoint. Nothing here touches a real user's
auth path — see tests/test_api_v1_chat.py for the persona_chat fallback itself."""

from __future__ import annotations

import dataclasses
import time

import pytest

from app.api import tester_auth
from app.config import settings as settings_module
from app.config.settings import PlaygroundTesterSettings

SECRET = "t" * 32
ENABLED = PlaygroundTesterSettings(enabled=True, secret=SECRET, require_secret=True, token_ttl_seconds=900.0)
DISABLED = PlaygroundTesterSettings(enabled=False, secret=SECRET)


@pytest.fixture
def tester_settings(monkeypatch):
    s = settings_module.settings

    def configure(value: PlaygroundTesterSettings):
        object.__setattr__(s, "tester_auth", value)

    saved = s.tester_auth
    configure(ENABLED)
    yield configure
    object.__setattr__(s, "tester_auth", saved)


# --- flag default and secret length -------------------------------------------------------------------

def test_the_flag_and_secret_default_off_empty_with_no_environment(monkeypatch):
    for name in ("PLAYGROUND_TESTER_AUTH_ENABLED", "PLAYGROUND_TESTER_SECRET", "PLAYGROUND_TESTER_REQUIRE_SECRET"):
        monkeypatch.delenv(name, raising=False)
    flags = PlaygroundTesterSettings()
    assert flags.enabled is False and flags.secret == "" and flags.require_secret is True


def test_startup_check_is_a_noop_when_the_feature_is_off(tester_settings):
    tester_settings(DISABLED)
    tester_auth.check_tester_secret()  # must not raise even with no secret configured


def test_startup_check_refuses_to_start_with_a_short_or_missing_secret(tester_settings):
    for bad in ("", "short", "s" * 31):
        tester_settings(dataclasses.replace(ENABLED, secret=bad))
        with pytest.raises(RuntimeError):
            tester_auth.check_tester_secret()


def test_startup_check_only_warns_when_require_secret_is_false(tester_settings, caplog):
    tester_settings(dataclasses.replace(ENABLED, secret="", require_secret=False))
    tester_auth.check_tester_secret()  # does not raise


def test_startup_check_passes_with_a_valid_secret(tester_settings):
    tester_settings(ENABLED)
    tester_auth.check_tester_secret()


# --- token issuance and verification ------------------------------------------------------------------

def test_a_freshly_issued_token_verifies_to_its_own_server_generated_id(tester_settings):
    issued = tester_auth.issue_tester_token(label="unit-test")
    assert issued.tester_id.startswith("tester:")
    assert issued.audience == tester_auth.AUDIENCE
    assert tester_auth.verify_tester_token(issued.token) == issued.tester_id


def test_two_issued_tokens_never_share_a_tester_id(tester_settings):
    a = tester_auth.issue_tester_token()
    b = tester_auth.issue_tester_token()
    assert a.tester_id != b.tester_id


@pytest.mark.parametrize("bad", [None, "", "not-a-token", "a.b.c", "a.b.c.d.e", "x" * 400])
def test_malformed_or_oversized_tokens_never_verify(tester_settings, bad):
    assert tester_auth.verify_tester_token(bad) is None


def test_a_tampered_signature_does_not_verify(tester_settings):
    issued = tester_auth.issue_tester_token()
    tampered = issued.token[:-1] + ("0" if issued.token[-1] != "0" else "1")
    assert tester_auth.verify_tester_token(tampered) is None


def test_a_wrong_audience_does_not_verify(tester_settings):
    issued = tester_auth.issue_tester_token()
    tester_id, _audience, expires_raw, _sig = issued.token.split(".")
    forged_payload = f"{tester_id}.some-other-audience.{expires_raw}"
    forged = f"{forged_payload}.{tester_auth._sign(forged_payload)}"
    assert tester_auth.verify_tester_token(forged) is None


def test_an_expired_token_does_not_verify(tester_settings, monkeypatch):
    issued = tester_auth.issue_tester_token()
    monkeypatch.setattr(tester_auth.time, "time", lambda: issued.expires_at + 1)
    assert tester_auth.verify_tester_token(issued.token) is None


def test_ttl_is_clamped_into_a_sane_range(monkeypatch):
    for name in ("PLAYGROUND_TESTER_TOKEN_TTL_SECONDS",):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PLAYGROUND_TESTER_TOKEN_TTL_SECONDS", "999999")
    assert PlaygroundTesterSettings().token_ttl_seconds == 3600.0
    monkeypatch.setenv("PLAYGROUND_TESTER_TOKEN_TTL_SECONDS", "1")
    assert PlaygroundTesterSettings().token_ttl_seconds == 60.0


# --- resolve_tester_identity: the only thing an endpoint ever calls ------------------------------------

def test_resolve_returns_none_when_the_flag_is_off(tester_settings):
    tester_settings(DISABLED)
    issued = tester_auth.issue_tester_token()
    assert tester_auth.resolve_tester_identity(issued.token) is None


def test_resolve_returns_a_tester_identity_distinct_from_real_users(tester_settings):
    issued = tester_auth.issue_tester_token()
    identity = tester_auth.resolve_tester_identity(issued.token)
    assert identity is not None
    assert identity.kind == "tester"
    assert identity.user_id == issued.tester_id
    assert identity.user_id.startswith("tester:")
    assert not identity.user_id.startswith(("anon:", "user:", "legacy:"))
    # Tester identities are never "authenticated" in the real-user sense; an endpoint must check
    # for kind == "tester" explicitly rather than relying on Identity.authenticated.
    assert identity.authenticated is False


def test_resolve_returns_none_for_a_bad_token_even_with_the_flag_on(tester_settings):
    assert tester_auth.resolve_tester_identity("garbage") is None
    assert tester_auth.resolve_tester_identity(None) is None


# --- POST /api/v1/testers/token ------------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch):
    from app.api import server

    s = settings_module.settings
    saved = s.tester_auth
    object.__setattr__(s, "tester_auth", ENABLED)
    testclient = pytest.importorskip("fastapi.testclient")
    try:
        yield testclient.TestClient(server.app)
    finally:
        object.__setattr__(s, "tester_auth", saved)


def test_the_route_is_404_when_the_feature_is_off(api):
    settings_module.settings
    object.__setattr__(settings_module.settings, "tester_auth", DISABLED)
    try:
        resp = api.post("/api/v1/testers/token", json={}, headers={"X-Tester-Secret": SECRET})
    finally:
        object.__setattr__(settings_module.settings, "tester_auth", ENABLED)
    assert resp.status_code == 404


def test_the_route_is_hidden_from_the_openapi_schema(api):
    assert "/api/v1/testers/token" not in api.get("/openapi.json").text


def test_issuing_without_the_secret_is_401(api):
    assert api.post("/api/v1/testers/token", json={}).status_code == 401
    assert api.post("/api/v1/testers/token", json={}, headers={"X-Tester-Secret": "wrong"}).status_code == 401


def test_issuing_with_the_correct_secret_returns_a_verifiable_token(api):
    resp = api.post("/api/v1/testers/token", json={"label": "ci"}, headers={"X-Tester-Secret": SECRET})
    assert resp.status_code == 200
    body = resp.json()
    assert body["tester_id"].startswith("tester:")
    assert body["audience"] == tester_auth.AUDIENCE
    assert tester_auth.verify_tester_token(body["token"]) == body["tester_id"]


def test_an_unconfigured_secret_fails_closed_even_with_the_flag_on(api):
    object.__setattr__(settings_module.settings, "tester_auth", dataclasses.replace(ENABLED, secret=""))
    try:
        resp = api.post("/api/v1/testers/token", json={}, headers={"X-Tester-Secret": ""})
    finally:
        object.__setattr__(settings_module.settings, "tester_auth", ENABLED)
    assert resp.status_code in (401, 503)


def test_an_oversized_label_is_rejected(api):
    resp = api.post("/api/v1/testers/token", json={"label": "x" * 81}, headers={"X-Tester-Secret": SECRET})
    assert resp.status_code == 422


def test_an_unknown_body_field_is_rejected(api):
    resp = api.post("/api/v1/testers/token", json={"nonsense": True}, headers={"X-Tester-Secret": SECRET})
    assert resp.status_code == 422


# --- S1: a weak secret with require_secret=False must never make tokens forgeable --------------------------------------

def _forge(key: bytes, tester_id: str = "tester:forged", expires_in: int = 600) -> str:
    import hashlib
    import hmac as _hmac

    payload = f"{tester_id}.{tester_auth.AUDIENCE}.{int(time.time()) + expires_in}"
    return f"{payload}.{_hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()}"


@pytest.mark.parametrize("weak", ["", "short", "s" * 31])
def test_s1_a_weak_secret_without_require_secret_rejects_forged_tokens(tester_settings, weak):
    tester_settings(dataclasses.replace(ENABLED, secret=weak, require_secret=False))
    tester_auth.check_tester_secret()                        # only warns: the deployment still starts
    for key in (b"", weak.encode(), b"\x00" * 32):
        forged = _forge(key)
        assert tester_auth.verify_tester_token(forged) is None
        assert tester_auth.resolve_tester_identity(forged) is None


@pytest.mark.parametrize("weak", ["", "short", "s" * 31])
def test_s1_a_weak_secret_issues_nothing(tester_settings, weak):
    tester_settings(dataclasses.replace(ENABLED, secret=weak, require_secret=False))
    with pytest.raises(tester_auth.TesterAuthUnavailable):
        tester_auth.issue_tester_token()
    with pytest.raises(tester_auth.TesterAuthUnavailable):
        tester_auth.issue_tester_token(subject="a" * 32)


def test_s1_a_token_issued_under_a_good_secret_stops_verifying_once_the_secret_is_weak(tester_settings):
    issued = tester_auth.issue_tester_token()
    tester_settings(dataclasses.replace(ENABLED, secret="", require_secret=False))
    assert tester_auth.verify_tester_token(issued.token) is None


def test_s1_the_token_route_is_503_with_a_weak_secret(api):
    object.__setattr__(settings_module.settings, "tester_auth",
                       dataclasses.replace(ENABLED, secret="short", require_secret=False))
    try:
        for presented in ("short", "", SECRET):
            resp = api.post("/api/v1/testers/token", json={}, headers={"X-Tester-Secret": presented})
            assert resp.status_code == 503
    finally:
        object.__setattr__(settings_module.settings, "tester_auth", ENABLED)


# --- S2: same trusted subject -> same identity; different subjects -> different identities ----------------------------

SUBJ_A = "pg_" + "a" * 29
SUBJ_B = "pg_" + "b" * 29


def test_s2_repeated_issuance_for_one_subject_returns_one_identity(tester_settings, monkeypatch):
    first = tester_auth.issue_tester_token(subject=SUBJ_A)
    monkeypatch.setattr(tester_auth.time, "time", lambda: first.expires_at + 5_000)   # long after the first expired
    second = tester_auth.issue_tester_token(subject=SUBJ_A)
    assert first.tester_id == second.tester_id
    assert first.token != second.token
    assert tester_auth.verify_tester_token(second.token) == first.tester_id


def test_s2_different_subjects_never_share_an_identity(tester_settings):
    ids = {tester_auth.issue_tester_token(subject=s).tester_id for s in (SUBJ_A, SUBJ_B, SUBJ_A + "x", "A" * 16)}
    assert len(ids) == 4
    assert all(i.startswith("tester:") and "." not in i for i in ids)


def test_s2_the_identity_is_derived_not_the_raw_subject(tester_settings):
    issued = tester_auth.issue_tester_token(subject=SUBJ_A)
    assert SUBJ_A not in issued.tester_id and SUBJ_A not in issued.token


def test_s2_rotating_the_secret_changes_every_derived_identity(tester_settings):
    before = tester_auth.issue_tester_token(subject=SUBJ_A).tester_id
    tester_settings(dataclasses.replace(ENABLED, secret="r" * 40))
    assert tester_auth.issue_tester_token(subject=SUBJ_A).tester_id != before


def test_s2_without_a_subject_every_identity_is_fresh(tester_settings):
    assert tester_auth.issue_tester_token().tester_id != tester_auth.issue_tester_token().tester_id


@pytest.mark.parametrize("bad", ["", "short", "x" * 129, "has space here pad", "dots.are.not.ok.pad", "ünïcødé_subject_x",
                                 "tester:abcdefghijklmnop", "a/b/c/d/e/f/g/h/i/j"])
def test_s2_a_malformed_subject_is_refused(tester_settings, bad):
    with pytest.raises(ValueError):
        tester_auth.issue_tester_token(subject=bad)


def test_s2_the_route_returns_the_same_identity_for_the_same_subject(api):
    h = {"X-Tester-Secret": SECRET}
    a1 = api.post("/api/v1/testers/token", json={"subject": SUBJ_A}, headers=h).json()
    a2 = api.post("/api/v1/testers/token", json={"subject": SUBJ_A, "label": "refresh"}, headers=h).json()
    b = api.post("/api/v1/testers/token", json={"subject": SUBJ_B}, headers=h).json()
    assert a1["tester_id"] == a2["tester_id"] != b["tester_id"]


@pytest.mark.parametrize("subject", ["short", "x" * 129, "has spaces in it ok", "ünïcødé_subject_x", 12345678901234567,
                                     ["list"], {"a": 1}])
def test_s2_the_route_rejects_a_malformed_subject_with_422(api, subject):
    resp = api.post("/api/v1/testers/token", json={"subject": subject}, headers={"X-Tester-Secret": SECRET})
    assert resp.status_code == 422


def test_s2_the_route_has_no_field_for_choosing_a_tester_id(api):
    for field in ("tester_id", "user_id", "identity", "name"):
        resp = api.post("/api/v1/testers/token", json={field: "tester:mine"}, headers={"X-Tester-Secret": SECRET})
        assert resp.status_code == 422


# --- S3: non-ASCII and malformed input is a controlled error, never a 500 ---------------------------------------------

@pytest.fixture
def raw_api(api):
    from fastapi.testclient import TestClient
    from app.api import server

    return TestClient(server.app, raise_server_exceptions=False)


@pytest.mark.parametrize("secret_header", ["ü".encode("utf-8") * 20, "प्लेग्राउंड".encode("utf-8"), b"\xff\xfe" * 20,
                                           (SECRET[:-1] + "é").encode("utf-8"), (SECRET + "é").encode("latin-1")])
def test_s3_a_non_ascii_tester_secret_is_401_not_500(raw_api, secret_header):
    resp = raw_api.post("/api/v1/testers/token", json={}, headers={"X-Tester-Secret": secret_header})
    assert resp.status_code == 401


@pytest.mark.parametrize("body", [b"not json", b"{", b"[]", b'"str"', b"null", "{\"label\": \"नमस्ते\"\x00".encode(),
                                  b'{"subject": "\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc\\u00fc"}'])
def test_s3_a_malformed_token_body_is_422_not_500(raw_api, body):
    resp = raw_api.post("/api/v1/testers/token", content=body,
                        headers={"X-Tester-Secret": SECRET, "Content-Type": "application/json"})
    assert resp.status_code == 422


@pytest.mark.parametrize("token", ["ü" * 10, "tester:ü.playground-tester-v1.9999999999." + "a" * 64,
                                   "tester:x.playground-tester-v1.９９９９９９９９９９." + "a" * 64,
                                   "tester:x.playground-tester-v1.-1." + "a" * 64,
                                   "tester:.playground-tester-v1.9999999999." + "a" * 64,
                                   "tester:x.playground-tester-v1.9999999999.ü" + "a" * 63,
                                   "\x00\x01\x02", "....", "tester:x.." + "a" * 64])
def test_s3_non_ascii_or_malformed_tokens_never_verify_and_never_raise(tester_settings, token):
    assert tester_auth.verify_tester_token(token) is None
    assert tester_auth.resolve_tester_identity(token) is None


@pytest.mark.parametrize("value", [123, b"bytes", ["list"], object()])
def test_s3_non_string_tokens_never_verify(tester_settings, value):
    assert tester_auth.verify_tester_token(value) is None


def test_hmac_sha256_signature_format(tester_settings):
    import hashlib
    import hmac as _hmac

    issued = tester_auth.issue_tester_token(subject=SUBJ_A)
    tester_id, audience, expires_raw, sig = issued.token.split(".")
    expected = _hmac.new(SECRET.encode(), f"{tester_id}.{audience}.{expires_raw}".encode(), hashlib.sha256).hexdigest()
    assert sig == expected and len(sig) == 64 and audience == "playground-tester-v1"


def test_a_tampered_tester_id_or_expiry_does_not_verify(tester_settings):
    issued = tester_auth.issue_tester_token(subject=SUBJ_A)
    tester_id, audience, expires_raw, sig = issued.token.split(".")
    other = tester_auth.issue_tester_token(subject=SUBJ_B).tester_id
    assert tester_auth.verify_tester_token(f"{other}.{audience}.{expires_raw}.{sig}") is None
    assert tester_auth.verify_tester_token(f"{tester_id}.{audience}.{int(expires_raw) + 3600}.{sig}") is None
    assert tester_auth.verify_tester_token(f"{tester_id}.{audience}.{expires_raw}.{sig.upper()}") is None
