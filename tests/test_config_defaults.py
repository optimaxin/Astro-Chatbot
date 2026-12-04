"""Model-role switches with no environment variables set.

Audit follow-up 2026-11-20 made the humanizer and the quality checker opt-in. Approved 2026-11-29 (five-model
configuration): they are part of the five responsibilities, so with the variables absent (or empty, or mistyped) the
Quality Checker runs in SHADOW mode and the Humanizer is LIVE, and a typo falls back to that default with a warning
instead of silently switching the role off. Turning one off takes an explicit `off`. No secret value is read."""

from __future__ import annotations

import dataclasses

import pytest

from tests.llm_fakes import reply, use_nvidia
from tests.test_model_roles import turn_env  # noqa: F401 — fixture: real graph, fake Redis, fixed chart

MAIN = "nvidia/nemotron-3.5-super-vl-120b-a12b"          # shipped primary (approved 2026-11-29)
INTENT = "poolside/laguna-xs-2.1"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
BOLT = "nvidia/nemotron-3.5-bolt-e4b"
ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
ROLE_VARS = ("QUALITY_CHECKER_MODE", "QUALITY_CHECKER_SAMPLE_RATE", "HUMANIZER_MODE", "CONCISE_REWRITE_MODE",
             "HUMANIZER_CLEAN_SAMPLE_RATE", "NVIDIA_MODEL", "NVIDIA_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_MODEL",
             "NVIDIA_QUALITY_CHECKER_MODEL", "NVIDIA_HUMANIZER_MODEL", "PRIMARY_MODEL", "FALLBACK_MODEL",
             "INTENT_MODEL", "INTENT_FALLBACK_MODEL", "QUALITY_MODEL", "HUMANIZATION_MODEL",
             "NVIDIA_CLASSIFIER_FALLBACK_MODEL")


@pytest.fixture
def no_env(monkeypatch):
    for name in ROLE_VARS:
        monkeypatch.delenv(name, raising=False)


def _flags():
    from app.config.settings import PipelineFlags

    return PipelineFlags()


def _apply_default_flags() -> None:
    """The settings object as a clean environment builds it (the suite's autouse
    fixture forces the roles off; conftest restores the original flags afterwards)."""
    from app.config import settings as settings_module

    fresh, s = _flags(), settings_module.settings
    object.__setattr__(s, "flags", dataclasses.replace(
        s.flags, humanizer_mode=fresh.humanizer_mode, quality_checker_mode=fresh.quality_checker_mode,
        concise_rewrite_mode=fresh.concise_rewrite_mode))


def test_with_no_environment_the_humanizer_is_live_and_the_checker_is_in_shadow(no_env) -> None:
    flags = _flags()
    assert flags.humanizer_mode == "live"
    assert flags.quality_checker_mode == "shadow"
    assert flags.concise_rewrite_mode == "off"                  # a separate, still opt-in feature


@pytest.mark.parametrize("value", ["", "   ", "banana", "true", "1", "enabled", "shdow"])
def test_an_empty_or_mistyped_value_uses_the_default_not_off(monkeypatch, value) -> None:
    monkeypatch.setenv("HUMANIZER_MODE", value)
    monkeypatch.setenv("QUALITY_CHECKER_MODE", value)
    flags = _flags()
    assert (flags.humanizer_mode, flags.quality_checker_mode) == ("live", "shadow")


@pytest.mark.parametrize("value", ["off", "OFF"])
def test_only_an_explicit_off_switches_a_role_off(monkeypatch, value) -> None:
    monkeypatch.setenv("HUMANIZER_MODE", value)
    monkeypatch.setenv("QUALITY_CHECKER_MODE", value)
    flags = _flags()
    assert (flags.humanizer_mode, flags.quality_checker_mode) == ("off", "off")


def test_the_checker_cannot_be_switched_to_on(monkeypatch) -> None:
    monkeypatch.setenv("QUALITY_CHECKER_MODE", "on")            # advisory only: "on" is not a mode it has
    assert _flags().quality_checker_mode == "shadow"            # so it keeps its default; it is never "live" by accident


@pytest.mark.parametrize("value,expected", [("shadow", "shadow"), ("SHADOW", "shadow"), ("live", "live"),
                                            (" on ", "live"), ("off", "off")])
def test_the_humanizer_runs_only_on_an_explicit_value(monkeypatch, value, expected) -> None:
    monkeypatch.setenv("HUMANIZER_MODE", value)
    assert _flags().humanizer_mode == expected


def test_the_checker_shadow_needs_an_explicit_value_and_keeps_its_sample_rate(monkeypatch, no_env) -> None:
    assert _flags().quality_checker_sample_rate == 0.1
    monkeypatch.setenv("QUALITY_CHECKER_MODE", "shadow")
    assert _flags().quality_checker_mode == "shadow"


def test_primary_fallback_classifier_models_are_unchanged(no_env) -> None:
    from app.config.settings import NvidiaSettings

    nvidia = NvidiaSettings()
    assert (nvidia.main, nvidia.fallback, nvidia.classifier, nvidia.classifier_fallback) == (MAIN, BOLT, INTENT, BOLT)
    assert nvidia.quality_checker == ULTRA and nvidia.humanizer == LIGHTNING   # named; they still run only when enabled


def test_the_role_registry_reports_both_roles_as_running(monkeypatch, no_env) -> None:
    from app.llm.roles import describe_five_roles

    use_nvidia(monkeypatch, [], nvidia={"quality_checker": ULTRA})
    _apply_default_flags()
    rows = {r["role"]: r for r in describe_five_roles()}
    assert rows["quality_checker"]["enabled"] is True and rows["quality_checker"]["mode"] == "shadow"
    assert rows["quality_checker"]["affects_reply"] is False                     # shadow never changes a reply
    assert rows["humanizer"]["enabled"] is True and rows["humanizer"]["mode"] == "live"
    assert rows["humanizer"]["affects_reply"] is True
    # use_nvidia pins the fixture topology (Lightning primary, Bolt classifier); only the switches are under test here
    assert rows["primary_response"]["model"] == LIGHTNING and rows["primary_response"]["fallback_model"] == BOLT
    assert rows["intent_classifier"]["model"] == BOLT and rows["fallback_response"]["model"] == BOLT


def _switch_off() -> None:
    from app.config import settings as settings_module

    s = settings_module.settings
    object.__setattr__(s, "flags", dataclasses.replace(s.flags, humanizer_mode="off", quality_checker_mode="off"))


def test_the_nodes_do_nothing_and_call_no_model_when_switched_off_explicitly(monkeypatch, no_env) -> None:
    from app.nodes.humanize import humanize_node
    from app.nodes.quality_check import quality_check_node

    _, client = use_nvidia(monkeypatch, [])
    _apply_default_flags()
    _switch_off()
    assert humanize_node({}) == {} and quality_check_node({}) == {}
    assert not client.requests


def test_a_turn_with_both_roles_switched_off_never_reaches_the_humanizer_or_the_checker(monkeypatch, no_env, turn_env) -> None:  # noqa: F811
    from app.graph.chatbot_graph import run_turn

    _, client = use_nvidia(monkeypatch, [reply("Your 7th lord Jupiter sits in your 3rd house.")] * 4)
    _apply_default_flags()
    _switch_off()
    state = run_turn("Meri shaadi kab hogi?", "cfg-1", "u1", response_style="whatsapp_hinglish")
    purposes = {str(t["purpose"]) for t in state["metrics"]["llm_trace"]}
    assert not purposes & {"humanize", "concise_rewrite", "quality_check"}, purposes
    assert ULTRA not in client.models
    assert not state.get("quality_check")
