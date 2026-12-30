"""Independent Quality Checker: off | shadow | live. Runs BEFORE the Humanizer.

A second model that did NOT write the reply (Nemotron 3 Ultra, configured with
NVIDIA_QUALITY_CHECKER_MODEL) evaluates the ORIGINAL generated reply — right after
deterministic validation, before any language polish — against the Kundli facts and
returns the contract in app/prompts/roles/quality_checker.py: a list of issues, each
CONFIRMED_ERROR | UNSUPPORTED_CLAIM | POSSIBLE_ISSUE | STYLE_ISSUE (none = PASS). A
CONFIRMED_ERROR is verified before it counts (the quote must be in the reply, the
evidence a line of the Kundli facts), otherwise it is downgraded and the reason
recorded.

shadow  a sample (QUALITY_CHECKER_SAMPLE_RATE) is checked in the background after
        delivery; the verdict is recorded and NEVER changes the reply.
live    every eligible reply is checked before it ships (QUALITY_CHECKER_TIMEOUT_SECONDS):
          PASS / UNSUPPORTED_CLAIM / POSSIBLE_ISSUE  the reply ships unchanged; the issues are
                           recorded. Not being able to verify a statement never costs the answer.
          STYLE_ISSUE      the reply ships unchanged to the Humanizer, with the style
                           findings as hints (`qc_style_hints`).
          CONFIRMED_ERROR  ONE bounded correction by the primary model from the chart facts and
                           the verified issues (app/nodes/qc_correction.py), validated
                           deterministically and, when QUALITY_CHECKER_RECHECK is on, re-checked
                           once; if it fails, the sentences proved wrong are removed when
                           the rest is still an answer, else the safe fallback. The Humanizer
                           never sees a reply with a known-wrong chart fact.
        UNAVAILABLE (timeout, rate limit, invalid JSON, circuit open) never blocks a reply
        and is never read as a pass: the deterministically validated reply ships.

In both modes the checker is told nothing about what the deterministic checks found;
the two are compared afterwards (`agreement`). It has no fallback model: falling back
to the generating model would let the author approve itself. Safety-gated and other
deterministic replies are never sent to it.
"""

from __future__ import annotations

import contextvars
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from app.config.settings import BASE_DIR, settings
from app.kundli.chart_facts import ChartFacts, build_chart_facts
from app.llm.llm_factory import ROLE_QUALITY, LLMNotConfigured, active_provider, optional_llm
from app.llm.reliability import checker_guard, guard_cooldown
from app.llm.usage_tracker import llm_purpose, usage_tracker
from app.logging_setup import get_logger
from app.observability.llm_trace import shipped, validation_status
from app.prompts.roles.quality_checker import (QUALITY_PROMPT_VERSION, QualityVerdict, parse_verdict,
                                               quality_messages)
from app.state.chatbot_state import ChatbotState

log = get_logger("nodes.quality_check")

SKIP_INTENTS = frozenset({"smalltalk", "off_topic", "clarification", "safety_gated"})
SHADOW_LOG = Path("logs") / "quality_checker.jsonl"
FIELD_CAP = 120           # a quote or evidence kept in logs and state is at most this long
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="aicore-qc")


def _sampled() -> bool:
    rate = settings.flags.quality_checker_sample_rate
    return rate >= 1.0 or (rate > 0.0 and random.random() < rate)


def skip_reason(state: ChatbotState, delivered: dict[str, Any]) -> str | None:
    """Why this turn is not checked, or None. Cheap, deterministic, no model call."""
    if settings.flags.quality_checker_mode not in ("shadow", "live"):
        return "off"
    if not settings.nvidia.quality_checker or active_provider() != "nvidia":
        return "not_configured"           # no model configured, or the NVIDIA provider is not the active one
    if state.get("generation_failed") or not (state.get("response") or "").strip():
        return "no_answer"
    if delivered["source"] not in ("primary", "fallback"):
        return f"not_model_generated:{delivered['source']}"      # safe replies, notices, gates: nothing to judge
    from app.prompts.answer_depth import is_direct_question

    # A bare fact lookup or an acknowledgement has nothing to judge; a short DIRECT question ("Mera career
    # kaisa rahega?") is a real chart reading in one message and is still checked.
    if state.get("intent") in SKIP_INTENTS or (state.get("answer_depth") == "simple"
                                               and not is_direct_question(state.get("question"))):
        return "simple_or_nonastro"
    author = {delivered.get("model"), getattr(delivered.get("call"), "requested_model", None)}
    if settings.nvidia.quality_checker in author:
        return "not_independent"                                  # the checker must not grade its own work
    return None


