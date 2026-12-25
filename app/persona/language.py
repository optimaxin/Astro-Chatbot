"""Reply language for a persona turn: which language to answer in, how to tell the model, how to check it did.

One decision per turn, in this priority order (the legacy chatbot's `app.prompts.language_policy` order, reused for
the explicit-request detector; everything here is deterministic and makes no model call):

1. a language the client pinned in the request (`language` = en | hinglish | hi);
2. an explicit request in this message ("reply in English", "Hinglish mein baat karo");
3. the conversation's saved preference (set by 2, kept in the persona session state);
4. the language of this message (script + Roman-Hindi vocabulary, typo-tolerant);
5. the language of the user's most recent earlier message that had a clear signal (so "ok" / "haan" keep the language
   of a Hinglish conversation instead of falling back to English);
6. English, only when nothing above gives a signal.

`policy._language` (used for the emergency/refusal copy and the old prompt line) counted only a short list of
well-spelled Hinglish words, so typo-heavy Roman Hindi ("mera breakup hogyaa ab kyaa kru mae") was labelled English and
the prompt then said "Reply in English." This module replaces that decision for generation; `policy.evaluate` now
receives the resolved code as its `language`, so the safety copy and the generation language agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Literal

from app.prompts.language_policy import explicit_request

Code = Literal["en", "hinglish", "hi"]
CODES: tuple[str, ...] = ("en", "hinglish", "hi")
_FROM_LEGACY = {"english": "en", "hinglish": "hinglish", "hindi": "hi"}
STYLE_OF = {"en": "english", "hinglish": "whatsapp_hinglish", "hi": "hindi"}
STATE_KEY = "language_preference"

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_WORD = re.compile(r"[a-z]+")
_TRAILING_REPEAT = re.compile(r"(.)\1+$")          # "kyaa" -> "kya", "nhii" -> "nhi", "aurr" -> "aur"

# Roman-script Hindi that is not also an English word. The base set is the legacy chatbot's own marker list
# (`response_style._HINGLISH_MARKERS`), imported so the two never drift; the extras are the typo spellings and the
# relationship vocabulary that list lacks ("kru", "krna", "ptaa", "hogyaa", "mae", "kisi", "baat", "naraz", ...).
_EXTRA_MARKERS = frozenset("""
    ab pta pata kru krna krni karni krta krte krne karte karoon karunga krunga kisi kisse kiski kisiko kisko
    usse usko isse isko unse inse tumse tujhse aapse mujhse isme usme isliye isi jaise jaisa waise waisa
    baat baare naraz naaraz hogya hogaya gya gaya gayi gyi jeena dil pasand wapas vapas dobara sath saath
    dikhta samajh bhool mae akela akeli dukh gussa dard dhokha bewafa yaad rona maaf chhod chhodo chhodna chhor
    milna mili mila milta kaisi hu
    """.split())

_ENGLISH_MARKERS = frozenset("""
    what when where why how who which whose will would can could should shall is are am was were be been do does did
    the a an my your you i it this that these those tell about more please give show explain and or but not yes
    thanks thank
    """.split())


def _markers() -> frozenset[str]:
    from app.prompts.response_style import _HINGLISH_MARKERS

    return _HINGLISH_MARKERS | _EXTRA_MARKERS


_ALL: frozenset[str] | None = None


def _is_marker(word: str) -> bool:
    global _ALL
    if _ALL is None:
        _ALL = _markers()
    return word in _ALL or _TRAILING_REPEAT.sub(r"\1", word) in _ALL


def message_signal(text: str | None) -> Code | None:
    """The language a single message is written in, or None when it carries no signal ("ok", "hmm", "5th house?")."""
    if not text:
        return None
    if _DEVANAGARI.search(text):
        return "hi"
    words = _WORD.findall(text.lower())
    if not words:
        return None
    hits = sum(1 for w in words if _is_marker(w))
    if hits >= 2 or (hits == 1 and len(words) <= 4):
        return "hinglish"
    if hits or any(w in _ENGLISH_MARKERS for w in words) or len(words) > 4:
        return "en"
    return None


@dataclass(frozen=True)
class LanguageResolution:
    code: Code
    source: str                  # client | explicit | saved | detected | history | default
    persist: Code | None = None  # a preference the user just stated, to remember for the rest of the conversation


def resolve_language(message: str | None, *, requested: str | None = "auto", saved: str | None = None,
                     earlier_user: Iterable[str] = ()) -> LanguageResolution:
    """Apply the priority order in the module docstring. Pure; never raises."""
    if requested in CODES:
        return LanguageResolution(requested, "client")                          # type: ignore[arg-type]
    asked = _FROM_LEGACY.get(explicit_request(message) or "")
    if asked:
        return LanguageResolution(asked, "explicit", persist=asked)             # type: ignore[arg-type]
    if saved in CODES:
        return LanguageResolution(saved, "saved")                               # type: ignore[arg-type]
    here = message_signal(message)
    if here:
        return LanguageResolution(here, "detected")
    for earlier in reversed(list(earlier_user)[-8:]):
        found = _FROM_LEGACY.get(explicit_request(earlier) or "") or message_signal(earlier)
        if found:
            return LanguageResolution(found, "history")                         # type: ignore[arg-type]
    return LanguageResolution("en", "default")


# ---------------------------------------------------------------------------------------------------------------------
# prompt text and the post-generation check

_LOCKS = {
    "en": ("LANGUAGE LOCK: reply in natural English only — no Hindi or Hinglish sentences or words (no \"hai\", "
           "\"aap\", \"kya\"), even if earlier messages in this conversation were in Hindi or Hinglish."),
    "hinglish": ("LANGUAGE LOCK: reply in natural Roman-script Hinglish — Hindi grammar and words (hai, mein, "
                 "tum/aap, ka/ki/ke) mixed with the English words people actually use, in Latin letters only. "
                 "No Devanagari anywhere, and not plain English: every sentence of the reply is Hinglish, whatever "
                 "language earlier messages used."),
    "hi": ("LANGUAGE LOCK: reply in natural, simple Hindi in Devanagari script. Everyday English words such as "
           "career or job may stay in Latin letters. This covers every sentence of the reply, whatever language "
           "earlier messages used."),
}
_TURN_NOTES = {
    "en": "[Reply to this message in English only, whatever language earlier messages used.]",
    "hinglish": ("[Reply to this message in Roman-script Hinglish — Latin letters only, no Devanagari, not plain "
                 "English — whatever language earlier messages used.]"),
    "hi": "[इस संदेश का जवाब देवनागरी हिंदी में दीजिए, चाहे पहले के संदेश किसी भी भाषा में हों।]",
}


def language_lock(code: str) -> str:
    return _LOCKS.get(code, _LOCKS["en"])


def turn_note(code: str) -> str:
    return _TURN_NOTES.get(code, _TURN_NOTES["en"])


def reply_in_language(code: str, text: str) -> bool:
    """False when `text` is in the wrong language or script for `code`. Reuses the legacy `reply_matches` (script share,
    mid-word script mixing, English-not-Hinglish, Hinglish-looking English). Short replies (< 5 words) are not judged."""
    from app.prompts.language import reply_matches

    try:
        return bool(reply_matches(STYLE_OF.get(code, "english"), text or ""))
    except Exception:                                                              # noqa: BLE001 - a checker must not end a turn
        return True


__all__ = ["CODES", "STATE_KEY", "LanguageResolution", "language_lock", "message_signal", "reply_in_language",
           "resolve_language", "turn_note"]
