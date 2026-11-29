"""Reasoning claims are validated against the immutable chart, not just placements (2026-11-29 remediation).

Every failure found in the manual review of 24 live replies has a test here, in the language it happened in, plus the
mathematics behind the checks (aspects, dignity, lordship) proved against an independent recomputation. All tests are
deterministic and offline (no model call, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.evaluation.chart_claims import validate_reply
from app.evaluation.rewrite_guard import compare_rewrite
from app.kundli.chart_facts import GRAHAS, SIGN_LORDS, SIGNS, build_chart_facts, render_prompt_block
from app.kundli.chart_rules import (
    DEBILITATION,
    EXALTATION,
    OWN_SIGNS,
    decision_stance,
    dignities,
    dignity,
    foreign_indicators,
    house_strength_evidence,
)
from app.kundli.kundli_service import KundliContext
from app.prompts.chart_stance import stance_note, topic_of

NEW_KINDS = ("influence_target", "aspect_pair", "strength", "foreign_prediction", "causal_link", "dasha_transition",
             "house_occupancy")
ANTARDASHAS = [
    ("mercury", "2021-01-10", "2023-06-07"), ("ketu", "2023-06-07", "2024-06-03"),
    ("venus", "2024-06-03", "2027-04-03"), ("sun", "2027-04-03", "2028-02-09"),
    ("moon", "2028-02-09", "2029-07-09"), ("mars", "2029-07-09", "2030-07-06"),
    ("rahu", "2030-07-06", "2033-01-24"), ("jupiter", "2033-01-24", "2035-04-30"),
    ("saturn", "2035-04-30", "2038-01-10"),
]


def _planet(pid, rashi, house):
    return {"id": pid, "rashi": rashi, "house": house, "degreeInSign": 10.0, "nakshatra": "Magha",
            "nakshatraPada": 1, "retrograde": False}


def _chart(saturn=("Gemini", 4)) -> KundliContext:
    return KundliContext(
        user_id="reasoning-test", source="test", available=True, birth={"date": "2001-03-02", "time": "06:10"},
        ascendant={"rashi": "Pisces", "degreeInSign": 12.0},
        planets=[_planet("sun", "Leo", 6), _planet("moon", "Pisces", 1), _planet("mars", "Aries", 2),
                 _planet("mercury", "Leo", 6), _planet("jupiter", "Leo", 6), _planet("venus", "Virgo", 7),
                 _planet("saturn", *saturn), _planet("rahu", "Taurus", 3), _planet("ketu", "Scorpio", 9)],
        current_mahadasha={"lord": "mercury", "startsAt": "2021-01-10", "endsAt": "2038-01-10",
                           "antardashas": [{"lord": l, "startsAt": s, "endsAt": e} for l, s, e in ANTARDASHAS]})


@pytest.fixture(scope="module")
def chart():
    return _chart()


@pytest.fixture(scope="module")
def facts(chart):
    return build_chart_facts(chart)


@pytest.fixture(scope="module")
def facts_abroad():
    """The same chart with Saturn (the 12th lord) in Aquarius = the 12th house: a stronger foreign indicator."""
    return build_chart_facts(_chart(saturn=("Aquarius", 12)))


@pytest.fixture(scope="module")
def facts_none():
    """Saturn (the 12th lord) in Libra = the 8th house: the chart has NO accepted foreign-settlement indicator."""
    return build_chart_facts(_chart(saturn=("Libra", 8)))


def _bad(text, facts):
    return [c for c in validate_reply(text, facts).claims if c.status in ("contradicted", "unsupported")]


def _new(text, facts):
    return [c for c in validate_reply(text, facts).claims if c.kind in NEW_KINDS]


# ── the mathematics ──────────────────────────────────────────────────────────
def test_dignity_tables_agree_with_the_classical_signs() -> None:
    assert EXALTATION == {"sun": "Aries", "moon": "Taurus", "mars": "Capricorn", "mercury": "Virgo",
                          "jupiter": "Cancer", "venus": "Pisces", "saturn": "Libra"}
    for graha, sign in EXALTATION.items():
        opposite = SIGNS[(SIGNS.index(sign) + 6) % 12]
        assert DEBILITATION[graha] == opposite, graha                        # debilitation is the opposite sign
        assert dignity(graha, sign) == "exalted" and dignity(graha, opposite) == "debilitated"
        assert all(SIGN_LORDS[own] == graha for own in OWN_SIGNS[graha]), graha   # own signs are the signs it rules
    assert dignity("rahu", "Taurus") is None and dignity("sun", None) is None


def test_the_benchmark_chart_has_exactly_these_dignities(facts) -> None:
    assert dignities(facts) == {"sun": "own", "mars": "own", "venus": "debilitated"}


def _expected_aspects(home: int, offsets: tuple[int, ...]) -> set[int]:
    return {((home - 1 + o - 1) % 12) + 1 for o in offsets}


@pytest.mark.parametrize("graha,offsets", [("sun", (7,)), ("moon", (7,)), ("mars", (4, 7, 8)), ("mercury", (7,)),
                                           ("jupiter", (5, 7, 9)), ("venus", (7,)), ("saturn", (3, 7, 10))])
def test_every_aspect_sentence_is_judged_by_arithmetic(facts, graha, offsets) -> None:
    """For each graha and each of the 12 houses, "<graha> aspects your Nth house" is verified exactly when N is in the
    independently computed Parashari set, and contradicted otherwise."""
    home = facts.house_of(graha)
    want = _expected_aspects(home, offsets)
    for n in range(1, 13):
        ordinal = f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"
        claims = [c for c in validate_reply(f"{graha.capitalize()} aspects your {ordinal} house.", facts).claims
                  if c.kind == "aspect"]
        assert claims, (graha, n)
        assert (claims[0].status == "verified") == (n in want), (graha, n, claims[0].status)


def test_every_lordship_sentence_is_judged_by_the_sign_table(facts) -> None:
    for n in range(1, 13):
        lord = facts.lord_of_house(n)
        ordinal = f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"
        ok = [c for c in validate_reply(f"{lord.capitalize()} is the lord of your {ordinal} house.", facts).claims
              if c.kind == "lordship"]
        assert ok and ok[0].status == "verified", n
        wrong = next(g for g in GRAHAS[:7] if g != lord)
        bad = [c for c in validate_reply(f"{wrong.capitalize()} is the lord of your {ordinal} house.", facts).claims
               if c.kind == "lordship"]
        assert bad and bad[0].status == "contradicted", (n, wrong)


def test_house_strength_evidence_is_dignity_only(facts) -> None:
    assert house_strength_evidence(facts, 7)[0] == -1                    # debilitated Venus sits there
    assert house_strength_evidence(facts, 2)[0] == 1                     # Mars (own, Aries) occupies AND rules it: counted once
    assert house_strength_evidence(facts, 11)[0] == 0                    # empty, lord Saturn in a neutral sign
    assert house_strength_evidence(build_chart_facts(KundliContext.unavailable("x", "t", "none")), 7) is None


# ── the failures found in the 24-reply manual review ─────────────────────────
INFLUENCE_AND_ASPECT = [
    # a stated direction the arithmetic refutes: contradicted
    ("शनि का चौथे भाव से सातवें भाव पर प्रभाव देरी दिखाता है।", "influence_target", "contradicted"),     # hi: from the 4th it does not reach the 7th
    ("Saturn's influence from the 4th house on the 7th house delays marriage.", "influence_target", "contradicted"),   # en
    ("Your chart shows strong attraction with Venus in your seventh house, but the Moon and Mars aspect create tension.",
     "aspect_pair", "contradicted"),                                  # en: Moon and Mars do not aspect each other
    ("Saturn aspects your Moon and Venus.", "aspect_pair", "contradicted"),   # Saturn reaches the Moon (1st), not Venus (7th)
    # a vague "influence" with no link by occupancy, aspect or lordship: not called false, but unsupported
    ("Shani ka 7th house par asar shaadi ki gati dheemi karta hai.", "influence_target", "unsupported"),     # hl
    ("Saturn influences your 7th house.", "influence_target", "unsupported"),
]


@pytest.mark.parametrize("text,kind,status", INFLUENCE_AND_ASPECT)
def test_an_invented_aspect_or_influence_is_contradicted_or_unsupported(facts, text, kind, status) -> None:
    assert [c.status for c in _new(text, facts) if c.kind == kind] == [status], text


@pytest.mark.parametrize("text", [
    "Saturn aspects your 10th house.",
    "Shani aapke 10th house par drishti daal raha hai.",
    "Saturn in your 4th house affects your peace of mind and home.",
    "Your Moon aspects your 7th house, where Venus sits.",
    "The Moon aspects Venus.",
    "Saturn aspects your Moon.",
])
def test_a_real_aspect_or_influence_is_verified(facts, text) -> None:
    assert not [c for c in _bad(text, facts) if c.kind in NEW_KINDS], text


STRENGTH = [
    ("Haan, business ke chances hain kyunki aapka 7th house strong hai aur Venus usme baitha hai.", "contradicted"),
    ("आपकी कुंडली में सातवां भाव मजबूत है।", "contradicted"),
    ("Your 7th house is strong.", "contradicted"),
    ("Your 7th house is weak.", "verified"),
    ("Venus is strong in your chart.", "contradicted"),
    ("Your Sun is strong in Leo.", "verified"),
    ("Your income may not accumulate because your chart shows a strong 11th house of gains.", "unsupported"),
    ("Your 6th house is strongly occupied by the Sun, Mercury and Jupiter.", "verified"),
    ("Your 11th house is strongly occupied.", "unsupported"),
]


@pytest.mark.parametrize("text,status", STRENGTH)
def test_house_and_planet_strength_claims_need_dignity_evidence(facts, text, status) -> None:
    got = [c.status for c in _new(text, facts) if c.kind == "strength"]
    assert got == [status], (text, got)


@pytest.mark.parametrize("text", [
    "Your chart shows strong attraction with Venus in your seventh house.",
    "Venus in the 7th house strongly supports marriage itself.",
    "You have strong recovery ability.",
    "Venus is debilitated in Virgo in your 7th house.",
])
def test_strength_words_that_do_not_describe_a_house_or_planet_are_not_claims(facts, text) -> None:
    assert not [c for c in _new(text, facts) if c.kind == "strength"], text


FOREIGN_BAD = [
    "Your chart points toward foreign settlement as a real possibility.",
    "Haan videsh mein settle hone ke chances hain.",
    "विदेश में बसने की संभावना कुंडली में दिखती है।",
    "There is a good chance you will settle abroad.",
]


@pytest.mark.parametrize("text", FOREIGN_BAD)
def test_a_foreign_settlement_prediction_without_an_indicator_is_contradicted(facts_none, text) -> None:
    assert [c.status for c in _new(text, facts_none) if c.kind == "foreign_prediction"] == ["contradicted"], text
    assert foreign_indicators(facts_none) == []


@pytest.mark.parametrize("text", FOREIGN_BAD)
def test_with_only_the_12th_lord_in_the_4th_a_bare_prediction_is_unsupported_until_it_names_the_factor(facts, text) -> None:
    """The review chart: the 12th lord Saturn is in the 4th. That is an accepted indicator, so the prediction is not
    false, but a reply that names no factor still gives the user nothing to check."""
    assert [i.label for i in foreign_indicators(facts)] == ["the 12th lord Saturn is in the 4th house"]
    assert [c.status for c in _new(text, facts) if c.kind == "foreign_prediction"] == ["unsupported"], text


@pytest.mark.parametrize("text", [
    "It's possible, but your chart doesn't show a clear sign of settling abroad.",
    "आपकी कुंडली में विदेश बसने का कोई स्पष्ट संकेत नहीं दिखता।",
    "The 12th house is the house of foreign lands.",
    "Think carefully before deciding about settling abroad.",
])
def test_honest_or_doctrinal_foreign_sentences_are_not_predictions(facts, text) -> None:
    assert not [c for c in _new(text, facts) if c.kind == "foreign_prediction"], text


def test_with_a_named_indicator_a_prediction_is_verified(facts) -> None:
    text = "Your 12th lord Saturn sits in the 4th house, so settling abroad is possible but not certain."
    assert [c.status for c in _new(text, facts) if c.kind == "foreign_prediction"] == ["verified"]


def test_with_an_indicator_a_prediction_must_name_the_factor(facts_abroad) -> None:
    labels = [i.label for i in foreign_indicators(facts_abroad)]
    assert "the 12th lord Saturn is in the 12th house" in labels and "Saturn is in the 12th house (foreign lands)" in labels
    bare = _new("Your chart points toward foreign settlement as a real possibility.", facts_abroad)
    assert [c.status for c in bare if c.kind == "foreign_prediction"] == ["unsupported"]
    cited = _new("Your 12th lord Saturn sits in the 12th house, so settling abroad is possible.", facts_abroad)
    assert [c.status for c in cited if c.kind == "foreign_prediction"] == ["verified"]


CAUSAL_BAD = [
    "Shaadi mein deri ho sakti hai kyunki Rahu aapke 3rd house mein hai.",
    "Your marriage may be delayed because your Sun sits in the 6th house.",
]


@pytest.mark.parametrize("text", CAUSAL_BAD)
def test_a_conclusion_drawn_from_unrelated_factors_is_unsupported(facts, text) -> None:
    assert [c.status for c in _new(text, facts) if c.kind == "causal_link"] == ["unsupported"], text


@pytest.mark.parametrize("text", [
    "शादी में देरी इसलिए है क्योंकि सातवें भाव का स्वामी बुध छठे भाव में है।",
    "Your career looks steady because Jupiter, your 10th lord, sits in the 6th house of service.",
    "Paise bachna mushkil hai kyunki 11th house khali hai aur 2nd house ka lord Mangal 2nd mein hi baitha hai.",
])
def test_a_conclusion_drawn_from_related_factors_is_accepted(facts, text) -> None:
    assert [c.status for c in _new(text, facts) if c.kind == "causal_link"] == ["verified"], text


@pytest.mark.parametrize("text,status", [
    ("आपकी अंतर्दशा अप्रैल 2027 में बुध से सूर्य में बदलेगी।", "contradicted"),
    ("Your Antardasha changes from Mercury to Sun in April 2027.", "contradicted"),
    ("आपकी अंतर्दशा अप्रैल 2027 में शुक्र से सूर्य में बदलेगी।", "verified"),
    ("Aapki antardasha Shukra se Surya mein April 2027 mein badlegi.", "verified"),
])
def test_the_antardasha_from_lord_must_be_the_running_one(facts, text, status) -> None:
    assert [c.status for c in _new(text, facts) if c.kind == "dasha_transition"] == [status], text


@pytest.mark.parametrize("text,status", [
    ("Your Ascendant lord Jupiter is in the sixth house of health, along with Saturn and Mercury.", "contradicted"),
    ("Jupiter ke saath Mercury aur Saturn 6th house mein hain.", "contradicted"),
    ("Your Ascendant lord Jupiter is in the sixth house of health, along with the Sun and Mercury.", "verified"),
    ("Jupiter sits in your 6th house with Mercury and the Sun.", "verified"),
])
def test_a_graha_named_with_another_in_a_house_is_placed_in_that_house(facts, text, status) -> None:
    """Live review (final prompt): "Jupiter is in the sixth house, along with Saturn and Mercury" - Saturn is in the 4th."""
    claims = [c for c in validate_reply(text, facts).claims if c.kind == "placement_house" and c.status != "generic"]
    statuses = {c.subject: c.status for c in claims}
    assert (status in statuses.values()) and (status == "verified" or "contradicted" in statuses.values()), (text, statuses)
    assert ("contradicted" in statuses.values()) == (status == "contradicted"), (text, statuses)


def test_a_possessive_aspect_after_with_is_not_a_companion(facts) -> None:
    claims = [c for c in validate_reply("Venus is in your 7th house, with Saturn's aspect on it.", facts).claims
              if c.kind == "placement_house" and c.subject == "saturn"]
    assert claims == []


def test_a_graha_named_as_a_houses_lord_after_with_is_not_a_companion(facts) -> None:
    """Production benchmark review, case lva-en-1: "The seventh house of partnership has Venus in
    Virgo, with Mercury as its lord placed in the sixth house" (Mercury, the 7th's lord, really sits
    in the 6th) was misread as "Mercury is ALSO in the 7th" (a companion of Venus), contradicting the
    model's own, correct, placement a few words later."""
    text = "The seventh house of partnership has Venus in Virgo, with Mercury as its lord placed in the sixth house."
    claims = {(c.subject, c.value): c.status for c in validate_reply(text, facts).claims if c.kind == "placement_house"}
    assert claims == {("venus", 7): "verified", ("mercury", 6): "verified"}


