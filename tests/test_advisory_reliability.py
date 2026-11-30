"""Reliability of the advisory roles (Quality Checker, correction, Humanizer), 2026-11-20.

The first replay lost ~30 checker verdicts to Nemotron Ultra timeouts: each call retried inside the gateway
after its caller had already given up at 20 s, its failures opened the model's circuit, and the cooldown /
probe cycle then cost another 20 s per probe. These tests pin the replacement: ONE attempt, a request
timeout equal to the budget the caller waits for, a fail-fast guard with a single probe, and a validated
reply that is never changed because an advisory role was unavailable."""

from __future__ import annotations

import pytest

from app.llm import reliability
from tests.llm_fakes import http_error, reply, timeout_error, use_nvidia
from tests.test_five_roles import (  # noqa: F401 — _isolated is an autouse fixture, imported to activate it
    GOOD, HING_BAD, HING_GOOD, MAIN, ULTRA, _answer_call, _flags, _hum_state, _isolated, _nvidia, _qc_state, hum, issue,
    verdict)

WRONG = GOOD.replace("3rd house", "5th house")


def _live(monkeypatch, script, **flags):
    _flags(quality_checker_mode="live", evaluation_async=False, **flags)
    _nvidia(quality_checker=ULTRA)
    return use_nvidia(monkeypatch, script, nvidia={"quality_checker": ULTRA})


def _run(kundli, **state):
    from app.nodes.quality_check import quality_check_node

    st = _qc_state(kundli, **state)
    _answer_call(st)
    return quality_check_node(st)


@pytest.mark.parametrize("failure", [http_error(500), http_error(503), timeout_error()])
def test_an_unavailable_checker_is_called_exactly_once(monkeypatch, kundli, failure) -> None:
    """Before: a 5xx was retried up to twice with back-off, and the abandoned retries kept spending tokens."""
    _, client = _live(monkeypatch, [reply(GOOD), failure, failure, failure])
    out = _run(kundli)
    assert out["quality_check"]["status"] == "UNAVAILABLE" and "response" not in out
    assert client.models == [MAIN, ULTRA]


def test_the_request_is_bounded_by_the_same_budget_the_caller_waits_for(monkeypatch, kundli) -> None:
    _, client = _live(monkeypatch, [reply(GOOD), reply(verdict())], quality_checker_timeout_seconds=7.0)
    _run(kundli)
    assert client.requests[-1]["timeout"] == 7.0                      # the HTTP call ends when the caller stops waiting
    assert "timeout" not in client.requests[0]                        # the primary answer is untouched


def test_advisory_failures_never_open_the_models_circuit(monkeypatch, kundli) -> None:
    _live(monkeypatch, [reply(GOOD)] + [http_error(500)] * 6)
    _run(kundli)
    for _ in range(5):
        _run_checker_only(kundli)
    assert reliability.breaker.state(("nvidia", ULTRA), 30.0) == "closed"


def _run_checker_only(kundli):
    from app.nodes.quality_check import quality_check_node

    return quality_check_node(_qc_state(kundli))


def test_the_guard_opens_after_consecutive_failures_and_then_skips_without_a_call(monkeypatch, kundli) -> None:
    _, client = _live(monkeypatch, [reply(GOOD)] + [http_error(500)] * 10)
    first = _run(kundli)["quality_check"]
    _run_checker_only(kundli)
    third = _run_checker_only(kundli)["quality_check"]
    assert third.get("guard_opened") is True and first["reason"].startswith("upstream")
    calls_before = len(client.requests)
    skipped = _run_checker_only(kundli)["quality_check"]
    assert skipped["reason"] == "degraded_skip" and skipped["latency_ms"] == 0 and skipped["final_action"] == "shipped_validated"
    assert len(client.requests) == calls_before                       # a skipped call costs nothing: no wait, no tokens
    assert reliability.checker_guard.skipped == 1 and reliability.checker_guard.opened == 1


def test_after_the_cooldown_exactly_one_probe_goes_through_and_a_success_closes_the_guard(monkeypatch, kundli) -> None:
    now = [1000.0]
    guard = reliability.RoleGuard("t", clock=lambda: now[0])
    monkeypatch.setattr(reliability, "checker_guard", guard)
    from app.nodes import quality_check

    monkeypatch.setattr(quality_check, "checker_guard", guard)
    _, client = _live(monkeypatch, [reply(GOOD)] + [http_error(500)] * 3 + [reply(verdict())])
    _run(kundli)
    _run_checker_only(kundli)
    _run_checker_only(kundli)
    assert guard.state() == "open"
    assert _run_checker_only(kundli)["quality_check"]["reason"] == "degraded_skip"
    now[0] += 61
    assert guard.state() == "half_open"
    probe = _run_checker_only(kundli)["quality_check"]
    assert probe["status"] == "PASS" and guard.state() == "closed"


def test_a_failed_probe_reopens_the_guard_for_a_full_cooldown() -> None:
    now = [0.0]
    g = reliability.RoleGuard("t", clock=lambda: now[0])
    for _ in range(3):
        assert g.allow()
        g.failure(threshold=3, cooldown=60, retry_after=None)
    assert not g.allow()
    now[0] = 61
    assert g.allow() and not g.allow()                                  # one probe at a time
    assert g.failure(threshold=3, cooldown=60) is True and not g.allow()
    now[0] = 100
    assert not g.allow()                                                # the new cooldown started at the failed probe


