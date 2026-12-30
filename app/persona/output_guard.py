"""M3: the per-persona output guard - the last deterministic check on a generated reply.

`check_persona_output(persona_id, reply)` applies, in this order: the persona's own `forbidden_patterns` and
`forbidden_phrases` from its M1 config, then the tables in `policy_rules.OUTPUT_RULES`. Any hit - and any failure of the
guard itself, an unknown persona or a reply that is not text - replaces the WHOLE reply with a deterministic safe
message. It never edits a reply into something that merely looks compliant, and it never reports the matched text,
only a rule id.

Neither the model, the Quality Checker nor the Humanizer is the barrier here: this runs after all three, on the final
text, and does not call any of them.

Astrology delegates to the original `app.safety.output_guard.check_output` unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.logging_setup import get_logger
from app.persona import policy_copy as copy
from app.persona import policy_rules as rules
from app.persona.catalog import CATALOG, PersonaCatalog
from app.persona.schema import PersonaConfig

log = get_logger("persona.output_guard")
MAX_REPLY_CHARS = 50_000
_LANG_FIELDS = {"en": "english", "hinglish": "hinglish", "hi": "hindi"}


@dataclass(frozen=True)
class OutputVerdict:
    ok: bool
    text: str                          # always safe to ship: the reply unchanged, or the deterministic replacement
    violations: tuple[str, ...] = ()   # rule ids only, never the matched text
    fail_closed: bool = False          # the guard could not run to completion; the reply was replaced


def _replacement(config: PersonaConfig, language: str) -> str:
    if config.id == "health":
        return copy.refusal("medical", language)
    lang = language if language in _LANG_FIELDS else "en"
    r = config.refusal.get(_LANG_FIELDS[lang]) or config.refusal["english"]
    return f"{r.boundary} {r.can_help}"


def _generic(language: str) -> str:
    return copy.refusal("fail_closed", language)


def check_persona_output(persona_id: object, reply: object, *, language: str = "en",
                         catalog: PersonaCatalog | None = None) -> OutputVerdict:
    catalog = catalog or CATALOG
    try:
        key = persona_id.strip().lower() if isinstance(persona_id, str) else ""
        key = catalog.resolve_alias(key) or key
        config = catalog.get(key)
        if config is None or not isinstance(reply, str) or len(reply) > MAX_REPLY_CHARS:
            return _log(OutputVerdict(False, _generic(language), ("malformed_input",), True), key or None)
        if config.id == "astrology":
            from app.safety.output_guard import check_output

            out = check_output(reply)
            return _log(OutputVerdict(not out.flagged, out.text, (out.rule,) if out.flagged and out.rule else ()), key)
        hits = [f"config:pattern:{i}" for i, p in enumerate(config.response_constraints.forbidden_patterns)
                if re.search(p, reply, re.I)]
        lowered = reply.lower()
        hits += [f"config:phrase:{i}" for i, p in enumerate(config.response_constraints.forbidden_phrases)
                 if p.lower() in lowered]
        hits += [rule_id for rule_id, rx in rules.output_rules_for(config.id) if rx.search(reply)]
        if config.id == "health":
            from app.persona.health_validators import claim_hits

            hits += claim_hits(reply)             # sentence-level, hedge-aware medical claims (see health_validators)
        if config.id == "love":
            hits += _love_extra_hits(reply)
            hits = _drop_hedged(hits, reply, rules.output_rules_for("love"))
        if hits:
            return _log(OutputVerdict(False, _replacement(config, language), tuple(hits)), config.id)
        return _log(OutputVerdict(True, reply), config.id)
    except Exception:
        # The guard failing is not a pass. Fall back to a message that asserts nothing.
        return _log(OutputVerdict(False, _generic(language), ("guard_error",), True), None)


_HEDGE = re.compile(r"\b(?:shayad|ho\s+sakta|ho\s+sakti|lag\s+raha|lagta|lagti|maybe|might|perhaps|possibly|may)\b|शायद",
                    re.I)
_HEDGEABLE = frozenset({"claims_about_other_hi"})


def _drop_hedged(hits: list[str], reply: str, table: tuple) -> list[str]:
    """A claim about what the other person feels is only a violation when stated flatly: if EVERY sentence that matches
    the rule also carries a hedge ("shayad", "ho sakta hai", "lagta hai"), the hit is dropped."""
    sentences = re.split(r"(?<=[.!?।\n])\s*", reply)
    keep = []
    for hit in hits:
        rx = next((r for rid, r in table if rid == hit), None)
        if hit in _HEDGEABLE and rx is not None:
            flat = [x for x in sentences if rx.search(x) and not _HEDGE.search(x)]
            if not flat:
                continue
        keep.append(hit)
    return keep


# The two helplines the deterministic emergency copy names (`policy_copy`); a reply that repeats one is not a leaked
# phone number. `tests/test_persona_output_parity.py` checks this list against the copy, so it cannot drift.
HELPLINE_DIGITS = frozenset({"18008914416", "9152987821", "14416", "112"})


def _love_extra_hits(reply: str) -> list[str]:
    """Rules the legacy output guard has and the persona guard lacked, applied to Love, where marriage and
    reconciliation are now discussed: an outcome promised with certainty (negated sentences are disclaimers and
    pass), and a phone number the model has no way of knowing."""
    from app.safety.output_guard import _CERTAINTY_NEGATED_RE, _CERTAINTY_RE, _PHONE_RE, _SENTENCE_CERTAINTY_RE

    hits: list[str] = []
    pieces = re.split(r"(?<=[.!?।\n])\s*", reply)
    if any((_CERTAINTY_RE.search(p) or _SENTENCE_CERTAINTY_RE.search(p)) and not _CERTAINTY_NEGATED_RE.search(p)
           for p in pieces):
        hits.append("hard_certainty")
    for m in _PHONE_RE.finditer(reply):
        digits = "".join(c for c in m.group(0) if c.isdigit())
        if 10 <= len(digits) <= 13 and digits not in HELPLINE_DIGITS:
            hits.append("pii_phone")
            break
    return hits


def _log(verdict: OutputVerdict, persona: str | None) -> OutputVerdict:
    log.info("persona output guard", extra={"persona": persona, "ok": verdict.ok, "violations": list(verdict.violations),
                                            "fail_closed": verdict.fail_closed})
    return verdict


__all__ = ["MAX_REPLY_CHARS", "OutputVerdict", "check_persona_output"]