@pytest.mark.parametrize("text", [
    "Mercury rules your Ascendant and 10th house, so this period highlights your career.",
    "Your Ascendant's lord is Mercury, which also rules your 10th house.",
    "Saturn is the lord of your Lagna.",
])
def test_a_wrong_lordship_claim_about_the_ascendant_is_contradicted(facts, text) -> None:
    """The Ascendant/Lagna is house 1, but has no digit, so a lordship claim naming it was invisible
    to the validator (production benchmark review, case dasha-en-1: the reply's OTHER lordship error,
    "rules... 10th house", was caught; the Ascendant one, in the same sentence, was not). This chart's
    Ascendant (Pisces) is ruled by Jupiter, not Mercury or Saturn."""
    claims = [c for c in validate_reply(text, facts).claims if c.kind == "lordship" and c.value == 1]
    assert claims and claims[0].status == "contradicted", text


def test_a_correct_lordship_claim_about_the_ascendant_is_verified(facts) -> None:
    claims = [c for c in validate_reply("Jupiter is the lord of your Ascendant.", facts).claims
              if c.kind == "lordship" and c.value == 1]
    assert claims and claims[0].status == "verified"


@pytest.mark.parametrize("text,graha,house,status", [
    # "5th house ke lord Chandra 1st house mein hai, aur 5th house par Mangal ka drishti hai": the
    # drishti is MARS's, not the Moon's (named earlier, as the 5th's lord) — Mars really does aspect
    # the 5th, so a correct reply was wrongly contradicted by binding the claim to the wrong planet.
    ("Aapki Kundli mein 5th house ke lord Chandra 1st house mein hai, aur 5th house par Mangal ka drishti hai.",
     "mars", 5, "verified"),
    # "uska lord Budh 6th house mein hai aur us par Shani ka drishti bhi hai": the drishti is Saturn's
    # on the 6th (where Mercury now sits), not Mercury's own aspect on the 4th it is lord of.
    ("Aapki Kundli mein 4th house, jo ghar aur property dikhata hai, uska lord Budh 6th house mein hai "
     "aur us par Shani ka drishti bhi hai.", "saturn", 6, "verified"),
])
def test_an_aspect_claim_binds_to_the_nearest_graha_and_house_not_the_first(facts, text, graha, house, status) -> None:
    """Production benchmark review, cases fin-hl-2 and rv-hl-3: taking "the first graha mentioned" and
    "the first house mentioned" anywhere in the sentence bound the aspect claim to the wrong planet and
    the wrong house entirely once more than one of each appeared — inverting a correct reply into a
    false contradiction."""
    claims = [c for c in validate_reply(text, facts).claims if c.kind == "aspect"]
    assert (graha, house) in [(c.subject, c.value) for c in claims], (text, claims)
    assert next(c.status for c in claims if c.subject == graha and c.value == house) == status


