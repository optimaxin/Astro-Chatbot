"""`/api/v1` persona endpoints.

    POST /api/v1/personas/recommend   (M2) advisory routing
    POST /api/v1/personas/chat        (M5) one turn with an explicitly chosen persona, behind its own flag
    POST /api/v1/personas/sessions/delete   delete one conversation's memory (same flag and identity rules as `chat`)

`recommend` tells the client which persona probably fits a message. It never creates a conversation, never reads or
writes memory, never changes the active persona and never generates an answer.

`chat` runs the separate persona graph (`app.persona.graph`): the persona is the one the client NAMED (resolved and
validated server-side; a recommendation is never applied), the owner is the verified signed-in identity (the body has no
user field), and the conversation is a server-signed session in the isolated persona memory (a token issued for another
user or persona is "session not found"). It answers 404 like a path that does not exist unless BOTH `MULTI_PERSONA_ENABLED`
and `PERSONA_CHAT_ENABLED` are on, and Health answers only with its own further flag. The legacy endpoints (`/chat`,
`/chat/stream`, `/chat/history`, `/personas`, ...) are not touched.

The router is mounted by `app.api.server` behind `require_multi_persona`: with `MULTI_PERSONA_ENABLED` off (the default)
every route here answers exactly like a path that does not exist (404), before any other work is done.

Errors use the existing envelope `{"error": <code>, "detail": <text>}`:
    401 auth_required / 403 forbidden / 503 auth_unavailable   (app-level handlers in server.py)
    404 persona_not_found                                      (unknown persona id)
    404 session_not_found                                      (chat: forged, expired, other user's or other persona's)
    409 turn_in_progress                                       (chat: the session already has a turn running)
    503 persona_unavailable                                    (chat: persona memory is not configured)
    422                                                        (FastAPI validation)
    429 rate_limited                                           (per identity)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.auth import AuthRequired, Forbidden, resolve_identity
from app.api.schemas import BirthDetails, RemedySource
from app.api.tester_auth import resolve_tester_identity
from app.config.settings import settings
from app.logging_setup import get_logger
from app.llm.usage_tracker import new_request_id
from app.memory.redis_memory import memory
from app.persona.graph import run_persona_turn
from app.persona.memory import MemoryAccessDenied, persona_memory
from app.persona.resolver import PersonaNotFound
from app.persona.routing import RouteResult, recommend

log = get_logger("api.v1")

router = APIRouter(prefix="/api/v1", tags=["personas-v1"])


CHAT_PATH = "/api/v1/personas/chat"


def require_multi_persona(request: Request) -> None:
    """Router-level gate: 404 (indistinguishable from an unknown path) unless the master flag is on. The chat path also
    needs its own flag, checked HERE so that a disabled chat route is rejected before rate limiting, authentication or
    body validation do any work (the route repeats the check as a second, independent gate)."""
    if not settings.persona.multi_persona_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    if request.url.path.rstrip("/") == CHAT_PATH and not settings.persona.chat_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


def require_persona_chat() -> None:
    """Route-level gate for the chat endpoint: 404 unless the master flag AND the chat flag are on (both default OFF)."""
    if not (settings.persona.multi_persona_enabled and settings.persona.chat_enabled):
        raise HTTPException(status_code=404, detail="Not Found")


def _bounded_text(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("message must not be blank")
    limit = settings.api.max_question_chars
    if len(value) > limit:
        raise ValueError(f"message must be at most {limit} characters")
    return value


class RecommendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str
    # The persona the user has explicitly selected, if any. It always wins; the response may only SUGGEST a switch.
    active_persona_id: str | None = Field(default=None, max_length=64)
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"

    @field_validator("message")
    @classmethod
    def _bounded_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        limit = settings.api.max_question_chars
        if len(value) > limit:
            raise ValueError(f"message must be at most {limit} characters")
        return value

    @field_validator("active_persona_id")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value is not None else None


class SwitchSuggestionOut(BaseModel):
    persona_id: str
    confidence: float
    reason: str


class RecommendResponse(BaseModel):
    status: Literal["recommended", "active_persona", "needs_clarification", "unavailable", "safety_priority"]
    recommended_persona_id: str | None = None
    # Set when the client named an active persona: it is echoed (canonical id) and stays active.
    active_persona_id: str | None = None
    confidence: float | None = None
    reason: str | None = None
    clarification: str | None = None
    # Only with needs_clarification: the personas the question is about (available ones, most likely first). These are
    # answer choices for the user, not recommendations.
    options: list[str] = Field(default_factory=list)
    # Only with active_persona: a clearly better persona, offered for the user to accept. Never applied.
    switch_suggestion: SwitchSuggestionOut | None = None
    language: Literal["en", "hi", "hinglish", "unknown"] = "unknown"
    method: Literal["lexicon", "llm", "none"] = "none"
    # True when the model tie-breaker was tried and failed (timeout, provider error, unusable output).
    degraded: bool = False
    requires_confirmation: bool = False


def _to_response(result: RouteResult) -> RecommendResponse:
    suggestion = result.switch_suggestion
    return RecommendResponse(
        status=result.status, recommended_persona_id=result.recommended_persona_id,
        active_persona_id=result.active_persona_id, confidence=result.confidence, reason=result.reason,
        clarification=result.clarification, options=list(result.options),
        switch_suggestion=(SwitchSuggestionOut(persona_id=suggestion.persona_id, confidence=suggestion.confidence,
                                               reason=suggestion.reason) if suggestion else None),
        language=result.language, method=result.method, degraded=result.degraded,
        requires_confirmation=result.requires_confirmation)


@router.post("/personas/recommend", response_model=RecommendResponse)
def recommend_persona(payload: RecommendRequest,
                      authorization: str | None = Header(default=None),
                      x_chat_session_token: str | None = Header(default=None)):
    """Which persona fits this message? Signed-in users only (no anonymous path for the new personas yet)."""
    if settings.auth.mode == "off":
        # The new surface never runs without real identities (a legacy identity is a body-supplied user id).
        raise Forbidden("Persona routing is not available when authentication is switched off.")
    identity = resolve_identity(authorization=authorization, session_token=x_chat_session_token,
                                body_user_id="", has_birth=False)

    limit = max(1, min(10, settings.api.rate_limit_per_minute))
    allowed, _ = memory.check_rate_limit(f"persona-recommend:{identity.key}", limit, 60)
    if settings.api.rate_limit_enabled and not allowed:
        log.warning("persona recommend rate limited", extra={"scope": "identity"})
        return JSONResponse(status_code=429, content={"error": "rate_limited",
                                                      "detail": "Too many requests. Please slow down."})

    try:
        result = recommend(payload.message, active_persona_id=payload.active_persona_id, language=payload.language,
                           user_id=identity.user_id)
    except PersonaNotFound:
        return JSONResponse(status_code=404, content={"error": "persona_not_found",
                                                      "detail": "That persona does not exist."})

    # Never the message text: sizes and outcomes only.
    log.info("persona recommendation", extra={
        "status": result.status, "persona": result.recommended_persona_id, "confidence": result.confidence,
        "method": result.method, "language": result.language, "llm_used": result.llm_used,
        "degraded": result.degraded, "had_active": payload.active_persona_id is not None,
        "message_chars": len(payload.message)})
    return _to_response(result)


# ── chat (M5) ───────────────────────────────────────────────────────────────────────────────────────

class PersonaChatRequest(BaseModel):
    # No user id, no owner, no flags: identity comes only from the verified bearer token. Unknown fields are a 422.
    model_config = ConfigDict(extra="forbid")

    persona_id: str = Field(min_length=1, max_length=64)           # the user's explicit choice; resolved server-side
    message: str
    session_token: str | None = Field(default=None, max_length=80)  # issued by this endpoint; omit to start a new chat
    language: Literal["auto", "en", "hi", "hinglish"] = "auto"
    # Optional: only read by a persona that declares `capabilities.uses_kundli_context` (e.g. Love). Recomputed and
    # cache-checked server-side (`kundli_service.resolve_chart`) exactly like the legacy chatbot's own birth form —
    # never a ready-made chart. Absent = that persona's turn simply carries no chart context; never required.
    birth: BirthDetails | None = None

    @field_validator("message")
    @classmethod
    def _bounded_message(cls, value: str) -> str:
        return _bounded_text(value)

    @field_validator("persona_id")
    @classmethod
    def _stripped_id(cls, value: str) -> str:
        return value.strip()


class PersonaSource(BaseModel):
    """One document the model was shown for this reply, from validated provenance only."""
    source_id: str
    source_version: str
    attribution: str | None = None


class PersonaChatResponse(BaseModel):
    status: Literal["answered", "redirect", "clarify", "refused", "emergency", "blocked", "unavailable", "delegated",
                    "safe_failure"]
    persona_id: str | None = None                  # canonical id of the persona that handled the turn
    reply: str = ""
    session_token: str | None = None               # send it back with the next message of this conversation
    new_session: bool = False
    redirect_to: str | None = None                 # a SUGGESTION: the client must start a new chat to act on it
    requires_confirmation: bool = False
    language: Literal["en", "hi", "hinglish"] = "en"
    persisted: bool = False                        # False: the turn was not saved (memory unreachable); the reply stands
    # M6.4: the documents the reply was grounded on. Present ONLY when knowledge was used, so every other response is
    # byte-for-byte what it was before M6.4.
    sources: list[PersonaSource] | None = None
    # Remedies Engine: where the practices this reply offered are documented. Present ONLY when the reply offered one.
    remedy_sources: list[RemedySource] | None = None


_CHAT_ERRORS = {
    "persona_not_found": (404, "That persona does not exist."),
    "session_not_found": (404, "That conversation was not found."),
    "turn_in_progress": (409, "Please wait for the previous reply before sending another message."),
    "memory_not_configured": (503, "Persona chat is not available right now."),
    "invalid_request": (422, "The message could not be processed."),
    "auth_required": (401, "Please sign in to use a persona."),
}


@router.post("/personas/chat", response_model=PersonaChatResponse, dependencies=[Depends(require_persona_chat)])
def persona_chat(payload: PersonaChatRequest, authorization: str | None = Header(default=None),
                 x_playground_tester_token: str | None = Header(default=None)):
    """One turn with the persona the user chose. Signed-in users only — except for a server-signed
    Playground tester identity (M7.1), accepted ONLY here and ONLY when PLAYGROUND_TESTER_AUTH_ENABLED
    is on: see app.api.tester_auth. A presented Authorization header always decides on its own (a real user
    wins; a bad bearer is 401 and never falls back), so the tester token is consulted only when no real
    credential was sent at all, and a signed-in Tredev user is unaffected either way."""
    if settings.auth.mode == "off":
        # The new surface never runs without real identities (a legacy identity is a body-supplied user id).
        raise Forbidden("Persona chat is not available when authentication is switched off.")
    if authorization is not None and authorization.strip():
        # A real credential was presented: it alone decides (precedence). A failed or expired bearer never falls back
        # to a tester token. Non-ASCII cannot be a valid bearer token and would otherwise crash the backend call.
        if not authorization.isascii():
            raise AuthRequired("Please sign in to use a persona.")
        identity = resolve_identity(authorization=authorization, session_token=None, body_user_id="", has_birth=False)
        if not identity.authenticated:
            raise AuthRequired("Please sign in to use a persona.")
    else:
        identity = resolve_tester_identity(x_playground_tester_token)
        if identity is None:
            raise AuthRequired("Please sign in to use a persona.")

    limit = max(1, min(20, settings.api.rate_limit_per_minute))
    allowed, _ = memory.check_rate_limit(f"persona-chat:{identity.key}", limit, 60)
    if settings.api.rate_limit_enabled and not allowed:
        log.warning("persona chat rate limited", extra={"scope": "identity"})
        return JSONResponse(status_code=429, content={"error": "rate_limited",
                                                      "detail": "Too many requests. Please slow down."})

    result = run_persona_turn(
        identity, payload.persona_id, payload.message, session_token=payload.session_token,
        language=payload.language, user_id=identity.user_id, request_id=new_request_id(),
        # Health answers need `health_chat_enabled` plus an identity that is allowed to use it: a signed-in user, or (only
        # while the separate `health_tester_chat_enabled` release switch is on) a server-signed Playground tester. The
        # tester switch defaults OFF, so by default a tester still never reaches Health generation.
        allow_health_generation=settings.persona.health_chat_enabled and (
            identity.kind == "user" or (identity.kind == "tester" and settings.persona.health_tester_chat_enabled)),
        birth=payload.birth.model_dump(exclude_none=True) if payload.birth else None)
    if result.status == "error":
        code, detail = _CHAT_ERRORS.get(result.error or "", (503, "Persona chat is not available right now."))
        return JSONResponse(status_code=code, content={"error": result.error or "persona_unavailable",
                                                       "detail": detail})
    response = PersonaChatResponse(
        status=result.status, persona_id=result.persona_id, reply=result.reply, session_token=result.session_token,
        new_session=result.new_session, redirect_to=result.redirect_to,
        requires_confirmation=result.redirect_to is not None,
        language=result.language if result.language in ("en", "hi", "hinglish") else "en", persisted=result.persisted,
        sources=[PersonaSource(source_id=c.source_id, source_version=c.source_version,
                               attribution=c.attribution_text if c.attribution_required else None)
                 for c in result.sources] or None)
    if result.status == "answered" and result.remedy_ids:
        from app.remedies.kb import public_sources

        found = public_sources(result.remedy_ids, result.reply)
        response.remedy_sources = [RemedySource(**item) for item in found] if found else None
    body = response.model_dump()
    if body["sources"] is None:
        del body["sources"]
    if body["remedy_sources"] is None:
        del body["remedy_sources"]
    return JSONResponse(content=body)


class PersonaSessionDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona_id: str = Field(min_length=1, max_length=64)
    session_token: str = Field(min_length=1, max_length=80)

    @field_validator("persona_id", "session_token")
    @classmethod
    def _stripped(cls, value: str) -> str:
        return value.strip()


@router.post("/personas/sessions/delete", dependencies=[Depends(require_persona_chat)])
def persona_session_delete(payload: PersonaSessionDeleteRequest, authorization: str | None = Header(default=None),
                           x_playground_tester_token: str | None = Header(default=None)):
    """Delete one conversation's memory (messages, state, summary, meta) for the caller. Same identity rules as `chat`.

    The session token already binds (owner, persona), so a token that is forged, expired, another user's or another
    persona's deletes nothing and is answered exactly like one that was already gone: `{"deleted": false}`. The
    response never says which, so it cannot be used to probe for other people's sessions. Idempotent. Only the
    conversation memory is removed here; it never touches what the caller's own client may have stored elsewhere."""
    if settings.auth.mode == "off":
        raise Forbidden("Persona chat is not available when authentication is switched off.")
    if authorization is not None and authorization.strip():
        if not authorization.isascii():
            raise AuthRequired("Please sign in to use a persona.")
        identity = resolve_identity(authorization=authorization, session_token=None, body_user_id="", has_birth=False)
        if not identity.authenticated:
            raise AuthRequired("Please sign in to use a persona.")
    else:
        identity = resolve_tester_identity(x_playground_tester_token)
        if identity is None:
            raise AuthRequired("Please sign in to use a persona.")

    limit = max(1, min(20, settings.api.rate_limit_per_minute))
    allowed, _ = memory.check_rate_limit(f"persona-delete:{identity.key}", limit, 60)
    if settings.api.rate_limit_enabled and not allowed:
        return JSONResponse(status_code=429, content={"error": "rate_limited",
                                                      "detail": "Too many requests. Please slow down."})
    try:
        deleted = persona_memory.delete_session(identity, payload.persona_id, payload.session_token)
    except (MemoryAccessDenied, PersonaNotFound):
        deleted = False
    except Exception as exc:                                                       # noqa: BLE001
        log.warning("persona session delete failed", extra={"error": type(exc).__name__})
        return JSONResponse(status_code=503, content={"error": "persona_unavailable",
                                                      "detail": "Persona chat is not available right now."})
    log.info("persona session delete", extra={"persona": payload.persona_id[:32], "deleted": deleted})
    return JSONResponse(content={"deleted": bool(deleted)})
