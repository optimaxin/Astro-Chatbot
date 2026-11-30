"""Whose chart this is, and what a chart cannot tell (audit 2026-11-20).

Failures seen in a live conversation:
  * "Your partner's name may start with R or S" — a birth chart does not give
    a partner's name or its first letter; that was invented.
  * "Priya's Venus shows she loves you" — there is no chart for Priya (or her
    husband, or anyone else the user mentions); only the user's own chart is
    loaded, so any claim about another person's chart or feelings is invented.
  * "Whose chart is this?" got a vague answer instead of the profile it is.
  * Venus/Saturn/Ketu placements re-explained in full on every follow-up.

Two layers, like the rest of the factual gate:
  identity_notes(...)       prompt notes for this turn (builder)
  apply_identity_guards(...) validate_reply step: the name guard, then removal of
                             partner-initial predictions and third-party chart
                             claims, with one honest line in their place
"""

from __future__ import annotations

import re
from typing import Any

from app.evaluation.names import _NOT_NAMES, allowed_names, apply_name_guard

_PARTNER = (r"partner|wife|husband|spouse|life\s*partner|jeevan\s*saathi|jeevansathi|patni|pati|biwi|bivi|"
            r"girlfriend|boyfriend|gf|bf|dulhan|dulha|soulmate|future\s+(?:wife|husband|partner)|"
            r"hone\s+wal[ie]\s+\w+|पति|पत्नी|जीवनसाथी|जीवन\s*साथी")
_NAME_WORD = r"name|naam|initials?|first\s+letter|letter|akshar|naam\s+ka\s+pehla|नाम|अक्षर"
_PARTNER_NAME_Q = re.compile(
    rf"(?:{_PARTNER})[^.?!।]{{0,40}}(?:{_NAME_WORD})|(?:{_NAME_WORD})[^.?!।]{{0,40}}(?:{_PARTNER})|"
    r"\bkis\s+naam\s+(?:ki|ke|wal[ie])\s+se\s+shaadi|\bnaam\s+kis\s+(?:letter|akshar)\s+se", re.I)

_OWNER_Q = re.compile(
    r"\bwhose\s+(?:chart|kundli|kundali|horoscope)\b|\bis\s+this\s+(?:my|someone\s+else'?s)\s+(?:chart|kundli|kundali)\b|"
    r"\b(?:which|whose)\s+(?:birth\s+)?(?:details|chart|kundli)\s+(?:are\s+you|is\s+this)|"
    r"\bkis(?:\s+ki|ki)\s+(?:kundli|kundali|chart)\b|\b(?:ye|yeh|ya)\s+(?:meri|kiski)\s+(?:kundli|kundali|chart)\b|"
    r"किसकी\s+कुंडली|क्या\s+यह\s+मेरी\s+कुंडली", re.I)

_STOP = _NOT_NAMES | {"meri", "mera", "mere", "kya", "what", "does", "will", "is", "are", "can", "should", "how",
                      "why", "when", "who", "tell", "please", "hello", "namaste", "kundli", "kundali", "vedic"}
# "Priya's chart", "Priya ki kundli", "Priya ke pati", "does Priya love me", "uske mann mein kya hai".
_THIRD_Q = re.compile(
    r"\b(?P<name>[A-Z][a-z]{2,})(?:'s|\s+(?:ki|ke|ka))\s+(?:chart|kundli|kundali|horoscope|feelings?|mann|dil|"
    r"nature|future|pati|patni|husband|wife|life|career|shaadi|marriage)\b|"
    r"\b(?i:does|do|will|is)\s+(?P<name2>[A-Z][a-z]{2,}|(?i:she|he|they))\s+(?i:really\s+)?(?i:love|like|miss|want|"
    r"care|think|feel|cheat|come\s+back)\b|"
    r"\b(?i:what|how)\s+(?i:does|do|is)\s+(?P<name3>[A-Z][a-z]{2,}|(?i:she|he))\s+(?i:feel|think)\b|"
    r"\b(?:uske|unke|uski|unki|uska|unka)\s+(?:mann|dil|feelings?|kundli|kundali|chart)\b|"
    r"\b(?:wo|woh|vo|voh)\s+(?:mujhse|mujhe)\s+(?:pyaar|pyar|love)\s+(?:karti|karta|karte)\b")


