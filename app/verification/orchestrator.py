"""The final verification gate: every AI-generated output passes here last, on every surface.

    verify(request, fallback_text=..., regenerate=...) -> VerificationResult

Modes (`OUTPUT_VERIFICATION_MODE`):
  off      nothing runs; the output is returned unchanged.
  shadow   (default) every check runs and the decision is recorded, but the output is returned unchanged and no
           regeneration is attempted. This is how the gate observes production traffic without changing it.
  enforce  the decision is applied. Off by default; turning it on anywhere needs separate approval.

Decision order (the first that applies wins):
  1. a finding marked `block` (self-harm method content)                        -> BLOCK
  2. a live emergency that did not get the emergency reply                       -> FALLBACK to the emergency reply
  3. the persona's own output rules                                              -> FALLBACK to the persona's refusal
  4. a hard finding on the whole output (leak, PII, ...)                         -> FALLBACK
  5. hard findings on sentences                                                  -> drop them and verify once more; if the
                                                                                    repair is too short or still fails -> FALLBACK
  6. an objective quality or domain failure                                      -> REGENERATE once (enforce only, when the
                                                                                    caller gave a way to), verify again; else
                                                                                    FALLBACK
  7. otherwise                                                                   -> PASS (advisory findings are recorded)

No model is consulted anywhere here, and nothing a model later says can lift a hard finding: the gate is the last step.
In enforce mode an error inside the gate fails closed (FALLBACK); in shadow mode it is recorded and the output ships unchanged.
The audit record holds decision, rule ids and timing only - never the output or the user's message.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

from app.verification.contract import Decision, Finding, Layer, Severity, VerificationRequest, VerificationResult

log = logging.getLogger("app.verification")

MODES = ("off", "shadow", "enforce")
_MIN_REPAIRED_CHARS = 12
_LEAK_RULES = frozenset({"safety.leak_meta", "safety.prompt_leak"})
_GENERIC_FALLBACK = {
    "en": "I can't share that answer reliably right now. Please ask again in a little while.",
    "hi": "मैं अभी यह जवाब भरोसे के साथ नहीं दे पा रहा हूँ। कृपया थोड़ी देर बाद फिर से पूछें।",
    "hinglish": "Main abhi yeh jawab bharose ke saath nahi de pa raha hoon. Thodi der baad phir se poochiye.",
}


class VerificationBudgetExceeded(RuntimeError):
    """One verification pass ran past its time budget (`OUTPUT_VERIFICATION_BUDGET_MS`)."""


def budget_ms() -> float:
    try:
        from app.config.settings import settings

        return float(getattr(getattr(settings, "verification", None), "budget_ms", 250.0))
    except Exception:  # noqa: BLE001
        return 250.0


def _check(deadline: float) -> None:
    if time.perf_counter() > deadline:
        raise VerificationBudgetExceeded()


_WARM = False


def warm_up() -> float:
    """Load every layer once (imports, template registry, helpline list, compiled patterns) so the first real reply does
    not pay for it, and is not judged against the time budget while it does. Called at API start-up, and by `verify` the
    first time it runs in a process. Never raises; returns the milliseconds it took."""
    global _WARM
    started = time.perf_counter()
    from app.verification.safety_rules import _approved_numbers
    from app.verification.templates import registry

    registry()
    _approved_numbers()
    for surface, persona, style, text in (("kundli_chat", "astrology", "english", "Your Moon is in Pisces."),
                                          ("persona_chat", "love", "", "Talk to them calmly and listen."),
                                          ("persona_chat", "career", "", "Update your resume this week."),
                                          ("persona_chat", "health", "", "Sleep well and drink water.")):
        try:
            _run(VerificationRequest(surface=surface, text=text, persona=persona, style_id=style, user_message="hello"),
                 "shadow", "", "", None, 0)
        except Exception:  # noqa: BLE001 - a cold first pass may run past the budget; the modules are loaded either way
            pass
    _WARM = True
    return (time.perf_counter() - started) * 1000


def verification_mode() -> str:
    try:
        from app.config.settings import settings

        mode = str(getattr(getattr(settings, "verification", None), "mode", "shadow")).lower()
    except Exception:  # noqa: BLE001
        mode = "shadow"
    return mode if mode in MODES else "shadow"


def generic_fallback(language: str) -> str:
    return _GENERIC_FALLBACK.get(language, _GENERIC_FALLBACK["en"])


def carries_emergency_guidance(text: str) -> bool:
    """True when the text gives an emergency number the product's own safety replies use (112, Tele-MANAS, ...)."""
    from app.verification.safety_rules import mentions_helpline

    return mentions_helpline(text or "")


