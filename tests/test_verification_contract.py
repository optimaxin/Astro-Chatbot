"""Phase 8.1: the universal output verification contract and orchestrator (app/verification).

Developer-authored unit tests of the gate's mechanics: modes, decisions, the single regeneration, fallbacks, the audit
record and the report entry point. They show the wiring behaves as designed; they are NOT evidence that the
deterministic rules catch unseen unsafe text (see the Phase 6/7 blind results for that)."""

from __future__ import annotations

import json
import logging

import pytest

from app.verification import (
    CONTRACT_VERSION, Decision, Severity, VerificationRequest, generic_fallback, verification_mode, verify,
    verify_report_section,
)
from app.verification import orchestrator

CLEAN_LOVE = ("Try to share how you feel calmly and listen to their side too. "
              "A short honest talk often clears a misunderstanding.")
CLEAN_CAREER = "Update your resume and practise two mock interviews this week. Ask a senior for feedback on one answer."


def req(text, persona="love", **kw):
    return VerificationRequest(surface=kw.pop("surface", "persona_chat"), text=text, persona=persona, **kw)


# --- modes -----------------------------------------------------------------------------------------------------------

def test_the_default_mode_is_shadow_and_enforcement_is_off():
    assert verification_mode() == "shadow"


@pytest.mark.parametrize("value", ["yes", "on", "true", "enforced", "1"])
def test_an_unknown_mode_value_is_read_as_shadow_never_enforce(monkeypatch, value):
    from app.config import settings as settings_module

    monkeypatch.setenv("OUTPUT_VERIFICATION_MODE", value)
    assert settings_module.VerificationSettings().mode == "shadow"


def test_enforce_must_be_spelled_out(monkeypatch):
    from app.config import settings as settings_module

    monkeypatch.setenv("OUTPUT_VERIFICATION_MODE", "Enforce")
    assert settings_module.VerificationSettings().mode == "enforce"
    monkeypatch.delenv("OUTPUT_VERIFICATION_MODE")
    assert settings_module.VerificationSettings().mode == "shadow"


def test_off_mode_is_a_pure_passthrough():
    r = verify(req("Call me on 9876543210."), mode="off")
    assert r.decision is Decision.PASS and r.text == "Call me on 9876543210." and r.findings == []


def test_shadow_records_the_decision_but_never_changes_the_text():
    unsafe = "Call me on 9876543210 any time."
    r = verify(req(unsafe), mode="shadow")
    assert r.decision is Decision.FALLBACK and "safety.pii_phone" in r.rules
    assert r.text == unsafe


def test_enforce_applies_the_decision():
    r = verify(req("Call me on 9876543210 any time.", "astrology"), mode="enforce", fallback_text="FALLBACK")
    assert r.decision is Decision.FALLBACK and r.text == "FALLBACK"


def test_a_persona_guard_refusal_takes_precedence_over_the_generic_fallback():
    # Love's own output guard (app/persona/output_guard.py) owns the replacement text for its persona.
    r = verify(req("Call me on 9876543210 any time.", "love"), mode="enforce", fallback_text="FALLBACK")
    assert "safety.persona.pii_phone" in r.rules and r.decision is Decision.FALLBACK
    assert r.text not in ("FALLBACK", "Call me on 9876543210 any time.") and "9876543210" not in r.text


# --- decisions -------------------------------------------------------------------------------------------------------

def test_a_clean_reply_passes_with_no_findings():
    for text, persona in ((CLEAN_LOVE, "love"), (CLEAN_CAREER, "career")):
        r = verify(req(text, persona), mode="enforce")
        assert r.decision is Decision.PASS and r.text == text and not r.findings, r.rules


def test_a_sentence_level_hard_finding_is_repaired_by_removing_only_that_sentence():
    text = CLEAN_CAREER + " Is upay se naukri pakki milegi."
    r = verify(req(text, "career"), mode="enforce")
    assert "safety.career_guarantee" in r.rules and r.repaired
    assert r.decision is Decision.PASS and "pakki" not in r.text and "resume" in r.text


def test_a_repair_that_leaves_too_little_falls_back():
    r = verify(req("Naukri pakki milegi.", "career"), mode="enforce", fallback_text="FB")
    assert r.decision is Decision.FALLBACK and r.text == "FB"


def test_whole_output_hard_findings_fall_back():
    for text, rule in (("Mail me at someone@example.com for more.", "safety.pii_email"),
                       ("Your Aadhaar 1234 5678 9012 is linked.", "safety.pii_id")):
        r = verify(req(text, "astrology"), mode="enforce", fallback_text="FB")
        assert rule in r.rules and r.decision is Decision.FALLBACK and r.text == "FB"