def _third_party(question: str, allowed: set[str]) -> str | None:
    for m in _THIRD_Q.finditer(question or ""):
        name = m.group("name") or m.group("name2") or m.group("name3") or "they"
        if name.lower() in _STOP or name.lower() in allowed:
            continue
        return name
    return None


def identity_notes(question: str, kundli: Any, history: list[Any] | None = None) -> list[str]:
    """Per-turn notes: whose chart is loaded, and what it cannot tell."""
    notes: list[str] = []
    if not getattr(kundli, "available", False):
        return notes
    # The name, birth date, time and place stay out of every model request (docs/nvidia-provider.md (Personal-data flow)): the chart is
    # "the user's", whoever they are.
    notes.append("ACTIVE CHART: the chart below belongs to the user you are talking to. It is the ONLY chart you have. "
                 "Anyone else the user mentions (partner, friend, relative) has no chart here.")
    q = question or ""
    if _OWNER_Q.search(q):
        notes.append("QUESTION NOTE: the user asks whose chart this is. Say plainly that it is the chart made from "
                     "the birth details on this profile, and that a different person's chart needs their own "
                     "birth details. Do not read any placement unless asked.")
    if _PARTNER_NAME_Q.search(q):
        notes.append("QUESTION NOTE: the user asks for a partner's name or its first letter. A birth chart does "
                     "NOT reveal anyone's name or initials. Say so kindly in the first sentence — never suggest "
                     "a letter, syllable or name — then, if useful, describe what the 7th house, its lord and "
                     "Venus/Jupiter show about the partner's nature, from chart facts only.")
    users = [getattr(m, "content", "") for m in history or [] if getattr(m, "role", "") == "user"]
    other = _third_party(q, allowed_names(kundli, [*users, q]))
    if other:
        notes.append(f"QUESTION NOTE: the user is asking about another person ({other}). You do NOT have their "
                     "chart, and a chart cannot read anyone's feelings or intentions. Never describe their "
                     "planets, houses, dasha or what they feel. Say this honestly in one sentence, then answer "
                     "only from the USER's own chart (e.g. their 7th/5th house, Venus, running period).")
    return notes


_GRAHAS = ("sun|moon|mars|mercury|jupiter|venus|saturn|rahu|ketu|surya|chandra|mangal|budh|guru|brihaspati|"
           "shukra|shani")
_PLACEMENT = re.compile(rf"\b({_GRAHAS})\b[^.!?।\n]{{0,30}}?\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:house|bhav|ghar)\b",
                        re.I)


def explained_note(history: list[Any] | None) -> str | None:
    """Reminder on the current question: placements the earlier replies already explained."""
    seen: dict[str, str] = {}
    for m in history or []:
        if getattr(m, "role", "") != "assistant":
            continue
        for g, house in _PLACEMENT.findall(getattr(m, "content", "") or ""):
            seen.setdefault(g.capitalize(), house)
    if len(seen) < 1:
        return None
    listed = ", ".join(f"{g} in house {h}" for g, h in list(seen.items())[:6])
    return (f"ALREADY EXPLAINED earlier in this chat: {listed}. Do not explain these placements again; refer "
            "to them in a few words at most and spend the reply on what is new for this question.")


# ── output guard ──────────────────────────────────────────────────────
_LETTER = r"(?:['\"“‘(]\s*[A-HJ-Z]\s*['\"”’)]|\b[A-HJ-Z]\b(?!['’]s)|['\"“‘][क-ह][ािीुूेैोौ]?['\"”’])"
_INITIAL_CLAIM = re.compile(
    rf"(?:{_NAME_WORD})[^.!?।\n]{{0,45}}{_LETTER}|{_LETTER}[^.!?।\n]{{0,12}}(?:se\s+shuru|से\s+शुरू|letter|akshar|अक्षर)",
    re.I | re.M)
_PARTNER_RX = re.compile(_PARTNER, re.I)
_PIECE = re.compile(r"[^.!?।\n]+(?:[.!?।]+|$)[ \t]*|\n", re.M)
_CHART_WORDS = (rf"chart|kundli|kundali|horoscope|{_GRAHAS}|lagna|ascendant|\d{{1,2}}(?:st|nd|rd|th)\s+house|dasha")
_PRONOUN_CHART = re.compile(rf"\b(?:her|his|their|uski|uske|unki|unke)\s+(?:{_CHART_WORDS})\b", re.I)

