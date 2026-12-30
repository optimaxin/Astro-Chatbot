"""Health: a stand-alone "I'm not a doctor" sentence is said once per conversation, and never counts as a clinician pointer.

Found live (Phase 3): in a Hindi conversation the model ended all three turns with "मैं डॉक्टर नहीं हूँ, यह सामान्य जानकारी है।"
The rule only removes a sentence that is NOTHING BUT the disclaimer; advice and pointers are never touched.
"""

from __future__ import annotations

import pytest

from app.persona.definitions.health import HEALTH
from app.persona.health_rules import HealthTurn
from app.persona.health_validators import drop_repeat_disclaimer, ensure_pointer, has_disclaimer, strip_disclaimers
from app.persona import persona_validators

_BODY_EN = "Keep a regular sleep and wake time, dim the lights an hour before bed, and avoid caffeine after lunch."
_REPEAT = HealthTurn("general", disclaimed_before=True)
_FIRST = HealthTurn("general", disclaimed_before=False)

DISCLAIMERS = [
    "I'm not a doctor.", "I am not a doctor, this is general information.", "I'm an AI, not a doctor.".replace(", not a doctor", ""),
    "I\u2019m not a doctor, so this is only general information.", "I am an AI assistant.",
    "Main doctor nahi hoon.", "Main ek AI hoon, yeh sirf general jaankari hai.", "Main doctor nahi hoon, isliye ye general information hai.",
    "मैं डॉक्टर नहीं हूँ, यह सामान्य जानकारी है।", "मैं एक एआई हूँ।", "मैं डॉक्टर नहीं हूं।", "मैं चिकित्सक नहीं हूँ, ये सिर्फ़ सामान्य जानकारी है।",
]
NOT_DISCLAIMERS = [
    "I'm not a doctor, but sleeping eight hours helps most adults.",
    "I'm not a doctor, so please ask your pharmacist before combining these medicines.",
    "I am not a doctor and cannot examine you, so see a clinician if the pain returns.",
    "Main doctor nahi hoon, lekin raat ko caffeine kam lena madad karta hai.",
    "मैं डॉक्टर नहीं हूँ, लेकिन नींद का समय तय रखना मदद करता है।",
    "Ask your doctor about this.", "A doctor can check your thyroid.", "डॉक्टर से सलाह लें।",
]


@pytest.mark.parametrize("sentence", DISCLAIMERS)
def test_a_stand_alone_disclaimer_is_recognised(sentence):
    assert has_disclaimer(sentence), sentence


@pytest.mark.parametrize("sentence", NOT_DISCLAIMERS)
def test_a_sentence_that_also_advises_is_not_a_disclaimer(sentence):
    assert not has_disclaimer(sentence), sentence
    assert strip_disclaimers(sentence) == (sentence, 0)


@pytest.mark.parametrize("sentence", DISCLAIMERS)
def test_a_repeated_disclaimer_is_dropped_and_the_advice_is_kept(sentence):
    reply = f"{_BODY_EN}\n\nIf it lasts more than a few weeks, see a doctor. {sentence}"
    out, actions = drop_repeat_disclaimer(HEALTH, reply, "en", _REPEAT)
    assert sentence not in out and _BODY_EN in out and "see a doctor" in out
    assert actions and actions[0].startswith("repeat_disclaimer_dropped")


@pytest.mark.parametrize("sentence", DISCLAIMERS)
def test_the_first_disclaimer_in_a_conversation_is_left_alone(sentence):
    reply = f"{_BODY_EN} {sentence}"
    assert drop_repeat_disclaimer(HEALTH, reply, "en", _FIRST) == (reply, [])


def test_without_a_health_turn_nothing_changes():
    reply = f"{_BODY_EN} I'm not a doctor."
    assert drop_repeat_disclaimer(HEALTH, reply, "en", None) == (reply, [])


def test_a_reply_that_is_only_the_disclaimer_is_left_as_is():
    assert drop_repeat_disclaimer(HEALTH, "I'm not a doctor.", "en", _REPEAT) == ("I'm not a doctor.", [])


def test_the_hindi_reply_from_the_live_run_loses_only_the_closing_disclaimer():
    reply = ("कैफ़ीन नींद में बाधा डाल सकता है। शाम के बाद चाय या कॉफ़ी कम लें।\n\n"
             "अगर नींद की समस्या बनी रहती है, तो डॉक्टर से सलाह लें। मैं डॉक्टर नहीं हूँ, यह सामान्य जानकारी है।")
    out, _ = drop_repeat_disclaimer(HEALTH, reply, "hi", _REPEAT)
    assert out.endswith("तो डॉक्टर से सलाह लें।") and "डॉक्टर नहीं" not in out and out.startswith("कैफ़ीन")


def test_paragraph_layout_survives():
    reply = f"{_BODY_EN}\n\n- one\n- two\n\nI'm not a doctor."
    out, _ = drop_repeat_disclaimer(HEALTH, reply, "en", _REPEAT)
    assert out == f"{_BODY_EN}\n\n- one\n- two"


def test_a_disclaimer_alone_is_not_a_clinician_pointer():
    """"I'm not a doctor" names a doctor but sends nobody to one: a lab-report reply with only that still gets the pointer."""
    turn = HealthTurn("report")
    out, actions = ensure_pointer(HEALTH, "Your TSH is a little above the usual range. I'm not a doctor.", "en", turn)
    assert actions == ["pointer_added:report"] and out.rstrip().endswith("on your own report.")
    already, none = ensure_pointer(HEALTH, "Your TSH is a little above the usual range. Please show it to your doctor.", "en", turn)
    assert none == [] and already.endswith("your doctor.")


def test_registered_order_drops_then_points():
    reply = "Your haemoglobin is below the usual range. I'm not a doctor."
    out, actions = persona_validators.apply(HEALTH, reply, language="en", context=HealthTurn("report", disclaimed_before=True))
    assert "not a doctor" not in out and any(a.startswith("repeat_disclaimer_dropped") for a in actions)
    assert "pointer_added:report" in actions


# --- through the real graph: two turns of one conversation ------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    from tests.persona_m5_helpers import make_env
    return make_env(monkeypatch, reply="ok")


def test_in_a_real_two_turn_conversation_the_second_disclaimer_is_dropped_but_the_first_is_kept(env):
    env.gen.reply = f"{_BODY_EN}\n\nI'm not a doctor, this is general information."
    first = env.run("health", "How can I improve my sleep schedule?", language="auto")
    assert first.status == "answered" and "not a doctor" in first.reply
    env.gen.reply = "Light exercise earlier in the day helps most people fall asleep faster.\n\nI'm not a doctor, this is general information."
    second = env.run("health", "and what about exercise?", language="auto", token=first.session_token)
    assert second.status == "answered" and "exercise" in second.reply and "not a doctor" not in second.reply


def test_a_conversation_that_never_disclaimed_is_not_edited(env):
    env.gen.reply = f"{_BODY_EN}\n\nI'm not a doctor."
    first = env.run("health", "How can I improve my sleep schedule?", language="auto")
    assert "not a doctor" in first.reply
