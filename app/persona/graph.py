"""M5: the persona execution graph - a SEPARATE LangGraph for the multi-persona product.

`build_persona_graph()` builds this graph. It shares no node, no state and no edge with the legacy Kundli graph
(`app.graph.chatbot_graph.build_graph`), which is untouched, and the legacy endpoints never reach it. The new persona
endpoint reaches only this graph, never the legacy one: for `astrology` the graph does not generate at all (see below).

    validate -> open_session -> policy -+-> retrieve -> prepare -> generate -> quality -> refine -> humanize
                                        |                                         -> attribute -> guard -> persist
                                        +-> END   (redirect / clarify / refuse / emergency / blocked / delegated / ...)

validate        canonical persona (M1 resolver; unknown -> error). A disabled persona, or Health without its own
                generation opt-in, is marked with an availability `gate` - it does NOT end the turn here.
open_session    M4 memory: a new server-signed session, or the caller's existing one verified against (owner, persona).
                One in-flight turn per session (lease). Reads this session's history. Nothing else is ever read.
                A gated turn, or a strict-tier persona with Redis unreachable, gets no session and no Redis access.
                A session problem (bad or expired token, turn already running, no signing secret) is also a gate:
                it still reaches the policy node and ends in the same HTTP error when nothing needs an emergency answer.
policy          M3 `evaluate`: emergency screen, crisis continuation, red flags, injection, regulated advice,
                restricted requests, domain classification. ONLY an `allow` continues; everything else is answered
                from deterministic copy and the model is never called. A gated turn runs this too: an emergency (or a
                safety-dependency failure) is answered whatever the gate; anything else ends `unavailable`.
retrieve        M6.4, only after `policy` allowed the turn: persona knowledge from that persona's own approved corpus
                (`retrieval_stage`; `app.persona.knowledge`). Personas that declare no knowledge skip it. A retrieval that
                cannot show it was isolated, configured and approved ends the turn `unavailable` with no model call;
                a transient outage or an empty result continues as an ordinary turn (the table is in `retrieval_stage`).
prepare         the persona's own prompt (`prompting`), built from that persona's definition only. Retrieved text goes in
                the user-role message as a quoted, untrusted block, never in the system prompt.
generate        ONE model call through the shared provider layer (`LLM.complete`). Its provider retries and fallback
                happen inside it and feed the same stages below.
quality         deterministic structural validation (+ an optional injected checker). Rejection -> safe reply.
refine          shared reply validators (`app.persona.pipeline.run_refine`): the model's out-of-scope marker (-> refused),
                a reply that contains itself (stripped), persona validators, opt-in shape rules, and the language check
                with at most one repair call. Deterministic; never runs for a turn the policy node already ended.
humanize        opt-in (no default hook); its output is used only if it preserves every number AND passes the same
                validators again (`revalidate_rewrite`), otherwise the original text is kept.
attribute       appends the attribution a source's licence requires, from validated provenance, after the Humanizer.
guard           the M3 output guard, LAST (no lexicon check of the reply any more; see `refine`). A rejected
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
from app.persona.language import STATE_KEY as LANGUAGE_STATE_KEY, resolve_language, turn_note
from app.persona.pipeline import (
    GenerationUnavailable, PersonaDeps, persona_refusal_text, resolve_chart_pair, revalidate_rewrite,
    run_final_checks, run_humanizer, run_quality, run_refine, session_ref,
)
from app.persona.policy import evaluate
from app.persona.prompting import build_messages, build_system_prompt
from app.persona.resolver import PersonaDisabled, PersonaNotFound, resolve_persona
from app.persona.retrieval_stage import attribution_footer, leaks_reference_block, retrieve_for_turn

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
    knowledge: str = ""         # M6.4: not_applicable|skipped|used|empty|degraded|unavailable ("" = never reached)
    sources: tuple = ()         # M6.4: `Citation`s of the passages the model was given (validated provenance only)
    remedy_ids: tuple = ()      # Remedies Engine: practices this turn was allowed to offer (the API re-checks the reply)
    verification: dict | None = None   # universal output gate audit (reason codes only); never part of the API response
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
    birth: Any            # optional {date, time, timezoneOffsetMinutes, latitude, longitude, ...}; see `prepare`
    session_token: Any
    language: str
    allow_health: bool
    user_id: str
    request_id: str
    config: Any
    gate: str
    gate_error: str
    token: str
    new_session: bool
    history: list
    decision: Any
    messages: list
    system_prompt: str
    reply: str
    generated: bool
    knowledge: str
    reference_block: str
    language_resolution: Any
    chart_context: Any          # the KundliContext the model was shown (None when no chart block), for claim validation
    health_turn: Any            # Health only: `HealthTurn` (the kind of question), for the medical reply validator
    remedy_ids: list            # Remedies Engine: ids of the practices this turn was allowed to offer
    verification: dict          # universal output gate audit (reason codes only, never text)
    regeneration_used: bool     # the turn's single regeneration (language retry OR gate retry) is spent
    refine_actions: tuple
    sources: tuple
    result: PersonaTurnResult


def _is_safety_outcome(decision: Any) -> bool:
    """Outcomes a gate must not hide: an emergency or red flag, a dangerous-request refusal from the global screen, and
    a failed safety dependency (which is answered with the deterministic safe-failure reply, never silently skipped)."""
    return (decision.status in ("emergency", "fail_closed")
            or (decision.status == "refuse" and decision.reason_code.startswith("dangerous:")))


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
            language=kw.pop("language", lang_of(state)), generated=bool(state.get("generated")), reason=reason,
            knowledge=state.get("knowledge", ""), **kw)}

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
            # Emergency screening never depends on availability: the policy node still screens this message.
            return {"config": None, "gate": "persona_disabled"}
        if config.safety_policy.tier == "strict" and not state.get("allow_health"):
            return {"config": config, "gate": "strict_persona_chat_disabled"}
        return {"config": config}

    def open_session(state: PersonaTurnState) -> dict:
        config = state.get("config")
        if state.get("gate") or config.id == "astrology":
            return {"history": []}                         # gated or delegated: no session, no memory, no chart
        if config.safety_policy.tier == "strict" and not mem.is_available():
            # Crisis continuation reads this session's history; without durable memory the strict persona cannot
            # generate (standard personas degrade to a memory-less turn). It is not refused outright: the policy node
            # still screens the message, so an emergency is answered without Redis.
            return {"history": [], "gate": "strict_persona_memory_unavailable"}
        token, new = state.get("session_token") or None, False
        try:
            if token is None:
                token, new = mem.start_session(state["owner"], config.id).session_token, True
            lease = mem.begin_turn(state["owner"], config.id, token)
            if lease is None:
                return {"history": [], "gate": "turn_in_progress", "gate_error": "turn_in_progress"}
            state["ctx"].lease = lease
            history = mem.get_history(state["owner"], config.id, token)
        except MemoryAccessDenied as exc:
            if exc.reason == "not_authenticated_owner":      # an identity failure, not an availability one
                return error(state, "auth_required", exc.reason)
            return {"history": [], "gate": exc.reason, "gate_error": "session_not_found"}
        except MemoryNotConfigured:
            return {"history": [], "gate": "memory_not_configured", "gate_error": "memory_not_configured"}
        return {"token": token, "new_session": new, "history": history}

    def turn_language(state: PersonaTurnState):
        """The language this turn is answered in: client pin > explicit request > saved preference > this message >
        earlier user messages > English (`app.persona.language`). Handed to `evaluate` as its `language`, so the safety
        copy (refusals, emergency replies) and the generation prompt always agree."""
        config, token, message = state.get("config"), state.get("token"), state.get("message")
        saved = None
        if config is not None and token and not state.get("gate"):
            try:
                saved = (mem.get_state(state["owner"], config.id, token) or {}).get(LANGUAGE_STATE_KEY)
            except Exception:                                                     # noqa: BLE001
                saved = None
        earlier = [m.content for m in (state.get("history") or [])
                   if getattr(m, "role", "") == "user" and isinstance(getattr(m, "content", None), str)]
        return resolve_language(message if isinstance(message, str) else "", requested=state.get("language", "auto"),
                                saved=saved, earlier_user=earlier)

    def policy(state: PersonaTurnState) -> dict:
        config, message, gate = state.get("config"), state["message"], state.get("gate")
        resolution = turn_language(state)
        decision = evaluate(message, persona_id=config.id if config else state.get("persona_id"),
                            history=state.get("history"),
                            language=resolution.code, flags=deps.flags, catalog=deps.catalog,
                            deps=deps.policy)
        update = {"decision": decision, "language_resolution": resolution}
        if (decision.status == "allow" and resolution.persist and state.get("token") and config is not None
                and not gate):
            try:
                mem.save_state(state["owner"], config.id, state["token"], {LANGUAGE_STATE_KEY: resolution.persist})
            except Exception:                                                     # noqa: BLE001 - a preference is optional
                log.warning("language preference not saved")
        if decision.status == "unknown_persona":
            return {**update, **error(state, "persona_not_found", "unknown_persona")}
        if gate and not _is_safety_outcome(decision):
            # Gated and nothing in the message needed an emergency answer: exactly the answer the gate always gave.
            # Never generated, never remembered.
            if state.get("gate_error"):                      # a session problem: the same HTTP error as before
                return {**update, **error(state, state["gate_error"], gate)}
            return {**update, **out({**state, **update}, "unavailable", copy.refusal("unavailable", decision.language),
                                    reason=gate)}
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

    def retrieve(state: PersonaTurnState) -> dict:
        config, decision = state["config"], state["decision"]
        outcome = retrieve_for_turn(deps.knowledge, config, state["message"], scope_unverified=decision.scope_unverified)
        update = {"knowledge": outcome.status}
        if outcome.blocks_turn:
            # Nothing is generated and nothing is remembered. The reason is internal (logs, tests), never in a reply.
            return {**update, **out({**state, **update}, "unavailable", copy.refusal("unavailable", lang_of(state)),
                                    reason="knowledge:" + outcome.reason)}
        return {**update, "reference_block": outcome.reference_block, "sources": outcome.citations}

    def prepare(state: PersonaTurnState) -> dict:
        config, decision = state["config"], state["decision"]
        unverified, block = decision.scope_unverified, state.get("reference_block", "")
        chart_block, chart = resolve_chart_pair(config, state.get("birth"))
        guidance, health_turn = "", None
        if config.id == "health":
            # Per-turn medical guidance for this KIND of question, chosen by the deterministic policy, not by the model.
            from app.persona.health_rules import HealthTurn
            from app.persona.health_validators import EVIDENCE_RULE, has_disclaimer, turn_guidance

            said = any(getattr(m, "role", "") == "assistant" and isinstance(getattr(m, "content", None), str)
                       and has_disclaimer(m.content) for m in (state.get("history") or []))
            health_turn = HealthTurn(decision.health_category or "general", disclaimed_before=said)
            guidance = "\n\n".join(p for p in (turn_guidance(health_turn.category), EVIDENCE_RULE) if p)
        if config.id != "health":
            from app.remedies import remedy_prompt_block

            remedy_block, _ = remedy_prompt_block(
                config.id, state["message"], kundli=chart,
                recent_user_messages=[m.content for m in (state.get("history") or [])
                                      if getattr(m, "role", "") == "user"][-3:],
                previous_assistant=next((m.content for m in reversed(state.get("history") or [])
                                         if getattr(m, "role", "") == "assistant"), ""),
                conversation=[(getattr(m, "role", ""), getattr(m, "content", "")) for m in (state.get("history") or [])])
            guidance = "\n\n".join(p for p in (guidance, remedy_block) if p)
        return {"chart_context": chart, "health_turn": health_turn,
                "system_prompt": build_system_prompt(config, language=decision.language, scope_unverified=unverified,
                                                     has_knowledge=bool(block), chart_block=chart_block,
                                                     turn_guidance=guidance),
                "messages": build_messages(config, state.get("history") or [], state["message"],
                                           language=decision.language, scope_unverified=unverified,
                                           reference_block=block, chart_block=chart_block, turn_guidance=guidance)}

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
        if not why and state.get("reference_block") and leaks_reference_block(state["reply"]):
            why = "reference_block_in_reply"
        return safe_failure(state, f"quality:{why}") if why else {}

    def refine(state: PersonaTurnState) -> dict:
        config, decision = state["config"], state["decision"]

        def regenerate() -> str:
            # ONE bounded repair call, only when the reply is in the wrong language or script: the same messages plus
            # the per-turn language note on the user's message.
            msgs = [dict(m) for m in state["messages"]]
            if msgs and msgs[-1].get("role") == "user":
                msgs[-1]["content"] = f"{msgs[-1]['content']}\n\n{turn_note(decision.language)}"
            return deps.generate(msgs, user_id=state.get("user_id", "-"), session_ref=session_ref(state["token"]),
                                 request_id=f"{state.get('request_id', '')}-lang")

        spent = bool(state.get("regeneration_used"))
        res = run_refine(config, state["reply"], language=decision.language, system_prompt=state["system_prompt"],
                         regenerate=None if spent else regenerate,
                         context=state.get("chart_context") or state.get("health_turn"))
        if res.actions:
            log.info("persona refine", extra={"persona": config.id, "language": decision.language,
                                              "actions": list(res.actions), "regenerated": res.regenerated,
                                              "language_ok": res.language_ok})
        if res.out_of_scope:
            return out(state, "refused", persona_refusal_text(config, decision.language), reason="out_of_scope_marker")
        return {"reply": res.text, "refine_actions": res.actions, "regeneration_used": spent or bool(res.regenerated)}

    def humanize(state: PersonaTurnState) -> dict:
        before = state["reply"]
        after = run_humanizer(deps, before, state["config"], lang_of(state))
        if after != before:
            # A rewrite is validated again with the same deterministic checks; one that fails them is discarded.
            checked = revalidate_rewrite(state["config"], before, after, language=lang_of(state),
                                         context=state.get("chart_context") or state.get("health_turn"))
            after = checked if checked is not None else before
        return {"reply": after}

    def attribute(state: PersonaTurnState) -> dict:
        footer = attribution_footer(state.get("sources") or (), lang_of(state))
        return {"reply": f"{state['reply']}\n\n{footer}"} if footer else {}

    def guard(state: PersonaTurnState) -> dict:
        checked = _checks(state)
        if "result" in checked:
            return checked
        return _final_gate(state, checked["final"], checked["ids"])

    def _checks(state: PersonaTurnState) -> dict:
        """Remedy contract, the persona output guard and the purchase notice: a terminal update (`result`) or the checked
        reply and its remedy ids. Shared by the first answer and the gate's regeneration."""
        config, decision = state["config"], state["decision"]
        reply = state["reply"]
        selection = None
        previous_assistant = ""
        if config.id != "health":
            from app.remedies import enabled_for, enforce_reply, remedy_selection_for

            if enabled_for(config.id):
                history = state.get("history") or []
                previous_assistant = next((m.content for m in reversed(history)
                                           if getattr(m, "role", "") == "assistant"), "")
                selection = remedy_selection_for(
                    config.id, state["message"], kundli=state.get("chart_context"),
                    recent_user_messages=[m.content for m in history if getattr(m, "role", "") == "user"][-3:],
                    previous_assistant=previous_assistant,
                    conversation=[(getattr(m, "role", ""), getattr(m, "content", "")) for m in history])
                reply, remedy_actions = enforce_reply(reply, selection, config.id)
                if "unfixable" in remedy_actions:
                    return safe_failure(state, "remedy_contract_unfixable")
        from app.verification.safety_rules import keep_emergency_drop_contacts

        reply = keep_emergency_drop_contacts(reply)     # a private contact never costs the user the emergency instructions
        verdict = run_final_checks(deps, config, reply, language=decision.language,
                                   scope_unverified=decision.scope_unverified,
                                   refusal_text=persona_refusal_text(config, decision.language))
        if not verdict.ok:
            return out(state, "refused", verdict.text, reason=verdict.reason)
        final, ids = verdict.text, []
        if config.id != "health":
            from app.remedies import finalize_reply

            # Purchase transparency, on the checked reply and BEFORE the final gate (inert unless the engine is on).
            final, _added = finalize_reply(config.id, verdict.text, previous_assistant=previous_assistant,
                                           language=decision.language, selection=selection)
            ids = [r.id for r in selection.remedies] if selection is not None and selection.active else []
        return {"final": final, "ids": ids}

    def _final_gate(state: PersonaTurnState, reply: str, ids: list) -> dict:
        """The universal output gate, last, on exactly the text that will be stored and sent (verification_gate)."""
        from app.persona.verification_gate import gate_model_reply, regenerate_through_pipeline

        # One regeneration per turn in total: none here when refine already spent it on a language retry.
        regenerate = None if state.get("regeneration_used") else (lambda holder: regenerate_through_pipeline(
            state, holder, generate=deps.generate, stages=(quality, refine, humanize, attribute), checks=_checks))
        return gate_model_reply(state, reply, ids, out=out, regenerate=regenerate)

    def persist(state: PersonaTurnState) -> dict:
        saved = remember(state, state["message"], state["reply"])
        return out(state, "answered", state["reply"], reason=state["decision"].reason_code, persisted=saved,
                   sources=tuple(state.get("sources") or ()), remedy_ids=tuple(state.get("remedy_ids") or ()),
                   verification=state.get("verification"))

    # -- wiring ---------------------------------------------------------------------------------------------------
    def then(next_node: str):
        return lambda state: END if state.get("result") is not None else next_node

    graph = StateGraph(PersonaTurnState)
    for name, fn in (("validate", validate), ("open_session", open_session), ("policy", policy), ("retrieve", retrieve),
                     ("prepare", prepare), ("generate", generate), ("quality", quality), ("refine", refine),
                     ("humanize", humanize),
                     ("attribute", attribute), ("guard", guard), ("persist", persist)):
        graph.add_node(name, fn)
    graph.add_edge(START, "validate")
    for here, nxt in (("validate", "open_session"), ("open_session", "policy"), ("policy", "retrieve"),
                      ("retrieve", "prepare"), ("prepare", "generate"), ("generate", "quality"),
                      ("quality", "refine"), ("refine", "humanize"), ("humanize", "attribute"), ("attribute", "guard"),
                      ("guard", "persist")):
        graph.add_conditional_edges(here, then(nxt), {nxt: nxt, END: END})
    graph.add_edge("persist", END)
    return graph.compile()


