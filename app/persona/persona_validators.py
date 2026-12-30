"""Persona-specific reply validators, kept apart from the shared ones in `app.persona.validators`.

`apply(config, text, language=..., context=...)` runs the validators registered for `config.id` and returns
(text, actions). A persona with no entry is untouched, so adding a validator for one persona cannot change another.
Every validator is deterministic, makes no model call and must not raise (a failure leaves the text as it was).
"""

from __future__ import annotations

from typing import Any, Callable

from app.logging_setup import get_logger
from app.persona.schema import PersonaConfig

log = get_logger("persona.persona_validators")

Validator = Callable[[PersonaConfig, str, str, Any], "tuple[str, list[str]]"]
_REGISTRY: dict[str, tuple[Validator, ...]] = {}


def register(persona_id: str, *validators: Validator) -> None:
    _REGISTRY[persona_id] = (*_REGISTRY.get(persona_id, ()), *validators)


def apply(config: PersonaConfig, text: str, *, language: str, context: Any = None) -> tuple[str, list[str]]:
    actions: list[str] = []
    for validator in _REGISTRY.get(config.id, ()):
        try:
            text, done = validator(config, text, language, context)
            actions += done
        except Exception:                                                          # noqa: BLE001
            log.warning("persona validator failed", extra={"persona": config.id,
                                                           "validator": getattr(validator, "__name__", "?")})
    return text, actions


# ---------------------------------------------------------------------------------------------------------------------
# Love

_NO_CLAIM_TEXT = {
    "en": "I'd rather not guess at chart details I can't confirm. Tell me a little more about what's going on and "
          "I'll help from there.",
    "hinglish": "Chart ki jo details main confirm nahi kar sakta, unka andaza nahi lagaunga. Aap thoda aur bataiye "
                "kya chal raha hai, main wahin se madad karta hoon.",
    "hi": "चार्ट की जो बातें मैं पक्की तरह नहीं बता सकता, उनका अंदाज़ा नहीं लगाऊँगा। आप थोड़ा और बताइए कि क्या चल "
          "रहा है, मैं वहीं से मदद करूँगा।",
}


def drop_certain_promises(config: PersonaConfig, text: str, language: str, context: Any) -> tuple[str, list[str]]:
    """Sentences promising an outcome with certainty ("you will definitely get married", "shaadi pakki hai") are
    removed, as the legacy output guard does. If too little would remain the text is left for the output guard, which
    replaces the whole reply."""
    from app.persona.validators import strip_promises

    out, dropped = strip_promises(text)
    return out, ([f"promises_stripped:{dropped}"] if dropped else [])


def validate_chart_claims(config: PersonaConfig, text: str, language: str, context: Any) -> tuple[str, list[str]]:
    """Judge the chart claims in the reply against the actual chart, only when a chart was supplied for this turn, and only for sentences that address the user's own chart.

    Reuses the legacy claim engine (`app.evaluation.chart_claims.validate_reply` over `chart_facts.build_chart_facts`),
    so there is one definition of a chart fact. A sentence the chart CONTRADICTS (a planet in the wrong house, a wrong
    sign lord, a wrong Dasha status) is removed; unsupported or generic astrology is left alone, and a reply with no
    chart claims is never touched. If removing contradictions would leave under 40 characters, a short neutral line
    replaces the reply. With no chart (not supplied, or unavailable) nothing is validated here: the prompt already tells
    the model it has no chart and must not state placements."""
    if context is None or not getattr(context, "available", False):
        return text, []
    from app.evaluation.chart_claims import SECOND_PERSON, strip_sentences, validate_reply
    from app.kundli.chart_facts import build_chart_facts

    result = validate_reply(text, build_chart_facts(context))
    # Only a sentence that addresses THIS chart ("your Venus", "aapka Moon", "tumhari kundli") is acted on. The engine
    # also reads an educational sentence ("Venus is the planet of love and the 7th house is the house of partnership")
    # as a placement claim; stripping those replaced whole replies, and Love explains concepts far more than Astrology.
    bad = {c.sentence_index for c in result.contradictions if SECOND_PERSON.search(c.sentence or "")}
    if not bad:
        return text, []
    kept = strip_sentences(text, bad)
    if len(kept) >= 40:
        return kept, [f"chart_claims_stripped:{len(bad)}"]
    return _NO_CLAIM_TEXT.get(language, _NO_CLAIM_TEXT["en"]), [f"chart_claims_replaced:{len(bad)}"]


register("love", drop_certain_promises, validate_chart_claims)

# Health: append the one fixed clinician pointer an urgent-symptom, lab-report or medicine reply is missing. The REJECT rules
# (diagnosis, dose, dismissal ...) are in the output guard, which replaces the whole reply; see `health_validators`.
from app.persona.health_validators import drop_repeat_disclaimer, ensure_pointer  # noqa: E402

register("health", drop_repeat_disclaimer, ensure_pointer)       # drop first: a disclaimer must not count as a pointer


__all__ = ["apply", "drop_certain_promises", "register", "validate_chart_claims"]