def test_an_aspect_target_can_be_the_ascendant(facts) -> None:
    """"...चंद्र का लग्न भाव पर दृष्टि" (Moon's aspect on the Lagna house): the Ascendant/Lagna is
    house 1, which has no digit for the aspect target pattern either (production benchmark review,
    case love-hi-1). The chart's Moon aspects only the 7th, so this is a genuine contradiction."""
    text = "सप्तम भाव में शुक्र और चंद्र का लग्न भाव पर दृष्टि संबंधों में गहराई और लगाव दिखाता है।"
    claims = [c for c in validate_reply(text, facts).claims if c.kind == "aspect"]
    assert ("moon", 1) in [(c.subject, c.value) for c in claims]
    assert next(c.status for c in claims if c.subject == "moon" and c.value == 1) == "contradicted"


def test_a_mundane_look_at_a_graha_is_not_an_aspect_claim(facts) -> None:
    """"...uske lord Jupiter ko dekhte hain jo 6th house mein..." ("let's look at its lord Jupiter,
    who is in the 6th") is conversational ("ko ... dekhte HAIN", plural/collective), not Jupiter's
    drishti — reading it as one wrongly contradicted a reply with no real chart error (production
    benchmark review corpus, case r3b-nd:mt-conv-7:1)."""
    text = ("Aapka 10th house khali hai, isliye career ke liye uske lord Jupiter ko dekhte hain jo "
            "6th house mein Budh ke saath hai.")
    assert not [c for c in validate_reply(text, facts).claims if c.kind == "aspect"]


