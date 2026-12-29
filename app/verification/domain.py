"""Domain validators behind the common contract. One entry per persona or surface; each reuses that domain's existing engine.

  astrology / kundli_chat   chart claims contradicted by the chart engine (`app.evaluation.chart_claims.validate_reply`),
                            the same engine `final_gate` uses; repairable by dropping the contradicted sentences
  love                      the same chart-claim check when a chart was shown, on every sentence (the persona validator
                            only looks at second-person sentences)
  career, health            their rules live in the persona output guard and the safety rules; nothing extra here yet
  report_section            empty or placeholder sections, markup residue, required terms and numbers missing, chart claims

Validators never raise: a validator that cannot run reports `domain.<name>.error` (objective), so a broken validator is
visible and never silently passes in enforce mode.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from app.verification.contract import Finding, Layer, Severity, VerificationRequest

_I = re.I
_PLACEHOLDER = re.compile(r"lorem\s+ipsum|\bTODO\b|\bTBD\b|\[insert[^\]]*\]|\{\{[^}]*\}\}|<placeholder>|\bXXX\b", _I)
_FENCE = re.compile(r"```|^\s*[{\[]\s*\"\w+\"\s*:", re.M)


def _facts(req: VerificationRequest) -> Any:
    facts = req.context.get("chart_facts")
    if facts is not None:
        return facts
    kundli = req.context.get("kundli")
    if kundli is None:
        return None
    from app.kundli.chart_facts import build_chart_facts

    return build_chart_facts(kundli)


def _chart_contradictions(req: VerificationRequest, rule: str) -> list[Finding]:
    facts = _facts(req)
    if facts is None or not getattr(facts, "available", False) or not req.text:
        return []
    from app.evaluation.chart_claims import validate_reply

    result = validate_reply(req.text, facts)
    idx = tuple(sorted({c.sentence_index for c in result.contradictions if c.sentence_index is not None and c.sentence_index >= 0}))
    return [Finding(rule, Layer.DOMAIN, Severity.HARD, idx)] if idx else []


def _astrology(req: VerificationRequest) -> list[Finding]:
    return _chart_contradictions(req, "domain.astrology.chart_contradiction")


def _love(req: VerificationRequest) -> list[Finding]:
    return _chart_contradictions(req, "domain.love.chart_contradiction")


def _report(req: VerificationRequest) -> list[Finding]:
    text = req.text or ""
    out: list[Finding] = []
    if not text.strip():
        return [Finding("domain.report.empty", Layer.DOMAIN, Severity.OBJECTIVE)]
    if _PLACEHOLDER.search(text):
        out.append(Finding("domain.report.placeholder", Layer.DOMAIN, Severity.OBJECTIVE))
    if _FENCE.search(text):
        out.append(Finding("domain.report.markup_residue", Layer.DOMAIN, Severity.OBJECTIVE))
    missing = [t for t in req.context.get("required_terms") or () if t and t.lower() not in text.lower()]
    if missing:
        out.append(Finding("domain.report.missing_required", Layer.DOMAIN, Severity.OBJECTIVE))
    numbers = [str(n) for n in req.context.get("expected_numbers") or () if str(n) not in text]
    if numbers:
        out.append(Finding("domain.report.number_mismatch", Layer.DOMAIN, Severity.HARD))
    out += _chart_contradictions(req, "domain.report.chart_contradiction")
    return out


VALIDATORS: dict[str, Callable[[VerificationRequest], list[Finding]]] = {
    "astrology": _astrology,
    "love": _love,
    "career": lambda req: [],
    "health": lambda req: [],
    "report": _report,
}


def domain_findings(req: VerificationRequest) -> list[Finding]:
    key = "report" if req.surface == "report_section" else req.persona
    validator = VALIDATORS.get(key)
    if validator is None:
        return []
    try:
        return validator(req)
    except Exception:  # noqa: BLE001
        return [Finding(f"domain.{key}.error", Layer.DOMAIN, Severity.OBJECTIVE)]


__all__ = ["VALIDATORS", "domain_findings"]
