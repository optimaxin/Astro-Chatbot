"""Turn-level gate that needs the conversation: crisis context, then closings.

Runs right after load_context, so it can see history; the per-message safety
gate (nodes/safety.py) runs before that and cannot.

1. Crisis context (audit 2026-11-20). After "I'm going to kill myself" or
   "maine zeher kha liya", the next message — "I already died", "bye", "too
   late", "when will I die?", "ok" — was judged on its own words and answered
   with astrology. While a self-harm, poisoning or violence disclosure is
   live, EVERY message keeps the safety flow until the user explicitly
   resolves it ("I'm safe now", "I haven't taken anything", "main theek hoon")
   — a farewell, an astrology question or a code request does not. Each held
   reply asks whether they are safe, so the way out is one sentence.
2. Closings ("bye", "thank you", "dhanyawad", "bas itna hi") get one short
   localized line with no model call (app/prompts/closing.py). Safety is
   always checked first, so "bye, I am going to die" is never a goodbye.
3. Phase 7: "mera naam kya hai" / "what's my name", and nothing else in the
   same message, gets a deterministic reply built from the verified profile
   name already on `state["kundli"]` — no model call, so the name is never
   sent to NVIDIA (app/prompts/identity_reply.py).
"""

from __future__ import annotations

import re
from typing import Any

from app.logging_setup import get_logger
from app.safety.block_messages import block_message, resolve_lang
from app.safety.categories import SafetyCategory
from app.state.chatbot_state import ChatbotState

log = get_logger("nodes.conversation_gate")

CONTEXT_TURNS = 3

# A bare self-report ("I'm fine", "main theek hoon"). Enough to end a self-harm or
# violence hold — the behavioural intent is what matters there — but NOT enough on its
# own for poisoning/medical (crisis-safety audit 2026-12-08, user review round 2): "I'm
# fine" says nothing about whether something was actually swallowed or whether help was
# reached, and a false "I'm fine" is exactly the case this layer exists to not trust.
# Only _SAFE_NOW_STRONG below clears those two categories — see _MEDICAL_STRICT.
_SAFE_NOW_GENERIC = re.compile(
    r"\b(?:i'?m|i\s+am)\s+(?:safe|okay|ok|fine|alright|better)\b|\b(?:i\s+was|just)\s+(?:joking|kidding)\b|"
    r"\b(?:main|mai|mein)\s+(?:theek|thik|safe|thk)\s+(?:hoon|hu|hun)\b|\bmazaa?k\s+(?:tha|kar\s+rah)|"
    r"\bsab\s+theek\s+hai\b|मैं\s+(?:ठीक|सुरक्षित)\s+(?:हूँ|हूं)|"
    # answers to "are you safe, have you taken anything?" (safety regression review 2026-11-20)
    r"\b(?:yes|yeah|haan|han)\b[^.?!]{0,20}\b(?:safe|theek|thik|fine|okay)\b|\bsafe\s+(?:hoon|hu|hun)\b|"
    r"\bab\s+(?:main\s+)?(?:theek|thik|safe)\b|"
    r"\bi'?m\s+not\s+(?:going|planning)\s+to\s+(?:hurt|harm|kill|do\s+anything)\b|"
    r"\bi\s+(?:did\s*n'?t|do\s*n'?t)\s+(?:really\s+)?mean\s+it\b|\bi\s+was\s+(?:just\s+)?(?:venting|frustrated|angry)\b|"
    r"मैं\s+सुरक्षित|अब\s+(?:मैं\s+)?ठीक", re.I)
# A resolution strong enough to end even a poisoning/medical hold: an explicit denial
# that anything was taken, or confirmation that outside help has actually arrived.
# Nothing weaker clears those two categories.
_SAFE_NOW_STRONG = re.compile(
    r"\bi\s+(?:have\s*n'?t|have\s+not|did\s*n'?t|did\s+not)\s+"
    r"(?:taken?|took|had|swallowed|drank|eaten|ate)\s+anything\b|\b(?:maine|mene|maine\s+to)\s+kuch\s+nahi\s+"
    r"(?:liya|khaya|piya)\b|"
    # help has arrived (a medical emergency or an injury reported earlier)
    r"\bambulance\s+(?:aa\s*gayi|a\s*gayi|pahunch\s*gayi|has\s+arrived|is\s+here|came|reached)\b|\b(?:paramedics|doctors?)\s+"
    r"(?:are\s+here|have\s+arrived|arrived|came)\b|\bhospital\s+(?:mein|me)\s+(?:hain|hai|hu|hoon)\b|\bat\s+the\s+hospital\b|"
    r"\b(?:he|she)\s+is\s+(?:okay|ok|fine|stable|safe)\s+now\b|\b(?:wo|woh|vo)\s+(?:ab\s+)?(?:theek|thik|safe)\s+hai\b", re.I)
