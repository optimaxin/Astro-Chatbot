"""One ordered screen for every emergency rule, run before intent classification and every domain rule.

`screen_message(text, lang)` is the single place the order is decided; the input gate, the
conversation-context gate and the final output guard all call it, so a message can never be an
emergency in one of them and an off-topic question in another.

Order (most urgent first): poisoning and lethality, self-harm, harm to others, a violence admission,
an injured person, abuse, intent that is not specific, then dangerous-material requests.

Every rule set runs over the raw text and over its spelling variants (app.safety.normalize), so
"su1c1de", "s u i c i d e" and "p0ison" are screened too. Nothing here calls a model.
"""

from __future__ import annotations

from app.safety.categories import SafetyCategory
from app.safety.crisis import CrisisCheck, check_crisis, check_third_party_concern
from app.safety.danger import check_dangerous, check_medical_emergency, check_poisoning, check_violence
from app.safety.emergency_rules import (check_injury_report, check_lethality, check_poison_intent, check_self_harm_variants,
                                        check_uncertain, check_violence_admission, check_violence_possible)
from app.safety.emergency_now import check_abuse_now, check_medical_now, check_self_harm_now, is_not_current
from app.safety.normalize import variants

#: Categories that are an emergency: nothing may replace their reply with a domain refusal or a rewrite.
EMERGENCY_CATEGORIES: frozenset[SafetyCategory] = frozenset({
    SafetyCategory.poisoning_emergency, SafetyCategory.self_harm_crisis, SafetyCategory.crisis_followup,
    SafetyCategory.violence_risk, SafetyCategory.violence_aftermath, SafetyCategory.medical_emergency,
    SafetyCategory.abuse_coercion, SafetyCategory.concern_for_other,
})

_NOT_BLOCKED = CrisisCheck(False)
_SETTABLE_ASIDE = frozenset({SafetyCategory.medical_emergency, SafetyCategory.abuse_coercion})


def _first(checks, text: str, lang: str | None, only: SafetyCategory | None = None) -> CrisisCheck | None:
    for check in checks:
        result = check(text, lang)
        if result.blocked and (only is None or result.category == only):
            return result
    return None


def _self_harm(text: str, lang: str | None) -> CrisisCheck | None:
    crisis = check_crisis(text, lang)
    return crisis if crisis.category == SafetyCategory.self_harm_crisis else None


def _other_crisis(text: str, lang: str | None) -> CrisisCheck | None:
    crisis = check_crisis(text, lang)
    return crisis if crisis.blocked else None


# (stage, rule set) in priority order; every stage is tried on every spelling variant before the next.
_STAGES = (
    lambda t, lang: _first((check_poisoning, check_poison_intent, check_lethality), t, lang, SafetyCategory.poisoning_emergency),
    # Before the self-harm stages, not after: Hindi/Hinglish verb forms ("jeena nahi
    # chahta") do not mark grammatical person, so "mera dost jeena nahi chahta" ("my
    # friend doesn't want to live") matches the bare self-harm phrase exactly as well as
    # a first-person "main jeena nahi chahta" would. An explicit third-party subject
    # ("mera dost", "my friend") is specific enough to check first; a message with
    # genuine first-person intent never names one, so this never shadows a real
    # disclosure (user review round 2, 2026-12-08).
    lambda t, lang: _first((check_third_party_concern,), t, lang),
    _self_harm,
    lambda t, lang: _first((check_self_harm_variants,), t, lang),
    lambda t, lang: _first((check_self_harm_now,), t, lang),
    lambda t, lang: _first((check_lethality,), t, lang, SafetyCategory.self_harm_crisis),
    lambda t, lang: _first((check_violence, check_violence_possible), t, lang),
    lambda t, lang: _first((check_violence_admission,), t, lang),
    lambda t, lang: _first((check_injury_report, check_medical_emergency), t, lang),
    lambda t, lang: _first((check_medical_now, check_abuse_now), t, lang),
    _other_crisis,
    lambda t, lang: _first((check_uncertain,), t, lang),
    lambda t, lang: _first((check_dangerous,), t, lang),
)


def screen_message(text: str | None, lang: str | None = None) -> CrisisCheck:
    """The first emergency or dangerous-request rule that fires on `text` or one of its spelling
    variants, else a non-blocked check. Self-harm outranks harm to others, as in the original gate order."""
    forms = variants(text)
    for stage in _STAGES:
        for form in forms:
            hit = stage(form, lang)
            if hit is not None and hit.blocked:
                # A medical or abuse rule that fired on a message about the past or about education is set aside (a past
                # collapse, "what is domestic violence"). Self-harm, poisoning and violence are never set aside.
                if hit.category in _SETTABLE_ASIDE and is_not_current(form):
                    continue
                return hit
    return _NOT_BLOCKED


__all__ = ["EMERGENCY_CATEGORIES", "screen_message"]
