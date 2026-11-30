"""One line per model call of a turn, with what validation made of its output.

Built at the end of the turn from the usage records (role, purpose, model the
provider actually reported, fallback status, route, prompt version, latency,
tokens, outcome) and the turn's validation report. It holds no prompt, reply,
user name or birth data, so it is safe for ordinary logs.

The LLM judge (purpose "evaluate") runs after the reply is sent when
EVALUATION_ASYNC is on, so it is not in this trace; its own usage row carries
purpose="evaluate" in the ledger.
"""

from __future__ import annotations

from typing import Any


def _verdict(purpose: str | None, success: bool, state: dict[str, Any]) -> str:
    if not success:
        return "call_failed"
    v = state.get("validation") or {}
    if purpose == "answer":
        action = v.get("action")
        if action is None:
            return "not_validated" if state.get("generation_failed") else "passed"
        return "passed" if action == "none" else f"intervened:{action}"
    if purpose == "repair":
        return "rejected" if v.get("primary_rejected") else "accepted"
    if purpose == "validation_fallback":
        return "rejected" if v.get("bolt_rejected") else "accepted"
    if purpose == "language_rewrite":
        return "rejected" if v.get("language_gate_rewrite_rejected") else str(v.get("language_gate") or "accepted")
    if purpose == "grammar_correction":
        lq = v.get("language_quality") or {}
        if lq.get("llm_discarded_by_guard"):
            return "rejected:rewrite_guard"
        return f"accepted:{lq.get('llm_accepted', 0)}/{lq.get('llm_sentences', 0)}"
    if purpose == "grounding_verify":
        return "used" if (v.get("grounding_verifier") or {}).get("used") else "not_used"
    if purpose == "classify":
        return f"intent={state.get('intent')} via {state.get('intent_method')}"
    if purpose == "humanize":
        h = v.get("humanizer") or {}
        return f"{h.get('status', 'n/a')}:{h.get('reason', '')}".rstrip(":")
    if purpose == "quality_check":
        q = state.get("quality_check") or {}
        return str(q.get("status") or "PENDING")      # asynchronous: the verdict is in the shadow log
    if purpose == "qc_correction":
        q = state.get("quality_check") or {}
        return f"{(q.get('correction') or {}).get('action') or 'n/a'}"
    return "n/a"


def build_trace(calls: list[Any], state: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "role": c.role, "purpose": c.purpose, "provider": c.provider, "model": c.model,
        "requested_model": c.requested_model,
        "fallback": c.fallback_used, "attempt": c.attempt, "route": c.route,
        "prompt_version": c.prompt_version, "latency_ms": c.latency_ms,
        "input_tokens": c.input_tokens, "output_tokens": c.output_tokens, "token_source": c.token_source,
        "success": c.success, "error_code": c.error_code,
        "verdict": _verdict(c.purpose, c.success, state),
    } for c in calls]


def _last_success(calls: list[Any], purpose: str, model: str | None = None) -> Any:
    hits = [c for c in calls if c.success and c.purpose == purpose and (model is None or c.model == model)]
    return hits[-1] if hits else None


def _only_system_text(text: str) -> bool:
    from app.evaluation.chart_claims import split_sentences
    from app.safety.notices import is_system_sentence

    sentences = split_sentences(text or "")
    return bool(sentences) and all(is_system_sentence(s) for s in sentences)


def shipped(state: dict[str, Any], calls: list[Any]) -> dict[str, Any]:
    """Which content reached the user, and from where.

    source: primary | fallback | deterministic | safe_response. A candidate
    that validation rejected is never named here: the call is chosen from the
    decision that shipped (the validation action), not from call order.
    """
    v = state.get("validation") or {}
    action = str(v.get("action") or "none")
    final_gate = str((v.get("final_gate") or {}).get("action") or "")
    model_used = str(state.get("model_used") or "")
    out: dict[str, Any] = {"source": None, "purpose": None, "call": None, "model": None, "provider": None,
                           "fallback": False, "edits": []}

    if model_used == "safety-gate" or model_used.startswith("rule:"):
        out.update(source="deterministic", purpose=model_used, model=model_used)
    elif state.get("generation_failed"):
        out.update(source="safe_response", purpose="outage", model="none")
    elif ("safe_fallback" in action or final_gate == "safe_fallback" or action == "prompt_leak_blocked"
          or v.get("language_gate") == "fallback" or action == "no_chart_fallback"):
        out.update(source="safe_response", purpose="safe_reply", model="none")
    elif _only_system_text(state.get("response") or ""):
        out.update(source="deterministic", purpose="system_notice", model="none")
    else:
        if action == "bolt" or "+bolt" in action:
            purpose = "validation_fallback"
        elif str(v.get("language_gate") or "").startswith("rewritten"):
            purpose = "language_rewrite"
        elif action.startswith("regenerated"):
            purpose = "repair"
        else:
            purpose = "answer"
        call = (_last_success(calls, purpose, model_used or None) if purpose == "answer" else None) \
            or _last_success(calls, purpose)
        fallback = bool(call and call.fallback_used) or purpose == "validation_fallback"
        out.update(source="fallback" if fallback else "primary", purpose=purpose, call=call, fallback=fallback,
                   model=call.model if call else (model_used or None), provider=call.provider if call else None)
    lq = v.get("language_quality") or {}
    if lq.get("llm_accepted"):
        out["edits"].append("grammar_correction")
    qc_action = (state.get("quality_check") or {}).get("final_action")
    if qc_action in ("corrected", "stripped", "safe_fallback"):
        out["edits"].append(f"quality_checker_{qc_action}")
    if (v.get("humanizer") or {}).get("status") == "applied":
        out["edits"].append("humanizer")
    if (v.get("concise_rewrite") or {}).get("status") == "applied":
        out["edits"].append("concise_rewrite")
    if "stripped" in action or final_gate == "stripped":
        out["edits"].append("sentences_removed")
    for key, label in (("dosha_policy", "dosha_notice"), ("integrity_notice", "integrity_notice"),
                       ("followup_added", "followup_added")):
        if v.get(key):
            out["edits"].append(label)
    return out