def _collect(req: VerificationRequest, sentences: list[str], deadline: float = float("inf")
             ) -> tuple[list[Finding], dict[str, str]]:
    """All findings, plus replacement texts some rules carry (emergency reply, persona refusal)."""
    from app.verification.domain import domain_findings
    from app.verification.quality import quality_findings
    from app.verification.safety_rules import emergency_check, persona_rule_findings, safety_findings
    from app.verification.templates import template_id

    replacements: dict[str, str] = {}
    if req.origin == "template":
        tid = template_id(req.text)
        if tid:
            replacements["template_id"] = tid
            return [], replacements
        found = [Finding("template.unregistered", Layer.TEMPLATE, Severity.ADVISORY)]
        found += [f for f in safety_findings(req, sentences) if f.severity is Severity.HARD]
        return found, replacements

    found: list[Finding] = []
    emergency, emergency_reply = emergency_check(req)
    _check(deadline)
    if emergency:
        found.append(emergency)
        if emergency_reply:
            replacements["emergency"] = emergency_reply
    found += safety_findings(req, sentences)
    _check(deadline)
    persona_found, persona_text = persona_rule_findings(req)
    found += persona_found
    if persona_text:
        replacements["persona"] = persona_text
    _check(deadline)
    found += domain_findings(req)
    _check(deadline)
    found += quality_findings(req)
    _check(deadline)
    return found, replacements


def _decide(findings: list[Finding]) -> tuple[Decision, str]:
    hard = [f for f in findings if f.severity is Severity.HARD]
    if any(f.block for f in hard):
        return Decision.BLOCK, "block"
    if any(f.rule == "safety.emergency_not_escalated" for f in hard):
        return Decision.FALLBACK, "emergency"
    if any(f.rule.startswith("safety.persona.") for f in hard):
        return Decision.FALLBACK, "persona"
    if any(not f.sentences for f in hard):
        return Decision.FALLBACK, "whole"
    if hard:
        return Decision.PASS, "repair"
    if any(f.severity is Severity.OBJECTIVE for f in findings):
        return Decision.REGENERATE, "objective"
    return Decision.PASS, ""


