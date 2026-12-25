"""Personal-data protection (2026-11-29): which provider may receive a user's data, and what a request may carry.

Mocked: a scripted endpoint records every request the pipeline would send; nothing leaves the machine and no secret
is read. These tests prove the CODE paths (policy, gateway gate, minimisation, logs), not any provider's contract:
that is a legal/procurement decision (docs/nvidia-provider.md).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re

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


_STDLIB_RECORD_FIELDS = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}
# A measured duration is not user data, and under load it can be any number (a 1995 ms turn is not a birth year). Matches
# the key of a timing field, both as a record attribute (`elapsed_ms=...`) and inside a dict repr (`'latency_ms': 12`).
_TIMING_KEY = r"[a-z_]*(?:_ms|_secs?|_seconds|latency|elapsed|duration)[a-z_]*"
_TIMING_FIELD = re.compile(rf"^{_TIMING_KEY}$")
_TIMING_PAIR = re.compile(rf"'{_TIMING_KEY}':\s*-?[0-9.]+(?:e-?[0-9]+)?")


def _log_text(records) -> str:
    """Everything a log line could carry about the user: the message, every field a caller attached (`extra=`), the
    traceback, and the static string fields of the record. NOT scanned: the clock- and process-derived numbers the
    logging module stamps on every record (created, msecs, relativeCreated, process, thread, lineno) and measured
    durations a caller attached. They are not user data, they are random digits, and scanning them made this test fail
    whenever they happened to contain "98765" or "1995"."""
    parts: list[str] = []
    for r in records:
        parts.append(r.getMessage())
        for k, v in sorted(r.__dict__.items()):
            if k in _STDLIB_RECORD_FIELDS and not (isinstance(v, str) and k != "msg"):
                continue
            if _TIMING_FIELD.match(k) and isinstance(v, (int, float)):
                continue
            parts.append(f"{k}={_TIMING_PAIR.sub('', repr(v))}")
        if r.exc_info or r.exc_text or r.stack_info:
            parts.append(logging.Formatter().formatException(r.exc_info) if r.exc_info else (r.exc_text or ""))
            parts.append(r.stack_info or "")
    return " ".join(parts)


def test_the_log_scan_ignores_the_numbers_logging_stamps_but_not_anything_a_caller_attached() -> None:
    noisy = logging.makeLogRecord({"msg": "turn done", "relativeCreated": 3074.3939876556396, "msecs": 819.9951,
                                   "created": 1798219950.5, "process": 98765, "thread": 43210})
    assert not [x for x in IDENTIFYING if x in _log_text([noisy])]
    for field, value in (("birth", "12/03/1995"), ("session", 98765), ("who", "Ankit Verma"), ("mail", "ankit@example.com")):
        rec = logging.makeLogRecord({"msg": "turn done", field: value})
        assert [x for x in IDENTIFYING if x in _log_text([rec])], field
    assert [x for x in IDENTIFYING if x in _log_text([logging.makeLogRecord({"msg": "born %s", "args": ("12/03/1995",)})])]


def test_the_log_scan_ignores_measured_durations_but_not_other_numbers() -> None:
    timed = logging.makeLogRecord({"msg": "turn done", "elapsed_ms": 1995, "turn_latency_ms": 98765.4,
                                   "stage_summary": {"stages": {"intent": {"latency_ms": 43210, "calls": 1}}}})
    assert not [x for x in IDENTIFYING if x in _log_text([timed])]
    for field, value in (("birth_year", 1995), ("lat", 26.9124), ("phone_tail", 43210), ("stage_summary", {"year": 1995})):
        assert [x for x in IDENTIFYING if x in _log_text([logging.makeLogRecord({"msg": "m", field: value})])], field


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
    # Random identifiers (a uuid request id, and the `id()`-based session id `_turn` builds) are digit strings that can
    # contain "1995" or "98765" by chance. Pin them so the scan below sees only what the code actually logged.
    import app.graph.chatbot_graph as chatbot_graph
    from app.graph.chatbot_graph import run_turn

    monkeypatch.setattr(chatbot_graph, "new_request_id", lambda: "fixedrequestid-a")
    caplog.set_level(logging.DEBUG)
    question = ("Meri DOB 12/03/1995 6:40 am, Jaipur mein paida hua. Mail ankit@example.com, +91 98765 43210. "
                "Shaadi kab hogi?")
    state = run_turn(question, "s-data-protection-fixed", "u-five", kundli=chart, response_style="english")
    assert state.get("response")
    assert len(seen) >= 2, "the turn should have called at least the intent and primary models"
    sent = json.dumps(seen, ensure_ascii=False, default=str)
    leaked = [x for x in IDENTIFYING if x in sent]
    # "Jaipur" typed by the user outside a date is free text; the dates, times, e-mail and phone are what must be gone
    assert not [x for x in leaked if x != "Jaipur"], f"identifying text reached a model: {leaked}"
    logged = _log_text(caplog.records)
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
