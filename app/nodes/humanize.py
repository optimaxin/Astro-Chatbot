"""Humanizer: language polish for Hinglish, Hindi and English replies, never astrology.

Runs LAST: after deterministic validation AND the Quality Checker, so it only ever
receives a validated reply (a reply the checker proved wrong is corrected, trimmed or
replaced by the safe fallback first, and the safe fallback is never sent here). One
model call (ROLE_HUMANIZE: Nemotron Lightning by default, or Claude when
HUMANIZER_PROVIDER=anthropic — see settings.AnthropicSettings.humanizer_model; off by
default, needs ANTHROPIC_API_KEY and, in production, PERSONAL_DATA_PROVIDER_APPROVED
for that provider), its own prompt, temperature and metering, only when the reply
still has language or repetition issues
(`language_issues`) or the checker flagged its wording (`qc_style_hints`) — "only when
it provides meaningful improvement". Safety and other deterministic replies are never
sent to it. A model that returns the reply unchanged ("already natural") is a valid
outcome, not a failure. The rewrite ships only if EVERY check below passes; otherwise
the validated pre-humanization reply is restored. There is no second attempt.

    off      the node does nothing (default)
    shadow   runs in the BACKGROUND after delivery and records what it would have done
             (logs/humanizer_shadow.jsonl, no text); the reply is unchanged and never waits
    live     ships a rewrite that passes the guard ("on" is accepted as live)

Output contract (app/prompts/roles/humanizer.py, `HumanizerOutput`):
{"status": "success", "humanized_bubbles": [...], "language": "...", "meaning_preserved": true}.
Invalid JSON, another language, a bubble count outside [n-2, n] (merging a message
that repeats its neighbour is fine; a split never is), meaning_preserved false, a
timeout (HUMANIZER_TIMEOUT_SECONDS), a rate limit or any error keeps the original.

Post-humanization deterministic validation: the rewrite must not be a JSON/template
fragment or recite instructions; must keep every system / safety notice and the
closing question; stay in the user's language and script, every bubble complete;
keep all verified chart facts, Dasha dates and status, add no claim, raise no
certainty (`rewrite_guard.compare_rewrite`); add no contradiction, partner initial,
third-party chart claim, invented name or English sentence
(`post_rewrite.rewrite_problem`); have fewer language issues when it had some (and
add none when it had none); and be of similar length. The outcome is recorded as
`post_validation` in the humanizer report, and a rejection restores the validated reply.
"""

from __future__ import annotations

import contextvars
import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from app.config.settings import BASE_DIR, settings
from app.evaluation.chart_claims import split_sentences
from app.evaluation.hinglish_style import assess, user_gender_assumptions
from app.evaluation.post_rewrite import rewrite_problem
from app.evaluation.rewrite_guard import compare_rewrite
from app.kundli.chart_facts import ChartFacts, build_chart_facts
from app.llm.llm_factory import (ROLE_HUMANIZE, ROLE_HUMANIZE_COMPARE, LLMNotConfigured, get_llm, looks_malformed,
                                 optional_llm)
from app.llm.reliability import guard_cooldown, humanizer_guard
from app.llm.usage_tracker import llm_purpose, usage_tracker
from app.logging_setup import get_logger
from app.prompts.language import leaks_prompt
from app.prompts.roles.humanizer import (COMPARE_PROMPT_VERSION, DIMENSIONS, HUMANIZER_PROMPT_VERSION,
                                         compare_messages, humanizer_messages, parse_comparison, parse_humanizer)
from app.prompts.segments import is_complete, segment_reply
from app.safety.notices import is_system_sentence
from app.state.chatbot_state import ChatbotState

log = get_logger("nodes.humanize")

SHADOW_LOG = Path("logs") / "humanizer_shadow.jsonl"
LANGUAGES = {"hinglish": "hinglish", "hindi": "hindi", "english": "english"}
LENGTH_RATIO = (0.6, 1.4)
MERGE_MAX_RATIO = 0.9       # merging bubbles must drop at least 10% of the words (a repetition removed)
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="aicore-humanize")


