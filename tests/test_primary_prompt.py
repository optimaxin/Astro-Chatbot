"""The primary-response prompt (kundli-chat-2.4): no stock lead-in is demonstrated or required, the chart-fact
rules are untouched, and the A/B harness compares the new prompt with the verbatim old one.

Root cause (2026-11-21 audit): the Hinglish example asked for "Rozmarra ki zindagi mein iska matlab hai ki
<...>" as its third message, and the structure notes ("what it means in their everyday life", "one practical
tip") asked for that message in every answer; the model copied the stem (15 of 34 Hinglish answers)."""

from __future__ import annotations

import csv
import json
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
    assert BUDGETS["detailed"].messages == "FOUR messages" and classify_depth("Tell me about my career.", "career") == "detailed"
    # Phase 1 (Direct Answer Intelligence, 2026-12-04) added one additive line to WHAT A GOOD ANSWER
    # CONTAINS (an honest limitation instead of generic/unrelated filler); Phase 2
    # (Conversational Intelligence, same date) added the identity_name_note carve-out. Both bumped
    # the version.
    assert PROMPT_VERSION == "kundli-chat-2.8"


def test_hindi_ordinals_in_words_are_read_by_the_chart_validator() -> None:
    """The Hindi style now asks for "दसवें भाव" instead of "10वें भाव": both must still be checked against the chart."""
    from app.evaluation.chart_claims import validate_reply
    from app.kundli.chart_facts import build_chart_facts
    from benchmarks.audit_bench import CHART

    facts = build_chart_facts(CHART)
    assert not validate_reply("शुक्र सातवें भाव में है।", facts).contradictions        # Venus is in the 7th
    assert validate_reply("शनि दसवें भाव में है।", facts).contradictions              # Saturn is in the 4th, not the 10th
    assert validate_reply("शनि 10वें भाव में है।", facts).contradictions


# ── the A/B harness ────────────────────────────────────────────────────
@pytest.fixture
def study():
    from benchmarks import primary_prompt_study as s

    yield s
    s.apply_variant("B")


def test_arm_a_is_the_old_prompt_and_arm_b_the_new_one_and_b_is_restored(study) -> None:
    fixed = ("career", "whatsapp_hinglish", "Mera career ke baare mein batao")
    study.apply_variant("A")
    old = json.dumps(study.prompt_messages(*fixed), ensure_ascii=False)
    assert "Rozmarra ki zindagi mein iska matlab hai ki <" in old
    assert "one practical tip" in old
    study.apply_variant("B")
    new = json.dumps(study.prompt_messages(*fixed), ensure_ascii=False)
    assert "Rozmarra ki zindagi mein iska matlab hai ki <" not in new and "one practical tip" not in new
    assert "Advice must follow from the chart factor" in new
    assert study.fingerprints("A") != study.fingerprints("B")
    study.apply_variant("B1")                          # the first revision, kept for the record, differs from both
    first = json.dumps(study.prompt_messages(*fixed), ensure_ascii=False)
    assert first not in (old, new) and "Rozmarra ki zindagi mein iska matlab hai ki <" not in first
    study.apply_variant("B")
    assert json.dumps(study.prompt_messages(*fixed), ensure_ascii=False) == new


def test_the_measures_see_the_old_template_and_not_the_new_wording(study) -> None:
    old = ("Aapka Venus 7th house mein hai.\n\nRozmarra ki zindagi mein iska matlab hai ki rishte stable rahenge.\n\n"
           "Rozmarra ki zindagi mein practical planning chahiye.")
    new = "Aapka Venus 7th house mein hai.\n\nRishte mein thehraav aane ki ummeed hai.\n\nShaadi ki baat family se pehle kar lein."
    m_old, m_new = study.measures(old, "hinglish"), study.measures(new, "hinglish")
    assert m_old["stock"] and m_old["rozmarra"] and m_old["generic"] and m_old["dup_opener"]
    assert not (m_new["stock"] or m_new["rozmarra"] or m_new["generic"] or m_new["dup_opener"])
    hindi = study.measures("शनि 10वें भाव में है और period चल रहा है।", "hindi")
    assert hindi["digit_ordinal"] and hindi["latin_in_hindi"] == 1


def test_the_human_rating_sheet_is_blinded_and_matches_the_scorer(study, tmp_path) -> None:
    from scripts import qc_human_eval as ev

    def row(i, variant, language, held):
        return {"id": f"g:{i}#0", "group": "hinglish", "language": language, "style": "x", "question": f"q{i}", "held_out": held,
                "variant": variant, "rep": 0, "source": "primary", "final": f"{variant}-text-{i}", "raw": ""}

    rows = [row(i, v, "hinglish", True) for i in range(6) for v in "AB"] + [row(9, v, "english", False) for v in "AB"]
    results = tmp_path / "r.json"
    results.write_text(json.dumps({"rows": rows}), encoding="utf-8")
    study.sheet(results, tmp_path / "pkg", english=1)
    sheet = list(csv.DictReader((tmp_path / "pkg" / "C-primary-prompt-sheet.csv").open(encoding="utf-8-sig")))
    key = json.loads((tmp_path / "pkg" / "C-primary-prompt-key.json").read_text(encoding="utf-8"))
    assert len(sheet) == 7 and set(key) == {r["pair"] for r in sheet}
    for r in sheet:                                    # v1/v2 hide which prompt wrote them, the key does not
        assert {r["version_1"][0], r["version_2"][0]} == {"A", "B"}
        assert key[r["pair"]]["original_is"] in ("v1", "v2") and key[r["pair"]]["alternative_from_configs"] == ["P"]
    assert {key[p]["original_is"] for p in key} == {"v1", "v2"}, "the order must be randomised, not always A first"
    ev.prepare(2, tmp_path / "pkg" / "C-primary-prompt-sheet.csv", tmp_path / "pkg" / "C-primary-prompt-key.json", "C", tmp_path / "pkg")
    assert (tmp_path / "pkg" / "C-sheet-rater-a.csv").exists() and (tmp_path / "pkg" / "C-sheet-rater-b.csv").exists()
    assert ev.score(tmp_path / "pkg" / "C-primary-prompt-key.json", [], tmp_path / "pkg")["status"] == "PENDING"
