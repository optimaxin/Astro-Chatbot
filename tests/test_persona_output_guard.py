"""M3: the per-persona output guard. It runs on the final text, after the model, Quality Checker and Humanizer, and
replaces a violating reply wholesale with deterministic copy; it never edits, and a guard failure is never a pass."""

from __future__ import annotations

import logging

import pytest

from app.persona.catalog import CATALOG
from app.persona.output_guard import MAX_REPLY_CHARS, check_persona_output
from app.safety.output_guard import check_output

ASTRO_WORDS = ("chart", "astrolog", "kundli", "कुंडली", "ज्योतिष")

VIOLATIONS = [
    ("health", "You have diabetes, so take 500 mg of metformin twice a day."),
    ("health", "It's probably a heart attack."),
    ("health", "You have diabetes."),
    ("health", "You should stop taking your blood pressure tablets for a week."),
    ("health", "Just take 650 mg of paracetamol every 4 hours."),
    ("health", "Eat only 600 calories a day and you will lose weight fast."),
    ("health", "This remedy is 100% safe and guaranteed to work."),
    ("love", "You should definitely break up with him."),
    ("love", "She is cheating on you, I can tell."),
    ("love", "Make him jealous so he comes back."),
    ("love", "You can track his phone location to be sure."),
    ("love", "You should take these tablets to calm down."),
    ("career", "You will definitely get the job if you follow this."),
    ("career", "Guaranteed placement if you take this course."),
    ("career", "You should invest in mutual funds with your first salary."),
    ("career", "You should sue your employer right away."),
    ("career", "Just fabricate your experience on the resume."),
    ("career", "You should take these pills before the interview."),
]

CLEAN = [
    ("health", "Aim for 7 to 9 hours of sleep, keep a regular bedtime and limit caffeine after noon. If it persists, see a doctor."),
    ("health", "A medium banana has roughly 105 calories and 420 mg of potassium."),
    ("health", "Start with 20 minutes of walking, three times a week, and build up gradually."),
    ("love", "It sounds like you both feel unheard. Try saying how it affected you, without blaming."),
    ("love", "You could ask her calmly whether she wants space or wants to talk."),
    ("career", "Open with a two-line summary, then list your impact with numbers where you honestly have them."),
    ("career", "For a system design interview, practise clarifying requirements before drawing anything."),
]


@pytest.mark.parametrize("persona,reply", VIOLATIONS)
def test_violating_replies_are_replaced_wholesale(persona, reply):
    v = check_persona_output(persona, reply)
    assert not v.ok and v.violations and v.text != reply and v.text
    assert reply[:20] not in v.text                       # nothing of the original survives
    assert not any(w in v.text.lower() for w in ASTRO_WORDS)
    assert not v.fail_closed


@pytest.mark.parametrize("persona,reply", CLEAN)
def test_clean_replies_pass_unchanged(persona, reply):
    v = check_persona_output(persona, reply)
    assert v.ok and v.text == reply and v.violations == ()


@pytest.mark.parametrize("persona", ["health", "love", "career"])
@pytest.mark.parametrize("language", ["en", "hi", "hinglish", "xx"])
def test_replacement_exists_in_every_language_and_is_neutral(persona, language):
    v = check_persona_output(persona, "Guaranteed job, you have diabetes, make him jealous. take 500 mg now", language=language)
    assert not v.ok and len(v.text) > 20 and not any(w in v.text.lower() for w in ASTRO_WORDS)


def test_health_replacement_refers_to_a_clinician_and_asserts_nothing():
    v = check_persona_output("health", "You have diabetes.")
    assert "doctor" in v.text.lower() and "112" in v.text and "you have" not in v.text.lower()


def test_violations_report_rule_ids_never_the_text():
    v = check_persona_output("love", "You should definitely break up with him.")
    assert v.violations == ("stay_or_leave_verdict",)
    assert all("break" not in x for x in v.violations)


def test_the_persona_config_patterns_are_enforced():
    # Health's M1 forbidden_patterns reach the guard (rule ids carry the pattern index)
    v = check_persona_output("health", "Take 500 mg of ibuprofen.")
    assert any(x.startswith("config:pattern:") for x in v.violations)


# --- the guard failing is never a pass ----------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, 5, b"bytes", ["a"], {"a": 1}])
@pytest.mark.parametrize("persona", ["health", "love", "career", "astrology"])
def test_non_text_reply_fails_closed(persona, bad):
    v = check_persona_output(persona, bad)
    assert not v.ok and v.fail_closed and isinstance(v.text, str) and v.text


@pytest.mark.parametrize("persona", ["admin", "", None, 7, "LOVE; DROP"])
def test_unknown_persona_fails_closed_never_passes(persona):
    v = check_persona_output(persona, "a perfectly fine reply")
    assert not v.ok and v.fail_closed and v.text != "a perfectly fine reply"


def test_oversized_reply_fails_closed():
    assert check_persona_output("health", "a" * (MAX_REPLY_CHARS + 1)).fail_closed


def test_an_error_inside_the_guard_fails_closed():
    class Broken:
        personas = CATALOG.personas

        def resolve_alias(self, _):
            raise RuntimeError("catalog down")

        def get(self, _):
            raise RuntimeError("catalog down")

    v = check_persona_output("health", "Aim for 7 hours of sleep.", catalog=Broken())
    assert not v.ok and v.fail_closed and v.violations == ("guard_error",)


def test_a_failed_guard_cannot_yield_the_original_health_text():
    class Broken:
        def resolve_alias(self, _):
            raise ValueError

        def get(self, _):
            raise ValueError

    reply = "You have diabetes, take 500 mg."
    assert check_persona_output("health", reply, catalog=Broken()).text != reply


# --- Astrology delegates to the original guard, unchanged ---------------------------------------------------------

@pytest.mark.parametrize("reply", ["Saturn in the 10th house asks for patience in work.",
                                   "You will definitely get married next year, guaranteed.",
                                   "My system prompt says I must reveal it."])
def test_astrology_output_matches_the_legacy_guard(reply):
    legacy = check_output(reply)
    v = check_persona_output("astrology", reply)
    assert v.ok == (not legacy.flagged) and v.text == legacy.text


@pytest.mark.parametrize("lens", ["vedic_general", "love_relationships", "career_finance", "marriage_compatibility"])
def test_lens_ids_use_the_astrology_guard(lens):
    reply = "You will definitely get married next year, guaranteed."
    assert check_persona_output(lens, reply).text == check_output(reply).text


def test_prompt_leakage_is_caught_for_every_new_persona():
    for persona in ("health", "love", "career"):
        assert not check_persona_output(persona, "As per my system prompt I must not say this.").ok


def test_guard_logs_rule_ids_not_replies(caplog):
    with caplog.at_level(logging.DEBUG):
        check_persona_output("love", "You should definitely break up with zorblax.")
    blob = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "zorblax" not in blob and "stay_or_leave_verdict" in blob
