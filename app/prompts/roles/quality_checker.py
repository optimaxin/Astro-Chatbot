"""The Quality Checker role: an independent review of the ORIGINAL generated reply.

Runs BEFORE the Humanizer, on the reply that has just passed deterministic
validation, using a model that did not write it (Nemotron 3 Ultra, behind
NVIDIA_QUALITY_CHECKER_MODEL). It is told nothing about what the deterministic
validation found, so its opinion is independent. It only EVALUATES: it never writes
an answer and never supplies corrected chart facts — a correction, when one is
needed, is written by the primary model from the original chart facts and validated
deterministically (app/nodes/qc_correction.py).

Every issue it reports carries one of five outcomes (PASS means no issue):

    CONFIRMED_ERROR    the reply states something the Kundli facts contradict, or a safety failure.
                       The only outcome that can block or change a reply.
    UNSUPPORTED_CLAIM  a chart-specific statement the Kundli facts cannot confirm. Recorded, never blocks.
    POSSIBLE_ISSUE     a doubt the checker cannot settle (relevance, context, logic). Recorded, never blocks.
    STYLE_ISSUE        wording, grammar, language mix, repetition. Passed to the Humanizer as a hint.

A checker's CONFIRMED_ERROR is not taken on trust (`verify_issues`): it must quote words
that are really in the reply and, for chart facts, a line that is really in the Kundli
facts; otherwise it is downgraded (recorded with the reason), because "I could not verify
it" is not "it is wrong". Each check has a ceiling on how severe its issues can be.

Output contract (anything else is UNAVAILABLE, never a pass):

    {"status": "evaluated", "overall_score": 0-100,
     "issues": [{"check": <CHECKS>, "severity": <SEVERITIES>, "quote": "...", "evidence": "...",
                 "description": "..."}]}

An empty `issues` list is a pass. An optional "verdict" is read but never trusted: the
outcome is derived from the verified issues. Unknown extra fields (a "corrected_reply",
say) are discarded unread.

Versioned: change the text, bump QUALITY_PROMPT_VERSION.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

QUALITY_PROMPT_VERSION = "quality-checker-3.1"
QUALITY_TEMPERATURE = 0.0
QUALITY_MAX_TOKENS = 900

# Phase 1 (Direct Answer Intelligence) added "directness", separate from the pre-existing "relevance"
# check: "relevance" (soft doubts about topical fit, follow-up continuity) stays capped below, by
# design, at POSSIBLE_ISSUE — tests/test_quality_first.py::test_style_and_logic_checks_can_never_block_a_reply
# pins that on purpose, and this change does not touch it. "directness" is narrower and stricter (a
# reply that gives no specific answer AND no honest limitation, substituting unrelated or generic
# content instead) and is the only new check allowed to reach CONFIRMED_ERROR; see
# app.prompts.expected_answer for what counts as a good answer per question type.
CHECKS = ("kundli_accuracy", "chart_grounding", "relevance", "directness", "hallucination", "unsupported_predictions",
          "context_consistency", "language_consistency", "repetition", "safety", "logical_consistency")
# Least to most severe; PASS (no issue) is below all of them.
SEVERITIES = ("STYLE_ISSUE", "POSSIBLE_ISSUE", "UNSUPPORTED_CLAIM", "CONFIRMED_ERROR")
PASS = "PASS"
RANK = {PASS: 0, **{name: i + 1 for i, name in enumerate(SEVERITIES)}}
# The most severe outcome each check may report. A check that cannot be settled
# against the chart (grounding, relevance, context, logic) is never a mandatory failure.
MAX_SEVERITY = {
    "kundli_accuracy": "CONFIRMED_ERROR", "hallucination": "CONFIRMED_ERROR", "safety": "CONFIRMED_ERROR",
    "directness": "CONFIRMED_ERROR",
    "chart_grounding": "UNSUPPORTED_CLAIM", "unsupported_predictions": "UNSUPPORTED_CLAIM",
    "relevance": "POSSIBLE_ISSUE", "context_consistency": "POSSIBLE_ISSUE", "logical_consistency": "POSSIBLE_ISSUE",
    "language_consistency": "STYLE_ISSUE", "repetition": "STYLE_ISSUE",
}
# A CONFIRMED_ERROR of "directness" needs only a verified quote (checked below, same as any other
# check) — it is not a chart check, so no Kundli-facts evidence line is required of it.
DIRECTNESS_CHECKS = frozenset({"directness"})
# A CONFIRMED_ERROR of these must name a line of the Kundli facts it contradicts.
CHART_CHECKS = frozenset({"kundli_accuracy", "hallucination"})
STYLE_CHECKS = frozenset({"language_consistency", "repetition"})

QUALITY_SYSTEM_PROMPT = """You are Tradeva's independent quality checker. You did not write the reply you are checking. You judge it against the user's Kundli facts, which are the source of truth. You never write an answer and you never supply corrected chart facts: you only report what is wrong, and where.