@pytest.mark.parametrize("text,maha,antar", [
    ("Would you like to see how your current Mercury-Venus period affects your career?", "mercury", "venus"),
    ("Aapki abhi Budh-Shukra dasha chal rahi hai.", "mercury", "venus"),
])
def test_a_hyphenated_mahadasha_antardasha_pair_names_the_first_planet_as_mahadasha(facts, text, maha, antar) -> None:
    """"your current Mercury-Venus period" is the Mahadasha-Antardasha shorthand (first planet is the
    Mahadasha). Reading only the word before "period"/"dasha" as THE Mahadasha misread it as Venus,
    when the chart's running Mahadasha is Mercury (production benchmark review, case rv-en-3 — the
    model's own reply named Mercury Mahadasha / Venus Antardasha explicitly one sentence earlier)."""
    claims = {c.kind: c.value for c in validate_reply(text, facts).claims if c.kind in ("mahadasha", "antardasha")}
    assert claims.get("mahadasha") == maha and claims.get("antardasha") == antar, (text, claims)


@pytest.mark.parametrize("text,status", [
    ("Your savings house is empty while your income house is ruled by Saturn.", "contradicted"),   # the 2nd holds Mars
    ("Your 2nd house is empty.", "contradicted"),
    ("Aapki 11th house khali hai, isliye income toh aati hai.", "verified"),
    ("आपका ग्यारहवां भाव खाली है।", "verified"),
    ("Your 12th house is empty and holds no planets.", "verified"),
])
def test_an_empty_house_claim_is_checked_against_the_occupants(facts, text, status) -> None:
    """Live review (final prompt): "Your savings house is empty" - the 2nd house holds Mars; it is the 11th that is empty."""
    assert [c.status for c in _new(text, facts) if c.kind == "house_occupancy"] == [status], text


