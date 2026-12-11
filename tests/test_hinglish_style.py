"""Hinglish quality evaluation (audit follow-up 2026-11-20).

Covers natural grammar, English-sentence leakage, wrong gender / pronoun references,
repeated generic advice, repetitive planet explanations and unnatural constructions.
The checks are measure-only (app/evaluation/hinglish_style.py): none returns changed
text, so a language score can never be improved by touching a chart fact.

The last section evaluates REAL replies from the live models, collected by
`python -m benchmarks.collect_hinglish_samples` into tests/data/hinglish_generated.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.evaluation.hinglish_grammar import detect
from app.evaluation.hinglish_style import (assess, repeated_generic_advice, repeated_openers,
                                           repeated_planet_explanations, unnatural_constructions,
                                           user_gender_assumptions)
from app.prompts.language import has_english_sentence

NATURAL = [
    "Aapka Lagna Pisces hai aur 10th house Sagittarius, uska lord Jupiter 6th house mein baitha hai.",
    "Aapki Mercury Mahadasha chal rahi hai, jo 2038 tak rahegi.",
    "Dhairya rakhein, sahi samay par achchhe natije milenge.",
    "Shaadi ke liye 2027 achha rahega aur aapke life partner se achhi samajh banegi.",
    "Aapko apne kharch par dhyan dena chahiye, isse savings badhengi.",
]


def _categories(text: str, previous=(), language="hinglish") -> set[str]:
    return set(assess(text, language, previous).counts)


# ── natural Hinglish grammar ──────────────────────────────────────────
@pytest.mark.parametrize("text", NATURAL)
def test_natural_hinglish_raises_no_finding(text) -> None:
    assert assess(text).clean, assess(text).findings


@pytest.mark.parametrize("text,category", [
    ("Aapka Lagna Pisces hain.", "grammar:agreement"),
    ("Relationship mein samasya aa sakta hai.", "grammar:agreement"),
    ("Abhi aap Venus Antardash mein Mercury Mahadash chal rahe hain.", "grammar:spelling"),
    ("Aap ka kundli bahut interesting hai!", "grammar:agreement"),
])
def test_grammar_slips_are_reported_by_the_assessment(text, category) -> None:
    assert category in _categories(text)


def test_the_neutral_life_partner_is_not_a_possessive_error() -> None:
    """Found on real replies: the feminine noun 'life' made 'aapke life partner' look wrong."""
    assert not detect("Aapke life partner se achhi samajh banegi.", "hinglish")


# ── English sentence leakage ──────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "Aapka Venus 7th house mein hai. This indicates that your partner will be caring and loving towards you always.",
    "Mars is placed in the tenth house which gives you strong leadership and courage in your professional life.",
])
def test_an_english_sentence_inside_hinglish_is_leakage(text) -> None:
    assert "english_leak" in _categories(text)


@pytest.mark.parametrize("text", NATURAL + ["Rozmarra ki zindagi mein aapko role aur zimmedari mil sakti hai."])
def test_a_short_all_hindi_sentence_is_not_english(text) -> None:
    """Regression: 'Dhairya rakhein, sahi samay par achchhe natije milenge.' was called English."""
    assert not has_english_sentence(text)


# ── wrong gender and pronoun references ───────────────────────────────
@pytest.mark.parametrize("text", [
    "Aap bahut thaki hui hain aur aap akeli hain.",
    "Aap khush rahengi agar aap thoda sabr karengi.",
    "Aap ek ladki hain jo bahut mehnat karti hain.",
    "Aapke pati ka swabhav shaant hoga.",
    "Aapki patni aapka saath degi.",
    "Beta, aapki dasha achhi hai.",
    "Aapka partner caring hoga, he will support you.",
    "Aapki shaadi mein her family ka bada role hoga.",
    # Regression (2026-12-01, live Claude Haiku humanizer output): the real sentence has 67
    # characters between "aap" and "chahengi" — a 40-char proximity cap on the regex missed this
    # entirely, and the gendered closing question shipped unflagged.
    "Kya aap partner ki nature ya shaadi ki timing ke baare mein bhi jaanna chahengi?",
])
def test_an_assumed_gender_is_reported(text) -> None:
    assert user_gender_assumptions(text), text


@pytest.mark.parametrize("text", [
    "Aap kar sakte hain, aur aapke life partner se achhi samajh banegi.",
    "Aapki shaadi ke yog 2027 mein hain aur aapka jeevansathi samajhdaar hoga.",
    "Aap apni baat saaf rakhein, isse rishte mein vishwas badhega.",
    "Aapki Venus dasha chal rahi hai aur rishton ke liye achhi hai.",
])
def test_gender_neutral_phrasing_is_not_flagged(text) -> None:
    assert not user_gender_assumptions(text), text


def test_an_english_reply_is_not_checked_for_hinglish_pronouns() -> None:
    assert not user_gender_assumptions("She will support you and he will help.", language="english")


# ── repeated generic advice ───────────────────────────────────────────
def test_the_same_advice_twice_in_a_reply_is_reported() -> None:
    text = ("Dhairya rakhein aur positive rahein, sab theek hoga. Aapko sabr rakhna hai aur positive rahein aur dhairya "
            "rakhein, sab achha hoga.")
    assert [f.category for f in repeated_generic_advice(text)] == ["generic_advice"]


def test_advice_reworded_from_an_earlier_reply_is_reported() -> None:
    earlier = ["Partner ke saath saaf baat-karein, emotions share karein, aur koi bhi confusion samjhane ke liye time lein."]
    text = "Rishte mein saaf baat-karein, emotions share karein, aur koi bhi confusion samjhane ke liye dhyan rakhein."
    assert repeated_generic_advice(text, earlier)


def test_different_advice_and_chart_statements_are_not_repeats() -> None:
    earlier = ["Dhairya rakhein aur positive rahein, sab theek hoga."]
    text = "Apne kharch ka budget banayein aur savings ke liye alag khata kholein. Jupiter 6th house mein hai."
    assert not repeated_generic_advice(text, earlier)
    chart = "Aapka Jupiter 6th house mein hai, isliye mehnat karein."      # a chart fact makes it an answer, not boilerplate
    assert not repeated_generic_advice(chart, [chart])


def test_a_templated_opener_repeated_across_replies_is_reported() -> None:
    earlier = ["Rozmarra ki zindagi mein iska matlab hai ki aapko role mil sakta hai."]
    assert repeated_openers("Rozmarra ki zindagi mein iska matlab hai ki kharcha badh sakta hai.", earlier)
    assert not repeated_openers("Aapko budget banana chahiye.", earlier)


# ── repetitive planetary explanations ─────────────────────────────────
def test_the_same_placement_explained_twice_in_one_reply() -> None:
    text = ("Aapke 7th house ka lord Mercury 6th house mein baitha hai, jo samjh-samajh dikhata hai. Partner polite hoga. "
            "7th house ka lord Mercury 6th mein baithna dikhata hai ki baat-chit mein samasya aa sakti hai.")
    assert any(f.category == "repeated_explanation" for f in repeated_planet_explanations(text))


def test_a_placement_restated_from_an_earlier_reply() -> None:
    earlier = ["Jupiter 6th house mein baitha hai, jo aapko kaam karna sikhata hai."]
    assert repeated_planet_explanations("Jupiter 6th house mein baitha hai, jo aapko kaam karna sikhata hai.", earlier)


def test_different_planets_or_a_new_angle_are_not_repetition() -> None:
    text = "Jupiter 6th house mein hai. Mars 2nd house mein hai. Venus Virgo mein hai."
    assert not repeated_planet_explanations(text)
    earlier = ["Jupiter 6th house mein baitha hai, jo aapko kaam karna sikhata hai."]
    assert not repeated_planet_explanations("Jupiter 6th house mein hai, to naukri mein badlav 2026 ke baad dikhega.",
                                            earlier)


# ── unnatural construction ────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "Aap hai hai khush.",
    "Yeh kaam ke dwara hoga.",
    "Aapka career strong is aur paisa aayega.",
    "Aapka career will be good aur paisa aayega.",
    "Aapka career is strong aur paisa aayega.",
    "Aapki aur aur achhi tarah se judge karein.",
    "Aapko " + "kaam " * 40 + "karna hai.",
])
def test_word_for_word_english_constructions_are_reported(text) -> None:
    assert unnatural_constructions(text), text


@pytest.mark.parametrize("text", [
    "Is period mein relationship ko formal commitment ki taraf le jaane par focus rakhein.",     # audit 2026-11-22 false positive
    "Is samay aapki Mercury Mahadasha chal rahi hai.",
    "Aap ke is dauraan kharcha kam rakhein.",
    "Mercury is baat ka sanket hai ki kaam mein deri ho sakti hai.",
    "Venus Antardasha mein aur is placement se partnership strong hoti hai.",
])
def test_hindi_is_meaning_this_is_not_an_english_verb(text) -> None:
    """"is" is the Hindi demonstrative in these sentences, not the English verb."""
    assert not unnatural_constructions(text), text


@pytest.mark.parametrize("text", NATURAL + ["Bahut bahut dhanyavaad, aap kabhi kabhi mil sakte hain.",
                                            "Dheere dheere aapki aamdani badhegi."])
def test_natural_repetition_of_words_is_not_flagged(text) -> None:
    assert not unnatural_constructions(text), text


# ── chart facts are never touched ─────────────────────────────────────
def test_the_checks_only_measure() -> None:
    text = "Aapka Lagna Pisces hai. Jupiter 6th house mein hai. Mahadasha 2021 se 2038 tak hai. He is kind."
    before = text
    report = assess(text, "hinglish", ["Jupiter 6th house mein hai."])
    assert text == before and report.findings
    assert all(isinstance(f.span, str) and isinstance(f.hint, str) for f in report.findings)   # findings, never a rewrite


# ── real generated replies ────────────────────────────────────────────
SAMPLES = json.loads((Path(__file__).parent / "data" / "hinglish_generated.json").read_text(encoding="utf-8"))
# What the checks find on the replies the live models actually produced. A reply that
# gains a category is a regression in the model or the pipeline; one that loses a known
# category means a check got weaker.
# "stilted": the five real replies that open with "Rozmarra ki zindagi mein ..." / "Rozmarra ke liye"
# (five-stage brief 2026-11-29: textbook Hindi inside Hinglish is a defect the Humanizer is given).
KNOWN_FINDINGS = {
    ("career", 0): {"stilted"},
    ("career", 1): {"repeated_opener", "stilted"},
    ("career", 2): {"stilted"},
    ("career", 3): {"unnatural", "repeated_opener", "stilted"},
    ("basics", 0): {"stilted"},
    ("marriage", 0): {"repeated_explanation"},
    ("marriage", 1): {"repeated_explanation"},
    ("marriage", 2): {"generic_advice"},
    ("basics", 1): {"repeated_explanation"},
}


def test_the_real_sample_set_is_the_expected_size() -> None:
    assert len(SAMPLES) == 13 and {s["conversation"] for s in SAMPLES} == {"career", "marriage", "health", "basics"}
    assert all(s["source"] in ("primary", "fallback") for s in SAMPLES), "samples must be real model replies"


@pytest.mark.parametrize("sample", SAMPLES, ids=[f"{s['conversation']}-{s['turn']}" for s in SAMPLES])
def test_the_findings_on_a_real_reply_are_the_known_ones(sample) -> None:
    found = _categories(sample["reply"], sample["earlier_replies"])
    assert found == KNOWN_FINDINGS.get((sample["conversation"], sample["turn"]), set()), sample["reply"]


def test_no_real_reply_assumes_a_gender_or_leaks_english() -> None:
    assert not [s for s in SAMPLES if _categories(s["reply"], s["earlier_replies"]) & {"user_gender", "english_leak"}]