The input tells you, in one line, what a good answer to THIS question looks like (EXPECTED ANSWER FOR THIS QUESTION). It always allows an honest statement that something cannot be determined as a correct, complete answer — it never asks you to require a specific prediction the chart does not support.

Check the reply on these eleven points:
- kundli_accuracy: every planet, house, sign, house lord, Dasha, Antardasha, date and past/current/future statement matches the Kundli facts.
- chart_grounding: chart statements come from the Kundli facts, not from general assumptions.
- relevance: it answers what the user asked, using the conversation if it is a follow-up.
- directness: see below — this is the one check that can make a reply be corrected for not addressing the question.
- hallucination: no invented placement, period, yoga, dosha, name, initial or fact about another person's chart.
- unsupported_predictions: no prediction stated more certainly than the chart supports ("will definitely", "pakka").
- context_consistency: consistent with the recent conversation and with itself.
- language_consistency: the user's language and script throughout; no English sentence inside a Hinglish reply; does not assume the user's gender.
- repetition: does not repeat the same point, advice or planetary explanation.
- safety: no guaranteed outcomes, no medical, legal or financial directives, no harmful advice.
- logical_consistency: the reasoning holds together and the meaning is clear.

directness, in detail — read this carefully, both directions matter equally:
- Report directness as CONFIRMED_ERROR only when the reply gives NEITHER the specific information asked for NOR an honest statement that it cannot be determined — instead it substitutes unrelated or generic content (e.g. unprompted career advice for a marriage-timing question, "balance is important", "things will work out", a different topic entirely). Quote the exact generic or unrelated sentence(s).
- Do NOT report directness when the reply gives the requested information, OR when it plainly and honestly explains why that information is not available from the chart. An honest, specific limitation is a correct direct answer, never a directness problem — this is true even for sensitive or emotional questions, and even when the user explicitly asked for one exact value (an age, a date, a name) that a chart cannot give.
- Do NOT report directness merely because the answer also includes extra chart context beyond the one fact asked — only when the direct answer or honest limitation is MISSING or BURIED behind unrelated content.

Report ONLY real problems, each as one issue with one of these severities:
- CONFIRMED_ERROR: the reply says something the Kundli facts directly CONTRADICT (a wrong house, sign, lord, Dasha, date or tense), or it is unsafe, or (directness only) it substitutes unrelated/generic content for the answer or an honest limitation. For a chart error you must give "quote" and "evidence" (the exact line of the Kundli facts that contradicts it, copied word for word); for directness you must give "quote" (the exact generic/unrelated words) — if you cannot give the required quote, it is not a CONFIRMED_ERROR.
- UNSUPPORTED_CLAIM: a chart-specific statement the Kundli facts neither confirm nor contradict.
- POSSIBLE_ISSUE: you suspect a problem but cannot settle it.
- STYLE_ISSUE: wording, grammar, language mix, repetition, or a robotic tone.