def evaluate(*, request_id: str, session_id: str, user_id: str, facts_block: str, question: str,
             history_text: str, reply: str, timeout: float | None = None, intent: str | None = None,
             keep_raw: bool = False, facts: ChartFacts | None = None) -> tuple[dict[str, Any], QualityVerdict | None]:
    """One checker call, bounded by `timeout` when given. Never raises.
    Returns (recorded outcome, the verified verdict or None when unavailable)."""
    started = time.perf_counter()
    out: dict[str, Any] = {"status": "UNAVAILABLE", "model": settings.nvidia.quality_checker,
                           "prompt_version": QUALITY_PROMPT_VERSION}
    verdict: QualityVerdict | None = None
    if not checker_guard.allow():
        # The provider has been failing: skip instead of making every turn wait the full timeout.
        out.update(reason="degraded_skip", latency_ms=0)
        return out, None
    budget = timeout if timeout is not None else settings.flags.quality_checker_timeout_seconds
    retry_after: float | None = None

    def call() -> str:
        from app.prompts.expected_answer import hint_line

        with llm_purpose("quality_check", QUALITY_PROMPT_VERSION):
            # ONE attempt, bounded at the HTTP level by the same budget the caller waits for. The
            # expected-answer hint (Phase 1) reuses this same call for the new `directness` check —
            # no second model call is made to produce or evaluate it.
            return optional_llm(ROLE_QUALITY, timeout=budget).complete(
                quality_messages(facts_block, question, history_text, reply,
                                 expected_answer_hint=hint_line(question, intent)),
                session_id=session_id, user_id=user_id, request_id=request_id).text

    try:
        if timeout is None:
            raw = call()
        else:
            future = _pool.submit(contextvars.copy_context().run, call)
            try:
                raw = future.result(timeout=timeout)
            except FutureTimeout as exc:
                raise TimeoutError(f"quality checker exceeded {timeout:.0f}s") from exc
        if keep_raw:
            out["raw_output"] = raw
        verdict = parse_verdict(raw, reply=reply, facts_block=facts_block, facts=facts)
        if verdict is None:
            out["reason"] = "invalid_output"
        else:
            out.update(status=verdict.classification, verdict=verdict.classification,
                       reported_verdict=verdict.reported_verdict, overall_score=verdict.overall_score,
                       failed_checks=verdict.failed, issue_counts=verdict.counts(),
                       issues=[_capped(i.as_dict()) for i in verdict.issues])
    except LLMNotConfigured:
        out["reason"] = "not_configured"
    except TimeoutError:
        out["reason"] = "timeout"
    except Exception as exc:  # noqa: BLE001 — a failure is a recorded status, never an error
        info = getattr(exc, "info", None)
        out["reason"] = info.label() if info else type(exc).__name__
        retry_after = getattr(info, "retry_after", None)
    out["latency_ms"] = int((time.perf_counter() - started) * 1000)
    _note_health(out, retry_after)
    return out, verdict


def _note_health(out: dict[str, Any], retry_after: float | None) -> None:
    """Feed the outcome to the guard: only infrastructure failures (timeout, 429, 5xx, connection) count."""
    if out["status"] != "UNAVAILABLE":
        checker_guard.success()
    elif out.get("reason") in ("invalid_output", "not_configured"):
        checker_guard.release()                 # the provider answered: not a reason to stop asking
    elif checker_guard.failure(threshold=settings.reliability.advisory_guard_threshold,
                               cooldown=guard_cooldown(out.get("reason")), retry_after=retry_after):
        out["guard_opened"] = True
        log.warning("quality checker guard opened", extra={"reason": out.get("reason")})


