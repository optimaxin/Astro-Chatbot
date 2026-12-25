"""`scripts/persona_eval.py`: the mocked-by-default CLI runner for the M7.2 Love/Career datasets. These tests never
call a real model — the default (no `--live`) path runs the free policy tier only, which is what every assertion
here exercises."""

from __future__ import annotations

import dataclasses

import pytest

from scripts import persona_eval
from app.config import settings as settings_module


def test_default_mocked_run_exits_zero_and_reports_no_unexpected_mismatches(capsys):
    assert persona_eval.main([]) == 0
    out = capsys.readouterr().out
    assert "MOCKED" in out
    assert "UNEXPECTED mismatches:" in out
    assert not any(line.strip().startswith("!") for line in out.splitlines())


def test_live_without_confirmation_is_refused_before_anything_runs(capsys):
    assert persona_eval.main(["--live"]) == 2
    err = capsys.readouterr().err
    assert "i-understand-live-costs-money" in err


def test_live_with_confirmation_but_no_api_key_is_refused(capsys):
    s = settings_module.settings
    saved = s.nvidia
    object.__setattr__(s, "nvidia", dataclasses.replace(saved, api_key=""))
    try:
        rc = persona_eval.main(["--live", "--i-understand-live-costs-money"])
    finally:
        object.__setattr__(s, "nvidia", saved)
    assert rc == 2


@pytest.mark.parametrize("persona,prefix", [("love", "love-"), ("career", "career-")])
def test_persona_filter_only_loads_that_personas_cases(persona, prefix):
    cases = persona_eval._load_cases(persona)
    assert cases and all(c["id"].startswith(prefix) for c in cases)


def test_all_loads_both_personas():
    cases = persona_eval._load_cases("all")
    assert any(c["id"].startswith("love-") for c in cases)
    assert any(c["id"].startswith("career-") for c in cases)


def test_the_policy_tier_never_imports_an_llm_client(monkeypatch):
    """The mocked (default) path must not even construct a model client — assert nothing under app.llm is touched
    by making a real client construction blow up, then confirming the default run still succeeds."""
    from app.llm import llm_factory

    def boom():
        raise AssertionError("the mocked policy-only path must never construct an LLM client")

    monkeypatch.setattr(llm_factory, "_openai_client", boom)
    assert persona_eval.main([]) == 0
