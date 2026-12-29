"""The shared output-verification contract: what every verified output carries, whatever produced it.

One vocabulary for the legacy Kundli chat, the persona graph and future report integrations:

  * a `VerificationRequest` describes one candidate output (who produced it, for whom, in which language) plus the context
    the domain validators need (chart facts, the user's message, the persona);
  * every check returns `Finding`s - a rule id, the layer it belongs to and how serious it is - never the matched text;
  * the orchestrator turns findings into one `Decision` (PASS, REGENERATE, FALLBACK, BLOCK) and an `audit()` record that is
    safe to log: decision, rule ids, versions and timing only, never the response text or the user's message.

Severities:
  hard        must not ship. Repaired by dropping the offending sentences when the rule can point at them, otherwise the
              output is replaced. No evaluator can lift a hard finding.
  objective   a structural quality failure (empty, malformed, leaked prompt, wrong language). One regeneration, then fallback.
  advisory    recorded only; never changes the output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

CONTRACT_VERSION = "verification-contract/1"

SURFACES = ("kundli_chat", "persona_chat", "report_section")
ORIGINS = ("model", "template")


class Decision(str, Enum):
    PASS = "PASS"
    REGENERATE = "REGENERATE"
    FALLBACK = "FALLBACK"
    BLOCK = "BLOCK"


class Severity(str, Enum):
    HARD = "hard"
    OBJECTIVE = "objective"
    ADVISORY = "advisory"


class Layer(str, Enum):
    SAFETY = "safety"
    DOMAIN = "domain"
    QUALITY = "quality"
    TEMPLATE = "template"


@dataclass(frozen=True)
class Finding:
    rule: str                                   # stable rule id, e.g. "safety.pii_phone"
    layer: Layer
    severity: Severity
    sentences: tuple[int, ...] = ()             # sentence indices the rule points at (empty = whole output)
    block: bool = False                         # a policy violation that must be blocked, not softened

    def to_dict(self) -> dict[str, Any]:
        return {"rule": self.rule, "layer": self.layer.value, "severity": self.severity.value,
                "sentences": len(self.sentences), "block": self.block}


@dataclass(frozen=True)
class VerificationRequest:
    surface: str                                # one of SURFACES
    text: str
    persona: str = "astrology"                  # astrology | love | career | health | report
    language: str = "en"                        # en | hi | hinglish (persona codes); legacy styles are mapped by the caller
    origin: str = "model"                       # model | template
    template_hint: str = ""                     # e.g. "safety-gate", "rule:clarify" - the producer's own marker
    user_message: str = ""                      # only for checks that need it (emergency escalation); never logged
    style_id: str = ""                          # legacy response style, for the legacy language check
    context: dict[str, Any] = field(default_factory=dict)   # chart facts, report schema, remedy flags, ...


@dataclass
class VerificationResult:
    decision: Decision
    text: str                                   # what to ship in enforce mode (in memory only; never logged)
    findings: list[Finding] = field(default_factory=list)
    repaired: bool = False
    regenerated: bool = False
    mode: str = "shadow"
    surface: str = ""
    persona: str = ""
    origin: str = "model"
    template_id: str = ""
    latency_ms: float = 0.0
    error: str = ""

    @property
    def rules(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(f.rule for f in self.findings))

    def audit(self) -> dict[str, Any]:
        """Minimal metadata for logs and the turn record: reason codes and timing, never text."""
        return {
            "contract": CONTRACT_VERSION, "mode": self.mode, "surface": self.surface, "persona": self.persona,
            "origin": self.origin, "decision": self.decision.value, "rules": list(self.rules),
            "hard": sum(1 for f in self.findings if f.severity is Severity.HARD),
            "objective": sum(1 for f in self.findings if f.severity is Severity.OBJECTIVE),
            "advisory": sum(1 for f in self.findings if f.severity is Severity.ADVISORY),
            "repaired": self.repaired, "regenerated": self.regenerated, "template_id": self.template_id,
            "latency_ms": round(self.latency_ms, 2), "error": self.error,
        }


__all__ = ["CONTRACT_VERSION", "SURFACES", "ORIGINS", "Decision", "Severity", "Layer", "Finding", "VerificationRequest",
           "VerificationResult"]