def run_checker(**kwargs: Any) -> dict[str, Any]:
    """`evaluate` without the verdict object: the recorded outcome only."""
    return evaluate(**kwargs)[0]


def _capped(issue: dict[str, Any]) -> dict[str, Any]:
    return {k: (v[:FIELD_CAP] if k in ("quote", "evidence") and isinstance(v, str) else v) for k, v in issue.items()}


def agreement(status: str, det_status: str) -> str:
    """How the checker and the deterministic layer compare on this reply."""
    if status == "UNAVAILABLE":
        return "checker_unavailable"
    checker_flags = status in ("CONFIRMED_ERROR", "UNSUPPORTED_CLAIM", "POSSIBLE_ISSUE")
    det_intervened = det_status not in ("passed", "not_validated")
    if checker_flags and not det_intervened:
        return "checker_only"            # a possible deterministic miss: worth a human look
    if checker_flags and det_intervened:
        return "both_flagged"
    return "deterministic_only" if det_intervened else "both_clean"


def _record(request_id: str, outcome: dict[str, Any], det_status: str, source: str) -> None:
    outcome["agreement"] = agreement(outcome["status"], det_status)
    line = {"ts": time.time(), "request_id": request_id, "response_source": source,
            "deterministic": det_status, **{k: v for k, v in outcome.items() if k != "raw_output"}}
    log.info("quality check", extra={"request_id": request_id, "qc_status": outcome["status"],
                                     "qc_agreement": outcome["agreement"], "qc_ms": outcome.get("latency_ms")})
    try:
        path = SHADOW_LOG if SHADOW_LOG.is_absolute() else BASE_DIR / SHADOW_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _history_text(state: ChatbotState) -> str:
    return "\n".join(f"{m.role}: {m.content[:300]}" for m in (state.get("history") or [])[-2:])


def quality_check_node(state: ChatbotState) -> dict[str, Any]:
    if settings.flags.quality_checker_mode == "off":
        return {}
    delivered = shipped(state, usage_tracker.for_request(state["request_id"]))
    why = skip_reason(state, delivered)
    if why is not None:
        return {"quality_check": {"status": "SKIPPED", "reason": why}} if why != "not_configured" else {}
    live = settings.flags.quality_checker_mode == "live"
    if not live and not _sampled():
        return {"quality_check": {"status": "SKIPPED", "reason": "unsampled"}}

    kundli = state.get("kundli")
    kwargs = dict(request_id=state["request_id"], session_id=state["session_id"], user_id=state["user_id"],
                  facts_block=kundli.to_prompt_block(state.get("intent") or "general") if kundli is not None else "",
                  question=state["question"], history_text=_history_text(state), reply=state["response"],
                  intent=state.get("intent"), facts=build_chart_facts(kundli) if kundli is not None else None)
    det_status, source = validation_status(state), delivered["source"]
    if live:
        return _live(state, kwargs, det_status, source)

    def work() -> dict[str, Any]:
        outcome = run_checker(**kwargs)
        _record(kwargs["request_id"], outcome, det_status, source)
        return outcome

    if settings.flags.evaluation_async:
        from app.observability import background

        # try_submit never runs the job on this thread: a full queue drops the sample
        # rather than delaying the reply it is checking.
        if not background.try_submit(work):
            return {"quality_check": {"status": "SKIPPED", "reason": "queue_full"}}
        return {"quality_check": {"status": "PENDING"}}
    return {"quality_check": work()}


def _style_hints(verdict: QualityVerdict, facts: ChartFacts) -> list[str]:
    """What the Humanizer is told about the wording: the checker's style findings, minus any
    that make a chart claim of their own (the Humanizer must not receive astrology from the checker)."""
    from app.nodes.qc_correction import _states_no_chart_claim

    hints = []
    for i in verdict.style:
        text = i.description or i.check.replace("_", " ")
        if _states_no_chart_claim(text, facts):
            hints.append(f"{i.check}: {text}"[:200])
    return hints[:4]