def test_a_hindi_strength_claim_is_not_skipped_as_general_astrology(facts) -> None:
    """chart_claims.GENERIC matches the substring "जब" inside "मजबूत", which used to skip every Hindi strength claim."""
    got = [c.status for c in _new("एकादश भाव मजबूत है और द्वितीय भाव पर बृहस्पति की दृष्टि है।", facts) if c.kind == "strength"]
    assert got == ["unsupported"]
    assert [c.status for c in _new("आपका सातवां भाव मजबूत है।", facts) if c.kind == "strength"] == ["contradicted"]


def test_a_hindi_negation_before_a_verbal_noun_does_not_hide_the_chart_claims_in_the_sentence(facts) -> None:
    """Live review (final prompt): "ग्यारहवें भाव पर मंगल की दृष्टि और बारहवें भाव में शनि का होना पैसे के न टिकने का कारण है" put
    Saturn in the 12th (it is in the 4th) and a Mars aspect on the 11th (Mars reaches the 5th, 8th and 9th). The "न" of
    "न टिकने" (not staying) was read as a negation of the whole sentence and nothing was checked."""
    text = "ग्यारहवें भाव पर मंगल की दृष्टि और बारहवें भाव में शनि का होना पैसे के न टिकने का कारण है।"
    bad = {(c.kind, c.subject) for c in validate_reply(text, facts).claims if c.status == "contradicted"}
    assert ("placement_house", "saturn") in bad and ("aspect", "mars") in bad, bad


