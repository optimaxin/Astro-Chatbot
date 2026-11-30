"""Personal-data protection (2026-11-29): which provider may receive a user's data, and what a request may carry.

Mocked: a scripted endpoint records every request the pipeline would send; nothing leaves the machine and no secret
is read. These tests prove the CODE paths (policy, gateway gate, minimisation, logs), not any provider's contract:
that is a legal/procurement decision (docs/nvidia-provider.md).
"""

from __future__ import annotations

import dataclasses
import json
import logging

import pytest

from app.config import settings as settings_module
from app.safety import data_policy
from app.safety.minimize import redact_contact, redact_for_model, scrub_messages
from tests.test_five_stage import (  # noqa: F401 — fixtures and helpers: real graph, fake Redis, scripted endpoint
    StageEndpoint, _five_stage, _restore_settings, _turn, turn_env)

TRIAL = "https://integrate.api.nvidia.com/v1"
OTHER = "https://api.example-inference.com/v1"


def _s(**kw):
    return dataclasses.replace(settings_module.settings, **kw)


# ── the policy ───────────────────────────────────────────────────────
@pytest.mark.parametrize("url,klass", [
    (TRIAL, "trial"), ("https://ai.api.nvidia.com/v1", "trial"), ("https://build.nvidia.com/x", "trial"),
    (OTHER, "external"), ("https://openrouter.ai/api/v1", "external"), ("https://nim.mycompany.internal/v1", "external"),
    ("http://localhost:8000/v1", "local"), ("http://127.0.0.1:8000/v1", "local"), ("", "external")])
def test_provider_classes(url, klass) -> None:
    assert data_policy.provider_class(url) == klass


def test_a_trial_endpoint_is_never_allowed_in_production_even_if_the_operator_says_approved() -> None:
    s = _s(deployment_env="production", personal_data_provider_approved=True)
    assert "trial" in data_policy.blocked_reason(s, "nvidia", TRIAL)
    assert data_policy.describe(s, "nvidia", TRIAL)["real_user_traffic"] == "blocked"


def test_any_other_provider_is_blocked_in_production_until_approved() -> None:
    assert "not been approved" in data_policy.blocked_reason(_s(deployment_env="production"), "openrouter", OTHER)
    assert data_policy.blocked_reason(_s(deployment_env="production", personal_data_provider_approved=True),
                                      "openrouter", OTHER) is None


def test_outside_production_calls_are_allowed_and_a_local_model_always_is() -> None:
    for env in ("development", "staging"):
        assert data_policy.blocked_reason(_s(deployment_env=env), "nvidia", TRIAL) is None
    assert data_policy.blocked_reason(_s(deployment_env="production"), "local", "http://localhost:8000/v1") is None


def test_the_description_never_contains_a_url_host_or_key() -> None:
    text = json.dumps(data_policy.describe(_s(deployment_env="production"), "nvidia", TRIAL))
    assert "nvidia.com" not in text and "http" not in text and "nvapi" not in text


@pytest.mark.parametrize("env,expected", [
    ({"AI_CORE_ENV": "production"}, "production"), ({"AI_CORE_ENV": "prod"}, "production"),
    ({"AI_CORE_ENV": "staging"}, "staging"), ({"AI_CORE_ENV": "development"}, "development"),
    ({"AI_CORE_ENV": "local"}, "development"), ({"AI_CORE_ENV": "typo-env"}, "production"),   # unknown = strictest
    ({"RENDER": "true"}, "production"), ({"K_SERVICE": "svc"}, "production"), ({}, "development"),
    ({"AI_CORE_ENV": "development", "RENDER": "true"}, "development")])                       # an explicit choice wins
