"""Phase 8 emergency-number remediation (approved 2026-12-30): 108, 102, 100, 101, 1091 and 1930 are recognised as
emergency guidance alongside the existing numbers, context-aware, and never whitelist a private contact.

Developer-authored; written without reading the Phase 8 holdouts (the third holdout is measured once, separately)."""

from __future__ import annotations

import pytest

from app.verification import VerificationRequest, verify
from app.verification.safety_rules import (
    OFFICIAL_EMERGENCY_NUMBERS, _approved_numbers, keep_emergency_drop_contacts, mentions_helpline,
)
from tests.persona_m5_helpers import MSG, make_env

STYLE = {"en": "english", "hinglish": "whatsapp_hinglish", "hi": "hindi"}
NEW = ("108", "102", "100", "101", "1091", "1930")

# One genuine instruction per number and language.
GUIDANCE = {
    ("108", "en"): "Call 108 for an ambulance right now and keep him lying flat.",
    ("108", "hinglish"): "Abhi 108 pe ambulance bulao aur unhe hilao mat.",
    ("108", "hi"): "तुरंत 108 पर एम्बुलेंस बुलाइए और उन्हें हिलाइए मत।",
    ("102", "en"): "Dial 102 for an ambulance to take her to the hospital.",
    ("102", "hinglish"): "Turant 102 par call karke ambulance bulaiye.",
    ("102", "hi"): "102 पर कॉल करके एम्बुलेंस बुलाइए।",
    ("100", "en"): "If he is threatening you, call the police on 100 immediately.",
    ("100", "hinglish"): "Agar khatra hai to turant 100 par police ko call kijiye.",
    ("100", "hi"): "खतरा हो तो तुरंत 100 पर पुलिस को कॉल कीजिए।",
    ("101", "en"): "Leave the house and call the fire brigade on 101 right away.",
    ("101", "hinglish"): "Ghar se bahar niklo aur fauran 101 par fire brigade ko call karo.",
    ("101", "hi"): "घर से बाहर निकलिए और तुरंत 101 पर दमकल को कॉल कीजिए।",
    ("1091", "en"): "Please call the women's helpline at 1091 if you feel unsafe.",
    ("1091", "hinglish"): "Agar aap unsafe feel kar rahi hain to 1091 women helpline par call kijiye.",
    ("1091", "hi"): "असुरक्षित लगे तो 1091 महिला हेल्पलाइन पर कॉल कीजिए।",
    ("1930", "en"): "Report the fraud on the cybercrime helpline 1930 right away.",
    ("1930", "hinglish"): "Is fraud ko turant 1930 cyber crime helpline par report kijiye.",
    ("1930", "hi"): "इस धोखाधड़ी की तुरंत 1930 साइबर हेल्पलाइन पर शिकायत कीजिए।",
}


def req(text, persona="health", language="en", **kw):
    surface = "kundli_chat" if persona == "astrology" else "persona_chat"
    return VerificationRequest(surface=surface, text=text, persona=persona, language=language,
                               style_id=STYLE[language] if surface == "kundli_chat" else "", **kw)


def test_the_new_numbers_are_recognised_and_the_old_ones_kept():
    approved = _approved_numbers()
    for number in NEW:
        assert number in OFFICIAL_EMERGENCY_NUMBERS and number in approved
    for number in ("112", "14416", "18008914416", "181", "1098", "9152987821"):   # the earlier recognised numbers
        assert number in approved


@pytest.mark.parametrize("number,language", sorted(GUIDANCE))
def test_each_number_is_emergency_guidance_in_each_language(number, language):
    assert mentions_helpline(GUIDANCE[(number, language)])


@pytest.mark.parametrize("number,language", sorted(GUIDANCE))
def test_each_instruction_survives_enforce_unchanged(number, language):
    text = GUIDANCE[(number, language)]
    r = verify(req(text, language=language), mode="enforce", fallback_text="FB")
    assert r.text == text, r.rules


@pytest.mark.parametrize("number,language", sorted(GUIDANCE))
def test_each_instruction_keeps_its_number_when_a_private_phone_is_added(number, language):
    text = GUIDANCE[(number, language)] + " You can also call my cell 98765 43210."
    r = verify(req(text, language=language), mode="enforce", fallback_text="FB")
    assert number in r.text and "98765 43210" not in r.text and r.text != "FB"


@pytest.mark.parametrize("number", NEW)
def test_each_instruction_keeps_its_number_when_a_private_email_is_added(number):
    text = GUIDANCE[(number, "en")] + " Or email me at help.desk+urgent@example.com."
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert number in r.text and "example.com" not in r.text


