"""Data minimisation for calls that go to a third-party model.

The intent classifier runs on poolside Laguna, a model NVIDIA does not own and whose hosting terms differ from the
NVIDIA-owned models. It needs the user's latest message and just enough context to tell a follow-up from a new
question. It does not need the assistant's earlier replies (which quote the user's chart) or any date, time, address or
phone number the user typed. `minimise_history` keeps only recent USER messages and replaces those identifiers with
placeholders. Pure string work: it never raises and never logs the text.

This is a mitigation, not a guarantee: free text can still contain a name or a place. The real controls are the
provider's data terms and a signed processing agreement (docs/nvidia-provider.md).
"""

from __future__ import annotations

import re
from typing import Any, Iterable

_MONTHS = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
           r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?")
_DATE_NUMERIC = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b|\b\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}\b")
_DATE_DAY_MONTH = re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\.?,?\s+\d{{2,4}}\b", re.I)
_DATE_MONTH_DAY = re.compile(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{2,4}}\b", re.I)
_TIME = re.compile(r"\b\d{1,2}[:.]\d{2}(?:\s*(?:am|pm|a\.m\.|p\.m\.))?(?!\d)|\b\d{1,2}\s*(?:am|pm)\b", re.I)
_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
_PHONE = re.compile(r"(?<!\w)(?!\d{4}-\d{2}-\d{2}\b)\+?\d[\d\s\-]{8,}\d(?!\w)")     # an ISO date is not a phone number


def redact_personal(text: str) -> str:
    out = text or ""
    for rx, token in ((_EMAIL, "[email]"), (_DATE_NUMERIC, "[date]"), (_DATE_DAY_MONTH, "[date]"),
                      (_DATE_MONTH_DAY, "[date]"), (_PHONE, "[phone]"), (_TIME, "[time]")):
        out = rx.sub(token, out)
    return out


# A date or time right after a birth cue is the user's birth data. Elsewhere a date is ordinary astrology input (a wedding
# muhurta, "will I marry in March 2027"), so the primary model's input is only redacted where a cue makes it birth data.
_BIRTH_CUE = re.compile(
    r"(?:\b(?:born|birth(?:day|date|time|place)?|dob|d\.o\.b\.?|janm\w*|janam\w*|paida\w*)\b|जन्म\w*|जनम\w*|पैदा\w*)"
    r"(?:[^.!?\n।]|(?<=\d)\.(?=\d)){0,60}", re.I)


def redact_contact(text: str) -> str:
    """E-mail addresses and phone numbers: a chart reading never needs them."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text or ""))


def redact_for_model(text: str) -> str:
    """What may stay in the user's own words when they go to an answering or checking model: contact details are removed,
    and so is any date or time that follows a birth cue ("born on 12/03/1995 at 6:40 am"). The cue comes first: a bare
    date such as 1995-03-12 would otherwise be read as a phone number."""
    return redact_contact(_BIRTH_CUE.sub(lambda m: redact_personal(m.group(0)), text or ""))


def scrub_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The chat messages of ONE outbound request with the USER-role text passed through `redact_for_model`.

    Applied by the gateway to every request to every provider, so a node that forgets (the quality checker, the judge,
    the repair call) cannot leak what the main prompt withholds. System and assistant text are ours and pass unchanged;
    a message whose content is not a string (an image part list) is left alone."""
    return [({**m, "content": redact_for_model(m["content"])}
             if m.get("role") == "user" and isinstance(m.get("content"), str) else m) for m in messages]


def minimise_history(history: Iterable[Any], *, last: int = 3) -> str:
    """The last `last` USER messages, redacted, one per line ("" when there are none)."""
    users = [m for m in history if getattr(m, "role", None) == "user"]
    return "\n".join(f"user: {redact_personal(str(m.content))}" for m in users[-last:])


__all__ = ["redact_personal", "redact_contact", "redact_for_model", "scrub_messages", "minimise_history"]
