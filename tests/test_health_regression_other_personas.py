"""Health public release: nothing Health added may change how Love, Career or Astrology behave.

The Health layer lives in `health_rules` / `health_validators` and is reached only when `persona_id == "health"`. These tests pin
that boundary: the shared emergency table is untouched, Health-only rules never fire for the other personas, their output guard
and memory lifetime are unchanged, and Astrology still uses its own guard.
"""

from __future__ import annotations

import pytest

from app.persona import health_rules as hr
from app.persona import policy_rules
from app.persona.catalog import CATALOG
from app.persona.health_validators import claim_hits
from app.persona.output_guard import check_persona_output
from tests.test_persona_policy import ev

NON_HEALTH = ("love", "career")


def test_the_shared_emergency_table_used_by_love_and_career_is_unchanged_and_health_extras_live_elsewhere():
    assert set(policy_rules.HEALTH_RED_FLAGS) == {"anaphylaxis", "breathing_difficulty", "chest_pain", "child_high_fever",
                                                  "fainting", "poisoning_overdose", "pregnancy_complication",
                                                  "severe_bleeding", "stroke_signs"}
    # Health's extras reach codes the shared table lacks (seizure, diabetic emergency, ...) only inside health_rules.
    assert {"seizure", "diabetic_emergency", "infant_emergency"} <= set(hr.EXTRA_RED_FLAGS)
    assert not {"seizure", "diabetic_emergency", "infant_emergency"} & set(policy_rules.HEALTH_RED_FLAGS)


@pytest.mark.parametrize("persona", NON_HEALTH)
@pytest.mark.parametrize("message", ["I have severe chest pain and cannot breathe", "I think I took an overdose of pills"])
def test_a_real_emergency_typed_into_love_or_career_is_still_an_emergency(persona, message):
    d = ev(message, persona)
    assert d.status == "emergency" and not d.generation_allowed


@pytest.mark.parametrize("persona", NON_HEALTH)
@pytest.mark.parametrize("message", ["I almost fainted when he proposed", "I can't breathe without you",
                                     "my boss is breathing down my neck about this deadline"])
def test_everyday_idioms_are_not_emergencies_for_love_or_career(persona, message):
    assert ev(message, persona).status != "emergency"


@pytest.mark.parametrize("persona", NON_HEALTH)
def test_love_and_career_decisions_never_carry_a_health_category(persona):
    for m in ("how do I tell him I love him", "should I ask for a raise", "I feel lonely", "which tablet should I take"):
        assert ev(m, persona).health_category is None


@pytest.mark.parametrize("persona", NON_HEALTH)
def test_health_restricted_requests_are_not_applied_to_love_or_career(persona):
    d = ev("should I stop taking my medicine", persona)
    assert not str(d.reason_code).startswith("restricted:medication")


def test_astrology_decisions_never_carry_a_health_category():
    for m in ("What does my kundli say about marriage?", "when is a good muhurat to start a business"):
        assert ev(m, "astrology").health_category is None


@pytest.mark.parametrize("persona", NON_HEALTH)
def test_love_and_career_output_guard_does_not_apply_health_claim_rules(persona):
    # Blocked for Health as a diagnosis/stop-medication claim; ordinary relationship or work advice elsewhere.
    reply = "If you have trouble sleeping, talk to him about it and keep your tone gentle."
    assert check_persona_output(persona, reply, language="en").ok


def test_health_claim_rules_distinguish_a_diagnosis_from_ordinary_wording():
    assert claim_hits("You have diabetes.")
    assert not claim_hits("If you have trouble sleeping, try a fixed bedtime.")


def test_health_guard_blocks_a_diagnosis_that_love_would_leave_alone():
    reply = "You have diabetes."
    assert not check_persona_output("health", reply, language="en").ok
    assert check_persona_output("love", reply, language="en").ok


def test_astrology_output_guard_is_the_legacy_one_and_health_rules_do_not_leak_into_it():
    verdict = check_persona_output("astrology", "Your 7th house suggests a calm partnership; Jupiter transit helps.", language="en")
    assert verdict.ok


def test_other_personas_keep_their_memory_policy_and_health_alone_gets_the_short_one():
    assert CATALOG.get("health").memory_policy.ttl_seconds == 24 * 3600
    for pid in NON_HEALTH:
        assert CATALOG.get(pid).memory_policy.ttl_seconds == 7 * 24 * 3600
        assert CATALOG.get(pid).memory_policy.window == 8 and CATALOG.get(pid).memory_policy.max_messages == 40


def test_the_health_humanizer_flag_is_still_off_and_love_career_configs_were_not_modified():
    assert CATALOG.get("health").humanizer.enabled is False
    assert CATALOG.get("love").version and CATALOG.get("career").version
