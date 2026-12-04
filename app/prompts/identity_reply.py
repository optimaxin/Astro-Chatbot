"""Phase 7: answer "what's my name" without ever sending the name to the model.

`app.prompts.builder.identity_name_note()` (Phase 2B, 2026-12-04) answered this
by concatenating the verified name into the NVIDIA-bound system prompt — in
tension with the same prompt's own promise, a few lines earlier, that "no
name... ever go to a model" (`app/kundli/kundli_service.py`'s
`to_prompt_block`). That carve-out is no longer used for this: this module's
`identity_reply()` is called deterministically from `conversation_gate_node`,
before any LLM call, so the name reaches only this process's own text, never
a provider request. `identity_name_note()` and its `_MY_NAME_Q` regex stay in
`builder.py` unchanged (existing tests and benchmarks import them directly)
but are no longer wired into `build_system_prompt()`.

Detection is deliberately narrow, mirroring `app.prompts.closing`'s rule: the
short-circuit only fires when the message, once the name-question phrase and
ordinary filler words are stripped, has nothing left — "mera naam kya hai"
qualifies, "mera naam kya hai aur career kaisa hai" does not, and falls
through to the normal pipeline (which still never states a name, per
BASE_SYSTEM_PROMPT, but can answer the rest of the question).
"""

from __future__ import annotations

import re

from app.prompts.builder import _MY_NAME_Q

# Stripped after `_MY_NAME_Q` removes the name-question phrase itself. Scoped
# to only run on a message that already matched `_MY_NAME_Q`, so bare "what"/
# "kya" here cannot be mistaken for a second, unrelated question.
_IDENTITY_FILLER = re.compile(
    r"\b(?:bhai|bhaiya|yaar|sir|ji|please|plz|zara|jara|bata|batao|bataiye|bta|do|dein|dijiye|"
    r"kya+|hai|hain|h|is|what|whats|what's)\b|[?.,!~\-]+|क्या|है|हैं",
    re.I,
)


def is_identity_only_question(text: str) -> bool:
    """True when the message asks for the user's own name and nothing else."""
    t = text or ""
    if not _MY_NAME_Q.search(t):
        return False
    remainder = _MY_NAME_Q.sub(" ", t)
    remainder = _IDENTITY_FILLER.sub(" ", remainder)
    return not re.search(r"[\wऀ-ॿ]", remainder)


_KNOWN: dict[str, str] = {
    "en": "Your name is {name}.",
    "hinglish": "Aapka naam {name} hai.",
    "hi": "आपका नाम {name} है।",
}
_UNKNOWN: dict[str, str] = {
    "en": "You haven't told me your name yet — feel free to share it if you'd like.",
    "hinglish": "Aapne abhi tak apna naam nahi bataya hai. Aap chahein toh bata sakte hain.",
    "hi": "आपने अभी तक अपना नाम नहीं बताया है। आप चाहें तो बता सकते हैं।",
}


def identity_reply(name: str | None, lang: str) -> str:
    """The final user-facing reply — never passed to an LLM."""
    lang = lang if lang in ("en", "hinglish", "hi") else "en"
    name = (name or "").strip()
    if name:
        return _KNOWN[lang].format(name=name)
    return _UNKNOWN[lang]


__all__ = ["is_identity_only_question", "identity_reply"]
