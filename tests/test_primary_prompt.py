"""The primary-response prompt (kundli-chat-2.4): no stock lead-in is demonstrated or required, the chart-fact
rules are untouched,.

Root cause (2026-11-21 audit): the Hinglish example asked for "Rozmarra ki zindagi mein iska matlab hai ki
<...>" as its third message, and the structure notes ("what it means in their everyday life", "one practical
tip") asked for that message in every answer; the model copied the stem (15 of 34 Hinglish answers)."""

from __future__ import annotations

import re

import pytest

from app.prompts.answer_depth import BUDGETS, classify_depth, length_line, turn_length_note
from app.prompts.builder import BASE_SYSTEM_PROMPT, PROMPT_VERSION
from app.prompts.response_style import STYLES
from app.prompts.segments import SEGMENT_SHAPE_RULES

STOCK = re.compile(r"rozmarra|in everyday terms|practical (?:tip|step|suggestion)|this placement indicates|रोज़ की ज़िंदगी में", re.I)
CHART_RULES = ("USER KUNDLI", "never copy a placement", "Never promise an outcome", "Do not assume the user's gender")


def _example(style_id: str) -> str:
    return STYLES[style_id].instruction.split("WRITE LIKE THIS")[1].split("NOT LIKE THIS")[0]


@pytest.mark.parametrize("style_id", ["whatsapp_hinglish", "english", "hindi"])
def test_the_worked_example_demonstrates_no_stock_lead_in(style_id) -> None:
    assert not STOCK.search(_example(style_id)), "the example is what the model copies"


@pytest.mark.parametrize("style_id", ["whatsapp_hinglish", "english", "hindi"])
def test_each_style_forbids_the_stock_phrases_it_used_to_teach(style_id) -> None:
    text = STYLES[style_id].instruction
    assert STOCK.search(text), "the phrases are named so that the prohibition is explicit"
    for match in STOCK.finditer(text):
        before = text[max(0, match.start() - 260):match.start()].lower()
        assert re.search(r"never|no stock|stock phrases|stock lead", before), f"{match.group(0)!r} appears outside a prohibition"


@pytest.mark.parametrize("depth", ["simple", "normal", "detailed", "complex"])
def test_no_per_turn_note_asks_for_a_daily_life_message_or_a_practical_tip(depth) -> None:
    for text in (length_line(depth, "How is my career?"), turn_length_note(depth, "How is my career?")):
        assert not re.search(r"everyday life|daily life|practical (?:tip|step|suggestion)", text, re.I), text


def test_the_shape_rules_forbid_template_openings_generic_advice_and_meta_notes() -> None:
    assert re.search(r"No two messages open with the same words", SEGMENT_SHAPE_RULES)
    assert "stock lead-in" in SEGMENT_SHAPE_RULES and "generic advice" in SEGMENT_SHAPE_RULES
    assert re.search(r"notes about the\s+messages themselves", SEGMENT_SHAPE_RULES)
    assert "60% helpful human guidance, 40% meaningful astrology" in SEGMENT_SHAPE_RULES      # the product balance stays
    assert "generic advice" in BASE_SYSTEM_PROMPT.lower()


def test_the_chart_fact_rules_and_the_four_message_shape_are_unchanged() -> None:
    for style_id in STYLES:
        if style_id in ("whatsapp_hinglish", "english", "hindi"):
            text = STYLES[style_id].instruction
            assert "USER KUNDLI" in text and "never copy a placement from an example" in text
            assert len([p for p in _example(style_id).strip().split("\n\n") if p.strip()]) == 4
    for kept in ("The USER KUNDLI block is computed by the Kundli engine and is the ONLY source of chart facts",
                 "Anything not in the chart", "Never predict death, lifespan, or a medical diagnosis"):
        assert kept in BASE_SYSTEM_PROMPT
    assert BUDGETS["detailed"].messages == "FOUR messages" and classify_depth("How is my career?", "career") == "detailed"
    assert PROMPT_VERSION == "kundli-chat-2.4"