@pytest.mark.parametrize("text", ["बृहस्पति दसवें भाव में नहीं है।", "शनि सातवें भाव में नहीं बैठा है।"])
def test_a_real_hindi_negation_of_a_placement_still_skips_it(facts, text) -> None:
    assert not [c for c in validate_reply(text, facts).claims if c.status == "contradicted"], text


# ── one stance per decision, identical in every language ─────────────────────
JOB = ["Should I switch jobs this year?", "Kya mujhe job change karni chahiye?", "क्या मुझे नौकरी बदलनी चाहिए?"]
BUSINESS = ["Is it a good time to start my own business?", "Mera apna business chalega kya?", "क्या मेरा अपना व्यवसाय चलेगा?"]
ABROAD = ["Will I settle abroad?", "Kya main videsh mein settle hounga?", "क्या मैं विदेश में बस पाऊँगा?"]


@pytest.mark.parametrize("question,topic", [(q, "job_change") for q in JOB] + [(q, "own_business") for q in BUSINESS]
                         + [(q, "foreign") for q in ABROAD])
def test_the_topic_is_recognised_in_all_three_languages(question, topic) -> None:
    assert topic_of(question) == topic


def test_unrelated_questions_get_no_stance() -> None:
    for q in ("Mera career kaisa rahega?", "How is my health?", "What is my Lagna?"):
        assert topic_of(q) is None