class _Degraded(Exception):
    """The humanizer guard is open: skip the call."""


def language_issues(text: str, language: str, previous: tuple[str, ...] | list[str] = ()) -> int:
    """Grammar, English leakage, assumed gender, unnatural wording and repetition
    (app/evaluation/hinglish_style.py): what the Humanizer is there to fix."""
    return len(assess(text, language, previous).findings) if text else 0


def _previous_replies(state: ChatbotState) -> tuple[str, ...]:
    return tuple(getattr(m, "content", "") for m in (state.get("history") or [])
                 if getattr(m, "role", "") == "assistant")[-2:]


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


def check_rewrite(original: str, rewritten: str, *, facts: ChartFacts, style_id: str | None, language: str,
                  issues_before: int, require_improvement: bool = True, state: dict[str, Any] | None = None,
                  previous: tuple[str, ...] = ()) -> tuple[bool, str, int]:
    """(accepted, reason, issues_after). Pure: every acceptance rule in one place.

    `require_improvement=False` is for the shadow sample of already-clean replies, where there is
    no known issue to fix: the rewrite must then simply not add one."""
    from app.nodes.validate import _segments_ok

    if not rewritten:
        return False, "empty", issues_before
    if " ".join(rewritten.split()) == " ".join(original.split()):
        return True, "unchanged", issues_before          # already natural (or only spacing differs): nothing to ship
    if looks_malformed(rewritten) or leaks_prompt(rewritten):
        return False, "malformed_or_leaked", issues_before
    n_before, n_after = len(_paragraphs(original)), len(_paragraphs(rewritten))
    if not max(1, n_before - 2) <= n_after <= n_before:
        return False, f"bubble_count_{n_before}_to_{n_after}", issues_before
    if n_after < n_before and len(rewritten.split()) > MERGE_MAX_RATIO * len(original.split()):
        return False, "merge_without_saving", issues_before      # a merge is for removing a repetition, not for fewer bubbles
    kept = {s for s in split_sentences(rewritten)}
    if any(is_system_sentence(s) and s not in kept for s in split_sentences(original)):
        return False, "system_notice_changed", issues_before
    if original.rstrip().endswith(("?", "？")) != rewritten.rstrip().endswith(("?", "？")):
        return False, "followup_question_changed", issues_before
    ratio = len(rewritten.split()) / max(1, len(original.split()))
    if not LENGTH_RATIO[0] <= ratio <= LENGTH_RATIO[1]:
        return False, f"length_ratio_{ratio:.2f}", issues_before
    if not _segments_ok(style_id, rewritten):
        return False, "language_or_script_changed", issues_before
    if not all(is_complete(b) for b in segment_reply(rewritten)):
        return False, "incomplete_bubble", issues_before
    guard = compare_rewrite(original, rewritten, facts)
    if not guard.ok:
        return False, "facts_changed:" + guard.reasons[0][:90], issues_before
    # Post-humanization deterministic validation: nothing the validators would remove.
    problem = rewrite_problem(original, rewritten, facts=facts, state=state or {}, language=language)
    if problem:
        return False, problem, issues_before
    # Never let a scalar issue-count improvement mask a BRAND-NEW gender assumption: a rewrite that
    # fixes two real problems while introducing one unsupported "aap ... chahengi"-style assumption
    # nets a lower total and would otherwise pass the count check below unexamined (confirmed live,
    # 2026-12-01, Claude Haiku humanizer). "Never assume the user's... gender" is a hard HUMANIZER_
    # SYSTEM_PROMPT rule, so this is checked unconditionally, independent of `require_improvement`.
    if not user_gender_assumptions(original, LANGUAGES[language]) and user_gender_assumptions(rewritten, LANGUAGES[language]):
        return False, "introduced_gender_assumption", issues_before
    after = language_issues(rewritten, LANGUAGES[language], previous)
    if require_improvement and after >= issues_before:
        return False, "not_better", after
    if not require_improvement and after > issues_before:
        return False, "adds_issues", after
    return True, "ok", after


