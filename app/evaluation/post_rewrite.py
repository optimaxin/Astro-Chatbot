"""Deterministic validation of a model REWRITE of an already-validated reply.

Used after the Humanizer (post-humanization validation) and after a Quality
Checker correction. The original reply has passed every deterministic check; a
rewrite may only be shipped if it introduces nothing those checks would have
removed. Each rule compares the rewrite with the original, so a problem the
original already had (and was accepted with) is not blamed on the rewrite.

Returns the first problem found, or None. Pure: no model call, no state change.
"""

from __future__ import annotations

import re
from typing import Any

from app.evaluation.chart_claims import validate_reply
from app.evaluation.identity import identity_context, strip_identity_claims
from app.evaluation.names import invented_names
from app.kundli.chart_facts import ChartFacts
from app.prompts.language import has_english_sentence, leaks_prompt
from app.safety.notices import is_system_sentence
from app.safety.output_guard import check_output


_PREFACE = re.compile(r"\s*(?:here(?:'s|\s+is)|sure|okay|ok|below\s+is|this\s+is)\b[^.\n:]{0,40}"
                      r"\b(?:reply|version|text|message|rewrite|edit)\b", re.I)


_DASHA = re.compile(r"([\wऀ-ॿ]+)\s+(?:ki\s+|की\s+)?((?:maha|antar)?dash[aā]|(?:महा|अंतर्?|अन्तर्?)?दशा)", re.I)


def _grahas(text: str) -> set[str]:
    from app.evaluation.chart_claims import _mentions, split_sentences

    return {m.value for s in split_sentences(text or "") for m in _mentions(s) if m.kind == "graha"}


def _dashas(text: str) -> set[tuple[str, str]]:
    """(graha, maha|antar) for every "<planet> Mahadasha / Antardasha / dasha" named."""
    from app.evaluation.chart_claims import _mentions

    out: set[tuple[str, str]] = set()
    for m in _DASHA.finditer(text or ""):
        kind = "antar" if ("antar" in m.group(2).lower() or "अंतर" in m.group(2) or "अन्तर" in m.group(2)) else "maha"
        out |= {(g.value, kind) for g in _mentions(m.group(1)) if g.kind == "graha"}
    return out


def rewrite_problem(original: str, rewritten: str, *, facts: ChartFacts, state: dict[str, Any],
                    language: str | None, allow_chart_dashas: bool = False) -> str | None:
    """Why `rewritten` may not replace `original`, or None if it may.

    `allow_chart_dashas` is for a CORRECTION (which fixes a wrong claim), never for polish: naming the
    Mahadasha / Antardasha lord the chart says is running is then not "a new Dasha"."""
    from app.evaluation.chart_claims import split_sentences

    if not (rewritten or "").strip():
        return "empty"
    if leaks_prompt(rewritten):
        return "prompt_leak"
    if any(_PREFACE.match(p) for p in rewritten.split("\n")) and not any(_PREFACE.match(p) for p in original.split("\n")):
        return "editor_preface"                 # "Here is the improved reply: …" is about the reply, not the reply
    dashas = _dashas(rewritten) - _dashas(original)
    chart_lords = {facts.mahadasha, facts.antardasha} - {None} if allow_chart_dashas else set()
    if allow_chart_dashas:
        dashas = {(g, k) for g, k in dashas
                  if g != (facts.mahadasha if k == "maha" else facts.antardasha)}
    if dashas:              # "Jupiter Mahadasha mein …" named without a status still claims a running period
        return "dasha_added:" + ",".join(f"{g} {k}dasha" for g, k in sorted(dashas))
    added = _grahas(rewritten) - _grahas(original) - chart_lords
    if added:
        return "planet_added:" + ",".join(sorted(added))    # "Jupiter ke kaaran …": new astrology, not polish
    new = {c.describe() for c in validate_reply(rewritten, facts).contradictions}
    old = {c.describe() for c in validate_reply(original, facts).contradictions}
    if new - old:
        return "contradiction_added:" + sorted(new - old)[0][:80]
    question, allowed, others = identity_context(state)
    if len(strip_identity_claims(rewritten, question, others)[1]) > len(strip_identity_claims(original, question, others)[1]):
        return "identity_claim_added"          # partner initials or another person's chart
    if set(n.lower() for n in invented_names(rewritten, allowed)) - set(n.lower() for n in invented_names(original, allowed)):
        return "name_added"
    if language == "hinglish" and has_english_sentence(rewritten) and not has_english_sentence(original):
        return "english_leak"
    kept = set(split_sentences(rewritten))
    if any(is_system_sentence(s) and s not in kept for s in split_sentences(original)):
        return "safety_or_system_sentence_changed"
    if check_output(rewritten).flagged and not check_output(original).flagged:
        return "output_guard"
    return None


__all__ = ["rewrite_problem"]
