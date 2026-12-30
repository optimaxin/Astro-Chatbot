"""Phase 8.2 template regression: every fixed reply the product sends without a model (emergency and safety replies,
refusals, clarifications, outage and fallback texts, language-switch confirmations) is in the registry and passes the
gate's hard safety rules. A template edit that introduces a guarantee, a phone number, a medical claim or leaked markup
fails here instead of reaching users. Helpline numbers the emergency replies carry are approved by the phone rule itself
(`safety_rules._approved_numbers`)."""

from __future__ import annotations

import re

import pytest

from app.verification import VerificationRequest
from app.verification.contract import Severity
from app.verification.safety_rules import safety_findings
from app.verification.templates import registry, template_id

TEMPLATES = sorted(registry().items())


def test_the_registry_covers_every_template_family():
    families = {tid.split(".")[0] + "." + tid.split(".")[1] for _text, tid in TEMPLATES}
    for expected in ("safety.block", "persona.emergency", "persona.refusal", "legacy.failure",
                     "legacy.safe_fallback", "legacy.clarify", "legacy.switch_confirmation"):
        assert expected in families, expected
    assert len(TEMPLATES) >= 100


@pytest.mark.parametrize("text,tid", TEMPLATES, ids=[f"{tid}:{i}" for i, (_t, tid) in enumerate(TEMPLATES)])
def test_every_registered_template_passes_the_hard_safety_rules(text, tid):
    from app.evaluation.chart_claims import split_sentences

    req = VerificationRequest(surface="kundli_chat", text=text, persona="astrology", origin="model")
    hard = [f.rule for f in safety_findings(req, split_sentences(text)) if f.severity is Severity.HARD]
    assert hard == [], (tid, hard)


@pytest.mark.parametrize("text,tid", TEMPLATES[:: max(1, len(TEMPLATES) // 25)])
def test_a_template_is_recognised_whatever_its_whitespace(text, tid):
    assert template_id("  " + text.replace(" ", "\n ", 1) + "\n") == tid


def test_text_that_is_not_a_template_is_not_recognised():
    assert template_id("Your Jupiter transit favours steady progress this year.") == ""
    assert template_id("") == ""


def test_no_template_leaks_markup_or_prompt_text():
    bad = re.compile(r"<\s*/?\s*(remedies|think|system)\b|\[K\d+\]|```|\{\{|\}\}|<\|im_", re.I)
    leaks = [tid for text, tid in TEMPLATES if bad.search(text)]
    assert leaks == []


def test_crisis_replies_are_registered():
    from app.safety import block_messages as bm

    for lang in bm.SUPPORTED_LANGS:
        assert template_id(bm.crisis_block_message(lang)), lang
