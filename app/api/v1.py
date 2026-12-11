"""`/api/v1` persona endpoints (M2: recommendation only).

    POST /api/v1/personas/recommend

Advisory routing: it tells the client which persona probably fits a message. It never creates a conversation, never
reads or writes memory, never changes the active persona and never generates an answer. The legacy endpoints (`/chat`,
`/chat/stream`, `/chat/history`, `/personas`, ...) are not touched.

The router is mounted by `app.api.server` behind `require_multi_persona`: with `MULTI_PERSONA_ENABLED` off (the default)
every route here answers exactly like a path that does not exist (404), before any other work is done.

Errors use the existing envelope `{"error": <code>, "detail": <text>}`:
    401 auth_required / 403 forbidden / 503 auth_unavailable   (app-level handlers in server.py)
    404 persona_not_found                                      (unknown `active_persona_id`)
    422                                                        (FastAPI validation)
    429 rate_limited                                           (per identity)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.auth import Forbidden, resolve_identity
from app.config.settings import settings
from app.logging_setup import get_logger
from app.memory.redis_memory import memory
from app.persona.resolver import PersonaNotFound
from app.persona.routing import RouteResult, recommend

log = get_logger("api.v1")

router = APIRouter(prefix="/api/v1", tags=["personas-v1"])


def require_multi_persona() -> None:
    """Router-level gate: 404 (indistinguishable from an unknown path) unless the master flag is on."""
    if not settings.persona.multi_persona_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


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