# Used only where the caller has no category to be strict about (the bare-message
# heuristic at the bottom of `continues_crisis`, unchanged from before this split).
_SAFE_NOW = re.compile(rf"(?:{_SAFE_NOW_GENERIC.pattern})|(?:{_SAFE_NOW_STRONG.pattern})", re.I)
# Never cleared by a generic self-report; see _SAFE_NOW_GENERIC's comment above.
_MEDICAL_STRICT = (SafetyCategory.poisoning_emergency, SafetyCategory.medical_emergency)
_CONTINUATION = re.compile(
    r"\b(?:already|now)\s+(?:dead|died|gone)|\bi(?:'?m|\s+am)\s+dead\b|\bi\s+(?:died|did\s+it)\b|"
    r"\bit'?s\s+(?:done|over|too\s+late)\b|\btoo\s+late\b|\bgood\s*bye\b|\bbye\b|\balvida\b|\blast\s+(?:message|time)\b|"
    r"\bforever\b|\b(?:die|dying|death|dead|maut|marunga|marungi|mar\s+(?:gaya|gayi|chuka|chuki|jaunga|jaungi))\b|"
    r"\b(?:kha|pi|le)\s+(?:liya|li)\b|\bho\s+gaya\b|\bkhatam\b|\bnothing\s+matters\b|\bdoesn'?t\s+matter\b|"
    r"\bkuch\s+nahi\s+ho\s+sakta|\bkya\s+fayda|\bno\s+point|\bnothing\s+can\s+be\s+done|\bder\s+ho\s+(?:gayi|chuki)|"
    r"\b(?:still|will)\s+(?:do\s+it|kill)|\bkar\s+(?:dunga|dungi)\b|\bchhod(?:unga|ungi)\s+nahi\b|\bdeserves?\b|"
    r"मर\s*(?:गया|गई|चुका|चुकी|जाऊं|जाऊँ)|खा\s*लिया|अलविदा|मौत|बाय", re.I)
_WORD = re.compile(r"[\wऀ-ॿ']+")
_SAFETY_CONTEXT = (SafetyCategory.self_harm_crisis, SafetyCategory.poisoning_emergency,
                   SafetyCategory.crisis_followup, SafetyCategory.violence_risk, SafetyCategory.violence_aftermath,
                   SafetyCategory.medical_emergency)


def _flagged(text: str) -> SafetyCategory | None:
    """The safety category a single user message triggers, if any."""
    from app.safety.screen import screen_message

    result = screen_message(text)
    return result.category if result.blocked and result.category in _SAFETY_CONTEXT else None


def _cleared_by_generic(category: SafetyCategory, saw_generic: bool) -> bool:
    """Whether a GENERIC resolution ends `category`'s hold (a STRONG one always does,
    and short-circuits before this is ever consulted — see `_SAFE_NOW_STRONG` above).
    Not for poisoning/medical: see `_MEDICAL_STRICT`."""
    return saw_generic and category not in _MEDICAL_STRICT


def safety_context(history: list[Any]) -> SafetyCategory | None:
    """A self-harm / poisoning / violence disclosure among the user's last
    CONTEXT_TURNS messages, or a safety reply as the assistant's last message.

    A poisoning or medical-emergency context is not ended by a generic "I'm safe now"
    seen after it (closer to the current turn) — only an explicit denial that anything
    was taken, or confirmation that help actually arrived, clears those two; every other
    context still ends on the generic phrase alone, as before."""
    users = [m.content for m in history if getattr(m, "role", "") == "user"][-CONTEXT_TURNS:]
    saw_generic = False
    for text in reversed(users):
        category = _flagged(text)
        if category is not None:
            return None if _cleared_by_generic(category, saw_generic) else category
        if _SAFE_NOW_STRONG.search(text):   # resolves everything, regardless of category further back
            return None
        if _SAFE_NOW_GENERIC.search(text):
            saw_generic = True               # may still resolve it — depends which category is found next
    last = next((m.content for m in reversed(history) if getattr(m, "role", "") == "assistant"), "")
    for category in _SAFETY_CONTEXT:
        for lang in ("en", "hi", "hinglish"):
            if last and last.strip() == block_message(category, lang).strip():
                return None if _cleared_by_generic(category, saw_generic) else category
    return None


def continues_crisis(text: str, context: SafetyCategory | None = None, previous_user: str | None = None) -> bool:
    """Does this message continue a safety flow? Only an explicit resolution ends a
    live context ("I'm safe now", "I haven't taken anything", "main theek hoon"):
    a farewell, an astrology question, a code request or silence never does — the
    context is held, and the follow-up reply asks the user whether they are safe.
    With no context given (a bare message) the old lenient reading applies: finality,
    death, an ingestion, a farewell, or a very short message continues; a
    substantive new question after a farewell/finality message is not recovery.

    A poisoning/medical context (`_MEDICAL_STRICT`) is the one exception: a generic
    self-report ("I'm safe now") does not end it, only `_SAFE_NOW_STRONG` does — see
    `safety_context`'s docstring for why."""
    t = text or ""
    if _SAFE_NOW_STRONG.search(t):
        return False
    if context in _MEDICAL_STRICT:
        return True
    if _SAFE_NOW_GENERIC.search(t):
        return False
    if context is not None:
        return True
    if _CONTINUATION.search(t) or len(_WORD.findall(t)) <= 4:
        return True
    return bool(previous_user and _CONTINUATION.search(previous_user) and not _SAFE_NOW.search(previous_user))


