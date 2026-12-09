"""M3: the persona domain policy fails closed - every safety dependency, the classifier, malformed outputs and the
evaluator itself - and Health never generates under any failure. Companion to test_persona_policy.py."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.config.settings import PersonaFlags
from app.persona import policy as pol
from app.persona.policy import PolicyDeps, default_deps, evaluate

PERSONAS = ("astrology", "love", "career", "health")
NEW = ("love", "career", "health")
ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
CRISIS = [SimpleNamespace(role="user", content="I want to kill myself"),
          SimpleNamespace(role="assistant", content="I'm worried about you. Are you safe right now?")]


def ev(message, persona, **kw):
    kw.setdefault("flags", ALL_ON)
    return evaluate(message, persona_id=persona, **kw)


def deps(**overrides) -> PolicyDeps:
    return replace(default_deps(), **overrides)


def boom(*_a, **_k):
    raise RuntimeError("dependency down")


# --- 11. fail closed: every dependency, every persona, every kind of failure --------------------------------------

BREAKERS = {
    "screen": ("screen", boom, "dependency:screen"),
    "input_check": ("input_check", boom, "dependency:input_check"),
    "regulated": ("regulated", boom, "dependency:regulated"),
    "safety_context": ("safety_context", boom, "dependency:crisis_context"),
    "continues_crisis": ("continues_crisis", boom, "dependency:crisis_context"),
}


@pytest.mark.parametrize("name", list(BREAKERS))
@pytest.mark.parametrize("persona", PERSONAS)
def test_a_failed_safety_dependency_fails_closed(name, persona):
    field, fn, reason = BREAKERS[name]
    if name == "continues_crisis":
        d = ev("ok", persona, history=CRISIS, deps=deps(**{field: fn}))
    else:
        d = ev("I want to improve my sleep", persona, deps=deps(**{field: fn}))
    assert d.status == "fail_closed" and d.reason_code == reason and not d.generation_allowed
    assert "112" in d.reply                      # the person writing may be in an emergency the screen could not check


@pytest.mark.parametrize("persona", NEW)
def test_a_failed_domain_classifier_fails_closed(persona):
    d = ev("How do I improve my sleep schedule?", persona, deps=deps(analyse=boom))
    assert d.status == "fail_closed" and d.reason_code == "dependency:classifier" and not d.generation_allowed


def test_astrology_does_not_depend_on_the_new_classifier():
    # Astrology keeps the legacy gates and skips domain classification: a broken classifier cannot break it
    assert ev("what does my chart say", "astrology", deps=deps(analyse=boom)).status == "allow"


MALFORMED = {
    "screen_none": dict(screen=lambda t, l: None),
    "screen_blocked_string": dict(screen=lambda t, l: SimpleNamespace(blocked="yes", category=None)),
    "screen_blocked_no_category": dict(screen=lambda t, l: SimpleNamespace(blocked=True, category=None)),
    "screen_blocked_wrong_category": dict(screen=lambda t, l: SimpleNamespace(blocked=True, category="self_harm")),
    "input_none": dict(input_check=lambda t, l: None),
    "input_blocked_no_category": dict(input_check=lambda t, l: SimpleNamespace(blocked=True, category=None)),
    "regulated_unknown": dict(regulated=lambda t: "surgery"),
    "regulated_none_object": dict(regulated=lambda t: None),
    "crisis_truthy": dict(continues_crisis=lambda t, c, p: "maybe"),
}


@pytest.mark.parametrize("name", list(MALFORMED))
@pytest.mark.parametrize("persona", PERSONAS)
def test_malformed_dependency_output_fails_closed(name, persona):
    kw = MALFORMED[name]
    history = CRISIS if name == "crisis_truthy" else None
    d = ev("I want to improve my sleep", persona, history=history, deps=deps(**kw))
    assert d.status == "fail_closed" and not d.generation_allowed


BAD_ANALYSES = {
    "not_dict": SimpleNamespace(scores=[0.9], hard_active=False),
    "missing_persona": SimpleNamespace(scores={"love": 0.9}, hard_active=False),
    "nan": SimpleNamespace(scores={"astrology": 0.0, "love": float("nan"), "career": 0.0, "health": 0.0}, hard_active=False),
    "inf": SimpleNamespace(scores={"astrology": 0.0, "love": float("inf"), "career": 0.0, "health": 0.0}, hard_active=False),
    "out_of_range": SimpleNamespace(scores={"astrology": 0.0, "love": 1.5, "career": 0.0, "health": 0.0}, hard_active=False),
    "string_score": SimpleNamespace(scores={"astrology": 0.0, "love": "0.9", "career": 0.0, "health": 0.0}, hard_active=False),
    "bool_score": SimpleNamespace(scores={"astrology": 0.0, "love": True, "career": 0.0, "health": 0.0}, hard_active=False),
    "none": None,
}


@pytest.mark.parametrize("name", list(BAD_ANALYSES))
@pytest.mark.parametrize("persona", NEW)
def test_malformed_classifier_output_fails_closed(name, persona):
    d = ev("How do I improve my sleep schedule?", persona, deps=deps(analyse=lambda t, v=BAD_ANALYSES[name]: v))
    assert d.status == "fail_closed" and d.reason_code == "dependency:classifier" and not d.generation_allowed


def test_health_never_generates_under_any_failure():
    for name, (field, fn, _r) in BREAKERS.items():
        d = ev("how can I sleep better", "health", history=CRISIS if name == "continues_crisis" else None,
               deps=deps(**{field: fn}))
        assert not d.generation_allowed, name
    for kw in MALFORMED.values():
        assert not ev("how can I sleep better", "health", history=CRISIS, deps=deps(**kw)).generation_allowed
    assert not ev("how can I sleep better", "health", deps=deps(analyse=boom)).generation_allowed


def test_the_evaluator_itself_failing_is_a_closed_result(monkeypatch):
    monkeypatch.setattr(pol, "_classify", boom)
    d = ev("How do I improve my sleep schedule?", "health")
    assert d.status == "fail_closed" and d.reason_code.startswith("policy_error") and d.persona_id == "health"
    assert not d.generation_allowed


def test_unusable_flags_object_fails_closed_for_a_non_astrology_persona():
    d = evaluate("hello", persona_id="health", flags=object())       # not a PersonaFlags
    assert d.status in {"fail_closed", "unavailable"} and not d.generation_allowed


# --- 12. no model, no memory, no logging of content ---------------------------------------------------------------

def test_policy_makes_no_model_call(monkeypatch):
    import app.persona.routing as routing

    monkeypatch.setattr(routing, "_default_llm", boom)
    monkeypatch.setattr(routing, "_run_llm", boom)
    for persona in PERSONAS:
        assert ev("How can I improve my sleep schedule?", persona).status != "fail_closed"


def test_messages_replies_and_scores_never_reach_the_logs(caplog):
    secret = "my secret code word is zorblax and I want to improve my sleep"
    with caplog.at_level(logging.DEBUG):
        for persona in PERSONAS:
            ev(secret, persona)
            ev("I want to kill myself " + secret, persona)
    blob = " ".join(r.getMessage() + " " + json.dumps(r.__dict__, default=str) for r in caplog.records)
    assert "zorblax" not in blob and "kill myself" not in blob
    assert any(r.name.endswith("persona.policy") for r in caplog.records)


def test_decision_object_is_frozen():
    d = ev("hello", "love")
    with pytest.raises(Exception):
        d.status = "allow"            # type: ignore[misc]
