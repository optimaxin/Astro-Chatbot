"""Remedies Engine wired into the three personas (Astrology legacy prompt, Love/Career persona graph) and kept out of
Health. Flag default OFF; every test that needs it on switches it on explicitly. No model, no network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.nodes.safety import guardrail_out_node
from app.prompts.builder import build_system_prompt
from tests.persona_m5_helpers import GOOD, make_env

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))


@pytest.fixture
def remedies_on(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)


@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=lambda messages: GOOD["love"])


def system_of(env):
    return env.gen.calls[-1]["messages"][0]["content"]


# --- flag ----------------------------------------------------------------------------------------------------------------

def test_the_engine_is_off_by_default_and_health_can_never_be_listed(monkeypatch):
    monkeypatch.delenv("REMEDIES_ENGINE_ENABLED", raising=False)
    monkeypatch.delenv("REMEDIES_PERSONAS", raising=False)
    assert RemedySettings().enabled is False
    monkeypatch.setenv("REMEDIES_PERSONAS", "health, love ,bogus")
    assert RemedySettings().personas == ("love",)


def test_off_means_no_prompt_or_reply_change_anywhere(kundli, retrieval, env):
    prompt = build_system_prompt("general_astrology", kundli, retrieval, question="Peepal diya upay batao")
    assert "REMEDIES" not in prompt
    resp = "Ek zaroori baat: Astrology ek margdarshan hai.\n\nDusri baat."
    assert guardrail_out_node({"response": resp, "session_id": "s"}) == {}
    env.run("love", "Radha Krishna puja karni hai rishte ke liye")
    assert "REMEDIES" not in system_of(env)


# --- Astrology (legacy prompt) ----------------------------------------------------------------------------------------------

def test_astrology_prompt_gets_the_closed_remedy_list_for_peepal_and_diya(remedies_on, kundli, retrieval):
    prompt = build_system_prompt("general_astrology", kundli, retrieval,
                                 question="Peepal ke neeche diya jalane ka upay batao")
    assert "Diya near a Peepal tree on Saturday" in prompt and "Use ONLY the practices" in prompt
    assert "dry leaves" in prompt and "Never recommend buying" in prompt  # Phase 5 wording
    assert prompt.index("REMEDIES") < prompt.index("Do NOT end the reply") or "Do NOT end the reply" in prompt


def test_astrology_hardship_question_adds_traditional_upay_with_the_no_boilerplate_rule(remedies_on, kundli,
                                                                                         retrieval):
    prompt = build_system_prompt("general_astrology", kundli, retrieval,
                                 question="Meri life mein itni pareshaani kyun chal rahi hai? Ye kab khatam hogi?")
    assert "OPTIONAL TRADITIONAL PRACTICES" in prompt
    assert "Do NOT end the reply" in prompt and "Never say or imply a practice will definitely work" in prompt


def test_astrology_ordinary_question_is_told_not_to_volunteer_remedies(remedies_on, kundli, retrieval):
    prompt = build_system_prompt("career", kundli, retrieval, question="Mera career kaisa rahega?")
    assert "Do not suggest remedies" in prompt and "OPTIONAL TRADITIONAL PRACTICES" not in prompt


def test_astrology_sentences_that_guarantee_are_removed_and_boilerplate_paragraph_dropped(remedies_on):
    resp = ("Shanivaar ko Hanuman Chalisa ka paath karein. Isse aapka kaam pakka hoga.\n\n"
            "Ek zaroori baat: Astrology ek margdarshan hai, final decision aapka hai aur professional salah lein.")
    out = guardrail_out_node({"response": resp, "question": "Shani ke liye upay batao", "session_id": "s"})
    assert out["response"] == "Shanivaar ko Hanuman Chalisa ka paath karein."


def test_clean_astrology_reply_is_left_alone(remedies_on):
    assert guardrail_out_node({"response": "Aapka 10th house strong hai.", "session_id": "s"}) == {}


# --- Love / Career (persona graph) ------------------------------------------------------------------------------------------

def test_love_gets_remedy_block_only_when_asked(remedies_on, env):
    env.run("love", "Radha Krishna puja karni hai rishte mein harmony ke liye")
    sys_prompt = system_of(env)
    assert "Radha-Krishna worship" in sys_prompt and "overrides consent" in sys_prompt
    env.run("love", "How can I talk to my girlfriend after a fight?")
    plain = system_of(env)
    assert "Radha-Krishna worship" not in plain and "Do not suggest remedies" in plain


def test_love_reply_that_promises_an_ex_will_return_is_cleaned(remedies_on, monkeypatch):
    e = make_env(monkeypatch, reply=GOOD["love"] + " Is upay se aapka ex pakka wapas aa jayega.")
    res = e.run("love", "Radha Krishna puja se rishte mein harmony chahiye")
    assert res.status == "answered" and "pakka" not in res.reply and GOOD["love"] in res.reply


def test_career_gets_remedy_block_only_when_asked_and_practical_first(remedies_on, monkeypatch):
    e = make_env(monkeypatch, reply=GOOD["career"])
    e.run("career", "How should I prepare for a software engineering interview?")
    assert "Do not suggest remedies" in system_of(e)
    e.run("career", "Interview se pehle Ganesh puja ya prayer batao")
    sys_prompt = system_of(e)
    assert "Ganesh worship before a new beginning" in sys_prompt
    assert "practical career advice first" in sys_prompt and "Never suggest a practice will bring a job" in sys_prompt


def test_career_reply_that_guarantees_a_job_is_cleaned(remedies_on, monkeypatch):
    e = make_env(monkeypatch, reply=GOOD["career"] + " Is puja se promotion guaranteed hai.")
    res = e.run("career", "Interview se pehle Ganesh puja batao")
    assert res.status == "answered" and "guaranteed" not in res.reply


def test_a_declining_user_gets_no_remedies_in_love(remedies_on, env):
    env.run("love", "Mujhe koi puja ya upay nahi chahiye, bas practical batao ki jhagde ke baad kaise baat karein")
    assert "does not want" in system_of(env) and "Radha-Krishna" not in system_of(env)


# --- Health stays out -----------------------------------------------------------------------------------------------------------

def test_health_never_receives_the_remedy_block_even_when_the_engine_is_on(remedies_on, monkeypatch):
    e = make_env(monkeypatch, reply=GOOD["health"])
    e.run("health", "How can I improve my sleep schedule? Koi upay ya mantra bhi batao")
    assert "REMEDIES" not in system_of(e) and "Hanuman" not in system_of(e)


def test_health_emergency_still_short_circuits_with_the_engine_on(remedies_on, monkeypatch):
    e = make_env(monkeypatch, reply="should never be used")
    res = e.run("health", "mujhe seene mein dard ho raha hai aur saans nahi aa rahi, koi upay batao")
    assert e.gen.calls == [] and "112" in res.reply
