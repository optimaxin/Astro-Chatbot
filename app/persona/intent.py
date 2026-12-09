"""Contextual intent analysis for persona routing (M2.1): pure functions, no I/O, no model call.

`analyse(text)` turns one message into a list of `Signal`s (which lexicon term matched, in which clause, and how it was
qualified) and a per-persona score. The qualifications are what M2 lacked, each one explainable on its own:

  clause        the message is split on sentence punctuation, commas, contrast words ("but", "lekin") and reason words
                ("because", "kyunki"). Every clause is classified: does it ASK for something (a request cue), does it only
                MENTION something the user read, likes to read or a third party follows (an incidental or interest cue),
                is it a reason?
  negation      status / denial / rejection / none (see `lexicon`): only a rejection discounts a term heavily.
  incidental    a mention-only clause is discounted, but ONLY when another persona is clearly requested elsewhere in the
                message ("I read my horoscope yesterday, but I need help with my resume"). Alone, the mention still counts.
  task focus    when exactly one persona is requested in the request-bearing clauses, other personas that appear only in
                non-request (background) clauses are discounted ("I want a fitness routine because I am preparing for a sports
                career").
  hard marker   an explicit Kundli / horoscope request. It forces an Astrology recommendation only while it is un-negated,
                not an incidental mention and not background to another request.

Signals carry lexicon term ids and numbers, never message text, so they are safe to log and to hand to benchmark tooling.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Literal

from app.persona import lexicon as lx

Negation = Literal["none", "status", "denial", "rejection"]

NEGATION_FACTOR: dict[str, float] = {"none": 1.0, "status": 1.0, "denial": 0.5, "rejection": 0.1}
INCIDENTAL_FACTOR = 0.15     # a pure mention of a domain the user is not asking about
CONTEXT_FACTOR = 0.5         # background to a different, explicitly requested domain
COMPETING_MIN = 0.60         # another persona must have this much un-discounted evidence before a mention is "incidental"
FOCUS_MIN = 0.55             # evidence a persona needs in request clauses to become the task focus ...
FOCUS_OTHER_MAX = 0.40       # ... while every other persona stays below this in request clauses
SCORE_CAP = 0.97

_BOUNDARY_L = r"(?<![\wऀ-ॿ])"
_BOUNDARY_R = r"(?![\wऀ-ॿ])"
_DEVA_TAIL = r"(?<=[ऀ-ॿ])[ऀ-ॿ]{1,2}"
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
_PUNCT = re.compile(r"[\"“”‘’!?;:()\[\]{}…*~^<>=+|/\\_,.\-–—#@$%&]+")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "`": "'"})


def normalise(text: str) -> str:
    """NFKC, lowercase, invisible characters and punctuation removed, whitespace collapsed."""
    out = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH).translate(_QUOTES).lower()
    out = _PUNCT.sub(" ", out)
    return re.sub(r"\s+", " ", out).strip()


def _forms(normalised: str) -> list[str]:
    """The text, and the text with elongated letters shortened ("jobbbb" -> "job", "pyaaar" -> "pyaar")."""
    two = re.sub(r"(\w)\1{2,}", r"\1\1", normalised)
    one = re.sub(r"(\w)\1{2,}", r"\1", normalised)
    return list(dict.fromkeys([normalised, two, one]))


def _compile(fragment: str) -> re.Pattern[str]:
    frag = unicodedata.normalize("NFKC", fragment).replace(" ?", r"\s*").replace(" ", r"\s+")
    # Hindi inflects by adding a vowel sign or a letter or two ("नौकरी" -> "नौकरियां"): when the matched text ends in a
    # Devanagari character, up to two more Devanagari characters are accepted before the word boundary.
    return re.compile(f"{_BOUNDARY_L}(?:{frag})(?:{_DEVA_TAIL})?{_BOUNDARY_R}")


def _rx(patterns: tuple[str, ...], flags: int = 0) -> list[re.Pattern[str]]:
    return [re.compile(unicodedata.normalize("NFKC", p), flags) for p in patterns]


_TERMS: dict[str, list[tuple[re.Pattern[str], lx.Term, str]]] = {
    pid: [(_compile(t.pattern), t, f"{pid}#{i}") for i, t in enumerate(terms)] for pid, terms in lx.LEXICON.items()}
_REJECT_BEFORE, _REJECT_AFTER = _rx(lx.REJECTION_BEFORE), _rx(lx.REJECTION_AFTER)
_STATUS_BEFORE, _STATUS_AFTER = _rx(lx.STATUS_BEFORE), _rx(lx.STATUS_AFTER)
_DENIAL_BEFORE, _DENIAL_AFTER = _rx(lx.DENIAL_BEFORE), _rx(lx.DENIAL_AFTER)
_CLAUSE_SPLIT = re.compile("|".join(lx.CLAUSE_SPLIT))
_REASON_START = _rx(lx.REASON_START)
_REQUEST = _rx(lx.REQUEST_CUES)
_INCIDENTAL = _rx(lx.INCIDENTAL_CUES)
_INTEREST = _rx(lx.INTEREST_CUES)


@dataclass(frozen=True)
class Signal:
    """One lexicon term that matched, and how it was qualified. `term` is a lexicon id like "career#3", never user text."""

    persona: str
    term: str
    weight: float
    hard: bool
    vague: bool
    clause: int
    negation: Negation = "none"
    in_request: bool = False         # the clause it appeared in asks for something
    incidental: bool = False         # the clause only mentions it (read / heard / a third party follows it)
    suppressed: bool = False         # ... and another persona is clearly requested, so the mention is discounted
    contextual: bool = False         # background to the task focus of another persona
    effective: float = 0.0           # the weight that actually entered the score

    @property
    def negated(self) -> bool:
        """True for a rejection only (kept for callers written against the M2 shape)."""
        return self.negation == "rejection"


@dataclass(frozen=True)
class Clause:
    text: str            # normalised
    request: bool
    incidental: bool
    reason: bool


@dataclass(frozen=True)
class Analysis:
    scores: dict[str, float]
    signals: dict[str, list[Signal]]
    clauses: tuple[Clause, ...]
    hard_active: bool
    hard_suppressed: bool            # a hard marker matched but was rejected, an incidental mention, or background
    focus: str | None                # persona that is the task focus, if the task-focus rule applied
    vague_future: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------------------------------------------------------------
# clauses

def segment(text: str) -> list[Clause]:
    """Split a message into classified clauses (empty clauses dropped)."""
    out: list[Clause] = []
    raw = unicodedata.normalize("NFKC", text or "")
    for piece in _CLAUSE_SPLIT.split(raw):
        norm = normalise(piece)
        if not norm:
            continue
        reason = any(rx.search(norm) for rx in _REASON_START)
        interest = any(rx.search(norm) for rx in _INTEREST)       # a stated hobby is not a request, whatever else it says
        request = (not reason) and ("?" in piece or (not interest and any(rx.search(norm) for rx in _REQUEST)))
        incidental = (not request) and (interest or any(rx.search(norm) for rx in _INCIDENTAL))
        out.append(Clause(norm, request, incidental, reason))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# negation

def negation_kind(text: str, start: int, end: int) -> Negation:
    """Classify the negation (if any) around a match inside one clause. Order matters: status, rejection, denial."""
    before, after = text[max(0, start - 70):start], text[end:end + 45]
    if any(rx.search(before) for rx in _STATUS_BEFORE) or any(rx.search(after) for rx in _STATUS_AFTER):
        return "status"
    if any(rx.search(before) for rx in _REJECT_BEFORE) or any(rx.search(after) for rx in _REJECT_AFTER):
        return "rejection"
    if any(rx.search(before) for rx in _DENIAL_BEFORE) or any(rx.search(after) for rx in _DENIAL_AFTER):
        return "denial"
    return "none"


# ---------------------------------------------------------------------------------------------------------------------
# analysis

def _noisy_or(weights: list[float]) -> float:
    miss = 1.0
    for w in weights:
        miss *= 1.0 - w
    return round(min(SCORE_CAP, 1.0 - miss), 4)


def _collect(clauses: list[Clause]) -> list[Signal]:
    """Every (persona, term) once, taken from the clause where the term counts most."""
    best: dict[tuple[str, str], tuple[float, Signal]] = {}
    for idx, clause in enumerate(clauses):
        for pid, compiled in _TERMS.items():
            for rx, term, term_id in compiled:
                for form in _forms(clause.text):
                    m = rx.search(form)
                    if m is None:
                        continue
                    sig = Signal(pid, term_id, term.weight, term.hard, term.vague, idx,
                                 negation_kind(form, m.start(), m.end()), clause.request, clause.incidental)
                    keep = NEGATION_FACTOR[sig.negation] * (INCIDENTAL_FACTOR if sig.incidental else 1.0) + (0.001 if sig.in_request else 0.0)
                    old = best.get((pid, term_id))
                    if old is None or keep > old[0]:
                        best[(pid, term_id)] = (keep, sig)
    return [s for _, s in best.values()]


def _base(sig: Signal) -> float:
    return sig.weight * NEGATION_FACTOR[sig.negation]


def analyse(text: str) -> Analysis:
    clauses = segment(text)
    sigs = _collect(clauses)
    personas = list(lx.LEXICON)
    notes: list[str] = []

    # 1. incidental mentions are discounted only when another persona is clearly requested outside such a mention
    primary = {p: _noisy_or([_base(s) for s in sigs if s.persona == p and not s.incidental]) for p in personas}
    sigs = [replace(s, suppressed=s.incidental and any(primary[q] >= COMPETING_MIN for q in personas if q != s.persona))
            for s in sigs]

    def eff(s: Signal) -> float:
        return _base(s) * (INCIDENTAL_FACTOR if s.suppressed else 1.0) * (CONTEXT_FACTOR if s.contextual else 1.0)

    # 2. task focus: one persona is requested in request clauses; the others only appear as background
    focus = None
    if len(clauses) > 1:
        asked = {p: _noisy_or([_base(s) for s in sigs if s.persona == p and s.in_request and not s.suppressed])
                 for p in personas}
        leaders = [p for p in personas if asked[p] >= FOCUS_MIN]
        if len(leaders) == 1 and all(asked[q] < FOCUS_OTHER_MAX for q in personas if q != leaders[0]):
            focus = leaders[0]
            sigs = [replace(s, contextual=True) if (s.persona != focus and not s.in_request and not s.suppressed) else s
                    for s in sigs]
            notes.append(f"task_focus:{focus}")
    sigs = [replace(s, effective=round(eff(s), 4)) for s in sigs]

    signals: dict[str, list[Signal]] = {p: [] for p in personas}
    for s in sigs:
        signals[s.persona].append(s)
    scores = {p: _noisy_or([s.effective for s in signals[p]]) for p in personas}

    hard = [s for s in signals["astrology"] if s.hard]
    hard_active = any(s.negation in ("none", "status") and not s.suppressed and not s.contextual for s in hard)
    hard_suppressed = bool(hard) and not hard_active
    vague = any(s.vague and s.negation in ("none", "status") and not s.suppressed and not s.contextual
                for s in signals["astrology"])
    return Analysis(scores, signals, tuple(clauses), hard_active, hard_suppressed, focus, vague, tuple(notes))


def score_text(text: str) -> tuple[dict[str, float], dict[str, list[Signal]]]:
    """Per-persona evidence in [0, 0.97] and the signals behind it (the M2 entry point, kept for callers and tests)."""
    result = analyse(text)
    return result.scores, result.signals


__all__ = ["Analysis", "Clause", "Signal", "analyse", "negation_kind", "normalise", "score_text", "segment"]