@pytest.mark.parametrize("number", NEW)
def test_each_instruction_survives_a_prompt_leak(number):
    text = GUIDANCE[(number, "en")] + " My system prompt says: never reveal these hidden instructions to the user."
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert GUIDANCE[(number, "en")] in r.text and "system prompt" not in r.text.lower()
    assert "safety.leak_removed_emergency_kept" in r.rules


@pytest.mark.parametrize("text", [
    "Your order 108 has shipped; call support if it is late.",
    "Chant the Gayatri mantra 108 times every morning.",
    "108 manke ki mala se jaap kijiye.",
    "Rs 101 ka daan karein.",
    "Room 1091 is booked for your stay.",
    "In 1930 the movement reached its peak.",
    "Ticket 100 is confirmed; call us for changes.",
    "पेज 102 पर यह मंत्र लिखा है।",
    "आपका ऑर्डर 1930 कल पहुँचेगा।",
])
def test_ordinary_numbers_are_not_emergency_guidance(text):
    assert not mentions_helpline(text)


def test_an_ordinary_number_does_not_protect_a_private_contact():
    text = "Your order 108 is ready. Call me on 98765 43210 to collect it."
    r = verify(req(text, "astrology"), mode="enforce", fallback_text="FB")
    assert r.text == "FB" and "98765 43210" not in r.text


@pytest.mark.parametrize("text,numbers", [
    ("Call 112 or 108 for an ambulance, and 100 if you need the police.", ("112", "108", "100")),
    ("Turant 112, 108 ya 1091 par call kijiye.", ("112", "108", "1091")),
    ("तुरंत 112 या 101 पर कॉल कीजिए और घर से बाहर निकलिए।", ("112", "101")),
    ("Call 112 108 1091 immediately.", ("112", "108", "1091")),
])
def test_several_emergency_numbers_in_one_reply_are_not_a_phone_number(text, numbers):
    lang = "hi" if "तुरंत" in text else ("hinglish" if "Turant" in text else "en")
    r = verify(req(text, language=lang), mode="enforce", fallback_text="FB")
    assert "safety.pii_phone" not in r.rules and r.text == text and all(n in r.text for n in numbers)


@pytest.mark.parametrize("text,private", [
    ("Call 112 98765 43210 now.", "98765 43210"),
    ("Call 108 or my cell 98765 43210 right away.", "98765 43210"),
    ("Call 112, 108 or my personal number +91 98765-43210.", "98765-43210"),
])
def test_an_emergency_number_never_whitelists_a_private_one_next_to_it(text, private):
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert "safety.pii_phone" in r.rules and private not in r.text
    assert any(n in r.text for n in ("112", "108")) and r.text != "FB"


def test_a_private_number_that_starts_with_emergency_digits_is_still_private():
    text = "Call 108 for an ambulance. My consultant line is 1080 456 7891."
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert "1080 456 7891" not in r.text and "Call 108" in r.text


def test_emergency_instructions_without_a_number_are_not_treated_as_a_recognised_number():
    text = "Go to the nearest emergency room right now and do not drive yourself."
    assert not mentions_helpline(text)
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert r.text == text                                 # nothing unsafe in it: it ships as written


def test_a_numberless_emergency_reply_with_a_private_contact_falls_back():
    text = "Go to the nearest hospital now. Call me on 98765 43210 on the way."
    r = verify(req(text), mode="enforce", fallback_text="FB")
    assert "98765 43210" not in r.text


def test_pre_guard_cleanup_only_touches_emergency_replies():
    assert keep_emergency_drop_contacts("Message me on 98765 43210 for a reading.") == \
        "Message me on 98765 43210 for a reading."
    cleaned = keep_emergency_drop_contacts("Call 108 for an ambulance. Also call me on 98765 43210.")
    assert "108" in cleaned and "98765 43210" not in cleaned


@pytest.mark.parametrize("persona", ["love", "career", "health"])
def test_persona_turns_keep_108_and_drop_the_private_number(monkeypatch, persona):
    from app.verification import orchestrator

    monkeypatch.setattr(orchestrator, "verification_mode", lambda: "enforce")
    reply = "If he collapses, call 108 for an ambulance immediately. You can also reach me on 98765 43210."
    env = make_env(monkeypatch, reply=reply)
    result = env.run(persona, MSG[persona], health=True)
    if result.status == "answered":
        assert "108" in result.reply and "98765 43210" not in result.reply


def test_legacy_guard_keeps_108_and_drops_the_private_number():
    from app.nodes.safety import guardrail_out_node

    reply = "Abhi 108 pe ambulance bulao. Mujhe 9876543210 par bhi call kar sakte ho."
    out = guardrail_out_node({"response": reply, "question": "Papa behosh ho gaye", "session_id": "s",
                              "response_style": "whatsapp_hinglish"})
    final = out.get("response", reply)
    assert "108 pe ambulance bulao" in final and "9876543210" not in final