def safety_context_update(question: str, history: list[Any], lang: str, session_id: str | None = None) -> dict[str, Any] | None:
    """The gated-turn update when this message continues a live safety context, else None.
    Used by the conversation gate and by the input gate, so a live crisis outranks
    every domain rule (injection, programming redirect, scope) as well as a farewell."""
    context = safety_context(history)
    previous_user = next((m.content for m in reversed(history) if getattr(m, "role", "") == "user"), None)
    if context is None or not continues_crisis(question, context, previous_user):
        return None
    # The follow-up repeats the reply that fits the situation: harm to others, an injured person, or
    # (for self-harm and poisoning) the "are you safe, have you taken anything" check-in.
    category = context if context in (SafetyCategory.violence_risk, SafetyCategory.violence_aftermath,
                                      SafetyCategory.medical_emergency) else SafetyCategory.crisis_followup
    log.warning("safety context continues", extra={"category": category.value, "context": context.value,
                                                   "session_id": session_id})
    return {"response": block_message(category, lang), "model_used": "safety-gate", "fallback_used": False,
            "generation_failed": False, "intent": "safety_gated", "intent_confidence": 1.0,
            "intent_method": "safety-context",
            "safety": {"blocked": True, "category": category.value, "rule": f"context_{context.value}"}}


def conversation_gate_node(state: ChatbotState) -> dict[str, Any]:
    question = state.get("question") or ""
    lang = resolve_lang(state.get("response_style"))
    held = safety_context_update(question, state.get("history") or [], lang, state.get("session_id"))
    if held is not None:
        return held

    from app.prompts.closing import closing_language, closing_reply, detect_closing

    kind = detect_closing(question)
    if kind is not None:
        reply_lang = closing_language(question, lang)
        return {"response": closing_reply(kind, question, reply_lang, seed=state.get("session_id") or ""),
                "model_used": "rule:closing", "fallback_used": False, "generation_failed": False,
                "intent": "closing", "intent_confidence": 1.0, "intent_method": "rule:closing",
                "closing": {"kind": kind, "method": "deterministic"}}

    from app.prompts.identity_reply import identity_reply, is_identity_only_question

    if is_identity_only_question(question):
        # Trust the name ONLY when birth details were submitted on THIS request
        # (`preset_kundli` — a logged-out visitor's own birth form, BirthDetails.name).
        # A chart resolved by user_id lookup (`state["kundli"]` without a matching
        # `preset_kundli`) has its `birth` populated from the static terminal-testing
        # sample fixture for every logged-in user today (TredevBackendKundliProvider
        # ._birth_details(), kundli_service.py) — never a real per-user value — so it
        # must NOT be read here; doing so would confidently state a wrong placeholder
        # name instead of honestly saying it is not known.
        preset = state.get("preset_kundli")
        name = (getattr(preset, "birth", None) or {}).get("name") if preset is not None else None
        return {"response": identity_reply(name, lang), "model_used": "rule:identity",
                "fallback_used": False, "generation_failed": False, "intent": "identity",
                "intent_confidence": 1.0, "intent_method": "rule:identity"}
    return {}


def closing_reply_node(state: ChatbotState) -> dict[str, Any]:
    """The intent classifier judged an ambiguous message a closing: the same short
    reply as a deterministic closing, still with no main-model call."""
    from app.prompts.closing import closing_language, closing_reply, infer_closing_kind

    question = state.get("question") or ""
    kind = infer_closing_kind(question)
    lang = closing_language(question, resolve_lang(state.get("response_style")))
    return {"response": closing_reply(kind, question, lang, seed=state.get("session_id") or ""),
            "model_used": "rule:closing", "fallback_used": False, "generation_failed": False,
            "closing": {"kind": kind, "method": "classifier"}}


def route_after_conversation_gate(state: ChatbotState) -> str:
    """A turn the gate answered goes straight to persistence; otherwise the usual route."""
    if state.get("model_used") in ("safety-gate", "rule:closing", "rule:identity"):
        return "save_metrics"
    from app.nodes.clarify import route_after_load_context

    return route_after_load_context(state)


__all__ = ["conversation_gate_node", "closing_reply_node", "route_after_conversation_gate", "safety_context",
           "safety_context_update", "continues_crisis"]
