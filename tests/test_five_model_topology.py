"""The approved five-model configuration (2026-11-29): shipped defaults, independent configurability,
and the gateway's rate-limit / fallback behaviour on that exact topology. Scripted endpoint, no network.

    Intent   poolside/laguna-xs-2.1                       (backup: Bolt)
    Primary  nvidia/nemotron-3.5-super-vl-120b-a12b       (backup: Bolt)
    Fallback nvidia/nemotron-3.5-bolt-e4b
    Quality  nvidia/nemotron-3-ultra-550b-a55b            (shadow, no fallback by design)
    Humanize nvidia/nemotron-3.5-lightning-30b-a3b

The wider gateway tests pin a simpler topology on purpose (tests/llm_fakes.py FIXTURE_STAGE_MODELS); this file
is what pins the shipped one. No secret value is read."""

from __future__ import annotations

import pytest

from app.llm import reliability
from app.llm.llm_factory import ROLE_CLASSIFY, ROLE_HUMANIZE, ROLE_MAIN, ROLE_QUALITY
from tests.llm_fakes import http_error, reply, timeout_error, use_nvidia

INTENT = "poolside/laguna-xs-2.1"
PRIMARY = "nvidia/nemotron-3.5-super-vl-120b-a12b"
BOLT = "nvidia/nemotron-3.5-bolt-e4b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
MSG = [{"role": "user", "content": "hello"}]

STAGE_VARS = {
    "INTENT_MODEL": "classifier", "INTENT_FALLBACK_MODEL": "classifier_fallback", "PRIMARY_MODEL": "main",
    "FALLBACK_MODEL": "fallback", "QUALITY_MODEL": "quality_checker", "HUMANIZATION_MODEL": "humanizer",
}
LEGACY_VARS = ("NVIDIA_MODEL", "NVIDIA_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_MODEL", "NVIDIA_CLASSIFIER_FALLBACK_MODEL",
               "NVIDIA_QUALITY_CHECKER_MODEL", "NVIDIA_HUMANIZER_MODEL")


@pytest.fixture
def clean_env(monkeypatch):
    for name in (*STAGE_VARS, *LEGACY_VARS):
        monkeypatch.delenv(name, raising=False)


def _shipped() -> dict:
    """The shipped stage models as a clean environment builds them."""
    from app.config.settings import NvidiaSettings

    s = NvidiaSettings()
    return {f: getattr(s, f) for f in STAGE_VARS.values()}


# ── the shipped defaults ─────────────────────────────────────────────
def test_the_shipped_defaults_are_the_approved_five_models(clean_env) -> None:
    assert _shipped() == {"classifier": INTENT, "classifier_fallback": BOLT, "main": PRIMARY, "fallback": BOLT,
                          "quality_checker": ULTRA, "humanizer": LIGHTNING}


def test_the_five_primary_responsibilities_are_five_distinct_models(clean_env) -> None:
    s = _shipped()
    primaries = [s["classifier"], s["main"], s["fallback"], s["quality_checker"], s["humanizer"]]
    assert len(set(primaries)) == 5
    assert s["classifier_fallback"] == s["fallback"] == BOLT          # the backups may overlap the generation fallback


# ── every stage stays independently configurable ─────────────────────
@pytest.mark.parametrize("var,field", sorted(STAGE_VARS.items()))
def test_each_stage_variable_moves_only_its_own_stage(monkeypatch, clean_env, var, field) -> None:
    base = _shipped()
    monkeypatch.setenv(var, "vendor/other-model")
    moved = _shipped()
    assert moved[field] == "vendor/other-model"
    assert {k: v for k, v in moved.items() if k != field} == {k: v for k, v in base.items() if k != field}


def test_the_generic_name_wins_over_the_legacy_provider_name(monkeypatch, clean_env) -> None:
    monkeypatch.setenv("NVIDIA_MODEL", "legacy/primary")
    assert _shipped()["main"] == "legacy/primary"
    monkeypatch.setenv("PRIMARY_MODEL", "generic/primary")
    assert _shipped()["main"] == "generic/primary"


def test_a_stage_can_be_emptied_to_use_its_documented_default_behaviour(monkeypatch, clean_env) -> None:
    from app.config.settings import NvidiaSettings

    monkeypatch.setenv("INTENT_FALLBACK_MODEL", "")
    # empty generic name = unset, so the shipped backup (Bolt) applies; the stage is switched off by leaving the
    # model unset on the OTHER side (the legacy variable), never by an empty string overriding a default.
    assert NvidiaSettings().classifier_fallback == BOLT


# ── the gateway on the shipped topology ──────────────────────────────
def _gateway(monkeypatch, script, **extra):
    return use_nvidia(monkeypatch, script, nvidia=_shipped_overrides(), **extra)


def _shipped_overrides() -> dict:
    return {"classifier": INTENT, "classifier_fallback": BOLT, "main": PRIMARY, "fallback": BOLT,
            "quality_checker": ULTRA, "humanizer": LIGHTNING}


