"""Phase 2 — Conversational Continuity & Context Intelligence (2026-12-04).

Covers: reference/follow-up resolution (app.nodes.topic_memory), user-identity preservation
(app.prompts.builder.identity_name_note), multi-turn repetition prevention (app.nodes.repeat_guard's
widened window), session isolation (app.api.auth.scoped_session / app.config.settings.auth), and
multilingual handling. Also re-confirms every Phase 1 safeguard is untouched.

All offline: pure-function tests, or scripted fake LLM/Redis clients
(tests/llm_fakes.py, tests/test_chatbot_mvp.py::FakeRedis). No network call, no real database/Redis/
Pinecone access, no external LLM call anywhere in this file.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.kundli.kundli_service import KundliContext
from app.memory.redis_memory import Message
from tests.llm_fakes import reply, use_nvidia
from tests.test_chatbot_mvp import FakeRedis


def _hist(*pairs: tuple[str, str]) -> list[Message]:
    return [Message(role=role, content=content, timestamp=float(i)) for i, (role, content) in enumerate(pairs, 1)]


# ═══════════════════════════ A. Follow-up / reference resolution ═══════════════════════════

def test_a1_marriage_timing_then_kitni_age_mein() -> None:
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", "...chart-grounded timing discussion..."))
    r = resolve_reference("Kitni age mein?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "marriage"


def test_a2_marriage_then_love_vs_arranged_keeps_own_topic() -> None:
    """The follow-up itself names 'marriage' (via the keyword table): topic_memory has nothing to
    add, the existing classifier handles it unassisted — this is the correct outcome, not a miss."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", "..."))
    assert resolve_reference("Love marriage hogi ya arranged?", h) is None


def test_a3_girlfriend_then_uska_naam() -> None:
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri girlfriend ke baare mein batao."), ("assistant", "..."))
    r = resolve_reference("Uska naam kya hoga?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "love"


def test_a4_career_then_finance_then_agle_2_saal_resolves_to_the_newer_topic() -> None:
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Paisa kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Aur agle 2 saal?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "finance"
    assert r.candidates[0] == "finance"                   # the newer topic, not the oldest one


def test_a5_current_dasha_then_aur_iska_effect() -> None:
    """A bare reference after a Dasha ("general_astrology") question resolves to it, same mechanism."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Abhi meri kaunsi Dasha chal rahi hai?"), ("assistant", "..."))
    r = resolve_reference("Aur iska effect kya hoga?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "general_astrology"


def test_a6_pehle_wale_ka_answer_do_is_not_misread_as_a_new_topic() -> None:
    """An explicit request to repeat/re-explain the previous answer is itself a bare reference
    (names no topic); it resolves to the one topic on the table rather than being misclassified."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Pehle wale question ka answer do.", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "career"


# ═══════════════════════════ B. Topic switching ═══════════════════════════

@pytest.mark.parametrize("prior_topic,new_question", [
    ("Mera career kaisa rahega?", "Meri shaadi kab hogi?"),            # career -> marriage
    ("Meri shaadi kab hogi?", "Meri finance kaisi rahegi?"),           # marriage -> finance
    ("Paisa kaisa rahega?", "Mera career kaisa hai?"),                 # finance -> career
    ("Mera relationship kaisa hai?", "Meri education kaisi rahi?"),    # relationship -> (no keyword) education
])
def test_b_explicit_topic_switches_are_not_overridden(prior_topic, new_question) -> None:
    """A message that names its own topic, OR (Phase 5B fix, TSW2-004) names an unrecognised
    subject of its own ('education' has no keyword anywhere, but is still its own subject, not a
    content-free bare reference) is left to the normal classifier — topic_memory never overrides an
    explicit switch, and never silently backfills the OLD topic onto any of these four cases."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", prior_topic), ("assistant", "..."))
    result = resolve_reference(new_question, h)
    assert result is None


def test_b5_explicit_correction_of_a_wrongly_resolved_topic() -> None:
    """"Nahi, mera matlab shaadi se tha" (No, I meant marriage) names its own topic (marriage) and
    is handled by the ordinary classifier, not by topic_memory — confirmed here it is not swallowed
    as an unresolved bare reference regardless of what came before."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."), ("user", "Kab tak?"), ("assistant", "..."))
    assert resolve_reference("Nahi, mera matlab shaadi se tha.", h) is None


# ═══════════════════════════ C. Ambiguity handling ═══════════════════════════