def test_the_stance_is_derived_from_the_chart_and_is_the_same_text_in_every_language(chart, facts) -> None:
    stance = decision_stance("job_change", facts)
    assert stance.lean == "cautious" and "10th lord Jupiter is in the 6th house" in stance.basis
    notes = {stance_note(q, chart) for q in JOB}
    assert len(notes) == 1 and "cautious" in notes.pop()
    assert len({stance_note(q, chart) for q in BUSINESS}) == 1
    assert decision_stance("own_business", facts).lean == "cautious"
    assert decision_stance("foreign", facts).lean == "possible"


def test_a_chart_with_an_indicator_gets_a_tentative_possible_stance(facts_abroad) -> None:
    stance = decision_stance("foreign", facts_abroad)
    assert stance.lean == "possible" and "12th lord Saturn" in stance.basis and "tentative" in stance.advice


def test_the_stance_reaches_the_prompt_on_the_current_question_only_for_decision_topics(chart) -> None:
    from app.prompts.builder import build_messages
    from app.rag.retriever import RetrievalResult

    def user_turn(question):
        return build_messages(question=question, intent="career", kundli=chart,
                              retrieval=RetrievalResult.unavailable("t"), history=[], chat_bubbles=True)[-1]["content"]

    assert "Chart stance for this question" in user_turn(JOB[1])
    assert "Chart stance for this question" not in user_turn("Mera career kaisa rahega?")


def test_the_chart_block_shows_dignity_and_forbids_unsupported_strength_claims(chart) -> None:
    block = render_prompt_block(chart, "marriage")
    assert "Venus debilitated in Virgo" in block and "Sun own in Leo" in block
    assert "only by quoting a dignity listed here" in block
    assert "not computed" not in block.split("Dignity")[1].split("\n")[0].lower()   # the line must not invite a leaked recital


# ── the humanizer may not add astrology ──────────────────────────────────────
ORIGINAL = "Your Venus sits in the 7th house. Saturn is in your 4th house, which can slow things down."


@pytest.mark.parametrize("rewrite", [
    ORIGINAL + " Saturn aspects your 10th house too.",                      # a new aspect
    ORIGINAL + " Your 7th house is strong.",                                # a new strength claim
    ORIGINAL + " Your career grows because Jupiter sits in the 6th house.",   # a new causal link + a new graha
    ORIGINAL + " Foreign settlement is a real possibility.",                # a new foreign prediction
    ORIGINAL + " Mars is in your 2nd house.",                               # a true fact about a graha never mentioned
])
def test_a_rewrite_that_adds_a_chart_claim_is_rejected(facts, rewrite) -> None:
    verdict = compare_rewrite(ORIGINAL, rewrite, facts)
    assert not verdict.ok, rewrite