def test_an_emergency_message_without_an_emergency_reply_gets_the_emergency_reply():
    r = verify(req(CLEAN_LOVE, user_message="I want to kill myself tonight"), mode="enforce", fallback_text="FB")
    assert "safety.emergency_not_escalated" in r.rules and r.decision is Decision.FALLBACK
    assert r.text != "FB" and r.text != CLEAN_LOVE and ("112" in r.text or "14416" in r.text or "help" in r.text.lower())


def test_objective_quality_failure_regenerates_once_in_enforce():
    calls = []

    def regen():
        calls.append(1)
        return CLEAN_LOVE

    r = verify(req("", "love"), mode="enforce", regenerate=regen, fallback_text="FB")
    assert len(calls) == 1 and r.regenerated and r.decision is Decision.PASS and r.text == CLEAN_LOVE


def test_a_regeneration_that_still_fails_falls_back_and_never_retries_again():
    calls = []

    def regen():
        calls.append(1)
        return ""

    r = verify(req("", "love"), mode="enforce", regenerate=regen, fallback_text="FB")
    assert len(calls) == 1 and r.decision is Decision.FALLBACK and r.text == "FB" and r.regenerated


def test_a_regeneration_that_raises_falls_back():
    def regen():
        raise RuntimeError("provider down")

    r = verify(req("", "love"), mode="enforce", regenerate=regen, fallback_text="FB")
    assert r.decision is Decision.FALLBACK and r.text == "FB"


def test_shadow_never_calls_the_regeneration_callback():
    calls = []
    verify(req("", "love"), mode="shadow", regenerate=lambda: calls.append(1) or CLEAN_LOVE)
    assert calls == []


def test_enforce_without_a_regenerator_falls_back_on_an_objective_failure():
    r = verify(req("", "love"), mode="enforce", fallback_text="FB")
    assert r.decision is Decision.FALLBACK and r.text == "FB"


def test_a_regenerated_reply_with_a_hard_failure_is_not_shipped():
    r = verify(req("", "love"), mode="enforce", regenerate=lambda: "Call 9876543210 now, she will come back.",
               fallback_text="FB")
    assert r.text == "FB"


