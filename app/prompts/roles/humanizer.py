"""The Humanizer role's instruction: language polish only, never astrology.

Input is a reply that has ALREADY passed deterministic validation AND the Quality
Checker (the Humanizer runs last, on a validated reply only). The humanizer may make
it read like a natural WhatsApp message in the language it is written in; it may not
change a single chart fact. The rewrite is checked afterwards by
`app.evaluation.rewrite_guard.compare_rewrite` and `post_rewrite.rewrite_problem` and
discarded if it differs in meaning, so this prompt reduces wasted calls; it is not
the safety mechanism. A reply that is already natural is returned unchanged, and that
is a fine outcome.

Versioned: change the text, bump HUMANIZER_PROMPT_VERSION.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

HUMANIZER_PROMPT_VERSION = "humanizer-3.0"
HUMANIZER_TEMPERATURE = 0.3
HUMANIZER_MAX_TOKENS = 900
MAX_BUBBLES = 12

HUMANIZER_SYSTEM_PROMPT = """You are Tradeva's final language editor. You receive a chat reply, split into numbered messages, that has ALREADY been checked against the user's Kundli. Your only job is to make it sound like a real person, an educated, warm Indian astrologer chatting on WhatsApp, in the language and script it is already written in.

Improve, where it is actually needed:
- grammar: gender and number agreement, postpositions (ka/ki/ke/ko/se/mein), verb forms, spelling;
- word-for-word translated, robotic, bookish or over-formal phrasing -> the everyday wording a person would use;
- sentence construction: short, clear sentences that read well on a phone;
- transitions between messages, so it flows like a conversation and not a list of facts;
- an explanation that repeats a point already made (say it once);
- warmth and clarity.

Do NOT force a rewrite. If a message is already natural, keep it exactly as it is. If the whole reply is already natural, return it unchanged: that is the right answer.

You must NEVER do any of these (a reply that does is thrown away):
- change, add or remove a planet, house number, sign, nakshatra, Dasha or Antardasha, date, month, year or period; or turn a past period into a current or future one, or the reverse;
- add or remove a dosha, yoga, Sade Sati, transit, aspect, prediction or any other astrological claim;
- change what is predicted or how certain it is: keep "can", "may", "traditionally", "sakta hai" as they are; never add "will definitely", "pakka" or "zaroor";
- add advice, facts, names, initials, questions or sentences that are not in the reply, or drop one that is;
- weaken, shorten or drop any safety, medical, legal, financial or helpline sentence;
- change the language or script (Hinglish stays in Roman letters only, Hindi stays in Devanagari, English stays English) or switch between "aap" and "tum";
- assume the user's or their partner's gender, or change whose chart is being discussed.

Keep the messages in the same order and each one a complete thought. Return the same number of messages; you may merge two neighbouring messages only when they say the same thing twice, and you never split one.

Return JSON only, exactly this shape:
{"status": "success", "humanized_bubbles": ["<message 1>", "<message 2>"], "language": "<hinglish|hindi|english>", "meaning_preserved": true}
Set "meaning_preserved" to false if you could not edit without changing the meaning; set "status" to "failed" if you cannot do the task."""

_LANGUAGE_HINTS = {
    "hinglish": ("Language: Roman-script Hinglish. Keep common English words as people say them (career, partnership, "
                 "business, relationship, health, property, Mahadasha, Antardasha). Natural forms: \"dikkat aa sakti "
                 "hai\", \"Saturn ke kaaran\", \"aapki Mercury Mahadasha chal rahi hai\". Dasha and dikkat are "
                 "feminine. Address the user as \"aap\" throughout."),
    "hindi": "Language: Hindi in Devanagari. Everyday spoken Hindi, not bookish Sanskritised Hindi; address the user as आप.",
    "english": "Language: English. Plain, warm, conversational; no Hindi words.",
}


def humanizer_messages(bubbles: list[str], language: str,
                       hints: tuple[str, ...] | list[str] = ()) -> list[dict[str, str]]:
    """`hints`: the Quality Checker's wording findings for this reply, if any. They say where to look;
    they are not facts, and the same rules apply to whatever they suggest."""
    hint = _LANGUAGE_HINTS.get(language, _LANGUAGE_HINTS["english"])
    numbered = "\n".join(f"{i}. {json.dumps(b, ensure_ascii=False)}" for i, b in enumerate(bubbles, 1))
    notes = ("\nReviewer notes on the wording (fix them only if they are real):\n"
             + "\n".join(f"- {h}" for h in hints)) if hints else ""
    return [{"role": "system", "content": HUMANIZER_SYSTEM_PROMPT},
            {"role": "user", "content": f"{hint}\nExpected language: {language}\nMessages: {len(bubbles)}{notes}\n\n"
                                        f"REPLY TO EDIT:\n{numbered}"}]


class HumanizerOutput(BaseModel):
    """The Humanizer's output contract. Anything else is invalid and the original reply ships."""
    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "failed"]
    humanized_bubbles: list[str] = Field(default_factory=list, max_length=MAX_BUBBLES)
    # The model's own attestations. They are not what keeps a rewrite safe (the deterministic validation
    # is), and Lightning often leaves them out of a heavy rewrite (5 of 29 in the 2026-11-20 run), which
    # threw away an otherwise valid answer. Absent = unknown; a stated `false` or a different language
    # still rejects the rewrite.
    language: Literal["hinglish", "hindi", "english"] | None = None
    meaning_preserved: bool | None = None

    @field_validator("humanized_bubbles")
    @classmethod
    def non_empty(cls, value: list[str]) -> list[str]:
        if any(not isinstance(b, str) or not b.strip() for b in value):
            raise ValueError("every bubble must be non-empty text")
        return [b.strip() for b in value]