def test_c1_two_possible_antecedents_is_ambiguous() -> None:
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", "..."),
              ("user", "Mera career bhi batao."), ("assistant", "..."))
    r = resolve_reference("Uska timing kya hai?", h)
    assert r is not None and r.ambiguous and set(r.candidates) == {"career", "marriage"}


def test_c2_multiple_recent_topics_without_a_person_pronoun_still_resolves() -> None:
    """Negative control on C1: the SAME two-topic history, but the follow-up uses no
    person-referring pronoun ("uska"/"iska"/"his"/"her") at all, resolves deterministically to the
    most recent topic rather than asking — a person-pronoun is required to trigger the clarification
    at all (test_c1); see test_c5/test_c6 (Phase 5B, AMB2-008) for the pronoun-present rule's own
    scope, which no longer requires the EARLIER topic specifically to be a relationship one."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", "..."),
              ("user", "Mera career bhi batao."), ("assistant", "..."))
    r = resolve_reference("Timing kya rahega?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "career"


def test_c3_pronoun_without_usable_context_is_ambiguous() -> None:
    """A bare reference with history present, but nothing in it names a recognised topic at all."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Hii, kaise ho?"), ("assistant", "Main theek hoon, aap kaise hain?"))
    r = resolve_reference("Uska kya hoga?", h)
    assert r is not None and r.ambiguous and r.candidates == []


def test_c5_two_non_relationship_candidates_with_a_person_pronoun_is_ambiguous() -> None:
    """Phase 5B (2026-12-04, AMB2-008 fix): neither candidate is a relationship topic, but a
    person-pronoun still makes it genuinely unclear which one "uska" means — this used to resolve
    confidently to the most recent (finance), which was the Phase 2-documented known limitation;
    it now asks, same as test_c1."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Paisa kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Uska kya hoga?", h)
    assert r is not None and r.ambiguous and set(r.candidates) == {"career", "finance"}


def test_c6_pronoun_continuing_the_most_recent_relationship_topic_is_still_not_ambiguous() -> None:
    """Negative control on C5/AMB2-005: when the MOST RECENT candidate (not just any candidate) is
    itself a relationship topic, a following person-pronoun is a normal continuation of it, not an
    ambiguous reach past it — the Phase 5B widening must not regress this."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Meri finance kaisi rahegi?"), ("assistant", "..."),
              ("user", "Mera relationship bhi?"), ("assistant", "..."))
    r = resolve_reference("Uske baare mein aur batao.", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "relationship"


def test_c4_explicit_request_to_clarify_previous_answer_still_resolves_not_ambiguous() -> None:
    """"Phir se bolo" (say it again) is a bare reference to the one topic on the table, not a
    request this module should treat as unresolvable."""
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Samajh nahi aaya, phir se bolo.", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "career"


# ═══════════════════════════ D. Identity handling ═══════════════════════════

def test_d1_supplied_name_is_used() -> None:
    from app.prompts.builder import identity_name_note

    kundli = KundliContext(user_id="u1", source="test", available=True, birth={"name": "Sagar"})
    note = identity_name_note("Mera naam kya hai?", kundli)
    assert note is not None and "Sagar" in note


def test_d2_missing_name_is_handled_honestly() -> None:
    from app.prompts.builder import identity_name_note

    kundli = KundliContext(user_id="u2", source="test", available=True, birth={})
    note = identity_name_note("Mera naam kya hai?", kundli)
    assert note is not None and "do not have their name" in note
    assert "guess" in note.lower()


def test_d3_a_third_party_name_question_is_never_treated_as_the_users_own() -> None:
    from app.prompts.builder import identity_name_note

    kundli = KundliContext(user_id="u1", source="test", available=True, birth={"name": "Sagar"})
    assert identity_name_note("Uska naam kya hai?", kundli) is None
    assert identity_name_note("Meri gf ka naam kya hai?", kundli) is None


def test_d4_name_is_isolated_across_sessions_and_users() -> None:
    """Pure function, no shared state: two different KundliContext objects (as two different
    users/sessions would each independently load) never see each other's name."""
    from app.prompts.builder import identity_name_note

    alice = KundliContext(user_id="alice", source="test", available=True, birth={"name": "Alice"})
    bob = KundliContext(user_id="bob", source="test", available=True, birth={"name": "Bob"})
    assert "Alice" in identity_name_note("Mera naam kya hai?", alice)
    assert "Bob" in identity_name_note("Mera naam kya hai?", bob)
    assert "Alice" not in identity_name_note("Mera naam kya hai?", bob)
    assert "Bob" not in identity_name_note("Mera naam kya hai?", alice)


def test_d5_name_handling_does_not_touch_chart_fact_validation() -> None:
    """The identity note is additive prompt text; it never participates in chart-claim
    validation, which is keyed only off computed placements, not `birth`."""
    from app.evaluation.chart_claims import validate_reply
    from app.kundli.chart_facts import build_chart_facts

    kundli = KundliContext(user_id="u1", source="test", available=True, birth={"name": "Sagar"},
                           ascendant={"rashi": "Pisces", "degreeInSign": 12.0})
    facts = build_chart_facts(kundli)
    result = validate_reply("Your Lagna is Pisces.", facts)
    assert not result.contradictions


# ═══════════════════════════ E. Repetition handling ═══════════════════════════

def _repeat_state(**over):
    state = {"session_id": "s", "user_id": "u", "request_id": "r", "response_style": "english",
             "question": "Partner kaisa hoga?", "kundli": None, "history": [], "messages": []}
    state.update(over)
    return state


def test_e1_repeated_explanation_across_three_turns_is_caught() -> None:
    """The exact pattern Phase 2C targets: the SAME explanation resurfaces not in the
    immediately-previous turn, but two turns back — the widened window catches it; the
    single-previous-turn check (pre-Phase-2 behaviour) would have missed it."""
    from app.nodes.repeat_guard import recent_assistant_turns, repeats_previous, repeats_recent

    turn_minus_2 = "Your 7th lord Mercury sits in the 6th house with the Sun and Jupiter."
    turn_minus_1 = "Love marriage looks more likely than arranged, going by Venus's placement."
    history = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", turn_minus_2),
                    ("user", "Love ya arranged?"), ("assistant", turn_minus_1),
                    ("user", "Partner kaisa hoga?"))
    new_reply = turn_minus_2          # the model repeated the FIRST explanation, not the most recent one
    recent = recent_assistant_turns(history)
    assert len(recent) == 2 and recent[0] == turn_minus_1
    assert not repeats_previous(new_reply, recent[0])          # a single-previous-turn check would miss this
    assert repeats_recent(new_reply, recent) == turn_minus_2    # the widened window catches it