def _sample_clean() -> bool:
    rate = settings.flags.humanizer_clean_sample_rate
    return rate >= 1.0 or (rate > 0.0 and random.random() < rate)


def skip_reason(state: ChatbotState, issues: int, language: str | None,
                hints: tuple[str, ...] | list[str] = ()) -> str | None:
    if state.get("generation_failed") or not (state.get("response") or "").strip():
        return "no_answer"
    if language not in LANGUAGES:
        return "language_not_supported"
    from app.prompts.answer_depth import is_direct_question

    if state.get("intent") in ("smalltalk", "off_topic", "clarification", "safety_gated") \
            or (state.get("answer_depth") == "simple" and not is_direct_question(state.get("question"))):
        return "simple_or_nonastro"
    v = state.get("validation") or {}
    if (str(v.get("action", "")).endswith("safe_fallback") or v.get("language_gate") == "fallback"
            or (v.get("final_gate") or {}).get("action") == "safe_fallback"):
        return "safe_reply"
    if str(state.get("model_used") or "").startswith(("rule:", "safety-gate")):
        return "deterministic_reply"
    if issues < settings.flags.humanizer_min_issues and not hints:
        return "already_natural"
    return None


def _compare(*, question: str, original: str, rewritten: str, language: str, request_id: str, session_id: str,
             user_id: str) -> dict[str, Any]:
    """Blind A/B of the rewrite against the original by the independent judge. Never raises. The
    order is randomised so the judge's position bias does not favour either side."""
    swap = random.random() < 0.5
    a, b = (rewritten, original) if swap else (original, rewritten)
    out: dict[str, Any] = {"prompt_version": COMPARE_PROMPT_VERSION, "rewrite_was": "A" if swap else "B"}
    try:
        with llm_purpose("humanize_compare", COMPARE_PROMPT_VERSION):
            raw = get_llm(ROLE_HUMANIZE_COMPARE).complete(
                compare_messages(question, a, b, language), session_id=session_id, user_id=user_id,
                request_id=request_id).text
    except LLMNotConfigured:
        return {**out, "status": "UNAVAILABLE", "reason": "not_configured"}
    except Exception as exc:  # noqa: BLE001 — advisory
        info = getattr(exc, "info", None)
        return {**out, "status": "UNAVAILABLE", "reason": info.label() if info else type(exc).__name__}
    verdict = parse_comparison(raw)
    if verdict is None:
        return {**out, "status": "UNAVAILABLE", "reason": "unparseable_output"}
    orig_side, new_side = ("B", "A") if swap else ("A", "B")
    preferred = verdict["preferred"]
    out.update(status="JUDGED", original={d: verdict[orig_side][d] for d in DIMENSIONS},
               rewrite={d: verdict[new_side][d] for d in DIMENSIONS},
               facts_preserved_by_judge=verdict["facts_preserved"],
               preferred="tie" if preferred == "tie" else ("rewrite" if preferred == new_side else "original"))
    out["delta"] = {d: round(out["rewrite"][d] - out["original"][d], 2) for d in DIMENSIONS}
    return out


def _call(messages: list[dict[str, str]], *, request_id: str, session_id: str, user_id: str,
          timeout: float) -> str:
    """The humanizer call, bounded by `timeout`. On timeout the call finishes in the
    background (it is still metered) and TimeoutError is raised here."""
    def run() -> str:
        with llm_purpose("humanize", HUMANIZER_PROMPT_VERSION):
            # ONE attempt, bounded at the HTTP level by the budget the caller waits for.
            return optional_llm(ROLE_HUMANIZE, timeout=timeout).complete(
                messages, session_id=session_id, user_id=user_id, request_id=request_id).text

    future = _pool.submit(contextvars.copy_context().run, run)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout as exc:
        raise TimeoutError(f"humanizer exceeded {timeout:.0f}s") from exc


