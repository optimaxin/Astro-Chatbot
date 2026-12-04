"""Phase 5B — Conversational Continuity Remediation (2026-12-04).

The TOP5-001..014 matrix required by the Phase 5 brief: 14 deterministic, offline cases exercising
`app.nodes.topic_memory.resolve_reference` directly, covering the TSW2-004 (unrecognised-subject
deferral) and AMB2-008 (widened pronoun-ambiguity rule) fixes plus the surrounding behaviour the brief
asks to be reconfirmed unchanged (relationship-pronoun continuation, assistant-text non-authority,
history-window boundary). No LLM call anywhere in this file — see `PHASE5_TOPIC_CONTINUITY_TEST_
RESULTS.md` for the full input/expected/actual table this file's results feed into.
"""

from __future__ import annotations

from app.memory.redis_memory import Message
from app.nodes.topic_memory import LOOKBACK_MESSAGES, resolve_reference


def _hist(*pairs: tuple[str, str]) -> list[Message]:
    return [Message(role=role, content=content, timestamp=float(i)) for i, (role, content) in enumerate(pairs, 1)]


def test_top5_001_single_clear_topic_then_contextual_followup_resolves_correctly() -> None:
    h = _hist(("user", "Meri shaadi kab hogi?"), ("assistant", "..."))
    r = resolve_reference("Kitni age mein?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "marriage"


def test_top5_002_unrecognised_topic_message_does_not_inherit_the_previous_topic() -> None:
    """TSW2-004 itself: 'education' has no keyword anywhere; topic_memory must defer (None), not
    silently carry the prior 'relationship' topic onto an unrelated question."""
    h = _hist(("user", "Tell me about my relationship."), ("assistant", "..."))
    r = resolve_reference("How was my education indicated?", h)
    assert r is None


def test_top5_003_clear_new_topic_is_a_correct_switch() -> None:
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Meri shaadi kab hogi?", h)
    assert r is None     # names its own topic (marriage); the normal classifier switches cleanly


def test_top5_004_two_non_relationship_topics_plus_pronoun_asks_for_clarification() -> None:
    """AMB2-008 itself."""
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Paisa kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Uska kya hoga?", h)
    assert r is not None and r.ambiguous and set(r.candidates) == {"career", "finance"}


def test_top5_005_pronoun_with_one_clear_antecedent_resolves() -> None:
    h = _hist(("user", "Meri girlfriend ke baare mein batao."), ("assistant", "..."))
    r = resolve_reference("Uska naam kya hoga?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "love"


def test_top5_006_relationship_pronoun_continuing_the_relationship_topic_is_preserved() -> None:
    h = _hist(("user", "Meri finance kaisi rahegi?"), ("assistant", "..."),
              ("user", "Mera relationship bhi?"), ("assistant", "..."))
    r = resolve_reference("Uske baare mein aur batao.", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "relationship"


def test_top5_007_ambiguous_message_after_multiple_topic_switches_is_not_arbitrarily_resolved() -> None:
    """Three switches (career -> marriage -> finance), then a person-pronoun: the two most recent
    non-relationship candidates still make this genuinely unclear — must ask, not pick one."""
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Meri shaadi kab hogi?"), ("assistant", "..."),
              ("user", "Paisa kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Uska kya hoga?", h)
    assert r is not None and r.ambiguous


def test_top5_008_hindi_contextual_followup() -> None:
    h = _hist(("user", "मेरी शादी कब होगी?"), ("assistant", "..."))
    r = resolve_reference("कितनी उम्र में?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "marriage"


def test_top5_009_hinglish_contextual_followup() -> None:
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Paisa kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("Aur agle 2 saal?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "finance"


def test_top5_010_english_contextual_followup() -> None:
    h = _hist(("user", "What is my Lagna?"), ("assistant", "..."))
    r = resolve_reference("And what does that mean for me?", h)
    assert r is not None and not r.ambiguous and r.resolved_topic == "general_astrology"


def test_top5_011_assistant_mentioned_topic_is_never_authoritative() -> None:
    """Context-trust rule (module docstring): only the user's OWN messages are scanned. An assistant
    turn naming 'marriage' and 'career' must not make either one a resolvable candidate — the user
    never raised a topic of their own, so a bare pronoun after this has nothing to resolve against."""
    h = _hist(("user", "Hii, kaise ho?"),
              ("assistant", "I see you might be curious about marriage and career."))
    r = resolve_reference("Uska kya hoga?", h)
    assert r is not None and r.ambiguous and r.candidates == []


def test_top5_012_topic_beyond_the_history_window_is_not_inherited() -> None:
    """The real topic-bearing message is pushed outside LOOKBACK_MESSAGES by enough filler turns;
    it must become invisible to topic_memory, exactly as it already is to the rest of the pipeline."""
    pairs: list[tuple[str, str]] = [("user", "Meri shaadi kab hogi?"), ("assistant", "...")]
    for _ in range(LOOKBACK_MESSAGES):
        pairs.append(("user", "Hii, kaise ho?"))
        pairs.append(("assistant", "Main theek hoon."))
    h = _hist(*pairs)
    r = resolve_reference("Kitni age mein?", h)
    assert r is not None and r.ambiguous and r.candidates == []    # "marriage" has scrolled out of view


def test_top5_013_clear_topic_switch_after_a_long_discussion_takes_precedence() -> None:
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."),
              ("user", "Kab tak?"), ("assistant", "..."),
              ("user", "Samajh nahi aaya, phir se bolo."), ("assistant", "..."))
    r = resolve_reference("Meri shaadi kab hogi?", h)
    assert r is None     # names its own topic (marriage); the new topic wins, unconditionally


def test_top5_014_unrecognised_subject_defers_rather_than_fabricating_context() -> None:
    """Same mechanism as TOP5-002/TSW2-004, confirmed with an unrelated chart fixture: topic_memory's
    job here ends at NOT fabricating a backfilled topic — whether the downstream classifier then asks
    the user or answers directly from the message's own content is out of this module's scope and is
    not re-asserted here (see PHASE5_LIMITATIONS.md)."""
    h = _hist(("user", "Mera career kaisa rahega?"), ("assistant", "..."))
    r = resolve_reference("What about my studies this semester?", h)
    assert r is None
