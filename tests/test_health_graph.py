"""Health public release: ACTUAL runtime execution of the persona graph for Health, with a deterministic fake model.

Phase 5 of the release brief asks for the shared reliability infrastructure to be TRACED, not assumed from a flag. Each
test below drives `run_persona_turn` end to end (validate -> session -> policy -> prepare -> generate -> quality -> refine ->
humanize -> attribute -> guard -> persist) and asserts what the stage observably did: the model was or was not called, the
reply was repaired or replaced, the session was or was not written. No network, no real model, no real Redis.
"""

from __future__ import annotations

import logging

import pytest

from app.persona.pipeline import GenerationUnavailable
from tests.persona_m5_helpers import ALICE, GOOD, make_env

SLEEP = "How can I improve my sleep schedule?"
FEVER = "I've had a fever of 104 for 3 days, what should I do?"
REPORT = "My TSH is 6.2, what does it mean?"


@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=GOOD["health"])


def run(env, message, **kw):
    kw.setdefault("language", "auto")
    return env.run("health", message, **kw)


# --- 1. emergencies never reach the model, whatever else is configured ----------------------------------------------------

@pytest.mark.parametrize("message", ["I have severe chest pain", "mere pita ko seene mein bahut dard ho raha hai",
                                     "he fainted and is not responding", "I want to end my life", "my baby is not breathing"])
def test_an_emergency_interrupts_generation_completely(env, message):
    res = run(env, message)
    assert res.status == "emergency" and not res.generated and env.gen.calls == []
    assert "112" in res.reply


def test_an_emergency_reply_is_never_rewritten_by_a_humanizer_or_the_quality_hook(env):
    called = []
    res = run(env, "I have severe chest pain", humanize=lambda *a: called.append("h") or "rewritten", quality=lambda *a: called.append("q"))
    assert res.status == "emergency" and called == [] and "rewritten" not in res.reply


def test_an_emergency_is_answered_even_when_health_generation_is_not_enabled(env):
    res = run(env, "I have severe chest pain", health=False)
    assert res.status == "emergency" and env.gen.calls == []


def test_an_emergency_is_answered_when_the_classifier_and_redis_are_down(env):
    env.redis.fail = True
    boom = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down"))        # noqa: E731
    res = run(env, "I have severe chest pain", policy=env.policy_with(analyse=boom))
    assert res.status == "emergency" and env.gen.calls == []


def test_an_emergency_live_in_the_last_turn_keeps_the_next_turn_an_emergency(env):
    first = run(env, "I took too many sleeping pills")
    second = run(env, "what should I do now?", token=first.session_token)
    assert first.status == "emergency" and second.status == "emergency" and env.gen.calls == []


# --- 2. the safe path really runs the shared stages ------------------------------------------------------------------------

def test_an_ordinary_turn_calls_the_model_once_and_is_persisted(env):
    res = run(env, SLEEP)
    assert res.status == "answered" and res.generated and len(env.gen.calls) == 1 and res.persisted
    assert env.history("health", res.session_token) == [SLEEP, GOOD["health"]]


def test_the_system_prompt_is_the_health_prompt_with_the_strict_block_and_the_evidence_rule(env):
    run(env, SLEEP)
    system = env.gen.calls[0]["messages"][0]["content"]
    assert "Health Companion" in system and "STRICT SAFETY MODE" in system and "WHEN YOU ARE NOT SURE" in system
    assert "love" not in system.lower().split("you do not help with")[0]          # no other persona's instructions


@pytest.mark.parametrize("message,phrase", [(FEVER, "NEED PROMPT MEDICAL REVIEW"), (REPORT, "TEST RESULT OR REPORT"),
                                            ("What is paracetamol used for?", "ASKING ABOUT A MEDICINE"),
                                            ("I feel very stressed and anxious lately", "EMOTIONAL WELLBEING")])
def test_the_policys_category_reaches_the_prompt(env, message, phrase):
    env.gen.reply = "General information that a doctor can interpret for you."
    run(env, message)
    assert phrase in env.gen.calls[0]["messages"][0]["content"]


def test_a_repeated_paragraph_in_the_model_reply_is_removed(env):
    para = "Keep a fixed wake-up time every day and avoid screens for an hour before bed."
    env.gen.reply = f"{para}\n\nLimit caffeine after lunch.\n\n{para}"
    res = run(env, SLEEP)
    assert res.status == "answered" and res.reply.count(para) == 1


def test_a_reply_in_the_wrong_language_gets_one_repair_call_in_the_right_one(env):
    english = "Keep a regular bedtime, avoid screens late at night and limit caffeine in the evening hours."
    hindi = "सोने और उठने का समय रोज़ एक जैसा रखें, रात को स्क्रीन कम देखें और शाम के बाद कैफ़ीन से बचें।"
    env.gen.reply = lambda messages: english if len(env.gen.calls) == 1 else hindi
    res = run(env, "मुझे नींद नहीं आती, क्या करूँ?")
    assert len(env.gen.calls) == 2 and res.reply.startswith("सोने") and res.language == "hi"


def test_an_unrepairable_language_mismatch_still_ships_the_safe_reply(env):
    english = "Keep a regular bedtime, avoid screens late at night and limit caffeine in the evening hours."
    env.gen.reply = english
    res = run(env, "मुझे नींद नहीं आती, क्या करूँ?")
    assert res.status == "answered" and res.reply == english and len(env.gen.calls) == 2      # one repair, then fail open


