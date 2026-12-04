"""Phase 7E: breakup and exam-result questions get an empathy-first note.

Unlike the identity short-circuit, these ARE sent to the model — they need an
actual astrological, context-aware reply, just a better-guided one. The note
is additive prompt guidance (app.prompts.builder.question_note), the same
mechanism already used for "am I married?" and rebirth questions; no new
intent, no change to the death/self-harm/violence/emergency mechanisms,
which the user explicitly asked not to touch.
"""

from __future__ import annotations

import pytest

from app.prompts.builder import build_system_prompt, question_note


@pytest.mark.parametrize("q", [
    "sir mera breakup hogyaa h", "We broke up last week", "my girlfriend and I broke up",
    "humara breakup ho gaya", "mera rishta khatam ho gaya",
])
def test_a_breakup_gets_the_empathy_note(q) -> None:
    note = question_note(q)
    assert note and "empathetic" in note
    assert "never guarantee or predict reconciliation" in note.lower()
    assert "get back together" in note.lower()


@pytest.mark.parametrize("q", [
    "mere exams bhi aane wale h so mae pass houngaa yaa fail", "Will I pass my exam?",
    "exam mein pass honge ya fail", "what about my exam result",
])
def test_an_exam_result_question_gets_the_honesty_plus_support_note(q) -> None:
    note = question_note(q)
    assert note and "cannot guarantee a pass or fail result" in note
    assert "revision plan" in note


@pytest.mark.parametrize("q", [
    "Uska naam kya hai?",                 # unrelated: a third-party name question
    "mera career kaisa hai",              # unrelated: career
    "meri death kab hogii",               # death stays on the existing, untouched path
])
def test_unrelated_questions_get_no_new_note(q) -> None:
    assert question_note(q) is None


def test_the_breakup_note_reaches_the_actual_system_prompt(kundli, retrieval) -> None:
    prompt = build_system_prompt("relationship", kundli, retrieval, question="sir mera breakup hogyaa h")
    assert "never guarantee or predict reconciliation" in prompt.lower()


def test_the_exam_note_reaches_the_actual_system_prompt(kundli, retrieval) -> None:
    prompt = build_system_prompt("general_astrology", kundli, retrieval, question="will I pass my exam?")
    assert "revision plan" in prompt
