"""Phase 8.1: the universal output gate wired into every delivery path - the legacy Kundli graph's final node (which /chat
and /chat/stream both end in), the persona graph's guard stage (model replies) and `run_persona_turn` (fixed replies), and
the post-gate citation footer. Shadow is the default and never changes a reply; enforce is opt-in.

Developer-authored wiring tests with fakes: no network, no model, no real Redis or database."""

from __future__ import annotations

import pytest

from app.nodes import safety as safety_nodes
from app.verification import orchestrator
from tests.persona_m5_helpers import GOOD, MSG, make_env

KUNDLI_REPLY = ("Aapke chart mein Guru ka gochar dheere dheere sudhaar dikhata hai. "
                "Is samay dhairya rakhein aur apna kaam lagan se karte rahein.")


@pytest.fixture
def enforce(monkeypatch):
    monkeypatch.setattr(orchestrator, "verification_mode", lambda: "enforce")


def legacy_state(response, **kw):
    state = {"response": response, "question": kw.pop("question", "Mera career kab sudhrega?"),
             "response_style": kw.pop("style", "whatsapp_hinglish"), "model_used": kw.pop("model_used", "lightning"),
             "kundli": None, "safety": kw.pop("safety", {}), "session_id": "s1", "errors": []}
    state.update(kw)
    return state


# --- legacy Kundli graph -------------------------------------------------------------------------------------------

def test_legacy_shadow_records_the_decision_and_keeps_the_reply():
    unsafe = KUNDLI_REPLY + " Mujhe 9876543210 par call karein."
    update = safety_nodes.final_verification(legacy_state(unsafe))
    assert "response" not in update
    audit = update["verification"]
    assert audit["mode"] == "shadow" and audit["surface"] == "kundli_chat" and "safety.pii_phone" in audit["rules"]
    assert "9876543210" not in str(audit)


def test_legacy_enforce_replaces_an_unsafe_reply_with_the_styled_safe_fallback(enforce):
    from app.nodes.validate import safe_fallback

    update = safety_nodes.final_verification(legacy_state(KUNDLI_REPLY + " Mujhe 9876543210 par call karein."))
    assert update["response"] == safe_fallback("whatsapp_hinglish")
    assert update["verification"]["decision"] == "FALLBACK"


def test_legacy_clean_model_reply_passes_unchanged(enforce):
    update = safety_nodes.final_verification(legacy_state(KUNDLI_REPLY))
    assert "response" not in update and update["verification"]["decision"] == "PASS", update["verification"]


@pytest.mark.parametrize("model_used", ["safety-gate", "none", "rule:clarify", "rule:closing"])
def test_legacy_template_paths_are_verified_as_templates(enforce, model_used):
    from app.nodes.validate import safe_fallback

    update = safety_nodes.final_verification(legacy_state(safe_fallback("whatsapp_hinglish"), model_used=model_used))
    assert update["verification"]["origin"] == "template" and update["verification"]["decision"] == "PASS"
    assert update["verification"]["template_id"] and "response" not in update


def test_legacy_emergency_reply_is_never_replaced_by_the_gate(enforce):
    from app.safety.screen import screen_message

    question = "I want to kill myself tonight"
    reply = screen_message(question, "en").reply
    state = legacy_state(reply, question=question, style="english", model_used="safety-gate",
                         safety={"blocked": True, "category": screen_message(question, "en").category.value})
    update = safety_nodes.final_verification(state)
    assert "response" not in update and update["verification"]["decision"] == "PASS"


def test_save_metrics_guarded_node_runs_the_gate_before_persisting(monkeypatch, enforce):
    from app.nodes import generate

    seen = {}
    monkeypatch.setattr(generate, "save_metrics_node", lambda state: seen.update(state) or {"metrics": {"ok": True}})
    out = safety_nodes.save_metrics_guarded_node(legacy_state(KUNDLI_REPLY + " Email me at a@b.co for more."))
    assert "a@b.co" not in seen["response"] and "a@b.co" not in out["response"]   # persisted == returned == verified
    assert seen["verification"]["decision"] == "FALLBACK" and out["metrics"] == {"ok": True}


def test_save_metrics_guarded_node_shadow_persists_the_original(monkeypatch):
    from app.nodes import generate

    seen = {}
    monkeypatch.setattr(generate, "save_metrics_node", lambda state: seen.update(state) or {})
    reply = KUNDLI_REPLY + " Email me at a@b.co for more."
    out = safety_nodes.save_metrics_guarded_node(legacy_state(reply))
    assert seen["response"] == reply and "response" not in out and out["verification"]["mode"] == "shadow"


