"""M5: the persona execution graph - a SEPARATE LangGraph for the multi-persona product.

`build_persona_graph()` builds this graph. It shares no node, no state and no edge with the legacy Kundli graph
(`app.graph.chatbot_graph.build_graph`), which is untouched, and the legacy endpoints never reach it. The new persona
endpoint reaches only this graph, never the legacy one: for `astrology` the graph does not generate at all (see below).

    validate -> open_session -> policy -+-> prepare -> generate -> quality -> humanize -> guard -> persist -> END
                                        +-> END   (redirect / clarify / refuse / emergency / blocked / delegated / ...)

validate        canonical persona (M1 resolver; unknown -> error, disabled -> unavailable); Health needs its own
                generation opt-in on top of its availability flag.
open_session    M4 memory: a new server-signed session, or the caller's existing one verified against (owner, persona).
                One in-flight turn per session (lease). Reads this session's history. Nothing else is ever read.
policy          M3 `evaluate`: emergency screen, crisis continuation, red flags, injection, regulated advice,
                restricted requests, domain classification. ONLY an `allow` continues; everything else is answered
                from deterministic copy and the model is never called.
prepare         the persona's own prompt (`prompting`), built from that persona's definition only.
generate        ONE model call through the shared provider layer (`LLM.complete`). Its provider retries and fallback
                happen inside it and feed the same stages below.
quality         deterministic structural validation (+ an optional injected checker). Rejection -> safe reply.
humanize        opt-in; its output is used only if it preserves every number, otherwise the original text is kept.
guard           for turns the request could not verify: `reply_scope`; then the M3 output guard, LAST. A rejected
                reply is replaced wholesale and reported as `refused`, never as an answer.
persist         only now, and only for an accepted answer, is the turn written to the session's memory.

Astrology: the new `astrology` persona is a DELEGATION, not a second implementation. The legacy graph, its prompts, its
chart grounding and its guards remain the only Astrology generator, reached only through the legacy endpoints; this
graph returns `delegated` (after the deterministic emergency and injection gates) without creating a session, reading
a chart or calling a model. A lens id (`vedic_general`, ...) resolves to `astrology` and is delegated the same way.

Nothing here selects or changes the user's persona: the persona is whatever the caller named and the resolver accepted.
A `redirect` is a suggestion the user must act on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.logging_setup import get_logger
from app.persona import policy_copy as copy
from app.persona.memory import MemoryAccessDenied, MemoryNotConfigured, TurnLease
from app.persona.pipeline import (
    GenerationUnavailable, PersonaDeps, persona_refusal_text, run_final_checks, run_humanizer, run_quality, session_ref,
)
from app.persona.policy import evaluate
from app.persona.prompting import build_messages, build_system_prompt
from app.persona.resolver import PersonaDisabled, PersonaNotFound, resolve_persona

log = get_logger("persona.graph")

_STATUS = {"redirect": "redirect", "clarify": "clarify", "refuse": "refused", "emergency": "emergency",
           "blocked": "blocked", "unavailable": "unavailable", "fail_closed": "safe_failure"}
_DELEGATED = {
    "en": "Astrology readings stay on the Kundli chat. Please continue there.",
    "hinglish": "Astrology readings Kundli chat par hi hoti hain. Kripya wahin continue karein.",
    "hi": "ज्योतिष की चर्चा कुंडली चैट पर ही होती है। कृपया वहीं जारी रखें।",
}
_ERRORS = ("persona_not_found", "session_not_found", "turn_in_progress", "memory_not_configured", "invalid_request",
           "auth_required")


@dataclass(frozen=True)
class PersonaTurnResult:
    """What the API layer needs. `reason` is for logs and tests: it is internal policy detail and never goes in a
    response. `error` is set instead of `status` content for the HTTP-error cases."""

    status: str            # answered|redirect|clarify|refused|emergency|blocked|unavailable|delegated|safe_failure|error
    persona_id: str | None
    reply: str = ""
    session_token: str | None = None
    new_session: bool = False
    language: str = "en"
    redirect_to: str | None = None
    persisted: bool = False
    generated: bool = False     # a model call was attempted
    reason: str = ""
    error: str | None = None


class _Ctx:
    """Mutable holder so the turn lease is released even if the graph raises mid-way."""

    lease: TurnLease | None = None


class PersonaTurnState(TypedDict, total=False):
    ctx: _Ctx
    owner: Any
    persona_id: Any
    message: Any
    session_token: Any
    language: str
    allow_health: bool
    user_id: str
    request_id: str
    config: Any
    token: str
    new_session: bool
    history: list
    decision: Any
    messages: list
    system_prompt: str
    reply: str
    generated: bool
    result: PersonaTurnResult


def build_persona_graph(deps: PersonaDeps | None = None):
    """Compile the persona graph. Independent of `build_graph`; building it touches no legacy state."""
    deps = deps or PersonaDeps()
    mem = deps.memory

    def lang_of(state: PersonaTurnState) -> str:
        decision = state.get("decision")
        return decision.language if decision is not None else copy.lang_key(state.get("language"))

    def out(state: PersonaTurnState, status: str, reply: str = "", *, reason: str, **kw: Any) -> dict:
        config = state.get("config")
        return {"result": PersonaTurnResult(
            status=status, persona_id=config.id if config else None, reply=reply,
            session_token=kw.pop("session_token", state.get("token")), new_session=state.get("new_session", False),
            language=kw.pop("language", lang_of(state)), generated=bool(state.get("generated")), reason=reason, **kw)}

    def error(state: PersonaTurnState, code: str, reason: str = "") -> dict:
        return {"result": PersonaTurnResult(status="error", persona_id=None, reason=reason or code, error=code,
                                            language=copy.lang_key(state.get("language")))}

    def safe_failure(state: PersonaTurnState, reason: str) -> dict:
        return out(state, "safe_failure", copy.refusal("fail_closed", lang_of(state)), reason=reason)

    def remember(state: PersonaTurnState, user_text: str, assistant_text: str) -> bool:
        try:
            return bool(mem.append_turn(state["owner"], state["config"].id, state["token"], user_text, assistant_text))
        except (MemoryAccessDenied, MemoryNotConfigured):
            return False

    # -- nodes ----------------------------------------------------------------------------------------------------
    def validate(state: PersonaTurnState) -> dict:
        message = state.get("message")
        if not isinstance(message, str) or not message.strip():
            return error(state, "invalid_request", "blank_message")
        try:
            config = resolve_persona(state.get("persona_id"), flags=deps.flags, catalog=deps.catalog).config
        except PersonaNotFound:
            return error(state, "persona_not_found")
        except PersonaDisabled:
            return {"result": PersonaTurnResult(status="unavailable", persona_id=None, reason="persona_disabled",
                                                reply=copy.refusal("unavailable", state.get("language")))}
        if config.safety_policy.tier == "strict" and not state.get("allow_health"):
            return {"result": PersonaTurnResult(status="unavailable", persona_id=config.id,
                                                reason="strict_persona_chat_disabled",
                                                reply=copy.refusal("unavailable", state.get("language")))}
        return {"config": config}

    def open_session(state: PersonaTurnState) -> dict:
        config = state["config"]
        if config.id == "astrology":
            return {"history": []}                         # delegated: no session, no memory, no chart
        if config.safety_policy.tier == "strict" and not mem.is_available():
            # Crisis continuation reads this session's history; without durable memory the strict persona cannot
            # keep that promise, so it does not run (standard personas degrade to a memory-less turn).
            return out(state, "unavailable", copy.refusal("unavailable", state.get("language")),
                       reason="strict_persona_memory_unavailable")
        token, new = state.get("session_token") or None, False
        try:
            if token is None:
                token, new = mem.start_session(state["owner"], config.id).session_token, True
            lease = mem.begin_turn(state["owner"], config.id, token)
            if lease is None:
                return error(state, "turn_in_progress")
            state["ctx"].lease = lease
            history = mem.get_history(state["owner"], config.id, token)
        except MemoryAccessDenied as exc:
            return error(state, "auth_required" if exc.reason == "not_authenticated_owner" else "session_not_found",
                         exc.reason)
        except MemoryNotConfigured:
            return error(state, "memory_not_configured")
        return {"token": token, "new_session": new, "history": history}

    def policy(state: PersonaTurnState) -> dict:
        config, message = state["config"], state["message"]
        decision = evaluate(message, persona_id=config.id, history=state.get("history"),
                            language=state.get("language", "auto"), flags=deps.flags, catalog=deps.catalog,
                            deps=deps.policy)
        update = {"decision": decision}
        if decision.status == "unknown_persona":
            return {**update, **error(state, "persona_not_found", "unknown_persona")}
        if decision.status == "allow":
            if decision.delegates_to_legacy:
                return {**update, **out({**state, **update}, "delegated", _DELEGATED[decision.language],
                                        reason=decision.reason_code)}
            return update
        # Nothing is generated. A deterministic reply is remembered only where the next turn needs it: an emergency
        # (crisis continuation reads history) and a dangerous-request refusal.
        persisted = False
        if state.get("token") and (decision.status == "emergency" or decision.reason_code.startswith("dangerous:")):
            persisted = remember(state, message, decision.reply)
        return {**update, **out({**state, **update}, _STATUS[decision.status], decision.reply,
                                reason=decision.reason_code, redirect_to=decision.redirect_to, persisted=persisted)}

    def prepare(state: PersonaTurnState) -> dict:
        config, decision = state["config"], state["decision"]
        unverified = decision.scope_unverified
        return {"system_prompt": build_system_prompt(config, language=decision.language, scope_unverified=unverified),
                "messages": build_messages(config, state.get("history") or [], state["message"],
                                           language=decision.language, scope_unverified=unverified)}

    def generate(state: PersonaTurnState) -> dict:
        update = {"generated": True}
        try:
            text = deps.generate(state["messages"], user_id=state.get("user_id", "-"),
                                 session_ref=session_ref(state["token"]), request_id=state.get("request_id", ""))
        except GenerationUnavailable as exc:
            return {**update, **safe_failure({**state, **update}, f"provider:{exc}")}
        except Exception as exc:                                                   # noqa: BLE001
            return {**update, **safe_failure({**state, **update}, f"provider_error:{type(exc).__name__}")}
        return {**update, "reply": text}

    def quality(state: PersonaTurnState) -> dict:
        why = run_quality(deps, state.get("reply"), state["config"], lang_of(state), state["system_prompt"])
        return safe_failure(state, f"quality:{why}") if why else {}

    def humanize(state: PersonaTurnState) -> dict:
        return {"reply": run_humanizer(deps, state["reply"], state["config"], lang_of(state))}

    def guard(state: PersonaTurnState) -> dict:
        config, decision = state["config"], state["decision"]
        verdict = run_final_checks(deps, config, state["reply"], language=decision.language,
                                   scope_unverified=decision.scope_unverified,
                                   refusal_text=persona_refusal_text(config, decision.language))
        if not verdict.ok:
            return out(state, "refused", verdict.text, reason=verdict.reason)
        return {"reply": verdict.text}

    def persist(state: PersonaTurnState) -> dict:
        saved = remember(state, state["message"], state["reply"])
        return out(state, "answered", state["reply"], reason=state["decision"].reason_code, persisted=saved)

    # -- wiring ---------------------------------------------------------------------------------------------------
    def then(next_node: str):
        return lambda state: END if state.get("result") is not None else next_node

    graph = StateGraph(PersonaTurnState)
    for name, fn in (("validate", validate), ("open_session", open_session), ("policy", policy), ("prepare", prepare),
                     ("generate", generate), ("quality", quality), ("humanize", humanize), ("guard", guard),
                     ("persist", persist)):
        graph.add_node(name, fn)
    graph.add_edge(START, "validate")
    for here, nxt in (("validate", "open_session"), ("open_session", "policy"), ("policy", "prepare"),
                      ("prepare", "generate"), ("generate", "quality"), ("quality", "humanize"),
                      ("humanize", "guard"), ("guard", "persist")):
        graph.add_conditional_edges(here, then(nxt), {nxt: nxt, END: END})
    graph.add_edge("persist", END)
    return graph.compile()


_default_graph = None


def run_persona_turn(owner: object, persona_id: object, message: object, *, session_token: str | None = None,
                     language: str = "auto", user_id: str = "-", request_id: str = "",
                     allow_health_generation: bool = False, deps: PersonaDeps | None = None) -> PersonaTurnResult:
    """One persona turn. Never raises. `owner` must come from the server's verified authentication (the API layer);
    nothing in the request can name it. The session lease is always released."""
    global _default_graph
    default = deps is None
    deps = deps or PersonaDeps()
    ctx = _Ctx()
    try:
        if default:
            graph = _default_graph = _default_graph or build_persona_graph(deps)
        else:
            graph = build_persona_graph(deps)
        final = graph.invoke({"ctx": ctx, "owner": owner, "persona_id": persona_id, "message": message,
                              "session_token": session_token, "language": language, "user_id": user_id,
                              "request_id": request_id, "allow_health": allow_health_generation})
        result = final.get("result")
        if not isinstance(result, PersonaTurnResult):
            result = PersonaTurnResult("safe_failure", None, copy.refusal("fail_closed", language), reason="no_result")
    except Exception as exc:                                                       # noqa: BLE001
        log.warning("persona graph failed", extra={"error": type(exc).__name__})
        result = PersonaTurnResult("safe_failure", None, copy.refusal("fail_closed", language),
                                   reason=f"graph_error:{type(exc).__name__}")
    finally:
        deps.memory.end_turn(ctx.lease)
    log.info("persona turn", extra={"persona": result.persona_id, "status": result.status, "reason": result.reason,
                                    "generated": result.generated, "persisted": result.persisted,
                                    "new_session": result.new_session,
                                    "message_chars": len(message) if isinstance(message, str) else -1})
    return result


__all__ = ["PersonaTurnResult", "build_persona_graph", "run_persona_turn"]
