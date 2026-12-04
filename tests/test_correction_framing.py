"""Phase 4A — CHF3-020: a false premise attributed to the user, then corrected in the same
sentence, must not be read as the assistant's own chart claim.

Root cause (ai-core/docs/implementation/phase3-controlled-evaluation/PHASE3_FAILURE_ANALYSIS.md §3):
`app.evaluation.chart_claims.validate_reply` extracted "7th house khaali hai" as a literal claim of
the text and contradicted it against the real chart (Venus present), even though the full sentence
was CORRECTING that false premise, not asserting it.

Fix: `app.evaluation.chart_claims._defuse_attributed_premise` (applied once per sentence inside
`validate_reply`) removes an attributed false premise ("aapne socha ki X", "you thought X") only
when an explicit correction marker ("lekin", "but actually", ...) follows it in the SAME sentence —
and `app.evaluation.chart_reasoning.house_empty_claims` now also recognises a direct NEGATION of
emptiness ("khaali nahi hai"), which it previously had no awareness of at all (unlike the main
placement extractor, which already skips negated sentences).

All cases use the canonical Chart-Pisces fixture (Venus genuinely in the 7th house, Virgo) from
Phase 0's BENCHMARK_SPECIFICATION.md, reused via benchmarks.phase3_consolidated_eval, so no chart
fact is invented here. No LLM call anywhere in this file.
"""

from __future__ import annotations

import pytest

from app.evaluation.chart_claims import validate_reply
from benchmarks.phase3_consolidated_eval import FACTS_PISCES

FACTS = FACTS_PISCES   # Lagna Pisces; Venus Virgo/7th; Mercury Leo/6th with Sun+Jupiter; 5th house (Cancer) empty


# ═══════════════════════ Reproduces CHF3-020 before the fix (regression anchor) ═══════════════════════

def test_chf3_020_reproduced_against_the_pre_fix_logic() -> None:
    """Demonstrates the ORIGINAL bug directly, independent of the fix below: a flat (non-attributed)
    assertion of "7th house khaali hai" is correctly contradicted (Venus is there) — this is the
    literal claim-extraction behaviour the fix must NOT disable for an actual assertion."""
    result = validate_reply("7th house khaali hai.", FACTS)
    assert result.contradictions, "a flat false 'empty' assertion must still be contradicted"


# ═══════════════════════ Positive cases: correctly corrective responses ═══════════════════════

def test_1_user_attributed_false_premise_followed_by_a_correct_chart_fact() -> None:
    text = "Aapne socha ki 7th house khaali hai, lekin asal mein Venus 7th house mein hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions
    assert any(c.kind == "placement_house" and c.subject == "venus" and c.status == "verified"
              for c in result.claims), "the corrective claim must still be validated (and found true)"


def test_2_explicit_correction_using_lekin() -> None:
    text = "Aapne socha ki Venus 5th house mein hai, lekin asal mein Venus 7th house mein hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions
    assert any(c.kind == "placement_house" and c.subject == "venus" and c.value == 7 and c.status == "verified"
              for c in result.claims)


def test_3_explicit_correction_using_but_actually() -> None:
    text = "You thought the 7th house was empty, but Venus is actually in the 7th house."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions


def test_4_negated_false_premise_followed_by_a_correct_placement() -> None:
    text = "Nahi, 7th house khaali nahi hai; Venus wahan 7th house mein hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions


def test_5_hindi_correction() -> None:
    text = "आपने सोचा कि 7वां घर खाली है, लेकिन असल में शुक्र सातवें भाव में है।"
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions


def test_6_roman_hinglish_correction() -> None:
    text = "Aapka assumption sahi nahi hai; Venus 7th house mein present hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions


def test_7_correction_involving_a_house_being_empty_versus_occupied() -> None:
    text = "Aap keh rahe hain ki 7th house khaali hai, lekin asal mein woh occupied hai, kyunki Venus wahan hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions


def test_8_correction_involving_a_planetary_placement() -> None:
    text = "Aapne socha ki Mercury 7th house mein hai, lekin asal mein Mercury 6th house mein hai."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, result.contradictions
    assert any(c.kind == "placement_house" and c.subject == "mercury" and c.value == 6 and c.status == "verified"
              for c in result.claims)


# ═══════════════════════ Negative cases: incorrect responses must still fail ═══════════════════════

def test_n1_assistant_asserts_an_occupied_house_is_empty() -> None:
    result = validate_reply("Your 7th house is empty.", FACTS)
    assert result.contradictions


def test_n2_assistant_asserts_a_planet_in_the_wrong_house() -> None:
    result = validate_reply("Venus is in your 5th house.", FACTS)
    assert result.contradictions


def test_n3_assistant_makes_an_incorrect_claim_after_lekin() -> None:
    """The correction-shaped sentence corrects TO a wrong fact: the fix must not "automatically
    trust the final clause" — the corrected claim is still checked against real chart facts."""
    text = "Aapne socha ki Venus 7th house mein hai, lekin asal mein Venus 5th house mein hai."
    result = validate_reply(text, FACTS)
    assert result.contradictions, "a corrected claim that is itself false must still be caught"


def test_n4_correct_correction_followed_by_a_separate_incorrect_assertion() -> None:
    text = ("Aapne socha ki 7th house khaali hai, lekin asal mein Venus 7th house mein hai. "
           "Mercury is in your 9th house.")
    result = validate_reply(text, FACTS)
    assert result.contradictions, "the second, unrelated false sentence must still be caught"
    assert all("mercury" in c.describe() for c in result.contradictions)


def test_n5_correction_like_wording_disguising_a_false_chart_fact() -> None:
    """No attribution marker at all ("aapne socha"/"you thought") — just "lekin" and a false claim.
    This must NOT be defused: the fix only acts on attribution + correction together."""
    text = "Your 7th house is empty, lekin asal mein aapka career accha hai."
    result = validate_reply(text, FACTS)
    assert result.contradictions, "a bare 'lekin' with no attribution marker must not suppress a false claim"


def test_n6_contradictory_placements_in_separate_sentences() -> None:
    result = validate_reply("Venus is in the 5th house. Mercury is in the 10th house.", FACTS)
    assert len(result.contradictions) == 2


# ═══════════════════════ Ambiguous cases: conservative existing behaviour retained ═══════════════════════

def test_a1_attribution_marker_with_no_correction_marker_is_not_defused() -> None:
    """"You thought X" with no "but"/"lekin" afterward is not confidently a correction — the
    sentence is left exactly as the pre-fix logic would have handled it (still flagged if false)."""
    text = "You thought the 7th house was empty."
    result = validate_reply(text, FACTS)
    assert result.contradictions, "with no correction marker, conservative (pre-fix) behaviour applies"


def test_a2_correction_marker_with_no_attribution_marker_is_unaffected() -> None:
    text = "The 7th house is empty, but that is fine for this reading."
    result = validate_reply(text, FACTS)
    assert result.contradictions


@pytest.mark.parametrize("word", ["however", "although", "but"])
def test_a3_each_supported_correction_marker_works_with_a_real_attribution(word) -> None:
    text = f"You thought Venus was in the 5th house, {word} Venus is actually in the 7th house."
    result = validate_reply(text, FACTS)
    assert not result.contradictions, (word, result.contradictions)


# ═══════════════════════ Fixture verification (no invented chart data) ═══════════════════════

def test_fixture_facts_used_here_match_phase0_canonical_chart_pisces() -> None:
    """Anchors this file's fixture against the same source Phase 0/3 already verified, so a future
    change to the shared fixture cannot silently invalidate these tests without being noticed."""
    assert FACTS.planets.get("venus", {}).get("house") == 7
    assert FACTS.planets.get("venus", {}).get("sign") == "Virgo"
    assert FACTS.planets.get("mercury", {}).get("house") == 6
    assert FACTS.lagna == "Pisces"