def test_a_rate_limit_with_retry_after_keeps_the_guard_open_at_least_that_long() -> None:
    now = [0.0]
    g = reliability.RoleGuard("t", clock=lambda: now[0])
    assert g.failure(threshold=1, cooldown=60, retry_after=300) is True
    now[0] = 120
    assert not g.allow()                                                # the provider asked for 300 s
    now[0] = 301
    assert g.allow()


def test_invalid_output_is_not_an_infrastructure_failure(monkeypatch, kundli) -> None:
    _live(monkeypatch, [reply(GOOD)] + [reply("not json")] * 6)
    _run(kundli)
    for _ in range(4):
        out = _run_checker_only(kundli)["quality_check"]
        assert out["reason"] == "invalid_output"                        # still asked: the provider is up
    assert reliability.checker_guard.opened == 0


def test_a_degraded_checker_never_changes_the_validated_reply(monkeypatch, kundli) -> None:
    _live(monkeypatch, [reply(WRONG)] + [timeout_error()] * 6, quality_checker_timeout_seconds=2.0)
    for _ in range(5):
        out = _run_checker_only(kundli)
        assert "response" not in out and out["quality_check"]["final_action"] == "shipped_validated"


def test_a_failing_correction_never_opens_the_primary_models_circuit(monkeypatch, kundli) -> None:
    from app.nodes.qc_correction import run_correction
    from app.prompts.roles.quality_checker import parse_verdict

    _, client = _live(monkeypatch, [http_error(500)] * 12, quality_checker_max_corrections=2)
    v = parse_verdict(verdict(issue()), reply=WRONG, facts_block="")
    state = _qc_state(kundli, response=WRONG)
    for _ in range(4):
        result = run_correction(state, WRONG, v.confirmed)
        assert result["action"] in ("stripped", "safe_fallback")
    assert reliability.breaker.state(("nvidia", MAIN), 30.0) == "closed"
    assert len(client.requests) == 8                                    # 4 x 2 attempts: one HTTP request each, no fallback model


def test_the_humanizer_is_skipped_while_degraded_and_keeps_the_validated_reply(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    _, client = use_nvidia(monkeypatch, [http_error(503)] * 8)
    for _ in range(3):
        out = humanize_node(_hum_state(kundli))
        assert out["validation"]["humanizer"]["status"] == "failed" and "response" not in out
    assert client.models == [MAIN] * 3                                  # one attempt each
    out = humanize_node(_hum_state(kundli))
    report = out["validation"]["humanizer"]
    assert (report["status"], report["reason"], report["ms"]) == ("skipped", "degraded_skip", 0) and len(client.requests) == 3
    assert reliability.humanizer_guard.opened == 1


def test_a_successful_humanizer_call_resets_the_failure_count(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    use_nvidia(monkeypatch, [http_error(503), http_error(503), reply(hum(HING_GOOD)), http_error(503), http_error(503)])
    for _ in range(5):
        humanize_node(_hum_state(kundli))
    assert reliability.humanizer_guard.opened == 0


def test_a_rate_limit_skips_the_checker_briefly_and_a_timeout_for_the_full_cooldown() -> None:
    """The provider's limit is a sliding ~40/min window with no Retry-After: a 429 clears in seconds."""
    from app.config.settings import settings

    rel = settings.reliability
    assert reliability.guard_cooldown("rate_limited:429") == rel.advisory_guard_rate_limit_cooldown_seconds < 60
    assert reliability.guard_cooldown("timeout") == reliability.guard_cooldown("upstream_error:503") \
        == rel.advisory_guard_cooldown_seconds


def test_a_rate_limit_is_retried_once_quickly_because_it_costs_no_tokens(monkeypatch, kundli) -> None:
    """Ultra answered 429 to ~40% of calls even at one call per 8 s (2026-11-20). A 429 is rejected before any
    token is processed, so ONE retry after a short wait is free; a second 429 is a verdict."""
    slept = []
    monkeypatch.setattr(reliability, "sleep", lambda s: slept.append(s))
    _, client = _live(monkeypatch, [reply(GOOD), http_error(429), reply(verdict())])
    out = _run(kundli)
    assert out["quality_check"]["status"] == "PASS" and client.models == [MAIN, ULTRA, ULTRA]
    assert slept == [1.5]
    reliability.checker_guard.reset()
    _, client = _live(monkeypatch, [reply(GOOD), http_error(429), http_error(429), http_error(429)])
    out = _run(kundli)
    assert out["quality_check"]["reason"] == "rate_limited:429" and client.models == [MAIN, ULTRA, ULTRA]


def test_the_quick_rate_limit_retry_can_be_switched_off_and_honours_a_short_retry_after(monkeypatch, kundli) -> None:
    from app.config import settings as settings_module
    import dataclasses

    s = settings_module.settings
    object.__setattr__(s, "reliability", dataclasses.replace(s.reliability, optional_rate_limit_retry_seconds=0.0))
    try:
        _, client = _live(monkeypatch, [reply(GOOD), http_error(429), reply(verdict())])
        out = _run(kundli)
        assert out["quality_check"]["status"] == "UNAVAILABLE" and client.models == [MAIN, ULTRA]
    finally:
        object.__setattr__(s, "reliability", dataclasses.replace(s.reliability, optional_rate_limit_retry_seconds=1.5))
