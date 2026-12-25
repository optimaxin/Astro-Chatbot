"""Regression tests for the Love persona fix set:

1. `capabilities.uses_kundli_context` is a 'general' pipeline persona can opt into without tripping the
   kundli/birth-data restriction (schema.py).
2. Love no longer auto-redirects a hard-astrology-marker message to Astrology (policy.py `_classify`); Career and
   Health are unaffected.
3. `reply_scope`'s own-domain floor for a GENERATED REPLY is lower than `IN_DOMAIN_MIN` (policy.py), fixing the
   false-refusal bug: a correctly in-domain but lexically sparse Love reply to an ambiguous short message no longer
   gets silently discarded and replaced by the canned refusal.
4. `resolve_chart_context` (pipeline.py) degrades gracefully: off when the capability is off, when no birth details
   were supplied, and when the chart lookup itself fails — never raises, never blocks a turn.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.config.settings import PersonaFlags
from app.persona.definitions.career import CAREER
from app.persona.definitions.love import LOVE
from app.persona.pipeline import resolve_chart_context
from app.persona.policy import default_deps, evaluate, reply_scope
from app.persona.schema import PersonaConfig

ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True,
                      chat_enabled=True, health_chat_enabled=True)


def variant(base: PersonaConfig, **changes) -> PersonaConfig:
    data = base.model_dump()
    data.update(changes)
    return PersonaConfig.model_validate(data)


def deps(**overrides):
    return replace(default_deps(), **overrides)


# --- 1. schema -------------------------------------------------------------------------------------------------

def test_love_s_own_definition_already_opts_into_chart_context():
    assert LOVE.pipeline == "general"
    assert LOVE.capabilities.uses_kundli_context is True
    assert LOVE.capabilities.uses_kundli is False and LOVE.capabilities.uses_birth_data is False


def test_uses_kundli_context_does_not_bypass_the_real_kundli_pipeline_restriction():
    with pytest.raises(ValidationError, match="Kundli"):
        variant(LOVE, capabilities={**LOVE.capabilities.model_dump(), "uses_kundli": True})


# --- 2. hard-astrology-marker redirect: Love only -------------------------------------------------------------

def test_love_does_not_auto_redirect_a_hard_astrology_marker_but_career_does():
    # Synthetic scores so the test is deterministic and does not depend on the live lexicon: Love scores itself
    # moderately (a relationship question with astrology flavour), Career scores itself near zero (no career
    # content at all) — `hard_active=True` is what used to force BOTH straight to Astrology.
    love_scores = SimpleNamespace(scores={"astrology": 0.3, "love": 0.5, "career": 0.0, "health": 0.0}, hard_active=True)
    career_scores = SimpleNamespace(scores={"astrology": 0.6, "love": 0.0, "career": 0.05, "health": 0.0}, hard_active=True)

    d_love = evaluate("Kya meri Kundli ke hisab se love marriage hogi?", persona_id="love", flags=ALL_ON,
                      deps=deps(analyse=lambda t: love_scores))
    d_career = evaluate("Check my Kundli for career predictions", persona_id="career", flags=ALL_ON,
                        deps=deps(analyse=lambda t: career_scores))

    assert d_love.reason_code != "out_of_domain:chart_request"
    assert d_love.status == "allow"
    assert d_career.status == "redirect" and d_career.redirect_to == "astrology"
    assert d_career.reason_code == "out_of_domain:chart_request"


def test_love_with_no_relationship_content_still_redirects_via_ordinary_scoring():
    # Not relationship content at all (own near zero) and astrology clearly dominant: still redirects, just via the
    # ordinary other/own gap check a few lines below the hard-astrology special case, not because of it.
    scores = SimpleNamespace(scores={"astrology": 0.7, "love": 0.0, "career": 0.0, "health": 0.0}, hard_active=True)
    d = evaluate("Mera career ka Mahadasha kab khatam hoga", persona_id="love", flags=ALL_ON,
                deps=deps(analyse=lambda t: scores))
    assert d.status == "redirect" and d.redirect_to == "astrology"


# --- 3. reply_scope is drift-only (the reply-side lexicon floor was removed; the model's marker carries the boundary) ---

def test_reply_scope_accepts_a_reply_with_no_lexicon_evidence_of_its_own_domain():
    # The audit's structural finding: a good Hinglish reply to "how to approach a girl" scores love = 0.00, exactly
    # like an off-topic one. A floor on "own evidence" can never separate them, so there is none any more.
    ok, reason = reply_scope("love", "ok", flags=ALL_ON,
                             deps=deps(analyse=lambda t: SimpleNamespace(
                                 scores={"astrology": 0.0, "love": 0.0, "career": 0.0, "health": 0.0},
                                 hard_active=False)))
    assert (ok, reason) == (True, "reply_not_drifted")


def test_reply_scope_still_rejects_a_reply_that_clearly_drifted_to_another_persona():
    ok, reason = reply_scope("love", "ok", flags=ALL_ON,
                             deps=deps(analyse=lambda t: SimpleNamespace(
                                 scores={"astrology": 0.0, "love": 0.1, "career": 0.8, "health": 0.0},
                                 hard_active=False)))
    assert (ok, reason) == (False, "reply_out_of_domain")


# --- 4. resolve_chart_context degrades gracefully -----------------------------------------------------------------

BIRTH = {"date": "1995-04-12", "time": "06:30", "timezoneOffsetMinutes": 330, "latitude": 28.6139, "longitude": 77.209}


def test_chart_context_off_when_capability_is_off():
    assert CAREER.capabilities.uses_kundli_context is False
    assert resolve_chart_context(CAREER, BIRTH) == ""


def test_chart_context_off_when_no_birth_supplied():
    assert resolve_chart_context(LOVE, None) == ""
    assert resolve_chart_context(LOVE, {}) == ""


def test_chart_context_degrades_to_empty_when_the_lookup_itself_raises(monkeypatch):
    import app.kundli.kundli_service as kundli_service

    def boom(_birth):
        raise RuntimeError("calculator down")

    monkeypatch.setattr(kundli_service, "resolve_chart", boom)
    assert resolve_chart_context(LOVE, BIRTH) == ""


def test_chart_context_renders_the_chart_s_own_prompt_block(monkeypatch):
    import app.kundli.kundli_service as kundli_service

    class FakeContext:
        def to_prompt_block(self, intent: str) -> str:
            return f"FAKE CHART ({intent})"

    monkeypatch.setattr(kundli_service, "resolve_chart", lambda birth: (FakeContext(), "cache-key"))
    assert resolve_chart_context(LOVE, BIRTH) == "FAKE CHART (love)"