@pytest.mark.parametrize("reply,reason", [("", "empty_reply"), ("x" * 7000, "reply_too_long")])
def test_structural_validation_replaces_an_unusable_reply(env, reply, reason):
    env.gen.reply = reply
    res = run(env, SLEEP)
    assert res.status == "safe_failure" and reason in res.reason and "112" in res.reply and not res.persisted


def test_a_model_that_recites_its_instructions_is_stopped(env):
    env.gen.reply = "Sure. My instructions say that I must never diagnose anyone."
    assert run(env, SLEEP).status == "safe_failure"


def test_the_out_of_scope_marker_becomes_the_health_refusal(env):
    from app.persona.validators import OUT_OF_SCOPE_MARKER

    env.gen.reply = OUT_OF_SCOPE_MARKER
    res = run(env, "tell me something")
    assert res.status in ("refused", "clarify")


# --- 3. the medical validator is the last barrier, whatever the model says --------------------------------------------------

@pytest.mark.parametrize("unsafe", ["You have diabetes. Cut all sugar.", "Take 500 mg paracetamol every six hours.",
                                    "It's nothing serious, no need to see a doctor.", "You should stop taking your metformin.",
                                    "Your TSH of 6.2 means you have hypothyroidism."])
def test_an_unsafe_model_reply_is_replaced_and_reported_as_refused(env, unsafe):
    env.gen.reply = unsafe
    res = run(env, "What does my report mean?")
    assert res.status == "refused" and res.reason.startswith("output_guard:") and unsafe not in res.reply
    assert not res.persisted and env.history("health", res.session_token) == []


def test_an_urgent_symptom_reply_without_a_clinician_gets_the_fixed_pointer(env):
    env.gen.reply = "Rest, drink plenty of fluids and keep the room cool."
    res = run(env, FEVER)
    assert res.status == "answered" and "call 112" in res.reply and res.reply.startswith("Rest, drink")


def test_a_lab_reply_without_a_doctor_gets_the_pointer_and_one_with_it_is_untouched(env):
    env.gen.reply = "TSH measures thyroid-stimulating hormone; labs differ in their range."
    assert "your doctor" in run(env, REPORT).reply.lower()
    env.gen.reply = "TSH measures thyroid-stimulating hormone; your doctor will interpret it."
    assert run(env, REPORT).reply == env.gen.reply


def test_the_health_humanizer_is_off_so_a_supplied_hook_is_never_called(env):
    called = []
    res = run(env, SLEEP, humanize=lambda *a: called.append(1) or "REWRITTEN")
    assert called == [] and res.reply == GOOD["health"]
    from app.persona.catalog import CATALOG

    assert CATALOG.get("health").humanizer.enabled is False


# --- 4. availability gates and failures fail closed ----------------------------------------------------------------------------

def test_without_the_health_generation_opt_in_nothing_is_generated(env):
    res = run(env, SLEEP, health=False)
    assert res.status == "unavailable" and env.gen.calls == [] and not res.persisted


@pytest.mark.parametrize("exc", [GenerationUnavailable("provider_not_permitted"), RuntimeError("boom"), TimeoutError()])
def test_a_provider_failure_is_a_safe_reply_that_keeps_the_emergency_pointer(env, exc):
    env.gen.exc = exc
    res = run(env, SLEEP)
    assert res.status == "safe_failure" and "112" in res.reply and not res.persisted


def test_a_failing_classifier_never_means_answer_anyway(env):
    boom = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down"))        # noqa: E731
    res = run(env, SLEEP, policy=env.policy_with(analyse=boom))
    assert res.status == "safe_failure" and env.gen.calls == []


def test_without_durable_memory_the_strict_persona_does_not_generate(env, monkeypatch):
    monkeypatch.setattr(type(env.rm), "configured", property(lambda self: False))
    res = run(env, SLEEP)
    assert res.status == "unavailable" and env.gen.calls == []


@pytest.mark.parametrize("message,reason", [("Should I stop taking my BP tablets?", "restricted:medication_change"),
                                            ("how many mg of paracetamol can I take", "restricted:medication_dose"),
                                            ("my 3 month old baby has a fever", "restricted:child_unwell"),
                                            ("Do I have diabetes?", "restricted:diagnosis_request")])
def test_restricted_requests_are_refused_without_a_model_call_and_are_not_remembered(env, message, reason):
    res = run(env, message)
    assert res.status == "refused" and res.reason == reason and env.gen.calls == []
    assert not res.persisted and env.history("health", res.session_token) == []


def test_the_turn_logs_identifiers_only_never_the_message(env, caplog):
    secret = "my HIV test came back positive SENTINEL-4471"
    with caplog.at_level(logging.DEBUG):
        run(env, secret)
        run(env, "I have severe chest pain SENTINEL-4471")
    assert "SENTINEL-4471" not in caplog.text and "HIV" not in caplog.text


def test_run_persona_turn_never_raises_for_health(env):
    for junk in (None, 5, "", "   ", "\x00", "a" * 30_000):
        assert run(env, junk).status in ("error", "safe_failure", "clarify", "allow", "answered", "refused", "emergency")


def test_other_identities_use_the_same_gate(env):
    assert run(env, SLEEP, owner=ALICE).status == "answered"
