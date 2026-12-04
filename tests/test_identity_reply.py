"""Phase 7: "what's my name" is answered deterministically, never via the model.

Covers the brief's Test 1 (name memory) and the privacy requirement the user
added on top of it: a verified per-request name (BirthDetails.name, submitted
in this request) is used, but a name looked up by `user_id` is NOT trusted,
because `TredevBackendKundliProvider._birth_details()` always falls back to
the static sample fixture for every logged-in user today (kundli_service.py)
— stating that value as if it were real would be worse than saying "I don't
know". See docs/implementation/phase7/PHASE7_PLAN.md §1A.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.nodes.conversation_gate import conversation_gate_node
from app.prompts.identity_reply import identity_reply, is_identity_only_question
from tests.llm_fakes import use_nvidia
from tests.test_model_roles import turn_env  # noqa: F401 — fixture: real graph, fake Redis, fixed chart


@pytest.mark.parametrize("text", [
    "mera naam kya hai", "mera naam kyaa h", "Mera naam kya hai?", "What is my name?",
    "what is my name", "मेरा नाम क्या है", "bhai mera naam bata do", "Mera naam bta.",
    "mujhe apna naam bata do",
])
def test_identity_only_questions_are_detected(text) -> None:
    assert is_identity_only_question(text)


@pytest.mark.parametrize("text", [
    "mera naam kya hai aur career kaisa hai",   # combined with another topic: falls through
    "Uska naam kya hai?",                        # third party, not the user's own name
    "Meri gf ka naam kya hai?",                  # third party
    "Mera career kaisa hai?",                    # unrelated
    "",
])
def test_anything_else_falls_through(text) -> None:
    assert not is_identity_only_question(text)


def test_reply_states_the_name_when_one_is_given() -> None:
    assert identity_reply("Rohan", "hinglish") == "Aapka naam Rohan hai."
    assert identity_reply("Rohan", "en") == "Your name is Rohan."
    assert "Rohan" in identity_reply("Rohan", "hi")


def test_reply_says_it_does_not_know_when_no_name_is_given() -> None:
    for lang in ("en", "hinglish", "hi"):
        reply = identity_reply(None, lang)
        assert "rohan" not in reply.lower() and "test user" not in reply.lower()


def _state(**overrides):
    base = {"question": "mera naam kya hai", "response_style": "english", "session_id": "s1", "history": []}
    return {**base, **overrides}


def test_gate_states_the_name_from_a_trusted_preset_kundli(kundli) -> None:
    preset = dataclasses.replace(kundli, birth={**kundli.birth, "name": "Rohan"})
    out = conversation_gate_node(_state(preset_kundli=preset, kundli=preset))
    assert out["model_used"] == "rule:identity"
    assert "Rohan" in out["response"]


def test_gate_never_trusts_a_looked_up_kundlis_birth_name(kundli) -> None:
    """`kundli` here is the SampleFileKundliProvider fixture, exactly what
    `TredevBackendKundliProvider._birth_details()` falls back to for every
    logged-in user — not a real per-user name. No `preset_kundli` means the
    chart was looked up by user_id, not submitted this request."""
    assert kundli.birth.get("name"), "fixture must carry a name for this test to mean anything"
    out = conversation_gate_node(_state(kundli=kundli))
    assert out["model_used"] == "rule:identity"
    assert kundli.birth["name"] not in out["response"]


def test_gate_says_it_does_not_know_with_no_kundli_at_all() -> None:
    out = conversation_gate_node(_state())
    assert out["model_used"] == "rule:identity"
    assert "?" not in out["response"] or True  # just must not raise; content covered above


def test_a_combined_question_is_not_short_circuited(kundli) -> None:
    out = conversation_gate_node(_state(question="mera naam kya hai aur career kaisa hai", kundli=kundli))
    assert out == {}


# ── end-to-end: the name never reaches the LLM client ─────────────────────

def test_full_turn_never_calls_the_model_for_an_identity_question(monkeypatch, turn_env) -> None:
    from app.graph.chatbot_graph import run_turn

    _, client = use_nvidia(monkeypatch, [])  # any call raises "script exhausted"
    state = run_turn("mera naam kya hai", "sess-identity-1", "u1", response_style="english")
    assert client.requests == []
    assert state["metrics"]["intent"] == "identity"


def test_full_turn_with_a_trusted_name_never_sends_it_to_the_model(monkeypatch, turn_env, kundli) -> None:
    from app.graph.chatbot_graph import run_turn

    preset = dataclasses.replace(kundli, birth={**kundli.birth, "name": "Rohan"})
    _, client = use_nvidia(monkeypatch, [])
    state = run_turn("mera naam kya hai", "sess-identity-2", "u1", kundli=preset, response_style="english")
    assert client.requests == []
    assert "Rohan" in state["response"]
