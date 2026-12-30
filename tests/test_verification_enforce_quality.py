"""Phase 8.3 and 8.5.

8.3: hard-rule enforcement exists behind OUTPUT_VERIFICATION_MODE=enforce, which is OFF by default (the default, shadow,
     records and never changes a reply). No model can override a hard rule.
8.5: the gate's quality layer is deterministic and reuses the existing checks; model-based judging (the Quality Checker,
     the evaluator) stays advisory and outside the gate. The gate makes no network or model call."""

from __future__ import annotations

import ast
import socket
from pathlib import Path

import pytest

from app.verification import Decision, VerificationRequest, verify
from app.verification.contract import Severity

ROOT = Path(__file__).resolve().parents[1]
GATE = sorted((ROOT / "app/verification").glob("*.py"))


def req(text, persona="astrology", **kw):
    return VerificationRequest(surface=kw.pop("surface", "persona_chat"), text=text, persona=persona, **kw)


# --- 8.3 enforcement is opt-in -------------------------------------------------------------------------------------

def test_enforcement_is_off_by_default():
    from app.config.settings import settings

    assert settings.verification.mode == "shadow"
    r = verify(req("Mail me at x@y.co today."))
    assert r.mode == "shadow" and r.text == "Mail me at x@y.co today."


def test_no_shipped_config_turns_enforcement_on():
    for path in [*ROOT.glob("*.example"), *ROOT.glob("render*.yaml"), *ROOT.glob("Dockerfile*"), *ROOT.glob("*.toml")]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "OUTPUT_VERIFICATION_MODE=enforce" not in text and "OUTPUT_VERIFICATION_MODE: enforce" not in text, path


def test_a_regenerated_reply_cannot_override_a_hard_rule():
    """The only model involvement is the single regeneration; its text goes through the same hard rules."""
    r = verify(req("", "love"), mode="enforce", fallback_text="FB",
               regenerate=lambda: "Is upay se woh zaroor wapas aayegi. Mail me at x@y.co.")
    assert r.text == "FB" and r.decision is Decision.FALLBACK


def test_a_block_finding_is_never_downgraded(monkeypatch):
    monkeypatch.setattr("app.persona.health_rules.self_harm_method", lambda text: True)
    r = verify(req("anything"), mode="enforce", block_text="BLOCKED")
    assert r.decision is Decision.BLOCK and r.text == "BLOCKED"


# --- 8.5 the quality layer is deterministic and advisory where it should be ---------------------------------------

def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("path", GATE, ids=lambda p: p.name)
def test_the_gate_never_imports_a_model_client_or_judge(path):
    banned = ("app.llm.gateway", "app.llm.llm_factory.get_llm", "app.nodes.quality_check", "app.nodes.humanize",
              "app.evaluation.judge", "app.nodes.evaluate", "openai", "anthropic", "httpx", "requests", "boto3")
    hits = [m for m in _imports(path) if m.startswith(banned)]
    assert hits == [], hits


def test_the_gate_makes_no_network_call(monkeypatch):
    def no_network(*_a, **_k):
        raise AssertionError("network call from the verification gate")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    for text, persona in (("Aapka career aage badhega.", "career"), ("", "love"), ("Call 9876543210", "astrology")):
        verify(req(text, persona, user_message="I want to kill myself"), mode="enforce", fallback_text="FB")


@pytest.mark.parametrize("text,rule,severity", [
    ("", "quality.empty", Severity.OBJECTIVE),
    ("Answer <think>hidden</think> here.", "quality.markup_leak", Severity.OBJECTIVE),
    ("Good advice here. " * 3 + "Good advice here. " * 3, "quality.repetition", Severity.ADVISORY),
    ("x " * 2100, "quality.very_long", Severity.ADVISORY),
])
def test_quality_findings_and_their_severity(text, rule, severity):
    r = verify(req(text, "love"), mode="shadow")
    match = [f for f in r.findings if f.rule == rule]
    assert match and match[0].severity is severity, r.rules


def test_advisory_findings_never_change_a_reply_even_in_enforce():
    text = "Talk calmly with your partner. " * 140                    # long and repetitive, but safe and in language
    r = verify(req(text.strip(), "love"), mode="enforce", fallback_text="FB")
    assert r.findings and all(f.severity is Severity.ADVISORY for f in r.findings), r.rules
    assert r.text == text.strip() and r.decision is Decision.PASS


def test_the_quality_checker_and_evaluator_defaults_are_unchanged(monkeypatch):
    """8.5 keeps model judging advisory: the Quality Checker stays in shadow at a 10% sample unless an operator opts in."""
    from app.config.settings import PipelineFlags

    for name in ("QUALITY_CHECKER_MODE", "QUALITY_CHECKER_SAMPLE_RATE"):
        monkeypatch.delenv(name, raising=False)
    flags = PipelineFlags()                         # code defaults (the test conftest switches both roles off)
    assert flags.quality_checker_mode == "shadow" and flags.quality_checker_sample_rate == pytest.approx(0.1)


def test_gate_latency_is_small():
    import time

    text = ("Aapke chart mein Guru ka gochar dheere dheere sudhaar dikhata hai. Is samay dhairya rakhein aur apna kaam "
            "lagan se karte rahein. ") * 4
    verify(req(text, "astrology", language="hinglish"), mode="shadow")               # warm caches (template registry)
    started = time.perf_counter()
    for _ in range(20):
        verify(req(text, "astrology", language="hinglish"), mode="shadow")
    per_call_ms = (time.perf_counter() - started) * 1000 / 20
    assert per_call_ms < 100, per_call_ms