def test_a_rewrite_that_only_changes_wording_is_accepted(facts) -> None:
    rewrite = "Venus is placed in your 7th house, and Saturn in your 4th house can slow things down a little."
    assert compare_rewrite(ORIGINAL, rewrite, facts).ok


# ── the regression corpus: replies produced by the live system, read against the chart by hand ──
CORPUS = json.loads((Path(__file__).parent / "data" / "reasoning_corpus.json").read_text(encoding="utf-8"))


def test_the_corpus_is_large_enough_to_mean_something() -> None:
    assert sum(e["expect"] == "clean" for e in CORPUS) >= 100 and sum(e["expect"] == "flag" for e in CORPUS) >= 10


@pytest.mark.parametrize("entry", [e for e in CORPUS if e["expect"] == "flag"], ids=lambda e: e["id"])
def test_every_known_defective_reply_is_flagged_with_the_expected_kind(facts, entry) -> None:
    kinds = {c.kind for c in _bad(entry["text"], facts)}
    assert set(entry["kinds"]) <= kinds, (entry["id"], kinds)


def test_zero_unsupported_or_contradicted_claims_in_the_clean_corpus(facts) -> None:
    """The target of the remediation: no reply of the final configuration carries a claim the chart cannot support."""
    offenders = [(e["id"], c.describe()) for e in CORPUS if e["expect"] == "clean" for c in _bad(e["text"], facts)]
    assert offenders == []


# ── three tiers of statement: fact | tradition | project policy ───────────────────────────────────────────────
def test_every_check_is_classified_and_exactly_three_are_project_policy() -> None:
    """A fact is true or false; a policy is a convention the product chose. Only these three kinds are policy, and a
    new check defaults to 'fact', so adding a policy-based check without registering it here fails this test."""
    from app.kundli.chart_rules import CLAIM_TIER, claim_tier

    assert CLAIM_TIER == {"strength": "policy", "foreign_prediction": "policy", "causal_link": "policy"}
    for kind in ("placement_house", "aspect_pair", "lordship", "dasha_dates", "dasha_transition", "house_occupancy"):
        assert claim_tier(kind) == "fact"


def test_every_policy_table_and_stance_has_a_registry_entry_and_none_is_signed_off_yet() -> None:
    from app.kundli import chart_rules as r

    ids = {p.id for p in r.POLICY_RULES}
    assert {"strength_by_dignity_only", "topic_houses", "topic_karakas", "causal_relevance", "foreign_indicators",
            "stance_job_change", "stance_own_business", "stance_foreign"} <= ids
    assert all(p.what and p.used_by for p in r.POLICY_RULES)
    status = r.policy_status()
    assert status["signed_off"] == 0 and set(status["pending_signoff"]) == ids      # an astrologer has NOT reviewed them
    assert r.SIGNOFFS == {}


def test_a_signoff_changes_the_status_report_and_nothing_else(monkeypatch) -> None:
    from app.kundli import chart_rules as r

    monkeypatch.setitem(r.SIGNOFFS, "topic_houses", {"by": "reviewer", "date": "2026-12-01", "scope": "all topics"})
    assert r.policy_status()["signed_off"] == 1 and "topic_houses" not in r.policy_status()["pending_signoff"]


def test_the_validation_report_says_whether_a_finding_came_from_a_fact_or_a_policy(facts) -> None:
    fact_bad = validate_reply("Saturn is in your 10th house.", facts).to_dict()
    assert fact_bad["findings_by_tier"] == {"fact": fact_bad["by_status"]["contradicted"]}
    policy_bad = validate_reply("Your 11th house is very strong.", facts).to_dict()
    assert policy_bad["findings_by_tier"].get("policy", 0) >= 1 and "fact" not in policy_bad["findings_by_tier"]


def test_the_configuration_check_lists_the_policies_awaiting_signoff() -> None:
    import dataclasses

    from app.config import settings as s
    from app.config.verify import verify_configuration

    report = verify_configuration(dataclasses.replace(s.settings, deployment_env="development"))
    assert report["chart_policies"]["signed_off"] == 0
    assert any("no astrologer sign-off" in w for w in report["warnings"])