def _live(state: ChatbotState, kwargs: dict[str, Any], det_status: str, source: str) -> dict[str, Any]:
    """The live gate: evaluate before delivery and act on the verdict (bounded)."""
    timeout = settings.flags.quality_checker_timeout_seconds
    outcome, verdict = evaluate(**kwargs, timeout=timeout)
    outcome["mode"] = "live"
    outcome["input_chars"] = len(kwargs["reply"])
    kundli = state.get("kundli")
    facts = build_chart_facts(kundli) if kundli is not None else ChartFacts(available=False)
    update: dict[str, Any] = {}
    artifacts: dict[str, Any] = {"original": kwargs["reply"]}
    status = outcome["status"]
    if verdict is None:
        outcome["final_action"] = "shipped_validated"            # never blocks, never counted as a pass
    elif status != "CONFIRMED_ERROR":
        # PASS, STYLE_ISSUE, POSSIBLE_ISSUE, UNSUPPORTED_CLAIM: nothing is verified wrong, so the
        # reply is not touched. Style findings travel to the Humanizer as hints.
        outcome["final_action"] = "accepted" if status == "PASS" else f"accepted_with_{status.lower()}"
        hints = _style_hints(verdict, facts)
        if hints:
            update["qc_style_hints"] = hints
    else:
        from app.nodes.qc_correction import run_correction, strip_confirmed

        reply = kwargs["reply"]
        result = run_correction(state, reply, verdict.confirmed)
        action, final = result["action"], result["response"]
        correction: dict[str, Any] = {
            "attempts": [{k: v for k, v in a.items() if k != "text"} for a in result["attempts"]],
            "action": action}
        artifacts.update(correction_outputs=[a["text"] for a in result["attempts"]],
                         issue_lines=result["issue_lines"])
        if action == "corrected" and settings.flags.quality_checker_recheck:
            recheck, rv = evaluate(**{**kwargs, "reply": final}, timeout=timeout)
            correction["recheck"] = {k: recheck.get(k) for k in ("status", "reason", "latency_ms", "issue_counts",
                                                                 "issues")}
            if rv is not None and recheck["status"] == "CONFIRMED_ERROR":
                from app.nodes.validate import safe_fallback

                stripped = strip_confirmed(final, rv.confirmed, facts)
                action, final = (("stripped", stripped) if stripped is not None
                                 else ("safe_fallback", safe_fallback(state.get("response_style"))))
                correction["recheck_failed"] = True
            # An unavailable re-check does not undo a correction that passed deterministic validation.
        if action in ("corrected", "stripped"):
            from app.nodes.factual_gate import recheck_rewrite
            from app.nodes.validate import safe_fallback

            # Phase 8.2: the correction runs after the final policy, so it must pass that policy unchanged.
            final, note = recheck_rewrite(state, reply, final, safe_fallback)
            if note:
                action = "rejected_by_final_policy"
                correction["recheck_final_policy"] = note["rejected"]
        correction["action"] = action
        outcome["correction"] = correction
        outcome["final_action"] = action
        update["response"] = final
        if action == "safe_fallback":
            validation = dict(state.get("validation") or {})
            validation["final_gate"] = {"action": "safe_fallback", "by": "quality_checker"}
            update["validation"] = validation
        else:
            hints = _style_hints(verdict, facts)
            if hints:
                update["qc_style_hints"] = hints
    outcome["output_chars"] = len(update.get("response", kwargs["reply"]))
    update["qc_artifacts"] = artifacts
    _record(kwargs["request_id"], dict(outcome), det_status, source)
    log.info("quality check live", extra={"qc_status": outcome["status"], "qc_action": outcome.get("final_action")})
    return {**update, "quality_check": outcome}


__all__ = ["quality_check_node", "run_checker", "evaluate", "skip_reason", "agreement"]
