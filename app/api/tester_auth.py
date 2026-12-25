"""Playground tester authentication (M7.1).

A short-lived, server-signed identity the AI Model Playground can use to call
`POST /api/v1/personas/chat` for pre-release persona testing, without a real
Tredev user account.

Design, matched to the approved M7.1 requirements:

* Off by default (`PLAYGROUND_TESTER_AUTH_ENABLED=false`) — `POST
  /api/v1/testers/token` answers 404 like a path that does not exist, and
  `resolve_tester_identity` always returns `None`, until the flag is on.
* One dedicated secret, >= 32 characters (`PLAYGROUND_TESTER_SECRET`,
  `MIN_TESTER_SECRET_LENGTH` below), separate from `CHAT_SESSION_SECRET` — a
  Playground/ai-core credential, never a real-user one. It is both the HMAC
  signing key for tokens and the shared credential an operator (the
  Playground's own backend) presents to mint one.
* Tokens are short-lived (`PLAYGROUND_TESTER_TOKEN_TTL_SECONDS`, clamped
  60-3600s) and carry a fixed audience (`AUDIENCE` below); `verify_tester_token`
  rejects a wrong audience or an expired token the same way it rejects a bad
  signature.
* Tester identities are server-derived and namespaced `tester:<id>` — disjoint
  from real Tredev user ids (opaque backend ids), anonymous ids
  (`anon:<random>`) and the legacy identity (the raw body `user_id`), so a
  tester can never collide with or impersonate a real identity. With no
  `subject`, the id is random (`secrets.token_urlsafe`). With a `subject` — an
  opaque id the Playground's own backend generated for one tester session,
  never a tester name and never browser input — the id is
  `HMAC-SHA256(secret, subject)`, so re-issuing a token for the same subject
  (after the short TTL) keeps the same identity and the same persona memory,
  while different subjects can never share one. Rotating the secret
  deliberately orphans every tester identity.
* Fails closed on a weak secret: if `PLAYGROUND_TESTER_SECRET` is shorter than
  32 characters, nothing is issued and nothing verifies — even with
  `PLAYGROUND_TESTER_REQUIRE_SECRET=false`, which only turns the startup error
  into a warning. An empty key would otherwise let anyone forge a token.
* Every comparison is on bytes and every input is checked to be ASCII first,
  so non-ASCII or malformed headers produce a 401/422, never a 500.
* Only an endpoint that explicitly calls `resolve_tester_identity` can ever
  receive a tester `Identity` — this module does not touch `resolve_identity`,
  `AUTH_MODE`, or any other endpoint. See `app/api/v1.py::persona_chat` for the
  one place that currently does.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.auth import Identity
from app.config.settings import settings
from app.logging_setup import get_logger

log = get_logger("api.tester_auth")

AUDIENCE = "playground-tester-v1"
MIN_TESTER_SECRET_LENGTH = 32
MAX_TOKEN_CHARS = 300
# An opaque, server-generated subject (e.g. a UUID or token_urlsafe value). ASCII only, no "." (the token separator).
SUBJECT_PATTERN = r"^[A-Za-z0-9_-]{16,128}$"


class TesterAuthUnavailable(RuntimeError):
    """Tester auth is switched on but has no usable secret, so nothing can be issued."""


def check_tester_secret() -> None:
    """Startup check (mirrors `app.api.auth.check_session_secret`): refuse to start with the feature
    on but no usable secret, rather than silently signing tester tokens with a per-process key that
    breaks across workers and restarts, or — worse — accepting an empty/default secret."""
    if not settings.tester_auth.enabled:
        return
    configured = settings.tester_auth.secret
    if len(configured) >= MIN_TESTER_SECRET_LENGTH:
        return
    problem = "PLAYGROUND_TESTER_SECRET is not set" if not configured else \
        f"PLAYGROUND_TESTER_SECRET is shorter than {MIN_TESTER_SECRET_LENGTH} characters"
    if settings.tester_auth.require_secret:
        raise RuntimeError(
            f"{problem}, but PLAYGROUND_TESTER_AUTH_ENABLED=true. Set a dedicated "
            f"PLAYGROUND_TESTER_SECRET (>= {MIN_TESTER_SECRET_LENGTH} chars) distinct from "
            "CHAT_SESSION_SECRET, or set PLAYGROUND_TESTER_AUTH_ENABLED=false."
        )
    log.warning(f"{problem}; tester tokens will not be issued or accepted until a valid secret is configured")


def _tester_secret() -> bytes | None:
    """The signing key, or None when it is missing or too short. Never an empty or default key: with
    `require_secret=False` a weak secret disables the feature instead of making every token forgeable."""
    configured = settings.tester_auth.secret
    if not isinstance(configured, str) or len(configured) < MIN_TESTER_SECRET_LENGTH:
        return None
    return configured.encode("utf-8")


def _sign(payload: str, key: bytes | None = None) -> str:
    key = key if key is not None else _tester_secret()
    if key is None:
        raise TesterAuthUnavailable("no usable PLAYGROUND_TESTER_SECRET")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _subject_id(key: bytes, subject: str) -> str:
    digest = hmac.new(key, f"subject-v1:{subject}".encode("ascii"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:18]).decode("ascii")   # 24 chars, [A-Za-z0-9_-], never "."


def valid_subject(subject: object) -> bool:
    return isinstance(subject, str) and subject.isascii() and re.fullmatch(SUBJECT_PATTERN, subject) is not None


@dataclass(frozen=True)
class TesterToken:
    tester_id: str          # "tester:<random>" — server-generated, never caller-supplied
    token: str
    audience: str
    expires_at: int         # unix epoch seconds
    ttl_seconds: float


def issue_tester_token(label: str = "", subject: str | None = None) -> TesterToken:
    """Mint a short-lived signed token for a server-derived tester identity.

    `subject` (optional) is an opaque id the trusted issuer generated for one tester session; the same
    subject always maps to the same `tester:<id>`, a different one never does. Without it the identity
    is random and one-off. `label` is accepted only for the caller's own audit logging — it is never
    embedded in the token or trusted as part of the identity. Raises `TesterAuthUnavailable` without a
    usable secret and `ValueError` for a malformed subject."""
    key = _tester_secret()
    if key is None:
        raise TesterAuthUnavailable("no usable PLAYGROUND_TESTER_SECRET")
    if subject is None:
        tester_id = f"tester:{secrets.token_urlsafe(16)}"
    elif valid_subject(subject):
        tester_id = f"tester:{_subject_id(key, subject)}"
    else:
        raise ValueError("malformed subject")
    ttl = settings.tester_auth.token_ttl_seconds
    expires_at = int(time.time() + ttl)
    payload = f"{tester_id}.{AUDIENCE}.{expires_at}"
    token = f"{payload}.{_sign(payload, key)}"
    log.info("tester token issued", extra={"tester_id": tester_id, "label": label[:80], "ttl_seconds": ttl,
                                           "subject_bound": subject is not None})
    return TesterToken(tester_id=tester_id, token=token, audience=AUDIENCE, expires_at=expires_at, ttl_seconds=ttl)


def verify_tester_token(token: str | None) -> str | None:
    """The tester id for a valid, unexpired, correctly-audienced token; `None` for anything else
    (missing, malformed, wrong audience, expired, or a bad signature) — every failure is reported the
    same way, so a caller cannot distinguish "expired" from "forged" and tune a forgery attempt."""
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_CHARS or not token.isascii():
        return None
    key = _tester_secret()
    if key is None:
        return None
    parts = token.split(".")
    if len(parts) != 4:
        return None
    tester_id, audience, expires_raw, signature = parts
    if audience != AUDIENCE or not tester_id.startswith("tester:") or len(tester_id) <= len("tester:"):
        return None
    if not expires_raw.isdigit():
        return None
    expires_at = int(expires_raw)
    payload = f"{tester_id}.{audience}.{expires_raw}"
    if not hmac.compare_digest(signature.encode("ascii"), _sign(payload, key).encode("ascii")):
        return None
    if time.time() >= expires_at:
        return None
    return tester_id


def resolve_tester_identity(token: str | None) -> Identity | None:
    """`None` unless `PLAYGROUND_TESTER_AUTH_ENABLED` is on AND `token` is a currently-valid tester
    token. Never raises — a caller falls back to its own "not authenticated" handling on `None`,
    exactly as if this module did not exist."""
    if not settings.tester_auth.enabled:
        return None
    tester_id = verify_tester_token(token)
    if tester_id is None:
        return None
    return Identity(kind="tester", user_id=tester_id, key=tester_id)


# ── issuance endpoint ─────────────────────────────────────────────────────
router = APIRouter(prefix="/api/v1/testers", tags=["playground-tester-auth"])


def require_tester_auth_enabled() -> None:
    """404 (indistinguishable from an unknown path) unless the feature flag is on, matching
    `app.api.v1.require_multi_persona`'s own pattern for the persona routes."""
    if not settings.tester_auth.enabled:
        raise HTTPException(status_code=404, detail="Not Found")


class IssueTesterTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # An opaque id the issuer (the Playground's backend) generated for one tester session. Same subject -> same
    # tester identity on every re-issue; omitted -> a random, one-off identity. Never a tester name.
    subject: str | None = Field(default=None, pattern=SUBJECT_PATTERN)
    # For the issuer's own audit logging only; never trusted as identity.
    label: str = Field(default="", max_length=80)


class IssueTesterTokenResponse(BaseModel):
    tester_id: str
    token: str
    audience: str
    expires_at: int
    ttl_seconds: float


@router.post("/token", response_model=IssueTesterTokenResponse, dependencies=[Depends(require_tester_auth_enabled)])
def issue_token(payload: IssueTesterTokenRequest, x_tester_secret: str | None = Header(default=None)):
    """Mint a tester token. Gated by `require_tester_auth_enabled` (404 when the feature is off,
    checked before body validation) and by the dedicated `PLAYGROUND_TESTER_SECRET`, presented here as
    `X-Tester-Secret` — the same secret `verify_tester_token` signs with, so only whoever already holds
    it (the Playground's own backend, an operator) can mint a new tester identity. This is
    intentionally a *second*, independent gate: the route-level dependency closes the whole surface in
    production unless someone deliberately opts in; this check then closes who, among callers of an
    opted-in deployment, may mint identities."""
    key = _tester_secret()
    if key is None:
        raise HTTPException(status_code=503, detail="Tester auth is enabled but not configured.")
    presented = x_tester_secret if isinstance(x_tester_secret, str) else ""
    # Bytes, not str: hmac.compare_digest raises TypeError on non-ASCII str, which would surface as a 500.
    if not presented or not hmac.compare_digest(presented.encode("utf-8", "surrogateescape"), key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-Tester-Secret.")
    try:
        issued = issue_tester_token(label=payload.label, subject=payload.subject)
    except TesterAuthUnavailable:
        raise HTTPException(status_code=503, detail="Tester auth is enabled but not configured.") from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Malformed subject.") from None
    return IssueTesterTokenResponse(
        tester_id=issued.tester_id, token=issued.token, audience=issued.audience,
        expires_at=issued.expires_at, ttl_seconds=issued.ttl_seconds)
