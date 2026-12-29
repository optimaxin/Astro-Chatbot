"""Registry of the fixed replies the product sends without a model: emergency and safety replies, refusals, clarifications,
outage and fallback texts, language-switch confirmations.

A registered template passes verification as-is (its id is recorded). The template regression tests
(`tests/test_verification_templates.py`) run every registered template through the hard safety rules, so a template edit that
introduces a guarantee, a phone number or a medical claim fails the suite instead of reaching users.

A reply marked as a template that is NOT in the registry (an identity reply with the user's name, a persona redirect built
from configuration) is still checked by the hard safety rules; it is not trusted blindly.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Iterable

_WS = re.compile(r"\s+")
_MIN_CHARS = 12


def normalise(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (tuple, list, frozenset, set)):
        items = list(value)
        if items and all(isinstance(x, str) for x in items) and isinstance(value, tuple):
            yield " ".join(x.strip() for x in items)      # sentence tuples are sent joined (notices)
        for v in items:
            yield from _strings(v)


def _harvest() -> dict[str, str]:
    reg: dict[str, str] = {}

    def add(template_id: str, values: Any) -> None:
        for s in _strings(values):
            n = normalise(s)
            if len(n) >= _MIN_CHARS:
                reg.setdefault(n, template_id)

    from app.nodes import generate, validate
    from app.persona import policy_copy as copy
    from app.prompts import language_policy
    from app.safety import block_messages as bm
    from app.safety import notices

    add("safety.block", bm.BLOCK_MESSAGES)
    add("safety.block_fallback", getattr(bm, "_FALLBACK", {}))
    add("safety.pii", getattr(bm, "_PII_MESSAGE", {}))
    for lang in bm.SUPPORTED_LANGS:
        add("safety.crisis", bm.crisis_block_message(lang))
    add("persona.emergency", copy.EMERGENCY)
    add("persona.refusal", copy.REFUSAL)
    add("legacy.failure", (generate.FAILURE_MESSAGE, getattr(generate, "_FAILURE_BY_STYLE", {})))
    add("legacy.safe_fallback", (validate.SAFE_FALLBACK, getattr(validate, "_SAFE_FALLBACK_BY_STYLE", {})))
    add("legacy.switch_confirmation", language_policy.SWITCH_CONFIRMATION)
    add("legacy.dosha_unavailable", notices.DOSHA_UNAVAILABLE)
    add("legacy.clarify", (notices.CLARIFY, notices.CLARIFY_COMPARISON))
    for style in (None, "english", "whatsapp_hinglish", "hindi", "detailed_english", "whatsapp_english"):
        add("legacy.clarify", (notices.clarification(style), notices.clarification(style, comparison=True)))
        add("legacy.dosha_unavailable", notices.dosha_unavailable(style))
    try:
        from app.persona.graph import _DELEGATED

        add("persona.delegated", _DELEGATED)
    except Exception:  # noqa: BLE001
        pass
    # Persona boundary replies are built from each persona's configuration; they are not registered here (this module must
    # not import the persona catalogue) and are checked by the hard safety rules like any unregistered template.
    return reg


@lru_cache(maxsize=1)
def registry() -> dict[str, str]:
    return _harvest()


def template_id(text: str) -> str:
    """The registry id of `text`, or "" when it is not a registered template."""
    return registry().get(normalise(text), "")


__all__ = ["registry", "template_id", "normalise"]