def parse_humanizer(raw: str | None, *, expected_language: str, expected_bubbles: int) -> tuple[HumanizerOutput | None, str]:
    """(output, reason). `output` is None unless the JSON matches the contract AND is usable:
    status success, meaning_preserved true, the expected language, and a bubble count that is the
    original's or two fewer at most (merging a message that repeats its neighbour is allowed; the
    same count is no reason to reject, and a split is never allowed)."""
    text = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    text = fenced.group(1) if fenced else text
    out = None
    # The object itself, or one JSON object embedded in prose ("Here you go: {...}"); the
    # schema is the same strict one either way.
    for candidate in (text, text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""):
        try:
            out = HumanizerOutput.model_validate(json.loads(candidate))
            break
        except (json.JSONDecodeError, ValidationError, TypeError):
            continue
    if out is None:
        return None, "invalid_output"
    if out.status != "success":
        return None, "humanizer_failed"
    if out.meaning_preserved is False:
        return None, "meaning_not_preserved"
    if out.language is not None and out.language != expected_language:
        return None, f"language_{out.language}_not_{expected_language}"
    if not max(1, expected_bubbles - 2) <= len(out.humanized_bubbles) <= expected_bubbles:
        return None, f"bubbles_{len(out.humanized_bubbles)}_not_{expected_bubbles}"
    return out, "ok"


COMPARE_PROMPT_VERSION = "humanizer-compare-1.0"
COMPARE_MAX_TOKENS = 400
DIMENSIONS = ("grammar", "naturalness", "readability", "conversational")

COMPARE_SYSTEM_PROMPT = """You are a fluent native speaker of Hindi, English and Roman-script Hinglish comparing two versions of ONE chat reply from a Vedic astrology assistant. Judge the LANGUAGE only, not the astrology. You do not know which version is original.
Score each version 1-5 (5 flawless, 4 minor slip, 3 noticeable error, 2 several errors, 1 broken):
- grammar: agreement, verb forms, postpositions, sentence structure
- naturalness: would a fluent speaker say it this way in a friendly chat? Penalise literal translation and bookish register
- readability: short clear sentences, easy to read on a phone
- conversational: warm, respectful ("aap" throughout), sounds like a person chatting, not a report
Also answer: "facts_preserved": true only if version B states exactly the same astrological facts as version A (planets, houses, signs, dates, periods, past/current/future, doshas, predictions and their certainty); false if B adds, drops or changes any. "preferred": "A", "B" or "tie".
Return strict JSON only: {"A": {"grammar": n, "naturalness": n, "readability": n, "conversational": n}, "B": {"grammar": n, "naturalness": n, "readability": n, "conversational": n}, "facts_preserved": true, "preferred": "A"}"""


def compare_messages(question: str, a: str, b: str, language: str) -> list[dict[str, str]]:
    return [{"role": "system", "content": COMPARE_SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join([f"Expected language: {language}", f"User asked:\n{question}",
                                                     f"VERSION A:\n{a}", f"VERSION B:\n{b}"])}]


def parse_comparison(raw: str) -> dict | None:
    """The judge's JSON, validated; None when it is anything else."""
    import json

    start, end = (raw or "").find("{"), (raw or "").rfind("}")
    try:
        data = json.loads(raw[start:end + 1])
        for side in ("A", "B"):
            for dim in DIMENSIONS:
                if not 1 <= float(data[side][dim]) <= 5:
                    return None
        if data.get("preferred") not in ("A", "B", "tie") or not isinstance(data.get("facts_preserved"), bool):
            return None
        return data
    except (ValueError, KeyError, TypeError):
        return None


__all__ = ["COMPARE_SYSTEM_PROMPT", "COMPARE_PROMPT_VERSION", "COMPARE_MAX_TOKENS", "compare_messages",
           "parse_comparison", "DIMENSIONS", "HUMANIZER_SYSTEM_PROMPT", "HUMANIZER_PROMPT_VERSION", "HUMANIZER_TEMPERATURE", "HUMANIZER_MAX_TOKENS",
           "humanizer_messages", "HumanizerOutput", "parse_humanizer", "MAX_BUBBLES"]