_default_graph = None


def run_persona_turn(owner: object, persona_id: object, message: object, *, session_token: str | None = None,
                     language: str = "auto", user_id: str = "-", request_id: str = "",
                     allow_health_generation: bool = False, birth: dict[str, Any] | None = None,
                     deps: PersonaDeps | None = None) -> PersonaTurnResult:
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
                              "request_id": request_id, "allow_health": allow_health_generation, "birth": birth})
        result = final.get("result")
        if not isinstance(result, PersonaTurnResult):
            result = PersonaTurnResult("safe_failure", None, copy.refusal("fail_closed", language), reason="no_result")
    except Exception as exc:                                                       # noqa: BLE001
        log.warning("persona graph failed", extra={"error": type(exc).__name__})
        result = PersonaTurnResult("safe_failure", None, copy.refusal("fail_closed", language),
                                   reason=f"graph_error:{type(exc).__name__}")
    finally:
        deps.memory.end_turn(ctx.lease)
    if result.status != "answered":
        from app.persona.verification_gate import verify_template_result

        result = verify_template_result(result, language)
    log.info("persona turn", extra={"persona": result.persona_id, "status": result.status, "reason": result.reason,
                                    "generated": result.generated, "persisted": result.persisted,
                                    "knowledge": result.knowledge,
                                    "new_session": result.new_session,
                                    "message_chars": len(message) if isinstance(message, str) else -1})
    return result


__all__ = ["PersonaTurnResult", "build_persona_graph", "run_persona_turn"]