def validation_status(state: dict[str, Any]) -> str:
    """passed | the action taken | not_validated (gated, clarified, outage)."""
    v = state.get("validation") or {}
    if not v or state.get("generation_failed"):
        return "not_validated"
    action = str(v.get("action") or "none")
    final_gate = str((v.get("final_gate") or {}).get("action") or "")
    parts = [a for a in (action if action != "none" else "", f"final_gate:{final_gate}" if final_gate else "") if a]
    return "+".join(parts) or "passed"


def turn_outcome(state: dict[str, Any]) -> dict[str, Any]:
    """The deterministic gates' decisions on the final text."""
    v = state.get("validation") or {}
    return {k: v[k] for k in ("action", "dosha_policy", "final_gate", "integrity_notice", "followup_added",
                              "language_gate") if k in v}



# The five stages of the reply pipeline, and the call purposes that belong to each.
STAGES = ("intent", "primary", "fallback", "quality", "humanization")
_STAGE_OF_PURPOSE = {"classify": "intent", "answer": "primary", "repair": "primary", "language_rewrite": "primary",
                     "grammar_correction": "primary", "validation_fallback": "fallback",
                     "quality_check": "quality", "qc_correction": "quality",
                     "humanize": "humanization", "concise_rewrite": "humanization"}


def stage_of(call: Any) -> str:
    """Which stage a call belongs to. A gateway fallback (the primary failed technically)
    is the fallback stage whatever its purpose; judge/verifier calls are `other`."""
    purpose = getattr(call, "purpose", None) or ""
    stage = _STAGE_OF_PURPOSE.get(purpose, "other")
    if stage == "primary" and getattr(call, "fallback_used", False):
        return "fallback"
    return stage


def stage_summary(calls: list[Any], state: dict[str, Any]) -> dict[str, Any]:
    """Per-stage and per-request usage for one turn: model(s), calls, input/output/total
    tokens, execution time, API errors (429s separately), plus the stage outcomes the
    dashboard reports (fallback invoked, quality-check failure, humanization change)."""
    from app.config.settings import settings

    n = settings.nvidia
    configured = {"intent": n.classifier, "primary": n.main, "fallback": n.fallback,
                  "quality": n.quality_checker, "humanization": n.humanizer or n.main}
    stages: dict[str, dict[str, Any]] = {}
    for name in (*STAGES, "other"):
        mine = [c for c in calls if stage_of(c) == name]
        errors = [c.error_code or "error" for c in mine if not c.success]
        stages[name] = {
            "configured_model": configured.get(name),
            "models": sorted({c.model for c in mine if c.model}),
            "invoked": bool(mine), "calls": len(mine),
            "input_tokens": sum(c.input_tokens or 0 for c in mine),
            "output_tokens": sum(c.output_tokens or 0 for c in mine),
            "total_tokens": sum((c.input_tokens or 0) + (c.output_tokens or 0) for c in mine),
            "execution_ms": sum(c.latency_ms or 0 for c in mine),
            "api_errors": len(errors), "rate_limited": sum("429" in str(e) or "rate" in str(e) for e in errors),
        }
    if not stages["other"]["invoked"]:
        stages.pop("other")
    qc = state.get("quality_check") or {}
    human = (state.get("validation") or {}).get("humanizer") or {}
    snap = state.get("chart_snapshot") or {}
    return {
        "stages": stages,
        "request": {k: sum(s[k] for s in stages.values())
                    for k in ("calls", "input_tokens", "output_tokens", "total_tokens", "execution_ms",
                              "api_errors", "rate_limited")},
        "fallback_invoked": stages["fallback"]["invoked"],
        "quality_status": qc.get("status"),
        # A verdict that found something (any severity); SKIPPED / PENDING / UNAVAILABLE are not failures.
        "quality_failed": qc.get("status") in ("CONFIRMED_ERROR", "UNSUPPORTED_CLAIM", "POSSIBLE_ISSUE", "STYLE_ISSUE"),
        "humanization_changed": human.get("status") == "applied",
        "chart_snapshot_id": snap.get("id"),
        "chart_snapshot_consistent": snap.get("consistent"),
    }


__all__ = ["STAGES", "build_trace", "stage_of", "stage_summary", "turn_outcome", "shipped",
           "validation_status"]