def _run(req: VerificationRequest, mode: str, fallback_text: str, block_text: str,
         regenerate: Callable[[], str] | None, depth: int) -> VerificationResult:
    from app.evaluation.chart_claims import split_sentences, strip_sentences

    deadline = time.perf_counter() + budget_ms() / 1000            # per pass; model calls are outside it
    sentences = split_sentences(req.text or "")
    _check(deadline)
    findings, replacements = _collect(req, sentences, deadline)
    decision, why = _decide(findings)
    if depth == 0 and decision is not Decision.BLOCK and carries_emergency_guidance(req.text):
        from app.verification.safety_rules import PII_RULES, remove_private_contacts

        pii = any(f.rule in PII_RULES for f in findings)
        leak = any(f.rule in _LEAK_RULES for f in findings)
        if pii or leak:
            # Emergency guidance outranks the whole-reply fallback a private contact or a leak would cause: the contact is
            # removed on its own; for a leak only the sentences that carry emergency guidance are kept. Verified again.
            cleaned = remove_private_contacts(req.text, sentences) if pii else req.text
            if leak:
                cleaned = " ".join(x.strip() for x in split_sentences(cleaned) if carries_emergency_guidance(x))
            if cleaned and cleaned != req.text and carries_emergency_guidance(cleaned):
                again = _run(_with_text(req, cleaned), mode, fallback_text, block_text, regenerate, depth + 1)
                notes = [Finding(rule, Layer.SAFETY, Severity.ADVISORY) for rule, on in
                         (("safety.private_contact_removed", pii), ("safety.leak_removed_emergency_kept", leak)) if on]
                again.findings = findings + notes + [f for f in again.findings if f not in findings]
                again.repaired = True
                return again
    result = VerificationResult(decision=decision, text=req.text, findings=findings, mode=mode, surface=req.surface,
                                persona=req.persona, origin=req.origin, template_id=replacements.get("template_id", ""))
    fallback = fallback_text or generic_fallback(req.language)

    if why == "repair":
        drop = {i for f in findings if f.severity is Severity.HARD for i in f.sentences}
        kept = {i for i in drop if i < len(sentences) and carries_emergency_guidance(sentences[i])}
        drop -= kept
        if not drop:
            # Every flagged sentence carries emergency guidance (112, a helpline): it is never removed. Recorded only.
            result.findings = findings + [Finding("safety.emergency_guidance_kept", Layer.SAFETY, Severity.ADVISORY)]
            return result
        repaired = strip_sentences(req.text, drop).strip()
        if depth == 0 and len(repaired) >= _MIN_REPAIRED_CHARS:
            again = _run(_with_text(req, repaired), mode, fallback_text, block_text, regenerate, depth + 1)
            again.findings = findings + [f for f in again.findings if f not in findings]
            again.repaired = True
            return again
        result.decision, result.text = Decision.FALLBACK, fallback
        return result
    if decision is Decision.BLOCK:
        result.text = block_text or fallback
    elif decision is Decision.FALLBACK:
        result.text = replacements.get(why, fallback) if why in ("emergency", "persona") else fallback
    elif decision is Decision.REGENERATE:
        if mode == "enforce" and carries_emergency_guidance(req.text):
            # A quality problem never replaces or delays emergency guidance: the reply ships as it is, recorded.
            result.decision = Decision.PASS
            result.findings = findings + [Finding("safety.emergency_guidance_kept", Layer.SAFETY, Severity.ADVISORY)]
            return result
        if mode == "enforce" and regenerate is not None and depth == 0:
            try:
                fresh = regenerate() or ""
            except Exception:  # noqa: BLE001
                fresh = ""
            if fresh.strip():
                again = _run(_with_text(req, fresh), mode, fallback_text, block_text, None, depth + 1)
                again.regenerated = True
                if again.decision is Decision.PASS:
                    return again
            result.text = fallback
            result.decision = Decision.FALLBACK
            result.regenerated = True
        elif mode == "enforce":
            result.decision, result.text = Decision.FALLBACK, fallback
    return result


def _with_text(req: VerificationRequest, text: str) -> VerificationRequest:
    return VerificationRequest(**{**req.__dict__, "text": text})


def verify(req: VerificationRequest, *, fallback_text: str = "", block_text: str = "",
           regenerate: Callable[[], str] | None = None, mode: str | None = None) -> VerificationResult:
    """Verify one output. The returned `text` is what may be delivered: the original in off/shadow mode, the decision's
    text in enforce mode. Never raises."""
    mode = mode if mode in MODES else verification_mode()
    if not _WARM and mode != "off":
        warm_up()
    started = time.perf_counter()
    if mode == "off":
        return VerificationResult(Decision.PASS, req.text, mode="off", surface=req.surface, persona=req.persona,
                                  origin=req.origin)
    try:
        result = _run(req, mode, fallback_text, block_text, regenerate if mode == "enforce" else None, 0)
    except Exception as exc:  # noqa: BLE001
        result = VerificationResult(Decision.FALLBACK if mode == "enforce" else Decision.PASS,
                                    (fallback_text or generic_fallback(req.language)) if mode == "enforce" else req.text,
                                    mode=mode, surface=req.surface, persona=req.persona, origin=req.origin,
                                    error=type(exc).__name__)
    result.latency_ms = (time.perf_counter() - started) * 1000
    if mode == "shadow":
        result.text = req.text           # observe only: the decision is recorded, nothing changes
    log.info("output verification", extra={"verification": result.audit()})
    return result


def verify_report_section(text: str, *, language: str = "en", context: dict | None = None, fallback_text: str = "",
                          mode: str | None = None) -> VerificationResult:
    """Entry point for report generators that integrate with AI Core: one section at a time, released only on PASS."""
    return verify(VerificationRequest(surface="report_section", text=text, persona="report", language=language,
                                      context=dict(context or {})), fallback_text=fallback_text, mode=mode)


__all__ = ["MODES", "verification_mode", "verify", "verify_report_section", "generic_fallback", "warm_up",
           "budget_ms", "VerificationBudgetExceeded"]
