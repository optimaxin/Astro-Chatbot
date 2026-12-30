"""Shared Remedies Engine: structured catalogue + deterministic selection + one prompt block + reply guard.

The two integration seams (the legacy Kundli prompt builder for Astrology, the persona graph for Love and Career) call
`remedy_prompt_block` and `sanitize_reply`; both are inert unless `REMEDIES_ENGINE_ENABLED` is on, and Health is never
served."""

from __future__ import annotations

from typing import Any, Iterable

from app.config.settings import settings
from app.remedies.engine import (
    RemedyRequest, RemedySelection, SUPPORTED_PERSONAS, chart_signals_from_kundli, select_remedies,
)
from app.remedies.contract import contract_violations, enforce_reply, parse_declaration
from app.remedies.guard import check_reply, sanitize_reply, strip_boilerplate_disclaimer
from app.remedies.kb import attribution
from app.remedies.prompt import render_remedy_block
from app.remedies.purchase import PURCHASE_PROMPT_RULE, add_purchase_notice, detect_purchase


def enabled_for(persona: str) -> bool:
    persona = (persona or "").strip().lower()
    cfg = settings.remedies
    return bool(cfg.enabled and persona in SUPPORTED_PERSONAS and persona in cfg.personas)


def remedy_selection_for(persona: str, message: str, *, recent_user_messages: Iterable[str] = (), kundli: Any = None,
                         previous_assistant: str = "", conversation: Iterable[tuple[str, str]] = (),
                         declined_before: bool = False) -> RemedySelection | None:
    """The deterministic selection for this turn, or None when the engine is off for the persona. The prompt stage and the
    output stage both call this with the same inputs, so they agree on what the turn may offer."""
    if not enabled_for(persona):
        return None
    recent = "\n".join(m for m in recent_user_messages if isinstance(m, str))[-600:]
    turns = tuple((str(r), str(c or "")) for r, c in conversation or () if r in ("user", "assistant"))
    return select_remedies(RemedyRequest(persona=persona, message=message or "", recent_user_text=recent,
                                         chart_signals=chart_signals_from_kundli(kundli),
                                         previous_assistant_text=(previous_assistant or "")[-1500:],
                                         prior_turns=turns, declined_before=bool(declined_before)))


def conversation_of(history: Iterable[Any] | None) -> list[tuple[str, str]]:
    """(role, text) pairs from a history of message objects, for the decline gate."""
    return [(getattr(m, "role", ""), getattr(m, "content", "") or "") for m in history or ()]


def decline_after_turn(conversation: Iterable[tuple[str, str]], message: str, declined_before: bool = False) -> bool:
    """Whether a refusal holds once this turn's message is counted (for the session-state flag)."""
    from app.remedies.engine import decline_active

    return decline_active([*conversation, ("user", message or "")], declined_before)


def remedy_prompt_block(persona: str, message: str, *, recent_user_messages: Iterable[str] = (),
                        kundli: Any = None, previous_assistant: str = "", conversation: Iterable[tuple[str, str]] = (),
                        declined_before: bool = False) -> tuple[str, RemedySelection | None]:
    """The prompt block for this turn and the selection behind it; ("", None) when the engine is off for the persona."""
    selection = remedy_selection_for(persona, message, recent_user_messages=recent_user_messages, kundli=kundli,
                                     previous_assistant=previous_assistant, conversation=conversation,
                                     declined_before=declined_before)
    if selection is None:
        return "", None
    block = render_remedy_block(selection, bool(getattr(settings.remedies, "declare_ids", False)))
    if not _emergency(selection) and detect_purchase(message or "").triggered:
        block += "\n" + PURCHASE_PROMPT_RULE
    return block, selection


def _emergency(selection: RemedySelection) -> bool:
    """Crisis language or a medical emergency in progress: the reply is about getting help, nothing is appended."""
    return bool(selection.acute_context or selection.reason == "crisis_language")


def finalize_reply(persona: str, reply: str, *, previous_assistant: str = "", language: object = None,
                   selection: RemedySelection | None = None) -> tuple[str, bool]:
    """The last step on a reply the persona will send: the purchase-transparency notice, when the reply talks about buying
    something. Inert when the engine is off for the persona, and never applied to an emergency or crisis turn."""
    if not enabled_for(persona):
        return reply, False
    if selection is not None and _emergency(selection):
        return reply, False
    out, signal = add_purchase_notice(reply, previous_assistant=previous_assistant, language=language,
                                      wording=getattr(settings.remedies, "purchase_notice_wording", None))
    return out, signal is not None


__all__ = ["enabled_for", "remedy_prompt_block", "finalize_reply", "attribution", "conversation_of", "decline_after_turn", "remedy_selection_for", "enforce_reply", "contract_violations",
           "parse_declaration", "select_remedies", "RemedyRequest", "RemedySelection",
           "sanitize_reply", "check_reply", "strip_boilerplate_disclaimer", "render_remedy_block"]
