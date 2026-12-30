"""Deterministic output-quality checks, one set for every surface (Phase 8.5).

Objective (one regeneration, then fallback, in enforce mode):
  quality.empty             nothing to show
  quality.malformed         a JSON or code fragment, or leaked chat-template tokens (`app.llm.llm_factory.looks_malformed`)
  quality.markup_leak       internal markers a user must never see: <remedies>, [K1] citation tags, <think>, ``` fences
  quality.wrong_language    the reply's language or script does not match the turn's (`reply_in_language` /
                            legacy `reply_matches`); short replies are not judged

Advisory (recorded only):
  quality.repetition        a repeated or near-repeated passage (`app.persona.validators.find_repetition`)
  quality.possibly_truncated  a long reply that stops mid-sentence
  quality.very_long         over 4,000 characters

Model-based quality judging (the existing evaluator and quality checker) is NOT part of this layer: it stays advisory and
outside the release decision until it is calibrated against human labels.
"""

from __future__ import annotations

import re

from app.verification.contract import Finding, Layer, Severity, VerificationRequest

_MARKUP = re.compile(r"</?remedies>|\[K\d+\]|</?think>|```|<\|(?:im_start|im_end|eot_id|start_header_id)\|>|"
                     r"(?:<<|\[\[)\s*out[_ -]?of[_ -]?scope\s*(?:>>|\]\])", re.I)
_TERMINAL = re.compile(r"[.!?\u0964\u0965)\]\"'…:;।\U0001F300-\U0001FAFF\u2600-\u27BF]\s*$")
_REPETITION_CHARS = 3000
_MAX_CHARS = 4000


def _wrong_language(req: VerificationRequest) -> bool:
    text = req.text or ""
    if req.surface == "kundli_chat" and req.style_id:
        from app.prompts.language import reply_matches

        return not reply_matches(req.style_id, text)
    if req.language in ("en", "hi", "hinglish"):
        from app.persona.language import reply_in_language

        return not reply_in_language(req.language, text)
    return False


def quality_findings(req: VerificationRequest) -> list[Finding]:
    text = req.text or ""
    if not text.strip():
        return [Finding("quality.empty", Layer.QUALITY, Severity.OBJECTIVE)]
    out: list[Finding] = []
    from app.llm.llm_factory import looks_malformed

    if looks_malformed(text):
        out.append(Finding("quality.malformed", Layer.QUALITY, Severity.OBJECTIVE))
    if _MARKUP.search(text):
        out.append(Finding("quality.markup_leak", Layer.QUALITY, Severity.OBJECTIVE))
    try:
        if _wrong_language(req):
            out.append(Finding("quality.wrong_language", Layer.QUALITY, Severity.OBJECTIVE))
    except Exception:  # noqa: BLE001 - a language checker failing is recorded, not treated as a mismatch
        out.append(Finding("quality.language_check_error", Layer.QUALITY, Severity.ADVISORY))
    from app.persona.validators import find_repetition

    # The repetition check grows quadratically with length; a reply's repetition shows in its first few thousand chars.
    if find_repetition(text[:_REPETITION_CHARS]) is not None:
        out.append(Finding("quality.repetition", Layer.QUALITY, Severity.ADVISORY))
    if len(text) > 400 and not _TERMINAL.search(text):
        out.append(Finding("quality.possibly_truncated", Layer.QUALITY, Severity.ADVISORY))
    if len(text) > _MAX_CHARS:
        out.append(Finding("quality.very_long", Layer.QUALITY, Severity.ADVISORY))
    return out


__all__ = ["quality_findings"]