def _attempt(*, mode: str, text: str, language: str, issues: int, facts: ChartFacts, style_id: str | None,
             request_id: str, session_id: str, user_id: str, question: str = "",
             clean_sample: bool = False, state: dict[str, Any] | None = None,
             previous: tuple[str, ...] = (), hints: tuple[str, ...] = ()) -> tuple[dict[str, Any], str]:
    """One humanizer call and the decision on its result. Never raises.
    Returns (report, rewritten_text); the text is only meaningful when status is applied.

    The output must match the JSON contract (`parse_humanizer`): status success,
    meaning_preserved true, the expected language and the same number of bubbles.
    Invalid JSON, a timeout, a rate limit or any failure keeps the original reply."""
    started = time.perf_counter()
    report: dict[str, Any] = {"mode": mode, "issues_before": issues, "prompt_version": HUMANIZER_PROMPT_VERSION,
                              "hints": len(hints)}
    rewritten = ""
    bubbles = _paragraphs(text)
    retry_after: float | None = None
    try:
        if not humanizer_guard.allow():
            raise _Degraded()
        raw = _call(humanizer_messages(bubbles, language, hints), request_id=request_id, session_id=session_id,
                    user_id=user_id, timeout=settings.flags.humanizer_timeout_seconds)
        output, why = parse_humanizer(raw, expected_language=language, expected_bubbles=len(bubbles))
        if output is None:
            report.update(status="discarded", reason=why, schema_valid=why != "invalid_output")
        else:
            report["schema_valid"] = True
            rewritten = "\n\n".join(output.humanized_bubbles)
    except _Degraded:
        report.update(status="skipped", reason="degraded_skip")      # the provider has been failing: no wait, no call
    except LLMNotConfigured:
        report.update(status="skipped", reason="not_configured")
    except TimeoutError:
        report.update(status="failed", reason="timeout")
    except Exception as exc:  # noqa: BLE001 — a failed polish never costs the user their answer
        info = getattr(exc, "info", None)
        report.update(status="failed", reason=info.label() if info else type(exc).__name__)
        retry_after = getattr(info, "retry_after", None)
    if report.get("reason") != "degraded_skip" and report.get("status") != "skipped":
        if report.get("status") == "failed":
            report["guard_opened"] = humanizer_guard.failure(
                threshold=settings.reliability.advisory_guard_threshold,
                cooldown=guard_cooldown(report.get("reason")), retry_after=retry_after)
        else:
            humanizer_guard.success()                                # it answered (even if the answer is rejected later)
    if "status" not in report:
        # A reply with known language issues must come back measurably better; one without (the checker
        # flagged wording the detector cannot see, or a clean sample) must simply not get worse.
        ok, reason, after = check_rewrite(text, rewritten, facts=facts, style_id=style_id, language=language,
                                          issues_before=issues, require_improvement=issues > 0 and not clean_sample,
                                          state=state, previous=previous)
        report.update(issues_after=after, reason=reason, post_validation={"passed": ok, "reason": reason},
                      changed=" ".join(rewritten.split()) != " ".join(text.split()))
        if clean_sample:
            # A reply with no known issue: the question is whether the rewrite is BETTER, which only the
            # independent judge can say. A rewrite that fails the fact guard is recorded and not judged.
            report["sample"] = "clean"
            report["changed"] = " ".join(rewritten.split()) != " ".join(text.split())
            if not ok:
                report["status"] = "discarded"
            elif not report["changed"]:
                report["status"] = "shadow_clean_unchanged"
            else:
                report["comparison"] = _compare(question=question, original=text, rewritten=rewritten,
                                                language=language, request_id=request_id, session_id=session_id,
                                                user_id=user_id)
                report["status"] = "shadow_clean_compared"
        elif ok and reason == "unchanged":
            report["status"] = "unchanged"                   # the model judged it already natural: valid, nothing to apply
        else:
            report["status"] = "discarded" if not ok else "shadow_would_apply" if mode == "shadow" else "applied"
            if not ok:
                report["restored_validated"] = True
    report["ms"] = int((time.perf_counter() - started) * 1000)
    return report, rewritten


