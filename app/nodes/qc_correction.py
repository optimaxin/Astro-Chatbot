"""The live Quality Checker's bounded correction path.

Only a CONFIRMED_ERROR gets here (app/prompts/roles/quality_checker.py): the checker
quoted words that are really in the reply and, for a chart error, a line that is
really in the Kundli facts. The PRIMARY model (never the checker: the checker does not
supply chart facts) rewrites the reply once from the original Kundli facts and those
verified issues. The correction ships only if it passes the same deterministic
post-rewrite validation as a Humanizer rewrite (`post_rewrite.rewrite_problem`) plus
the language/script and length checks. At most QUALITY_CHECKER_MAX_CORRECTIONS attempts
(default 1); the caller may re-check the result once, there is no loop.

If no correction passes, in this order:
1. the sentences the checker proved wrong are removed (deterministically, by their
   quoted words) when what is left is still an answer — a shorter true answer beats a
   "please rephrase";
2. otherwise the localized safe fallback.
Either way the Humanizer never receives a reply with a known-wrong chart fact in it.

What reaches the correction model is only checker output that has been verified:
the reply's own quote, the Kundli line quoted as evidence, and the checker's
description only when it states no chart claim of its own (a description that names a
placement is dropped, so the checker can never smuggle in a corrected placement).
"""

from __future__ import annotations

import contextvars
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from app.config.settings import settings
from app.evaluation.chart_claims import split_sentences, strip_sentences, validate_reply
from app.evaluation.fact_claims import HARD_KINDS
from app.evaluation.post_rewrite import rewrite_problem
from app.kundli.chart_facts import ChartFacts, build_chart_facts
from app.llm.llm_factory import ROLE_MAIN, looks_malformed, optional_llm
from app.llm.usage_tracker import llm_purpose
from app.prompts.roles.quality_checker import DIRECTNESS_CHECKS, VerifiedIssue, _norm

CORRECTION_PROMPT_VERSION = "qc-correction-2.1"
CORRECTION_TEMPERATURE = 0.2   # a targeted fix, not a fresh answer: the primary's 0.7 made one error come back fixed or "fixed" with another planet
LENGTH_LIMIT = 1.6
ORPHAN_CHARS = 40              # what is left after removal must still be an answer, not a fragment
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="aicore-qc-correct")

CORRECTION_SYSTEM_PROMPT = """You correct one chat reply from Tradeva, a Vedic astrology assistant. An independent reviewer found the confirmed errors listed below, each with the exact sentence of the reply and, for a chart error, the line of the Kundli facts it contradicts. Fix ONLY those errors.

Rules:
- The Kundli facts are the only source of chart information. Change a wrong sentence so that it agrees with the Kundli facts, or remove it if you cannot. Never add a planet, house, sign, Dasha, date, yoga, dosha, name, initial or prediction that is not in the Kundli facts.
- Keep everything that is correct, in the same order and wording. Keep every safety, medical, legal, financial or helpline sentence exactly as written.
- Keep the same language and script (Hinglish in Roman letters, Hindi in Devanagari, English in English), "aap" for the user, and short messages separated by a blank line.
- Keep uncertainty ("can", "may", "sakta hai"); never write "will definitely", "pakka" or "zaroor".

Output ONLY the corrected reply: no preface, no notes, no JSON."""

# Phase 1 (Direct Answer Intelligence): appended to CORRECTION_SYSTEM_PROMPT only when at least one
# confirmed issue is a "directness" problem (the reply did not address the question). Kept separate
# from the base prompt so a pure chart-fact correction is unaffected — the base rule "never add a
# planet, house, sign, Dasha... not in the Kundli facts" already bounds what this rewrite may do, so a
# direct answer can only be built from facts already available, never invented.
DIRECTNESS_CORRECTION_ADDENDUM = """
One of the confirmed problems is that the reply does not address what the user asked — it substitutes unrelated or generic content instead of the requested information or an honest explanation that it is not available. Rewrite that part so it DIRECTLY addresses the user's actual question:
- If the Kundli facts support a specific answer, give it, using only facts already in the Kundli facts or already named in the reply.
- If they do not, say so plainly and briefly, in the user's own words — an honest, specific limitation is a correct answer; do not replace it with generic advice or an unrelated topic.
- Remove the unrelated or generic sentence(s) the reviewer quoted if they add nothing once the direct answer or honest limitation is in place."""


def _states_no_chart_claim(text: str, facts: ChartFacts) -> bool:
    """A checker description may be quoted to the correction model only if it makes no chart claim
    of its own that the facts contradict or cannot confirm."""
    if not text:
        return False
    try:
        result = validate_reply(text, facts)
    except Exception:  # noqa: BLE001 — unverifiable text is not forwarded
        return False
    return not result.contradictions and not [u for u in result.unsupported if u.kind in HARD_KINDS]


def issue_lines(confirmed: list[VerifiedIssue], facts: ChartFacts) -> list[str]:
    """One line per confirmed issue, built only from verified material."""
    lines = []
    for i in confirmed:
        if i.check in DIRECTNESS_CHECKS:
            line = f'- The reply does not address the question. Unrelated/generic sentence: "{i.quote}"'
        else:
            line = f'- Sentence: "{i.quote}"'
            if i.evidence and i.evidence_verified:
                line += f"\n  Kundli fact it contradicts: {i.evidence}"
            elif i.check == "safety":
                line += "\n  Problem: unsafe or an unjustified guarantee."
        if _states_no_chart_claim(i.description, facts):
            line += f"\n  Note: {i.description}"
        lines.append(line)
    return lines or ["- general chart accuracy"]


