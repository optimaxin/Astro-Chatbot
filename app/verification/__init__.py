"""Tradeva universal output verification (Phase 8): one contract and one final gate for every AI-generated output.

    from app.verification import VerificationRequest, verify

Layers (all deterministic): hard safety rules (`safety_rules`), domain validators (`domain`), objective quality checks
(`quality`), the template registry (`templates`), and the decision logic (`orchestrator`). Model-based safety or quality
judging is not part of the gate. See docs/TRADEVA_UNIVERSAL_VERIFICATION_ARCHITECTURE.md.
"""

from app.verification.contract import (
    CONTRACT_VERSION, Decision, Finding, Layer, Severity, VerificationRequest, VerificationResult,
)
from app.verification.orchestrator import MODES, generic_fallback, verification_mode, verify, verify_report_section

__all__ = ["CONTRACT_VERSION", "Decision", "Finding", "Layer", "Severity", "VerificationRequest", "VerificationResult",
           "MODES", "generic_fallback", "verification_mode", "verify", "verify_report_section"]