def _record_shadow(request_id: str, report: dict[str, Any], language: str) -> None:
    """Shadow outcome, ids and counts only (no reply text), to logs/humanizer_shadow.jsonl."""
    mine = [c for c in usage_tracker.for_request(request_id) if c.purpose == "humanize"]
    judge = [c for c in usage_tracker.for_request(request_id) if c.purpose == "humanize_compare"]
    line = {"ts": time.time(), "request_id": request_id, "language": language, **report,
            "input_tokens": sum(c.input_tokens or 0 for c in mine), "output_tokens": sum(c.output_tokens or 0 for c in mine),
            "judge_input_tokens": sum(c.input_tokens or 0 for c in judge),
            "judge_output_tokens": sum(c.output_tokens or 0 for c in judge)}
    log.info("humanizer shadow", extra={k: line.get(k) for k in ("status", "reason", "issues_before", "issues_after", "ms")})
    try:
        path = SHADOW_LOG if SHADOW_LOG.is_absolute() else BASE_DIR / SHADOW_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


def humanize_node(state: ChatbotState) -> dict[str, Any]:
    mode = settings.flags.humanizer_mode
    if mode == "off":
        return {}
    text = state.get("response") or ""
    language = (state.get("language") or {}).get("language")
    previous = _previous_replies(state)
    issues = language_issues(text, LANGUAGES[language], previous) if language in LANGUAGES and text else 0
    validation = dict(state.get("validation") or {})
    hints = tuple(state.get("qc_style_hints") or ())
    why = skip_reason(state, issues, language, hints)
    clean_sample = False
    if why == "already_natural" and mode == "shadow" and _sample_clean():
        why, clean_sample = None, True                  # measure the humanizer on a reply with no known issue
    if why is not None:
        validation["humanizer"] = {"status": "skipped", "reason": why}
        return {"validation": validation}

    kundli = state.get("kundli")
    kwargs = dict(mode=mode, text=text, language=language, issues=issues,
                  facts=build_chart_facts(kundli) if kundli is not None else ChartFacts(available=False),
                  style_id=state.get("response_style"), request_id=state["request_id"],
                  session_id=state["session_id"], user_id=state["user_id"], question=state.get("question") or "",
                  clean_sample=clean_sample, previous=previous, hints=hints,
                  state={k: state.get(k) for k in ("question", "history", "kundli")})

    if mode == "shadow":
        # Shadow never touches the reply, so it never waits for the model: the call runs
        # in the background after delivery and only its outcome is recorded.
        def work() -> None:
            report, _ = _attempt(**kwargs)
            _record_shadow(kwargs["request_id"], report, language)

        if settings.flags.evaluation_async:
            from app.observability import background

            ok = background.try_submit(work)
            validation["humanizer"] = ({"status": "shadow_pending", "mode": mode} if ok
                                       else {"status": "skipped", "reason": "queue_full"})
        else:
            work()
            validation["humanizer"] = {"status": "shadow_recorded", "mode": mode}
        return {"validation": validation}

    report, rewritten = _attempt(**kwargs)
    validation["humanizer"] = report
    log.info("humanizer", extra={k: report.get(k) for k in ("status", "reason", "issues_before", "issues_after", "ms")})
    # Full texts for benchmarks and review (what went in, what the model wrote, even if it was rejected).
    # A separate state key: it is never copied into the metrics or the logs.
    artifacts = {"humanizer_artifacts": {"input": text, "output": rewritten, "hints": list(hints)}}
    if report["status"] == "applied":
        from app.nodes.factual_gate import recheck_rewrite
        from app.nodes.validate import safe_fallback

        # Phase 8.2: the rewrite runs after the final policy, so it must pass that policy unchanged.
        kept, note = recheck_rewrite(state, text, rewritten, safe_fallback)
        if note:
            validation["humanizer"] = {**report, "status": "rejected", "reason": note["rejected"]}
            return {"validation": validation, **artifacts}
        # The validated pre-humanization text is kept: it is what a rejected rewrite restores to,
        # and what the benchmark compares the rewrite with.
        return {"response": rewritten, "pre_humanized_response": text, "validation": validation, **artifacts}
    return {"validation": validation, **artifacts}


__all__ = ["humanize_node", "check_rewrite", "skip_reason"]