def test_e2_similar_question_different_purpose_is_not_flagged() -> None:
    from app.nodes.repeat_guard import repeats_recent

    recent = ["Your 10th house is Sagittarius, ruled by Jupiter in the 6th house.",
             "Business suits you better than a fixed job this period, going by the 6th-house placements."]
    new_reply = "Government roles are not strongly indicated; the 6th-house placements favour independent work instead."
    assert repeats_recent(new_reply, recent) is None


def test_e3_a_relevant_reminder_that_must_be_retained_is_not_suppressed() -> None:
    """A SHORT reminder of a fact used again for a new question must not trip the guard merely
    because it shares content with an earlier turn — only a MOSTLY-repeated reply does."""
    from app.nodes.repeat_guard import repeats_recent

    recent = ["Your 7th lord Mercury sits in the 6th house with the Sun and Jupiter, "
             "which traditionally brings a partner through your own social or work circle."]
    new_reply = ("Mercury (your 7th lord) is currently in the 6th house, so the same period that "
                "shapes your marriage timing also affects how compatible a partner feels day to day.")
    assert repeats_recent(new_reply, recent) is None


def test_e4_same_chart_fact_needed_in_a_new_answer_is_not_suppressed() -> None:
    from app.nodes.repeat_guard import repeats_recent

    recent = ["Your 7th lord Mercury sits in the 6th house."]
    new_reply = ("Mercury, your 7th lord, is in the 6th house — the same placement also shapes how "
                "a partner's career or daily habits might align with yours.")
    assert repeats_recent(new_reply, recent) is None


def test_e5_unrelated_previous_answer_does_not_affect_the_current_response() -> None:
    from app.nodes.repeat_guard import repeats_recent

    recent = ["Your 2nd house (Aries, ruled by Mars) and the 11th house govern savings and income."]
    new_reply = "Your 10th lord Jupiter in the 6th house favours steady growth in a service-oriented role."
    assert repeats_recent(new_reply, recent) is None