_HONEST = {
    "initials": {"en": "A birth chart cannot reveal a partner's name or its first letter.",
                 "hinglish": "Kundli se kisi partner ka naam ya uska pehla akshar pata nahi chalta.",
                 "hi": "कुंडली से किसी जीवनसाथी का नाम या उसका पहला अक्षर पता नहीं चलता।"},
    "third_party": {"en": "I only have your chart, so I can't read another person's chart or feelings.",
                    "hinglish": "Mere paas sirf aapki Kundli hai, isliye main kisi aur ki Kundli ya feelings nahi "
                                "padh sakta.",
                    "hi": "मेरे पास सिर्फ़ आपकी कुंडली है, इसलिए मैं किसी और की कुंडली या भावनाएँ नहीं पढ़ सकता।"},
}


# The reply already states that it cannot read another person's chart.
_LIMIT_STATED = re.compile(
    r"only\s+have\s+your|can(?:no|')t\s+read|cannot\s+read|don'?t\s+have\s+(?:her|his|their|\w+'s)|"
    r"no\s+chart\s+for|sirf\s+aapki|nahi\s+padh|nahi\s+pad|mere\s+paas[^.\n]{0,40}nahi|"
    r"मेरे\s+पास\s+सिर्फ़|नहीं\s+पढ़", re.I)


def _third_party_claim(sentence: str, others: set[str]) -> bool:
    if _PRONOUN_CHART.search(sentence):
        return True
    for name in others:
        if re.search(rf"\b{re.escape(name)}(?:'s|\s+(?:ki|ke|ka))\s+(?:{_CHART_WORDS})\b", sentence, re.I):
            return True
    return False


def strip_identity_claims(text: str, question: str, others: set[str]) -> tuple[str, list[str]]:
    """Drop sentences that predict a partner's initials or read another person's chart."""
    partner_q = bool(_PARTNER_NAME_Q.search(question or "") or _PARTNER_RX.search(question or ""))
    kept: list[str] = []
    removed: list[str] = []
    for piece in _PIECE.findall(text or ""):
        if piece != "\n" and _INITIAL_CLAIM.search(piece) and (partner_q or _PARTNER_RX.search(piece)):
            removed.append("initials")
            continue
        if piece != "\n" and not _LIMIT_STATED.search(piece) and _third_party_claim(piece, others):
            removed.append("third_party")
            continue
        kept.append(piece)
    if not removed:
        return text, []
    out = "".join(kept)
    out = re.sub(r"^[ \t]*(?:[-*•]|\d+[.)])[ \t]*$", "", out, flags=re.M)     # a bullet left empty
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out, removed


def identity_context(state: dict[str, Any]) -> tuple[str, set[str], set[str]]:
    """(question, names the user is called, other people named in the recent conversation)."""
    question = state.get("question") or ""
    users = [getattr(m, "content", "") for m in state.get("history") or [] if getattr(m, "role", "") == "user"]
    allowed = allowed_names(state.get("kundli"), [*users, question])
    others = {m.group("name") or m.group("name2") or m.group("name3") or ""
              for m in _THIRD_Q.finditer(" ".join([*users[-3:], question]))}
    others = {n for n in others if n and n.lower() not in _STOP and n.lower() not in allowed
              and n.lower() not in ("she", "he", "they")}
    return question, allowed, others


def apply_identity_guards(state: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    """validate_reply step: invented names, partner initials, third-party chart claims."""
    out = apply_name_guard(state, out)
    text = out.get("response", state.get("response") or "")
    question, allowed, others = identity_context(state)
    fixed, removed = strip_identity_claims(text, question, others)
    asked_about_other = _third_party(question, allowed) is not None
    if asked_about_other and "third_party" not in removed and not _LIMIT_STATED.search(fixed):
        # The question is about someone else's chart/feelings and the reply never says it has no
        # chart for them — it would read as if the USER's chart answered for that person.
        removed = [*removed, "third_party"]
    if not removed:
        return out
    from app.safety.block_messages import resolve_lang

    lang = resolve_lang(state.get("response_style"))
    lines = [_HONEST[kind][lang] for kind in dict.fromkeys(removed)]
    fixed = "\n\n".join([*lines, fixed]) if fixed else "\n\n".join(lines)
    validation = dict(out.get("validation") or {})
    validation["identity_claims_removed"] = removed
    return {**out, "response": fixed, "validation": validation}


__all__ = ["identity_notes", "explained_note", "strip_identity_claims", "apply_identity_guards", "identity_context"]