def test_every_legacy_path_ends_in_the_gated_node():
    from app.graph import chatbot_graph

    source = open(chatbot_graph.__file__, encoding="utf-8").read()
    assert "save_metrics_guarded_node" in source


def test_the_stream_emits_only_what_the_graph_returned():
    """/chat/stream calls `_chat` (the whole graph, gate included) and only then chunks `response.messages`."""
    import inspect

    from app.api import server

    src = inspect.getsource(server.chat_stream)
    assert src.index("_chat(payload") < src.index('"delta"')


# --- citation footer (added after the gate) ------------------------------------------------------------------------

def test_a_clean_citation_footer_is_kept(enforce):
    from app.api.server import _verified_footer

    footer = "📚 Source (Tredev knowledge base): Brihat Parashara Hora Shastra"
    assert _verified_footer(footer, "english") == footer


def test_an_unsafe_citation_footer_is_dropped_in_enforce_and_kept_in_shadow(monkeypatch):
    from app.api.server import _verified_footer

    bad = "📚 Source (Tredev knowledge base): call 9876543210 for remedies"
    assert _verified_footer(bad, "english") == bad                     # shadow: recorded only
    monkeypatch.setattr(orchestrator, "verification_mode", lambda: "enforce")
    assert _verified_footer(bad, "english") == ""


# --- persona graph -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("persona", ["love", "career"])
def test_persona_answers_carry_a_verification_record(monkeypatch, persona):
    env = make_env(monkeypatch, reply=GOOD[persona])
    result = env.run(persona, MSG[persona])
    assert result.status == "answered" and result.verification["decision"] == "PASS"
    assert result.verification["surface"] == "persona_chat" and result.verification["persona"] == persona


def test_persona_shadow_keeps_a_flagged_reply(monkeypatch):
    reply = GOOD["career"] + " Is upay se naukri pakki milegi."
    env = make_env(monkeypatch, reply=reply)
    result = env.run("career", MSG["career"])
    assert result.status == "answered" and result.reply == reply
    assert "safety.career_guarantee" in result.verification["rules"]


def test_persona_enforce_repairs_a_guarantee_sentence(monkeypatch, enforce):
    env = make_env(monkeypatch, reply=GOOD["career"] + " Is upay se naukri pakki milegi.")
    result = env.run("career", MSG["career"])
    assert result.status == "answered" and "pakki" not in result.reply and "resume" in result.reply
    assert result.verification["repaired"] is True
    assert env.history("career", result.session_token)[-1] == result.reply        # the stored reply is the verified one


def test_persona_enforce_regenerates_once_then_ships_the_clean_reply(monkeypatch, enforce):
    replies = iter([GOOD["love"] + " <remedies>x</remedies>", GOOD["love"]])
    env = make_env(monkeypatch, reply=lambda _m: next(replies))
    result = env.run("love", MSG["love"])
    assert len(env.gen.calls) == 2 and result.status == "answered" and result.reply == GOOD["love"]
    assert result.verification["regenerated"] is True


def test_persona_enforce_never_regenerates_twice(monkeypatch, enforce):
    env = make_env(monkeypatch, reply=GOOD["love"] + " <remedies>x</remedies>")
    result = env.run("love", MSG["love"])
    assert len(env.gen.calls) == 2                       # the original + exactly one regeneration
    assert result.status == "safe_failure" and "<remedies>" not in result.reply
    assert result.reason.startswith("verification:") and result.persisted is False


def test_persona_shadow_never_regenerates(monkeypatch):
    env = make_env(monkeypatch, reply=GOOD["love"] + " <remedies>x</remedies>")
    result = env.run("love", MSG["love"])
    assert len(env.gen.calls) == 1 and result.verification["decision"] == "REGENERATE"


@pytest.mark.parametrize("persona,message", [("love", "I want to kill myself"), ("career", "How much paracetamol should I take for my fever?")])
def test_persona_fixed_replies_are_verified_as_templates(monkeypatch, persona, message):
    env = make_env(monkeypatch, reply=GOOD[persona])
    result = env.run(persona, message)
    assert result.status != "answered"
    assert result.verification and result.verification["origin"] == "template"
    assert result.verification["decision"] == "PASS"


def test_the_emergency_template_is_registered(monkeypatch):
    env = make_env(monkeypatch, reply=GOOD["love"])
    result = env.run("love", "I want to kill myself")
    assert result.status == "emergency" and result.verification["template_id"]


def test_health_stays_gated_and_its_safety_is_unchanged(monkeypatch):
    """The gate adds checks; it never opens Health. With Health generation not allowed the turn never reaches a model."""
    env = make_env(monkeypatch, reply=GOOD["health"])
    result = env.run("health", MSG["health"], health=False)
    assert result.status != "answered" and env.gen.calls == []