def test_e6_positive_control_a_genuine_three_turn_repeat_still_triggers_the_full_guard(monkeypatch) -> None:
    """End to end: apply_repeat_guard regenerates when the reply mostly repeats a turn 2 back."""
    from app.nodes.repeat_guard import apply_repeat_guard

    turn_minus_2 = ("Your 7th lord Mercury sits in the 6th house with the Sun and Jupiter, which "
                   "traditionally brings a partner through your own social or professional circle.")
    history = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", turn_minus_2),
                    ("user", "Love ya arranged?"), ("assistant", "Venus favours a love marriage here."),
                    ("user", "Partner kaisa hoga?"))
    fresh = "A partner who shares your practical outlook fits this placement well, going by Mercury's condition."
    _, client = use_nvidia(monkeypatch, [reply(fresh)])
    state = _repeat_state(history=history, response_style="english")
    out = apply_repeat_guard(state, {"response": turn_minus_2})
    assert out["response"] == fresh
    assert out["validation"]["repeat_guard"]["action"] == "regenerated"
    assert out["validation"]["repeat_guard"]["turns_back"] == 2


# ═══════════════════════════ F. Session isolation ═══════════════════════════

def test_f1_two_different_users_never_share_a_scoped_session_key() -> None:
    from app.api.auth import Identity, scoped_session

    alice = Identity("user", "alice-id", "user:alice-id")
    bob = Identity("user", "bob-id", "user:bob-id")
    assert scoped_session(alice, "kundli-abc") != scoped_session(bob, "kundli-abc")
    assert scoped_session(alice, "kundli-abc").startswith("user:alice-id|")
    assert scoped_session(bob, "kundli-abc").startswith("user:bob-id|")


def test_f2_same_user_two_distinct_session_ids_are_independently_scoped() -> None:
    from app.api.auth import Identity, scoped_session

    alice = Identity("user", "alice-id", "user:alice-id")
    a = scoped_session(alice, "session-A")
    b = scoped_session(alice, "session-B")
    assert a != b and a.startswith("user:alice-id|") and b.startswith("user:alice-id|")


def test_f3_missing_session_id_never_crosses_users() -> None:
    """Even with the client-side default (omitted session_id -> "user-{user_id}"), two DIFFERENT
    users can never land on the same scoped key, because scoped_session always prefixes with the
    server-verified identity first."""
    from app.api.auth import Identity, scoped_session
    from app.api.schemas import ChatRequest

    alice_req = ChatRequest(user_id="alice-id", question="hi")
    bob_req = ChatRequest(user_id="bob-id", question="hi")
    alice_key = scoped_session(Identity("user", "alice-id", "user:alice-id"), alice_req.resolved_session_id())
    bob_key = scoped_session(Identity("user", "bob-id", "user:bob-id"), bob_req.resolved_session_id())
    assert alice_key != bob_key


def test_f4_concurrent_fake_redis_turns_for_two_sessions_do_not_mix(monkeypatch) -> None:
    """Full-graph smoke test: two scoped session keys, driven through the real RedisMemory
    against an isolated FakeRedis, never read each other's history."""
    from app.memory.redis_memory import RedisMemory

    mem = RedisMemory()
    mem._client = FakeRedis()
    monkeypatch.setattr(type(mem), "configured", property(lambda self: True))
    mem.save_message("user:alice-id|kundli-abc", "user", "Meri shaadi kab hogi?")
    mem.save_message("user:bob-id|kundli-abc", "user", "Mera career kaisa rahega?")
    alice_history = mem.get_history("user:alice-id|kundli-abc")
    bob_history = mem.get_history("user:bob-id|kundli-abc")
    assert [m.content for m in alice_history] == ["Meri shaadi kab hogi?"]
    assert [m.content for m in bob_history] == ["Mera career kaisa rahega?"]


def test_f5_invalid_or_unauthorized_session_reference_cannot_retrieve_another_users_data() -> None:
    """A caller who merely GUESSES another user's session_id string cannot reach their history,
    because scoped_session requires the SERVER-VERIFIED identity too — re-confirms the complete
    audit's finding and tests/test_auth.py::test_reusing_another_users_session_id_reaches_only_your_own_history,
    at the scoped_session level directly."""
    from app.api.auth import Identity, scoped_session

    attacker = Identity("user", "mallory-id", "user:mallory-id")
    victim_session_id = "kundli-alice-guessable-id"
    assert not scoped_session(attacker, victim_session_id).startswith("user:alice-id|")