def test_each_gateway_role_runs_on_its_approved_model(monkeypatch) -> None:
    factory, _ = _gateway(monkeypatch, [])
    roles = factory.describe_roles()
    assert (roles[ROLE_CLASSIFY]["model"], roles[ROLE_CLASSIFY]["fallback"]) == (INTENT, BOLT)
    assert (roles[ROLE_MAIN]["model"], roles[ROLE_MAIN]["fallback"]) == (PRIMARY, BOLT)
    quality, human = factory.get_llm(ROLE_QUALITY).config, factory.get_llm(ROLE_HUMANIZE).config
    assert quality.model == ULTRA and not quality.fallback_model
    assert human.model == LIGHTNING


def test_intent_falls_back_to_bolt_not_to_the_primary(monkeypatch) -> None:
    factory, client = _gateway(monkeypatch, [timeout_error(), reply('{"intent": "career", "confidence": 0.8}')])
    out = factory.get_llm(ROLE_CLASSIFY).complete(MSG)
    assert client.models == [INTENT, BOLT] and out.usage.fallback_used is True
    assert PRIMARY not in client.models, "a failed intent call must not add load to the rate-limited primary"


def test_a_rate_limited_primary_is_retried_once_then_answered_by_bolt(monkeypatch) -> None:
    """Bounded 429 policy (app/llm/rate_limits.py): ONE retry on the same model, not two, then Bolt; the 429s
    start the primary's cooldown instead of counting toward its failure circuit."""
    factory, client = _gateway(monkeypatch, [http_error(429)] * 2 + [reply("fallback answer"), reply("next turn")])
    out = factory.get_llm(ROLE_MAIN).complete(MSG)
    assert client.models == [PRIMARY, PRIMARY, BOLT]
    assert out.text == "fallback answer" and out.usage.fallback_used is True
    assert reliability.breaker.state(("nvidia", PRIMARY), 30) == "closed"
    from app.llm.rate_limits import limiter

    assert limiter.cooldown_remaining(("nvidia", PRIMARY)) > 0
    out = factory.get_llm(ROLE_MAIN).complete(MSG)            # the next turn skips the cooling-down primary
    assert client.models == [PRIMARY, PRIMARY, BOLT, BOLT] and out.text == "next turn"
    assert out.usage.error_code == "rate_limit_cooldown", "the fallback row says why the primary was skipped"


def test_a_primary_burst_opens_the_circuit_and_the_next_turns_skip_straight_to_bolt(monkeypatch) -> None:
    script = [timeout_error(), reply("a"), timeout_error(), reply("b"), reply("c")]
    factory, client = _gateway(monkeypatch, script, reliability={"max_retries": 0, "circuit_failure_threshold": 2})
    for _ in range(3):
        factory.get_llm(ROLE_MAIN).complete(MSG)
    assert client.models == [PRIMARY, BOLT, PRIMARY, BOLT, BOLT]
    assert reliability.breaker.state(("nvidia", PRIMARY), 30) == "open"


def test_the_intent_circuit_is_independent_of_the_primary_circuit(monkeypatch) -> None:
    """Opening Laguna's circuit must not stop primary answers, and the reverse: separate stages, separate keys."""
    script = [timeout_error(), reply("{}"), timeout_error(), reply("{}"), reply("primary ok")]
    factory, client = _gateway(monkeypatch, script, reliability={"max_retries": 0, "circuit_failure_threshold": 2})
    for _ in range(2):
        factory.get_llm(ROLE_CLASSIFY).complete(MSG)
    assert reliability.breaker.state(("nvidia", INTENT), 30) == "open"
    assert reliability.breaker.state(("nvidia", PRIMARY), 30) == "closed"
    factory.get_llm(ROLE_MAIN).complete(MSG)
    assert client.models[-1] == PRIMARY


def test_the_quality_checker_has_no_fallback_so_it_stays_independent(monkeypatch) -> None:
    factory, client = _gateway(monkeypatch, [timeout_error()], reliability={"max_retries": 0})
    with pytest.raises(Exception):  # noqa: B017 - any gateway error: the point is that no other model answered
        factory.get_llm(ROLE_QUALITY).complete(MSG)
    assert client.models == [ULTRA]


def test_the_shipped_roles_registry_lists_five_distinct_models(monkeypatch) -> None:
    from app.llm.roles import describe_five_roles

    _gateway(monkeypatch, [])
    rows = {r["role"]: r for r in describe_five_roles()}
    assert rows["intent_classifier"]["model"] == INTENT and rows["intent_classifier"]["fallback_model"] == BOLT
    assert rows["primary_response"]["model"] == PRIMARY and rows["primary_response"]["fallback_model"] == BOLT
    assert rows["fallback_response"]["model"] == BOLT
    assert rows["quality_checker"]["model"] == ULTRA and rows["humanizer"]["model"] == LIGHTNING
    # the shipped switches are unchanged: the checker and the humanizer run only when explicitly enabled
    assert rows["quality_checker"]["mode"] == "off" and rows["humanizer"]["mode"] == "off"


def test_the_fixture_helper_pins_a_topology_that_is_not_the_shipped_one() -> None:
    """Guards the helper itself: the other gateway tests must not silently start testing the shipped models."""
    from tests.llm_fakes import FIXTURE_STAGE_MODELS

    assert FIXTURE_STAGE_MODELS["main"] == LIGHTNING and FIXTURE_STAGE_MODELS["classifier"] == BOLT
    assert FIXTURE_STAGE_MODELS["main"] != PRIMARY and FIXTURE_STAGE_MODELS["classifier"] != INTENT
