"""The universal output gate (app/verification) on the persona graph's replies.

* `gate_model_reply`: a model answer, last in the guard stage, on exactly the text that will be stored and sent. Shadow by
  default (recorded, unchanged). In enforce mode at most one regeneration, which the graph runs through the complete
  first-pass pipeline (`graph._regenerated_reply`), and only when the turn has not already spent it on a language retry.
* `verify_template_result`: the FIXED replies (emergency, refusal, redirect, clarify, unavailable, safe failure) that
  `run_persona_turn` returns without a model answer. When the gate itself replaced a model reply, the record keeps the
  original reason codes under `cause`."""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Iterable

from app.persona import policy_copy as copy
from app.verification import VerificationRequest, verify


def gate_model_reply(state: dict, reply: str, ids: list, *, out: Callable[..., dict],
                     regenerate: Callable[[dict], str] | None) -> dict:
    config, decision = state["config"], state["decision"]
    holder: dict = {}
    result = verify(VerificationRequest(
        surface="persona_chat", text=reply, persona=config.id, language=decision.language, origin="model",
        user_message=state["message"] if isinstance(state.get("message"), str) else "",
        context={"kundli": state.get("chart_context")}),
        fallback_text=copy.refusal("fail_closed", decision.language),
        regenerate=(lambda: regenerate(holder)) if regenerate is not None else None)
    audit = result.audit()
    if holder.get("stopped"):
        audit["regeneration_stopped"] = holder["stopped"]
    if result.decision.value in ("FALLBACK", "BLOCK") and result.text != reply:
        return out(state, "safe_failure", result.text, reason=f"verification:{','.join(result.rules[:3])}",
                   verification=audit)
    if result.regenerated:
        # The regenerated answer carries its own remedy ids (its own contract run); they ship only with that exact text.
        kept = holder.get("ids", []) if result.text == holder.get("text") else []
        return {"reply": result.text, "remedy_ids": kept, "verification": audit, "regeneration_used": True}
    return {"reply": result.text, "remedy_ids": ids if result.text == reply else [], "verification": audit}


def regenerate_through_pipeline(state: dict, holder: dict, *, generate: Callable[..., str],
                                stages: Iterable[Callable[[dict], dict]], checks: Callable[[dict], dict]) -> str:
    """The gate's single regeneration, run through the COMPLETE first-pass pipeline: `stages` are the graph's quality,
    refine (persona cleaning, the out-of-scope marker), humanizer and knowledge-attribution nodes, then `checks` (remedy
    contract, persona output guard, purchase notice). A stage that would end the turn makes the result "" and the gate
    falls back. The budget is marked spent first, so refine cannot add a second retry."""
    from app.persona.pipeline import session_ref

    raw = generate(state["messages"], user_id=state.get("user_id", "-"), session_ref=session_ref(state["token"]),
                   request_id=f"{state.get('request_id', '')}-verify")
    current: dict = {**state, "reply": raw if isinstance(raw, str) else "", "regeneration_used": True}
    for stage in stages:
        update = stage(current)
        if "result" in update:
            holder["stopped"] = update["result"].reason
            return ""
        current = {**current, **update}
    checked = checks(current)
    if "result" in checked:
        holder["stopped"] = checked["result"].reason
        return ""
    holder["text"], holder["ids"] = checked["final"], checked["ids"]
    return checked["final"]


def verify_template_result(result: Any, language: str) -> Any:
    """Fixed replies (emergency, refusal, redirect, clarify, unavailable, safe failure) through the same gate. A registered
    template passes as-is; anything else is checked by the hard safety rules. Shadow by default: recorded only."""
    if not result.reply:
        return result
    lang = result.language if result.language in ("en", "hi", "hinglish") else "en"
    checked = verify(VerificationRequest(surface="persona_chat", text=result.reply, persona=result.persona_id or "unknown",
                                         language=lang, origin="template", template_hint=result.status),
                     fallback_text=copy.refusal("fail_closed", lang))
    audit = checked.audit()
    prior = result.verification
    if prior:
        # The replacement text is verified too, but the record keeps WHY the model reply was replaced.
        audit["cause"] = {k: prior.get(k) for k in ("decision", "rules", "hard", "objective", "repaired", "regenerated",
                                                   "regeneration_stopped", "error") if k in prior}
    return dataclasses.replace(result, reply=checked.text, verification=audit)


__all__ = ["gate_model_reply", "regenerate_through_pipeline", "verify_template_result"]
