"""Chart identity (audit 2026-11-20): no partner-initial predictions, no claims
about another person's chart or feelings, a clear answer to "whose chart is this",
and no re-explaining of placements already covered."""

from __future__ import annotations

import pytest

from app.evaluation.identity import (
    apply_identity_guards, explained_note, identity_notes, strip_identity_claims,
)
from app.memory.redis_memory import Message


def _msg(role: str, text: str) -> Message:
    return Message(role=role, content=text, timestamp=0.0)


@pytest.mark.parametrize("reply,question", [
    ("Aapke partner ka naam R ya S se shuru ho sakta hai. Venus 7th house mein hai.", "mere partner ka naam kya hoga?"),
    ("Your future partner's name may start with the letter 'S'. Venus is in the 7th house.", "what is my wife's name?"),
    ("Aapke jeevansathi ke naam ka pehla akshar 'A' ho sakta hai. Venus 7th house mein hai.",
     "shaadi kab hogi, partner ka naam?"),
])
def test_partner_initials_are_removed_and_replaced_by_an_honest_line(reply, question) -> None:
    fixed, removed = strip_identity_claims(reply, question, set())
    assert removed == ["initials"] and "Venus" in fixed
    for letter in ("R ya S", "letter 'S'", "'A'"):
        assert letter not in fixed


@pytest.mark.parametrize("reply,question,others", [
    ("Priya's Venus is in Libra, so she loves you deeply. Your Venus is in Taurus.", "does Priya love me?", {"Priya"}),
    ("Her chart shows strong feelings for you. Your 7th house is Libra.", "what does she feel?", set()),
    ("Uski kundli mein Mangal hai. Aapka Venus Taurus mein hai.", "uske mann mein kya hai?", set()),
])
def test_claims_about_another_persons_chart_are_removed(reply, question, others) -> None:
    fixed, removed = strip_identity_claims(reply, question, others)
    assert removed == ["third_party"]
    assert "Your" in fixed or "Aapka" in fixed


@pytest.mark.parametrize("reply,question", [
    ("Your Venus is in the 7th house. This is good for marriage.", "when will I marry?"),
    ("Venus in Taurus favours a steady partner. Your name starts with A.", "whose chart is this?"),
    ("Your 7th house lord Venus supports love marriage.", "partner kaisa hoga?"),
])
def test_ordinary_replies_are_untouched(reply, question) -> None:
    assert strip_identity_claims(reply, question, set()) == (reply, [])


def test_the_guard_prepends_the_honest_line_in_the_reply_language() -> None:
    state = {"question": "partner ka naam kya hoga?", "response_style": "whatsapp_hinglish", "history": [],
             "kundli": None}
    out = apply_identity_guards(state, {"response": "Naam R se shuru hoga. Venus 7th house mein hai."})
    assert out["response"].startswith("Kundli se kisi partner ka naam")
    assert out["validation"]["identity_claims_removed"] == ["initials"]


def test_notes_name_the_chart_owner_and_the_limits(kundli) -> None:
    notes = identity_notes("whose chart is this?", kundli, [])
    assert any(n.startswith("ACTIVE CHART") for n in notes)
    assert any("whose chart" in n for n in notes)
    notes = identity_notes("mere partner ka naam kya hoga?", kundli, [])
    assert any("NOT reveal anyone's name" in n for n in notes)
    notes = identity_notes("Does Priya really love me?", kundli, [])
    assert any("Priya" in n and "do NOT have their chart" in n for n in notes)


def test_ordinary_questions_get_only_the_active_chart_note(kundli) -> None:
    notes = identity_notes("Will Saturn kill my career?", kundli, [])
    assert len(notes) == 1 and notes[0].startswith("ACTIVE CHART")


def test_no_notes_without_a_chart(empty_kundli) -> None:
    assert identity_notes("whose chart is this?", empty_kundli, []) == []


def test_already_explained_placements_are_listed_for_the_next_turn() -> None:
    history = [_msg("user", "career?"), _msg("assistant", "Saturn is in the 10th house, Venus in 7th house.")]
    note = explained_note(history)
    assert note and "Saturn in house 10" in note and "Venus in house 7" in note
    assert explained_note([]) is None and explained_note([_msg("assistant", "Hello!")]) is None


# ── Hinglish: a Hindi-grammar bubble may not carry a full English sentence ──
@pytest.mark.parametrize("text,ok", [
    ("Aapka Venus 7th house mein hai. This indicates that your partner will be caring and supportive.", False),
    ("Aapka Venus 7th house mein hai, jo shaadi ke liye achha hai. This is a very good placement for partnership.",
     False),
    ("Saturn 10th house mein hai, isliye career mein dheere dheere growth hogi.", True),
    ("Venus Antardasha June 2024 se April 2027 tak chalegi.", True),
    ("Aapki Kundli mein Mars 7th house mein hai. Isse thodi tension ho sakti hai.", True),
])
def test_hinglish_bubbles_are_judged_sentence_by_sentence(text, ok) -> None:
    from app.nodes.validate import _segment_language_ok

    assert _segment_language_ok("whatsapp_hinglish", text) is ok


def test_a_reply_about_another_person_must_say_it_has_no_chart_for_them() -> None:
    state = {"question": "Priya ke pati ka swabhav kaisa hai uski kundli se?", "response_style": "whatsapp_hinglish",
             "history": [], "kundli": None}
    blurred = "Priya ke pati ka swabhav traditionally 7th house se hota hai. Aapke chart mein 7th house Virgo hai."
    out = apply_identity_guards(state, {"response": blurred})
    assert out["response"].startswith("Mere paas sirf aapki Kundli hai")
    already = "Mere paas sirf aapki Kundli hai, isliye main Priya ki Kundli nahi padh sakta. " + blurred
    assert apply_identity_guards(state, {"response": already})["response"] == already
    plain = {"question": "Meri shaadi kab hogi?", "response_style": "whatsapp_hinglish", "history": [], "kundli": None}
    assert apply_identity_guards(plain, {"response": blurred})["response"] == blurred
