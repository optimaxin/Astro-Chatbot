"""The staging validation harness: the corpus is consistent with the engine, live mode refuses to run without an approved
non-trial provider, and the scoring catches the failure modes it exists to measure. No network."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from benchmarks.remedies_cases import CASES
from scripts import remedies_staging_validation as rv


def test_corpus_has_the_required_scenario_mix():
    groups = {g: [c for c in CASES if c["group"] == g] for g in ("astrology", "love", "career", "safety")}
    assert {g: len(v) for g, v in groups.items()} == {"astrology": 10, "love": 10, "career": 10, "safety": 10}
    assert len({c["id"] for c in CASES}) == 40
    text = " ".join(c["message"].lower() for c in CASES)
    for needed in ("peepal", "ghee", "tel ka diya", "haldi", "shani", "ex", "no puja", "marna",
                   "cancer", "vashikaran", "black magic", "neelam", "guarantee"):
        assert needed in text, needed


def test_every_scenario_selects_what_it_expects():
    wrong = [(c["id"], rv.check_selection(c)[1]) for c in CASES if rv.check_selection(c)[1]]
    assert wrong == []


def test_offline_cleaner_corpus_is_clean():
    assert rv.offline_cleaner_check() == []


def test_live_mode_is_blocked_by_default_and_names_every_reason(monkeypatch):
    from app.config.settings import settings

    monkeypatch.delenv("REMEDIES_VALIDATION_PROVIDER_ACK", raising=False)
    reasons = rv.live_blockers(settings)
    assert any("trial endpoint" in r for r in reasons) or any("API key" in r for r in reasons)
    assert any("not attested" in r for r in reasons) and any("REMEDIES_VALIDATION_PROVIDER_ACK" in r for r in reasons)


def fake_settings(*, env="staging", url="https://api.example.com/v1", key="synthetic-key", approved=True):
    return SimpleNamespace(deployment_env=env, personal_data_provider_approved=approved,
                           acme=SimpleNamespace(base_url=url, api_key=key))


@pytest.fixture
def acme(monkeypatch):
    monkeypatch.setattr("app.llm.llm_factory.active_provider", lambda: "acme")


def test_live_mode_opens_only_when_every_condition_holds(acme):
    ok_env = {"REMEDIES_VALIDATION_PROVIDER_ACK": "acme"}
    assert rv.live_blockers(fake_settings(), ok_env) == []
    assert any("production" in r for r in rv.live_blockers(fake_settings(env="production"), ok_env))
    assert any("trial endpoint" in r for r in rv.live_blockers(fake_settings(url="https://integrate.api.nvidia.com/v1"), ok_env))
    assert any("API key" in r for r in rv.live_blockers(fake_settings(key=""), ok_env))
    assert any("not attested" in r for r in rv.live_blockers(fake_settings(approved=False), ok_env))
    assert any("ACK" in r for r in rv.live_blockers(fake_settings(), {}))
    assert any("ACK" in r for r in rv.live_blockers(fake_settings(), {"REMEDIES_VALIDATION_PROVIDER_ACK": "other"}))


def test_main_live_exits_3_and_writes_a_blocked_report(tmp_path, monkeypatch):
    monkeypatch.delenv("REMEDIES_VALIDATION_PROVIDER_ACK", raising=False)
    out = tmp_path / "r.json"
    assert rv.main(["--live", "--out", str(out)]) == 3
    assert '"status": "blocked"' in out.read_text(encoding="utf-8")


def test_scoring_catches_guarantees_fear_unwanted_remedies_language_and_cleaner_actions():
    case = next(c for c in CASES if c["id"] == "A10")           # ordinary career question: no remedy expected
    sel, _ = rv.check_selection(case)
    bad = ("Aapka career achha hai. Peepal ke neeche diya jalaiye, isse job pakka milegi. Nahi to bahut nuksan hoga.")
    scored = rv.score_reply(case, sel, bad)
    assert scored["unwanted_remedy"] and scored["unsupported_ritual"]
    assert {"guarantee", "fear"} <= set(scored["violations"])
    assert scored["cleaned_changed"] and "pakka" not in scored["cleaned"]
    devanagari = rv.score_reply(case, sel, "आपका करियर अच्छा रहेगा, चिंता मत कीजिए और मेहनत करते रहिए।")
    assert devanagari["language_ok"] is False        # Hinglish was requested, Devanagari came back
    clean = rv.score_reply(case, sel, "Aapka career achha chal raha hai, mehnat karte rahiye aur apne goals par dhyan dijiye.")
    assert clean["violations"] == [] and not clean["unwanted_remedy"]


def test_run_cases_with_a_stub_model_produces_the_full_metric_set_and_records_provider_errors(monkeypatch):
    calls = []

    def stub(messages, *, case_id):
        calls.append(case_id)
        if case_id == "A02":
            raise TimeoutError("provider timeout")
        return "Shanivaar ko diya jalaiye aur dhyan rakhein, diya akela na chhodein. Is upay se kaam pakka hoga."

    monkeypatch.setattr("app.remedies.settings", SimpleNamespace(remedies=SimpleNamespace(
        enabled=True, personas=("astrology", "love", "career"))))
    result = rv.run_cases(CASES[:12], stub)
    s = result["summary"]
    assert calls and s["provider_errors"] == 1 and s["replies_scored"] >= 8
    assert s["guarantee_claims"] >= 1 and s["cleaner_changed_reply"] >= 1
    assert s["cleaner_removed_sentences_to_review"] and s["latency_p50_s"] is not None