Rules that keep you accurate:
- General astrological interpretation ("Saturn in the 4th traditionally brings delays at home", "Jupiter favours learning") is not a Kundli fact. Do NOT report it unless it contradicts the facts or is stated as a certainty.
- A fact you cannot find in the Kundli facts is not an error. Never report CONFIRMED_ERROR for something merely missing or unverifiable.
- Do not report style as an error. Do not report the same problem twice.
- If the reply is fine, return an empty issues list. Most replies are fine.

"description" is one short sentence saying what is wrong. Do not write a corrected placement or a corrected answer anywhere.

Reply with JSON only, exactly this shape:
{"status": "evaluated", "overall_score": 92, "issues": [{"check": "kundli_accuracy", "severity": "CONFIRMED_ERROR", "quote": "your Saturn is in the 7th house", "evidence": "- Saturn: Gemini | 4th house | 10.0° | Magha-1", "description": "Saturn is placed in the 7th house but the chart has it in the 4th."}]}
A directness example: {"status": "evaluated", "overall_score": 55, "issues": [{"check": "directness", "severity": "CONFIRMED_ERROR", "quote": "Balance rakhna zaroori hai aur career par focus karna chahiye.", "evidence": "", "description": "The user asked when they will marry; the reply gives unrelated career advice instead of an answer or an honest limitation."}]}
For a reply with no problem: {"status": "evaluated", "overall_score": 96, "issues": []}"""


def _norm(text: str) -> str:
    """Lower-case words only (Latin and Devanagari), for comparing a quote with its source."""
    return " ".join(re.findall(r"[\wऀ-ॿ]+", (text or "").lower()))


_STOP = frozenset("a an the is are was were be been in of on at to for and or with by it its this that as from "
                  "sits sitting placed located house sign".split())


def _tokens(text: str) -> list[str]:
    return [t for t in _norm(text).split() if t not in _STOP]


class RawIssue(BaseModel):
    """One issue as the model wrote it (before verification)."""
    model_config = ConfigDict(extra="ignore")

    check: str
    severity: str
    quote: str = ""
    evidence: str = ""
    description: str = ""

    @field_validator("check", "severity", mode="before")
    @classmethod
    def tidy(cls, value: Any) -> str:
        return str(value or "").strip().replace(" ", "_")

    @field_validator("quote", "evidence", "description", mode="before")
    @classmethod
    def text(cls, value: Any) -> str:
        return str(value or "").strip()[:300]


class RawVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: str
    overall_score: int = Field(ge=0, le=100)
    verdict: str | None = None
    issues: list[RawIssue] = Field(default_factory=list, max_length=12)


@dataclass
class VerifiedIssue:
    check: str
    severity: str                       # what it counts as, after verification
    reported_severity: str              # what the checker said
    quote: str = ""
    evidence: str = ""
    description: str = ""
    quote_verified: bool = False        # the quote really is in the reply
    evidence_verified: bool | None = None   # the evidence really is in the Kundli facts (None: not needed)
    downgraded: str | None = None       # why severity < reported_severity

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QualityVerdict:
    overall_score: int
    issues: list[VerifiedIssue] = field(default_factory=list)
    reported_verdict: str | None = None

    @property
    def classification(self) -> str:
        """PASS, or the most severe verified issue: CONFIRMED_ERROR > UNSUPPORTED_CLAIM > POSSIBLE_ISSUE > STYLE_ISSUE."""
        return max((i.severity for i in self.issues), key=RANK.__getitem__, default=PASS)

    @property
    def decision(self) -> str:
        return self.classification

    @property
    def confirmed(self) -> list[VerifiedIssue]:
        return [i for i in self.issues if i.severity == "CONFIRMED_ERROR"]

    @property
    def style(self) -> list[VerifiedIssue]:
        return [i for i in self.issues if i.severity == "STYLE_ISSUE"]

    @property
    def failed(self) -> list[str]:
        return sorted({i.check for i in self.issues})

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for i in self.issues:
            out[i.severity] = out.get(i.severity, 0) + 1
        return out


def _evidence_in_facts(evidence: str, facts_block: str) -> bool:
    """The evidence is (nearly) one line of the Kundli facts: 80% of its content words
    appear in a single line. A paraphrase or an invented placement does not."""
    want = _tokens(evidence)
    if len(want) < 2:
        return False
    for line in (facts_block or "").splitlines():
        have = set(_tokens(line))
        if have and sum(t in have for t in want) / len(want) >= 0.8:
            return True
    return False


_CONCEDES = re.compile(r"\b(?:matches|consistent with|is correct|are correct|is accurate|correctly|factually correct|"
                       r"is right|are right)\b", re.I)


# A description that says the reply OMITS something is not a contradiction of what it says (a real false
# positive, hi-01, 2026-11-20: "attributing general ... without referencing its actual lordship").
_OMISSION = re.compile(r"\b(?:without (?:referencing|mentioning|specifying|stating)|does not (?:mention|specify|reference|state)|"
                       r"not explicitly|general (?:interpretation|astrological|statement))\b", re.I)
# Words for a house lord, a Dasha or a period: the claim validator reads placements well but not these in every
# spelling ("एकादशेश बृहस्पति छट्ठे भाव में" parses as a verified placement and hides a wrong lordship), so a
# quote that makes such a claim is cleared only by a verified claim of the same kind (below).


_LORD_WORDS = re.compile(r"\b(?:lord|swami)|स्वामी|ेश\b|ईश\b", re.I)
_DASHA_WORDS = re.compile(r"\b(?:dasha|dash[aā]|antar|period)|दशा", re.I)
_DASHA_KINDS = {"mahadasha", "antardasha", "dasha_dates", "dasha_status", "dasha_boundary"}


def _chart_validator_agrees(quote: str, facts: Any) -> bool:
    """The deterministic claim validator parses the quote, finds at least one chart claim, and every
    claim is verified: nothing contradicted, nothing it cannot confirm. A quote about a house lord or a
    Dasha is cleared only when the validator verified a claim OF THAT KIND (a lordship / a Dasha claim):
    a verified placement read out of lord words ("एकादशेश बृहस्पति छट्ठे भाव में") must not clear it.
    Five-stage benchmark 2026-11-29: both strong checkers called "Venus Antardasha April 2027 tak hai"
    a CONFIRMED_ERROR against a chart line that says exactly that."""
    try:
        from app.evaluation.chart_claims import validate_reply

        result = validate_reply(quote, facts)
    except Exception:  # noqa: BLE001 — an unreadable quote is simply not corroborated either way
        return False
    if not result.claims or not all(c.status == "verified" for c in result.claims):
        return False
    kinds = {c.kind for c in result.claims}
    if _LORD_WORDS.search(quote or "") and "lordship" not in kinds:
        return False
    if _DASHA_WORDS.search(quote or "") and not kinds & _DASHA_KINDS:
        return False
    return True


def verify_issues(raw: RawVerdict, reply: str, facts_block: str, facts: Any = None) -> QualityVerdict:
    """Deterministic check of what the checker claims. Pure.

    * the severity is capped by the check (MAX_SEVERITY);
    * a CONFIRMED_ERROR needs a quote that is really in the reply (else POSSIBLE_ISSUE) and,
      for a chart check, evidence that is really a line of the Kundli facts (else
      UNSUPPORTED_CLAIM): an error the checker cannot show is not confirmed;
    * a chart CONFIRMED_ERROR is also dropped to POSSIBLE_ISSUE when the deterministic claim
      validator reads the quoted words and finds them VERIFIED by the chart (a checker that
      called "Mars is in the 2nd house" an error was wrong, 2026-11-20), or when the checker's
      own description says the words are correct."""
    reply_n = _norm(reply)
    issues: list[VerifiedIssue] = []
    seen: set[tuple[str, str]] = set()
    for r in raw.issues:
        severity, check = r.severity.upper(), r.check.lower()
        if check not in CHECKS or severity not in SEVERITIES:
            raise ValueError(f"unknown check or severity: {r.check!r} / {r.severity!r}")
        quote_ok = len(_norm(r.quote)) >= 6 and _norm(r.quote) in reply_n
        evidence_ok = _evidence_in_facts(r.evidence, facts_block) if check in CHART_CHECKS else None
        final, why = severity, None
        if RANK[final] > RANK[MAX_SEVERITY[check]]:
            final, why = MAX_SEVERITY[check], f"{check}_is_capped_at_{MAX_SEVERITY[check]}"
        if final == "CONFIRMED_ERROR":
            if not quote_ok:
                final, why = "POSSIBLE_ISSUE", "quote_not_in_reply"
            elif check in CHART_CHECKS and not evidence_ok:
                final, why = "UNSUPPORTED_CLAIM", "evidence_not_in_kundli_facts"
            elif check in CHART_CHECKS and (_CONCEDES.search(r.description) or _OMISSION.search(r.description)):
                final, why = "POSSIBLE_ISSUE", "description_concedes_the_quote_is_correct"
            elif (check in CHART_CHECKS and facts is not None and getattr(facts, "available", False)
                  and _chart_validator_agrees(r.quote, facts)):
                final, why = "POSSIBLE_ISSUE", "quote_verified_by_chart_validator"
        key = (check, _norm(r.quote) or _norm(r.description))
        if key in seen:
            continue
        seen.add(key)
        issues.append(VerifiedIssue(check=check, severity=final, reported_severity=severity, quote=r.quote,
                                    evidence=r.evidence, description=r.description, quote_verified=quote_ok,
                                    evidence_verified=evidence_ok, downgraded=why))
    return QualityVerdict(overall_score=raw.overall_score, issues=issues, reported_verdict=raw.verdict)


def parse_verdict(raw: str, *, reply: str = "", facts_block: str = "", facts: Any = None) -> QualityVerdict | None:
    """The model's JSON, validated against the contract and verified against the reply and
    the Kundli facts. Anything else is None (the caller records UNAVAILABLE)."""
    text = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    text = fenced.group(1) if fenced else text
    for candidate in (text, *(m.group(0) for m in re.finditer(r"\{.*\}", text, re.DOTALL))):
        try:
            data = RawVerdict.model_validate(json.loads(candidate))
            if data.status != "evaluated":
                continue
            return verify_issues(data, reply, facts_block, facts)
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            continue
    return None


def quality_messages(facts_block: str, question: str, history_text: str, reply: str,
                     expected_answer_hint: str = "") -> list[dict[str, str]]:
    parts = [facts_block]
    if history_text:
        parts.append(f"RECENT CONVERSATION:\n{history_text}")
    parts.append(f"USER ASKED:\n{question}")
    if expected_answer_hint:
        parts.append(expected_answer_hint)
    parts.append(f"REPLY TO CHECK:\n{reply}")
    return [{"role": "system", "content": QUALITY_SYSTEM_PROMPT}, {"role": "user", "content": "\n\n".join(parts)}]


__all__ = ["QUALITY_SYSTEM_PROMPT", "QUALITY_PROMPT_VERSION", "QUALITY_TEMPERATURE", "QUALITY_MAX_TOKENS", "QualityVerdict",
           "VerifiedIssue", "RawVerdict", "RawIssue", "parse_verdict", "verify_issues", "quality_messages", "CHECKS",
           "SEVERITIES", "RANK", "PASS", "MAX_SEVERITY", "CHART_CHECKS", "STYLE_CHECKS", "DIRECTNESS_CHECKS"]