def correction_messages(facts_block: str, question: str, reply: str, issues: list[str],
                        language: str | None, directness: bool = False) -> list[dict[str, str]]:
    system = CORRECTION_SYSTEM_PROMPT + (DIRECTNESS_CORRECTION_ADDENDUM if directness else "")
    return [{"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join([facts_block, f"Language: {language or 'english'}",
                                                     f"USER ASKED:\n{question}", f"REPLY:\n{reply}",
                                                     "CONFIRMED ERRORS:\n" + "\n".join(issues)])}]


def _call(messages: list[dict[str, str]], state: dict[str, Any], timeout: float) -> str:
    def run() -> str:
        with llm_purpose("qc_correction", CORRECTION_PROMPT_VERSION):
            # Advisory: one attempt, bounded by the same budget the caller waits for, never counted toward
            # the primary model's circuit (a failed correction falls back to a trim or the safe reply).
            return optional_llm(ROLE_MAIN, timeout=timeout, intent=state.get("intent"),
                                temperature=CORRECTION_TEMPERATURE).complete(
                messages, session_id=state["session_id"], user_id=state["user_id"],
                request_id=state["request_id"]).text

    future = _pool.submit(contextvars.copy_context().run, run)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout as exc:
        raise TimeoutError(f"correction exceeded {timeout:.0f}s") from exc


def validate_correction(original: str, corrected: str, *, facts: ChartFacts, state: dict[str, Any],
                        language: str | None) -> str | None:
    """Why the correction may not ship, or None."""
    from app.nodes.validate import _segments_ok

    text = (corrected or "").strip()
    if not text or looks_malformed(text):
        return "empty_or_malformed"
    if text == (original or "").strip():
        return "unchanged"
    if len(text.split()) > LENGTH_LIMIT * max(1, len(original.split())):
        return "too_long"
    if not _segments_ok(state.get("response_style"), text):
        return "language_or_script_changed"
    return rewrite_problem(original, text, facts=facts, state=state, language=language, allow_chart_dashas=True)


def strip_confirmed(reply: str, confirmed: list[VerifiedIssue], facts: ChartFacts) -> str | None:
    """The reply without the sentences the checker proved wrong, or None when nothing usable is left.
    Removal cannot add a claim, so only the chart check and a minimum length are applied."""
    quotes = [q for q in (_norm(i.quote) for i in confirmed) if len(q) >= 6]
    if not quotes:
        return None
    sentences = split_sentences(reply)
    drop = set()
    for idx, sentence in enumerate(sentences):
        s = _norm(sentence)
        if any(q in s or (len(s) >= 12 and s in q) for q in quotes):
            drop.add(idx)
    if not drop:
        return None
    kept = strip_sentences(reply, drop).strip()
    if len(re.sub(r"\s+", "", kept)) < ORPHAN_CHARS:
        return None
    if facts.available:
        result = validate_reply(kept, facts)
        if result.contradictions:
            return None
    return kept


def run_correction(state: dict[str, Any], reply: str, confirmed: list[VerifiedIssue]) -> dict[str, Any]:
    """At most `quality_checker_max_corrections` attempts. Never raises.
    Returns {"action": corrected|stripped|safe_fallback, "response": str, "attempts": [...]}.
    Each attempt records the correction model's output (`text`) for the benchmark artifacts."""
    from app.nodes.validate import safe_fallback

    kundli = state.get("kundli")
    facts = build_chart_facts(kundli) if kundli is not None else ChartFacts(available=False)
    facts_block = kundli.to_prompt_block(state.get("intent") or "general") if kundli is not None else ""
    language = (state.get("language") or {}).get("language")
    lines = issue_lines(confirmed, facts)
    directness = any(i.check in DIRECTNESS_CHECKS for i in confirmed)
    attempts: list[dict[str, Any]] = []
    for _ in range(settings.flags.quality_checker_max_corrections):
        started = time.perf_counter()
        corrected = ""
        try:
            corrected = _call(correction_messages(facts_block, state.get("question") or "", reply, lines, language,
                                                  directness=directness),
                              state, settings.flags.quality_checker_timeout_seconds)
            problem = validate_correction(reply, corrected, facts=facts, state=state, language=language)
        except TimeoutError:
            problem = "timeout"
        except Exception as exc:  # noqa: BLE001 — a failed correction falls back, never raises into the turn
            info = getattr(exc, "info", None)
            problem = info.label() if info else type(exc).__name__
        attempts.append({"result": problem or "ok", "ms": int((time.perf_counter() - started) * 1000),
                         "text": corrected.strip()})
        if problem is None:
            return {"action": "corrected", "response": corrected.strip(), "attempts": attempts, "issue_lines": lines}
    stripped = strip_confirmed(reply, confirmed, facts)
    if stripped is not None:
        return {"action": "stripped", "response": stripped, "attempts": attempts, "issue_lines": lines}
    return {"action": "safe_fallback", "response": safe_fallback(state.get("response_style")), "attempts": attempts,
            "issue_lines": lines}


__all__ = ["run_correction", "validate_correction", "correction_messages", "strip_confirmed", "issue_lines",
           "CORRECTION_PROMPT_VERSION"]