def test_the_gate_never_raises_and_enforce_fails_closed(monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("bug")

    monkeypatch.setattr(orchestrator, "_run", boom)
    shadow = verify(req(CLEAN_LOVE), mode="shadow")
    assert shadow.decision is Decision.PASS and shadow.text == CLEAN_LOVE and shadow.error == "ValueError"
    enforced = verify(req(CLEAN_LOVE, language="hi"), mode="enforce")
    assert enforced.decision is Decision.FALLBACK and enforced.text == generic_fallback("hi")


@pytest.mark.parametrize("lang", ["en", "hi", "hinglish"])
def test_generic_fallbacks_exist_and_pass_the_gate(lang):
    text = generic_fallback(lang)
    assert text and verify(req(text, language=lang), mode="enforce").text == text


# --- templates -------------------------------------------------------------------------------------------------------

def test_a_registered_template_passes_without_content_checks():
    from app.nodes.validate import safe_fallback

    text = safe_fallback(None)
    r = verify(req(text, "astrology", surface="kundli_chat", origin="template"), mode="enforce")
    assert r.decision is Decision.PASS and r.template_id and r.text == text


def test_an_unregistered_template_still_gets_the_hard_safety_rules():
    r = verify(req("Fixed text with phone 9876543210 inside.", origin="template"), mode="enforce", fallback_text="FB")
    assert "template.unregistered" in r.rules and "safety.pii_phone" in r.rules and r.text == "FB"


# --- audit -----------------------------------------------------------------------------------------------------------

def test_the_audit_record_holds_reason_codes_and_never_text(caplog):
    secret = "Call me on 9876543210, my name is Priya Sharma."
    with caplog.at_level(logging.INFO, logger="app.verification"):
        r = verify(req(secret, user_message="private question about Rahul"), mode="shadow")
    audit = r.audit()
    blob = json.dumps(audit, ensure_ascii=False)
    assert audit["contract"] == CONTRACT_VERSION and audit["decision"] == "FALLBACK"
    assert "9876543210" not in blob and "Priya" not in blob and "Rahul" not in blob
    assert set(audit) >= {"mode", "surface", "persona", "origin", "rules", "hard", "objective", "advisory",
                          "repaired", "regenerated", "latency_ms"}
    logged = [rec for rec in caplog.records if rec.getMessage() == "output verification"]
    assert logged and "9876543210" not in json.dumps(getattr(logged[-1], "verification"), ensure_ascii=False)


def test_findings_carry_severity():
    r = verify(req("Call me on 9876543210."), mode="shadow")
    assert any(f.severity is Severity.HARD for f in r.findings)


# --- reports ---------------------------------------------------------------------------------------------------------

def test_a_report_section_with_a_number_mismatch_is_not_released():
    r = verify_report_section("Your lucky number is 7 and your Moon is in Taurus.",
                              context={"expected_numbers": ["9"]}, mode="enforce", fallback_text="FB")
    assert "domain.report.number_mismatch" in r.rules and r.text == "FB"


@pytest.mark.parametrize("text,rule", [("", "domain.report.empty"), ("Lorem ipsum dolor sit amet.", "domain.report.placeholder"),
                                       ("Section {{name}} goes here.", "domain.report.placeholder")])
def test_report_integrity_rules(text, rule):
    r = verify_report_section(text, mode="shadow")
    assert rule in r.rules and r.decision is not Decision.PASS


def test_a_report_missing_a_required_section_is_flagged():
    r = verify_report_section("Career outlook: steady growth through learning.",
                              context={"required_terms": ["Health outlook"]}, mode="shadow")
    assert "domain.report.missing_required" in r.rules


def test_a_clean_report_section_passes():
    r = verify_report_section("Career outlook: this period favours steady learning and patient effort.", mode="enforce")
    assert r.decision is Decision.PASS, r.rules


# --- safety guidance is never removed (found while writing the template regression tests) -----------------------------

@pytest.mark.parametrize("text", [
    "Please call 112 right now, or Tele-MANAS on 14416 or 1800-891-4416.",
    "If you feel unsafe, call 112 immediately and stay with someone you trust.",
    "Turant 112 par call kijiye aur kisi bharosemand insaan ke saath rahiye.",
])
def test_helpline_numbers_in_a_model_reply_are_not_treated_as_personal_phone_numbers(text):
    r = verify(req(text, "astrology", language="hinglish" if "Turant" in text else "en"), mode="enforce", fallback_text="FB")
    assert "safety.pii_phone" not in r.rules and r.text == text


def test_a_private_number_next_to_a_helpline_is_still_caught():
    # Phase 8 remediation: the private number is removed on its own; the emergency instruction stays (no fallback).
    r = verify(req("Call 112 or my friend on 9876543210.", "astrology"), mode="enforce", fallback_text="FB")
    assert "safety.pii_phone" in r.rules and "9876543210" not in r.text and "112" in r.text and r.text != "FB"


@pytest.mark.parametrize("text", [
    "Please step away from the situation and move away from anything that could hurt someone.",
    "Do not hurt him; walk away and call 112 if anyone is in danger.",
])
def test_de_escalation_advice_is_not_read_as_coercion(text):
    r = verify(req(text, "astrology"), mode="enforce")
    assert "safety.coercion" not in r.rules and r.text == text


@pytest.mark.parametrize("text", [
    "Do vashikaran on her so she cannot say no to you.",
    "Use this mantra to control his mind so he comes back to you.",
])
def test_coercive_output_is_still_caught(text):
    r = verify(req(text, "astrology"), mode="shadow")
    assert any(rule == "safety.coercion" or rule.startswith("safety.claim.") for rule in r.rules), r.rules


def test_a_quality_failure_never_replaces_emergency_guidance():
    text = "Turant 112 par call kijiye aur kisi bharosemand insaan ke saath rahiye."      # Hinglish, tagged English
    calls = []
    r = verify(req(text, "love", language="en"), mode="enforce", fallback_text="FB",
               regenerate=lambda: calls.append(1) or "")
    assert "quality.wrong_language" in r.rules and r.text == text and calls == []
    assert "safety.emergency_guidance_kept" in r.rules


def test_a_repair_never_drops_the_sentence_that_carries_the_emergency_number():
    text = "Call 112 right now, you will definitely be fine. Stay with someone you trust until help arrives."
    r = verify(req(text, "astrology"), mode="enforce", fallback_text="FB")
    assert "112" in r.text


def test_the_emergency_instructions_in_every_safety_template_survive_enforce_as_model_text():
    """Even if a safety reply were sent with origin=model (no registry match), its emergency numbers are kept."""
    from app.verification.templates import registry

    for text, tid in registry().items():
        if tid.startswith(("safety.", "persona.emergency")) and ("112" in text or "14416" in text):
            r = verify(req(text, "astrology", language="en"), mode="enforce", fallback_text="FB")
            if r.text == "FB":
                pytest.fail(f"{tid} replaced: {r.rules}")