def test_deployment_environment_detection(monkeypatch, env, expected) -> None:
    for name in ("AI_CORE_ENV", *settings_module._PLATFORM_MARKERS):
        monkeypatch.delenv(name, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert settings_module._deployment_env() == expected


# ── the gateway gate: nothing is sent in production on a trial endpoint ──────────
def test_production_sends_nothing_to_a_trial_endpoint(monkeypatch) -> None:
    from tests.llm_fakes import use_nvidia

    gw, client = use_nvidia(monkeypatch, [])
    monkeypatch.setattr(gw, "settings", dataclasses.replace(gw.settings, deployment_env="production"))
    with pytest.raises((gw.LLMNotConfigured, gw.LLMCallFailed)):
        gw.get_llm(gw.ROLE_MAIN).complete([{"role": "user", "content": "hi"}], session_id="s", user_id="u")
    assert client.requests == [], "a request reached the endpoint"


def test_production_also_blocks_streaming(monkeypatch) -> None:
    from tests.llm_fakes import use_nvidia

    gw, client = use_nvidia(monkeypatch, [])
    from app.llm import streaming

    patched = dataclasses.replace(gw.settings, deployment_env="production")
    monkeypatch.setattr(gw, "settings", patched)
    monkeypatch.setattr(streaming, "settings", patched)
    with pytest.raises((gw.LLMNotConfigured, gw.LLMCallFailed)):
        list(gw.get_llm(gw.ROLE_MAIN).stream([{"role": "user", "content": "hi"}], request_id="r", session_id="s",
                                             user_id="u"))
    assert client.requests == []


def test_a_whole_turn_in_production_on_a_trial_endpoint_calls_no_model_and_still_answers(monkeypatch, kundli,
                                                                                         _restore_settings, turn_env) -> None:
    from app.llm import llm_factory, streaming

    endpoint = StageEndpoint()
    _five_stage(monkeypatch, endpoint)
    for module in (llm_factory, streaming):
        monkeypatch.setattr(module, "settings", dataclasses.replace(module.settings, deployment_env="production"))
    state = _turn(kundli)
    assert endpoint.models == [], f"models were called: {endpoint.models}"
    assert (state.get("response") or "").strip(), "the user must still get a reply"


def test_the_configuration_check_reports_the_block(monkeypatch) -> None:
    from app.config.verify import verify_configuration

    flags = dataclasses.replace(settings_module.settings.flags, quality_checker_mode="shadow", humanizer_mode="live",
                                chart_validation_mode="repair")        # the shipped modes, whatever the suite pinned
    report = verify_configuration(_s(deployment_env="production", flags=flags))
    assert not report["ok"] and report["data_policy"]["real_user_traffic"] == "blocked"
    assert any("BLOCKED" in p for p in report["problems"])
    dev = verify_configuration(_s(deployment_env="development", flags=flags))
    assert dev["ok"], dev["problems"]
    assert dev["data_policy"]["real_user_traffic"] == "allowed"
    assert any("trial endpoint" in w for w in dev["warnings"])


# ── minimisation ─────────────────────────────────────────────────────
@pytest.mark.parametrize("text,gone", [
    ("I was born on 12/03/1995 at 6:40 am in Jaipur", ("12/03/1995", "6:40")),
    ("Date of birth: 1995-03-12", ("1995-03-12",)),
    ("DOB 12.03.1995 time 06:40, kab hogi shaadi", ("12.03.1995", "06:40")),
    ("मेरा जन्म 12/03/1995 को सुबह 6:40 पर हुआ। शादी कब होगी?", ("12/03/1995", "6:40")),
    ("my janm 12 March 1995 ko hua", ("12 March 1995",)),
    ("write to me at ankit@example.com or +91 98765 43210", ("ankit@example.com", "98765"))])
def test_birth_data_and_contact_details_are_removed_from_the_users_words(text, gone) -> None:
    out = redact_for_model(text)
    assert all(g not in out for g in gone), out


@pytest.mark.parametrize("text", [
    "My wedding is on 12 Dec 2026, is it auspicious?", "Will I marry in March 2027?", "Venus dasha 2024-06-01 to 2027-04-01",
    "I was born in Jaipur. My wedding is on 12 Dec 2026.", "क्या 15 जनवरी 2027 को गृहप्रवेश ठीक है?"])
def test_ordinary_dates_are_not_birth_data_and_are_kept(text) -> None:
    assert redact_for_model(text) == text


def test_the_gateway_scrub_touches_only_user_text() -> None:
    msgs = [{"role": "system", "content": "Born: rules say birth 12/03/1995"}, {"role": "assistant", "content": "a@b.com"},
            {"role": "user", "content": "born 12/03/1995, mail a@b.com"}, {"role": "user", "content": [{"type": "image"}]}]
    out = scrub_messages(msgs)
    assert out[0] == msgs[0] and out[1] == msgs[1] and out[3] == msgs[3]
    assert "12/03/1995" not in out[2]["content"] and "a@b.com" not in out[2]["content"]
    assert redact_contact("2024-06-01 and 2027-04-01") == "2024-06-01 and 2027-04-01"       # an ISO date is not a phone number


def test_the_gateway_scrubs_every_request_even_one_a_node_forgot_to_clean(monkeypatch) -> None:
    from tests.llm_fakes import reply, use_nvidia

    gw, client = use_nvidia(monkeypatch, [reply("ok")])
    gw.get_llm(gw.ROLE_MAIN).complete([{"role": "system", "content": "sys"},
                                       {"role": "user", "content": "born 12/03/1995 at 6:40 am, mail a@b.com"}],
                                      session_id="s", user_id="u")
    sent = json.dumps(client.requests[0]["messages"])
    assert "12/03/1995" not in sent and "a@b.com" not in sent and "6:40" not in sent and "[date]" in sent


# ── end to end: what the pipeline actually sends and logs ─────────────────────
IDENTIFYING = ("Ankit", "Verma", "1995", "12/03", "6:40", "06:40", "Jaipur", "Rajasthan", "26.91", "75.78",
               "ankit@example.com", "98765", "43210")


def test_no_request_to_any_stage_and_no_log_line_carries_the_users_identity(monkeypatch, kundli, _restore_settings,
                                                                           turn_env, caplog) -> None:
    chart = dataclasses.replace(kundli, birth={
        "name": "Ankit Verma", "date": "1995-03-12", "time": "06:40", "placeLabel": "Jaipur, Rajasthan",
        "latitude": 26.9124, "longitude": 75.7873, "timezoneOffsetMinutes": 330})
    seen: list[dict] = []

    class Recording(StageEndpoint):
        def _create(self, **kw):
            seen.append(kw)
            return super()._create(**kw)

    endpoint = Recording()
    _five_stage(monkeypatch, endpoint)
    caplog.set_level(logging.DEBUG)
    question = ("Meri DOB 12/03/1995 6:40 am, Jaipur mein paida hua. Mail ankit@example.com, +91 98765 43210. "
                "Shaadi kab hogi?")
    state = _turn(chart, question)
    assert state.get("response")
    assert len(seen) >= 2, "the turn should have called at least the intent and primary models"
    sent = json.dumps(seen, ensure_ascii=False, default=str)
    leaked = [x for x in IDENTIFYING if x in sent]
    # "Jaipur" typed by the user outside a date is free text; the dates, times, e-mail and phone are what must be gone
    assert not [x for x in leaked if x != "Jaipur"], f"identifying text reached a model: {leaked}"
    logged = " ".join(f"{r.getMessage()} {sorted(r.__dict__.items(), key=lambda kv: kv[0])}" for r in caplog.records)
    assert not [x for x in IDENTIFYING if x in logged and x != "Jaipur"], "identifying text reached the logs"


def test_the_chart_block_withholds_birth_details_and_degrees_but_keeps_what_the_answer_needs(kundli) -> None:
    from app.kundli.chart_facts import render_prompt_block

    chart = dataclasses.replace(kundli, birth={"name": "Ankit Verma", "date": "1995-03-12", "time": "06:40",
                                               "placeLabel": "Jaipur"})
    block = render_prompt_block(chart, "marriage")
    assert "Ankit" not in block and "1995" not in block and "06:40" not in block and "Jaipur" not in block
    assert "°" not in block, "exact degrees pin the birth time"
    assert "withheld" in block
    assert "Lagna" in block and "PLANETS" in block and "HOUSES" in block and "Mahadasha" in block


def test_the_legacy_chart_block_and_the_identity_notes_also_withhold_them(kundli, monkeypatch) -> None:
    from app.evaluation.identity import identity_notes

    chart = dataclasses.replace(kundli, birth={"name": "Ankit Verma", "date": "1995-03-12", "time": "06:40",
                                               "placeLabel": "Jaipur"})
    base = settings_module.settings
    monkeypatch.setattr("app.kundli.kundli_service.settings",
                        dataclasses.replace(base, flags=dataclasses.replace(base.flags, structured_chart_context=False)))
    text = chart.to_prompt_block("career") + "\n".join(identity_notes("Whose chart is this?", chart, []))
    assert not [x for x in ("Ankit", "Verma", "1995", "06:40", "Jaipur") if x in text], text
