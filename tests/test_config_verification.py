"""The approved five-responsibility configuration really takes effect when environment variables are loaded.

Mocked / local: settings objects are rebuilt from a controlled environment (no network, no model call, no secret read).
Covers: shipped defaults, precedence (generic name > legacy name > default), role-mode parsing (a typo must not silently
disable a responsibility), the startup/health verification, and loading through a real .env file in a fresh process."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from app.config.settings import NvidiaSettings, PipelineFlags
from app.config.verify import verify_configuration

ROOT = Path(__file__).resolve().parents[1]
INTENT, INTENT_BACKUP = "poolside/laguna-xs-2.1", "nvidia/nemotron-3.5-bolt-e4b"
PRIMARY, FALLBACK = "nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/nemotron-3.5-bolt-e4b"
QUALITY, HUMANIZER = "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-lightning-30b-a3b"

MODEL_VARS = ("INTENT_MODEL", "INTENT_FALLBACK_MODEL", "PRIMARY_MODEL", "FALLBACK_MODEL", "QUALITY_MODEL",
              "HUMANIZATION_MODEL", "NVIDIA_MODEL", "NVIDIA_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_MODEL",
              "NVIDIA_CLASSIFIER_FALLBACK_MODEL", "NVIDIA_QUALITY_CHECKER_MODEL", "NVIDIA_HUMANIZER_MODEL")
MODE_VARS = ("QUALITY_CHECKER_MODE", "HUMANIZER_MODE", "CHART_VALIDATION_MODE", "CLASSIFIER_MODE")


@pytest.fixture
def clean(monkeypatch):
    for name in (*MODEL_VARS, *MODE_VARS, "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)


class _Settings:
    """What verify_configuration reads, built from the current environment."""

    def __init__(self) -> None:
        self.nvidia, self.flags = NvidiaSettings(), PipelineFlags()


# ── defaults ─────────────────────────────────────────────────────────────────
def test_the_shipped_defaults_are_the_approved_configuration_with_every_role_enabled(clean) -> None:
    nv, flags = NvidiaSettings(), PipelineFlags()
    assert (nv.classifier, nv.classifier_fallback, nv.main, nv.fallback, nv.quality_checker, nv.humanizer) == (
        INTENT, INTENT_BACKUP, PRIMARY, FALLBACK, QUALITY, HUMANIZER)
    assert flags.quality_checker_mode == "shadow" and flags.humanizer_mode == "live"
    assert flags.chart_validation_mode == "auto"
    report = verify_configuration(_Settings())
    assert report["ok"] and report["problems"] == []
    assert all(report["roles"][r]["source"] == "default" and report["roles"][r]["is_approved_default"]
               for r in ("intent", "intent_backup", "primary", "fallback", "quality_checker", "humanizer"))
    assert "always on" in report["deterministic_validation"]


def test_the_shipped_models_are_five_distinct_ids_with_overlap_only_in_the_backups(clean) -> None:
    report = verify_configuration(_Settings())
    assert not any("distinct models" in w for w in report["warnings"])


# ── precedence ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("generic,legacy,field", [
    ("INTENT_MODEL", "NVIDIA_CLASSIFIER_MODEL", "classifier"),
    ("INTENT_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_FALLBACK_MODEL", "classifier_fallback"),
    ("PRIMARY_MODEL", "NVIDIA_MODEL", "main"),
    ("FALLBACK_MODEL", "NVIDIA_FALLBACK_MODEL", "fallback"),
    ("QUALITY_MODEL", "NVIDIA_QUALITY_CHECKER_MODEL", "quality_checker"),
    ("HUMANIZATION_MODEL", "NVIDIA_HUMANIZER_MODEL", "humanizer"),
])
def test_generic_name_beats_legacy_name_beats_default(monkeypatch, clean, generic, legacy, field) -> None:
    default = getattr(NvidiaSettings(), field)
    monkeypatch.setenv(legacy, "legacy/model")
    assert getattr(NvidiaSettings(), field) == "legacy/model" != default
    monkeypatch.setenv(generic, "generic/model")
    assert getattr(NvidiaSettings(), field) == "generic/model"
    monkeypatch.delenv(generic)
    monkeypatch.delenv(legacy)
    assert getattr(NvidiaSettings(), field) == default


def test_the_source_of_each_value_is_reported(monkeypatch, clean) -> None:
    monkeypatch.setenv("PRIMARY_MODEL", "vendor/a")
    monkeypatch.setenv("NVIDIA_FALLBACK_MODEL", "vendor/b")
    report = verify_configuration(_Settings())
    assert report["roles"]["primary"]["source"] == "env:PRIMARY_MODEL"
    assert report["roles"]["fallback"]["source"] == "env:NVIDIA_FALLBACK_MODEL"
    assert report["roles"]["intent"]["source"] == "default"


def test_changing_one_stage_never_moves_another(monkeypatch, clean) -> None:
    before = NvidiaSettings()
    monkeypatch.setenv("QUALITY_MODEL", "vendor/other")
    after = NvidiaSettings()
    assert after.quality_checker == "vendor/other"
    assert (after.classifier, after.main, after.fallback, after.humanizer) == (
        before.classifier, before.main, before.fallback, before.humanizer)


# ── a typo must not silently turn a responsibility off ───────────────────────
@pytest.mark.parametrize("var,field,default", [("QUALITY_CHECKER_MODE", "quality_checker_mode", "shadow"),
                                               ("HUMANIZER_MODE", "humanizer_mode", "live")])
@pytest.mark.parametrize("typo", ["shdow", "banana", "true", "1", "enabled"])
def test_an_unrecognised_mode_uses_the_default_and_says_so(monkeypatch, clean, caplog, var, field, default, typo) -> None:
    monkeypatch.setenv(var, typo)
    with caplog.at_level(logging.WARNING, logger="aicore.config"):
        flags = PipelineFlags()
    assert getattr(flags, field) == default
    assert any("unrecognised role mode" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("value", ["", "  "])
def test_an_empty_mode_means_the_default(monkeypatch, clean, value) -> None:
    monkeypatch.setenv("QUALITY_CHECKER_MODE", value)
    monkeypatch.setenv("HUMANIZER_MODE", value)
    flags = PipelineFlags()
    assert (flags.quality_checker_mode, flags.humanizer_mode) == ("shadow", "live")


def test_explicit_values_are_honoured_and_on_means_live(monkeypatch, clean) -> None:
    monkeypatch.setenv("QUALITY_CHECKER_MODE", "LIVE")
    monkeypatch.setenv("HUMANIZER_MODE", "on")
    flags = PipelineFlags()
    assert (flags.quality_checker_mode, flags.humanizer_mode) == ("live", "live")


def test_turning_a_role_off_takes_an_explicit_off_and_is_reported(monkeypatch, clean) -> None:
    monkeypatch.setenv("QUALITY_CHECKER_MODE", "off")
    monkeypatch.setenv("HUMANIZER_MODE", "off")
    report = verify_configuration(_Settings())
    assert not report["ok"]
    assert any("quality_checker" in p and "OFF" in p for p in report["problems"])
    assert any("humanizer" in p and "OFF" in p for p in report["problems"])


# ── independence and validation ──────────────────────────────────────────────
def test_a_checker_that_is_the_primary_is_reported(monkeypatch, clean) -> None:
    monkeypatch.setenv("QUALITY_MODEL", PRIMARY)
    assert any("same model as the primary" in p and p.startswith("quality_checker") for p in
               verify_configuration(_Settings())["problems"])


def test_a_fallback_that_is_the_primary_is_reported(monkeypatch, clean) -> None:
    monkeypatch.setenv("FALLBACK_MODEL", PRIMARY)
    assert any(p.startswith("fallback") for p in verify_configuration(_Settings())["problems"])


def test_validation_that_only_logs_is_reported_and_the_repairing_modes_are_not(monkeypatch, clean) -> None:
    for mode in ("auto", "repair", "strip"):
        monkeypatch.setenv("CHART_VALIDATION_MODE", mode)
        assert not [p for p in verify_configuration(_Settings())["problems"] if p.startswith("validation")], mode
    monkeypatch.setenv("CHART_VALIDATION_MODE", "log")
    assert [p for p in verify_configuration(_Settings())["problems"] if p.startswith("validation")]


def test_a_missing_checker_model_is_a_problem(monkeypatch, clean) -> None:
    class S:
        def __init__(self):
            import dataclasses

            self.nvidia = dataclasses.replace(NvidiaSettings(), quality_checker="")
            self.flags = PipelineFlags()

    assert any(p == "quality_checker: no model configured" for p in verify_configuration(S())["problems"])


def test_the_report_contains_no_secret(monkeypatch, clean) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-SECRET-VALUE-123")
    text = str(verify_configuration(_Settings()))
    assert "SECRET-VALUE" not in text and "nvapi-" not in text


# ── loading through a real .env file in a fresh process ───────────────────────
def _run(code: str, env: dict[str, str]) -> str:
    base = {"PATH": "", "SystemRoot": "C:\\Windows", **env}
    out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=base, capture_output=True, text=True,
                         timeout=90, check=False)
    assert out.returncode == 0, out.stderr[-500:]
    return out.stdout.strip()


def test_values_in_an_env_file_take_effect_and_real_environment_variables_beat_the_file(tmp_path) -> None:
    env_file = tmp_path / "test.env"
    env_file.write_text("PRIMARY_MODEL=file/primary\nINTENT_MODEL=file/intent\nHUMANIZER_MODE=shadow\n", encoding="utf-8")
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
            f"from dotenv import load_dotenv; load_dotenv({str(env_file)!r})\n"
            "from app.config.settings import NvidiaSettings, PipelineFlags\n"
            "n, f = NvidiaSettings(), PipelineFlags()\n"
            "print(n.main, n.classifier, f.humanizer_mode)\n")
    assert _run(code, {}) == "file/primary file/intent shadow"
    # a variable already in the process environment wins over the file (python-dotenv never overrides)
    assert _run(code, {"PRIMARY_MODEL": "process/primary"}) == "process/primary file/intent shadow"


def test_the_verify_script_reports_ok_for_the_shipped_configuration_and_fails_for_a_disabled_role() -> None:
    ok = subprocess.run([sys.executable, "-m", "scripts.verify_config"], cwd=ROOT, capture_output=True, text=True,
                        timeout=90, check=False,
                        env={"PATH": "", "SystemRoot": "C:\\Windows"})
    assert ok.returncode == 0 and '"ok": true' in ok.stdout
    off = subprocess.run([sys.executable, "-m", "scripts.verify_config"], cwd=ROOT, capture_output=True, text=True,
                         timeout=90, check=False,
                         env={"PATH": "", "SystemRoot": "C:\\Windows", "QUALITY_CHECKER_MODE": "off"})
    assert off.returncode == 1 and "OFF" in off.stdout