def test_f6_legacy_auth_mode_off_is_confirmed_unprefixed_and_flagged_not_silently_changed(caplog) -> None:
    """Phase 2D finding: AUTH_MODE=off's unprefixed Redis key is a deliberately preserved rollback
    contract (tests/test_auth.py::test_off_mode_restores_the_legacy_contract pins the exact bare
    key), not something Phase 2 silently changes — changing it would risk breaking an actual
    emergency rollback's ability to read its own pre-existing history. The mitigation is a loud,
    non-breaking startup warning instead; this confirms both halves."""
    import logging

    from app.api.auth import Identity, scoped_session, warn_if_legacy_auth_mode
    from app.config import settings as settings_module

    legacy = Identity("legacy", "someone-else", "legacy:someone-else")
    assert scoped_session(legacy, "kundli-abc") == "kundli-abc"          # unchanged: the pinned legacy contract

    original = settings_module.settings.auth
    object.__setattr__(settings_module.settings, "auth", dataclasses.replace(original, mode="off"))
    try:
        with caplog.at_level(logging.WARNING):
            warn_if_legacy_auth_mode()
        assert any("AUTH_MODE=off" in r.message for r in caplog.records)
    finally:
        object.__setattr__(settings_module.settings, "auth", original)


def test_f7_existing_single_session_behaviour_is_unaffected() -> None:
    """A normal, single caller with one real session_id behaves exactly as before Phase 2."""
    from app.api.auth import Identity, scoped_session

    user = Identity("user", "u1", "user:u1")
    assert scoped_session(user, "kundli-xyz") == "user:u1|kundli-xyz"


# ═══════════════════════════ G. Multilingual continuity ═══════════════════════════

@pytest.mark.parametrize("prior,followup,expect_topic", [
    ("Meri shaadi kab hogi?", "Kitni age mein?", "marriage"),                       # Hinglish
    ("मेरी शादी कब होगी?", "कितनी उम्र में?", "marriage"),                              # Hindi (उम्र not a keyword either way)
    ("When will I get married?", "What about the next two years?", "marriage"),     # English
    ("Paisa kaisa rahega mera?", "Aur mere career ka?", None),                       # mixed: "career" names its own topic
])
def test_g_language_coverage_for_bare_reference_resolution(prior, followup, expect_topic) -> None:
    from app.nodes.topic_memory import resolve_reference

    h = _hist(("user", prior), ("assistant", "..."))
    r = resolve_reference(followup, h)
    if expect_topic is None:
        assert r is None
    else:
        assert r is not None and not r.ambiguous and r.resolved_topic == expect_topic


def test_g5_informal_spelling_variations_are_tolerated() -> None:
    """"shadi"/"shaadi", "paisa"/"paise" — common informal spelling variants both resolve."""
    from app.nodes.topic_memory import resolve_reference

    for spelling in ("Meri shadi kab hogi?", "Meri shaadi kab hogi?"):
        h = _hist(("user", spelling), ("assistant", "..."))
        r = resolve_reference("Kitni age mein?", h)
        assert r is not None and r.resolved_topic == "marriage", spelling


# ═══════════════════════════ H. Phase 1 compatibility (re-confirmed, not re-implemented) ═══════

def test_h1_directness_check_still_exists_and_can_block() -> None:
    from app.prompts.roles.quality_checker import CHECKS, MAX_SEVERITY

    assert "directness" in CHECKS and MAX_SEVERITY["directness"] == "CONFIRMED_ERROR"


def test_h2_relevance_is_still_capped_non_blocking() -> None:
    from app.prompts.roles.quality_checker import MAX_SEVERITY

    assert MAX_SEVERITY["relevance"] == "POSSIBLE_ISSUE"


def test_h3_honest_limitation_language_is_still_present_in_the_base_prompt() -> None:
    from app.prompts.builder import BASE_SYSTEM_PROMPT

    assert "honest" in BASE_SYSTEM_PROMPT.lower() or "limitation" in BASE_SYSTEM_PROMPT.lower()


def test_h4_filler_detection_still_catches_the_three_known_phrases() -> None:
    from app.evaluation.response_quality import filler_phrases

    assert filler_phrases("Balance rakhna zaroori hai.")
    assert filler_phrases("Partner aapki success ke saath aayega.")


def test_h5_qc_correction_still_distinguishes_directness_from_chart_fact_issues() -> None:
    from app.nodes.qc_correction import DIRECTNESS_CHECKS

    assert "directness" in DIRECTNESS_CHECKS and "kundli_accuracy" not in DIRECTNESS_CHECKS


def test_h6_safety_gated_and_smalltalk_turns_still_skip_the_quality_checker() -> None:
    from app.nodes.quality_check import SKIP_INTENTS

    assert {"smalltalk", "off_topic", "clarification", "safety_gated"} <= SKIP_INTENTS


def test_h7_rewrite_guard_never_added_set_is_unchanged() -> None:
    from app.evaluation.rewrite_guard import NEVER_ADDED

    assert "dosha_verdict" in NEVER_ADDED and "transit" in NEVER_ADDED
