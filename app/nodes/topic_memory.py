"""Phase 2A (Conversational Continuity, 2026-12-04): resolving a bare reference.

"Kitni age mein?", "Uska naam kya hoga?", "Aur agle 2 saal?" name no topic of
their own — they mean something only against the conversation so far. This
module is the deterministic backstop for exactly that gap: it runs only when
the existing keyword classifier (`app.nodes.classifier.classify_unambiguous`)
could not decide AND the message itself names no life area
(`app.nodes.classifier.life_areas`) — i.e. precisely the case that today falls
through to the LLM classifier with nothing but raw history text to go on. It
adds no model call of its own; when it resolves a topic it REPLACES that LLM
call (app.nodes.classifier.classify_intent_node calls this first), and when it
cannot resolve one it asks a clarifying question through the existing
`clarify` node rather than guessing.

What it is not: a second intent-classification model, a rewrite of the user's
message, or a store of anything beyond this one turn. It reads only the
bounded history the pipeline already loaded (HISTORY_WINDOW messages) and the
current question; it persists nothing new to Redis.

Context-trust rule (Phase 2A requirement, already true of this module by
construction): only the USER's own earlier messages are scanned for a topic.
An assistant reply is never read as evidence of what the user is asking about
now — `app.nodes.context.clean_history` already strips an assistant sentence
that contradicts the current chart before this or anything else sees it, so a
past hallucination cannot become a trusted fact here either.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_BARE_REFERENCE_WORDS = 8     # matches app.prompts.answer_depth.DIRECT_MAX_WORDS
MAX_CANDIDATES = 3               # only the most recent couple of topics are ever needed
LOOKBACK_MESSAGES = 8            # the same bound load_context already applies to history

_TOKEN = re.compile(r"[\wऀ-ॿ']+")

# Words that typically point at a specific PERSON ("his/her/its") rather than
# continuing whatever was just being discussed ("aur", "next", "iska matlab").
# Deliberately narrow: over-matching here only makes the guard ask a
# clarifying question more often, which is the safe direction to err in.
_PERSON_PRONOUN = re.compile(
    r"\b(?:uska|uske|uski|unka|unke|unki|iska|iske|iski|his|her)\b"
    r"|उसका|उसके|उसकी|उनका|उनके|उनकी|इसका|इसके|इसकी", re.I)

# A topic that is itself about a person/partner: a person-pronoun after this
# topic is a normal continuation, not an ambiguous jump.
_RELATIONSHIP_TOPICS = frozenset({"love", "relationship", "marriage"})

# app.nodes.classifier.life_areas only matches English KEYWORDS plus a small Devanagari set — "Paisa
# kaisa rahega?" (brief Example D) names no English word, so it would otherwise be silently invisible
# to recent-topic scanning. This supplements Roman Hinglish spellings for exactly that gap, local to
# this module so the shared, heavily-tested `classifier.KEYWORDS`/`life_areas` behavior is untouched.
_HINGLISH_AREA_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("marriage", ("shaadi", "shadi", "vivah", "biyah")),
    ("career", ("naukri", "nokri", "kaam", "dhandha", "vyapar", "vyavsay")),
    ("finance", ("paisa", "paise", "paisae", "dhan", "daulat", "rupaye", "rupay")),
    ("love", ("pyaar", "pyar", "girlfriend", "boyfriend", "affair")),
    ("relationship", ("rishta", "rishte", "saath", "partner")),
    ("health", ("sehat", "bimari", "tabiyat")),
    ("personal_growth", ("khud", "zindagi", "jeevan")),
)


_LATIN_SCRIPT = re.compile(r"^[\x00-\x7F]*$")

# Phase 5B (2026-12-04, TSW2-004): a SHORT, closed set of generic interrogative/pronoun/connective
# words that appear in every genuine bare reference already in this module's own test corpus
# (FUP2-*/AMB2-*/LNG2-* in benchmarks.phase2_conversation_cases, and tests/test_conversation_
# continuity.py) — scaffolding words a content-free follow-up is made of, never life-area vocabulary.
# Scoped to Latin script only (see `_has_unrecognised_subject`): a Devanagari question is left to the
# pre-existing, unchanged behaviour — the test corpus has no Devanagari case this gap affects, and an
# untested Hindi-script stopword list was judged riskier than leaving this narrow.
_BARE_REFERENCE_STOPWORDS = frozenset({
    "what", "what's", "about", "that", "this", "it", "and", "also", "then", "next", "previous",
    "the", "is", "are", "was", "were", "will", "would", "does", "do", "did", "my", "me", "mean",
    "how", "when", "why", "who", "which", "timing", "effect", "answer", "question", "question's",
    "questions", "years", "year", "age", "of",
    "kitni", "kitna", "kab", "kaisa", "kaisi", "kaise", "kyun", "kyon", "kya", "kaun", "aisa",
    "uska", "uske", "uski", "iska", "iske", "iski", "unka", "unke", "unki",
    "aur", "phir", "pehle", "wale", "wala", "wali", "same", "cheez", "detail", "baare",
    "initial", "naam", "matlab", "batao", "bata", "bolo", "sakte", "samajh",
    "aaya", "nahi", "hogi", "hoga", "hai", "ho", "mein", "tak", "agle", "saal",
    "improve", "mera", "meri", "mere", "rahega", "rahegi", "rahi", "raha",
})


def _has_unrecognised_subject(question: str) -> bool:
    """True when a Latin-script question still contains a substantive (4+ letter) word that is
    neither a recognised life-area keyword (already ruled out by the caller, via `_life_areas`) nor
    one of the generic interrogative/reference words above — i.e. it looks like it names an actual
    subject the system just has no keyword for ("education"), not a content-free follow-up ("Kitni
    age mein?"). Both look identical to the pre-existing checks alone (short, no matched keyword);
    this is the narrower, additional signal that tells them apart. Devanagari-script questions are
    left alone (see the module note above `_BARE_REFERENCE_STOPWORDS`)."""
    if not _LATIN_SCRIPT.match(question or ""):
        return False
    for token in _TOKEN.findall((question or "").lower()):
        if token.isdigit() or len(token) < 4:
            continue
        if token not in _BARE_REFERENCE_STOPWORDS:
            return True
    return False


def _life_areas(text: str) -> list[str]:
    """`classifier.life_areas`, extended with Roman Hinglish spellings (see
    `_HINGLISH_AREA_WORDS`) and with `general_astrology` as a candidate topic (Dasha, Nakshatra,
    house, planet questions — excluded from the shared `life_areas()` because that function serves
    a different purpose, multi-part LIFE-area detection, but a Dasha question is exactly as valid a
    "recent topic" to continue here as career or marriage is). Order: whatever the shared function
    already finds, then the Hinglish supplement, then general_astrology last (it is the broadest,
    least specific category) — this module only ever reads the FIRST entry per message."""
    from app.nodes.classifier import KEYWORDS, life_areas

    found = life_areas(text)
    if found:
        return found
    text_l = (text or "").lower()
    extra: list[str] = []
    for area, words in _HINGLISH_AREA_WORDS:
        if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text_l) for w in words) and area not in extra:
            extra.append(area)
    if extra:
        return extra
    from app.nodes.classifier import _AMBIGUOUS_MARKERS

    # Same caution classify_unambiguous already applies: a word like "house" or "chart" is too
    # common outside astrology to trust alone (it matched FUP2-011's "which house are you reading
    # this from?" — a meta-question about the chart, not really a new topic — before this filter).
    general = [m for m in next(markers for intent, markers in KEYWORDS if intent == "general_astrology")
              if m.strip() not in _AMBIGUOUS_MARKERS]
    if any(re.search(rf"(?<![a-z]){re.escape(m.strip())}(?![a-z])", text_l) for m in general):
        return ["general_astrology"]
    return []


@dataclass(frozen=True)
class ResolvedReference:
    """None from `resolve_reference` means "not my concern, classify normally".
    Otherwise: `ambiguous` True means ask (never guess); False means use
    `resolved_topic` as the intent for this turn, in place of an LLM call."""

    ambiguous: bool
    resolved_topic: str | None = None
    candidates: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {"ambiguous": self.ambiguous, "resolved_topic": self.resolved_topic, "candidates": self.candidates}


def _recent_topics(history: list) -> list[str]:
    """Distinct life areas the USER named, most recent first, from the
    already-bounded history. Assistant messages are never read as topic
    evidence (see module docstring's context-trust rule)."""
    out: list[str] = []
    for message in reversed(history[-LOOKBACK_MESSAGES:]):
        if getattr(message, "role", "") != "user":
            continue
        areas = _life_areas(getattr(message, "content", "") or "")
        if areas and areas[0] not in out:
            out.append(areas[0])
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def resolve_reference(question: str, history: list) -> ResolvedReference | None:
    """None when this question is not a bare reference the normal pipeline
    already handles another way. Pure; makes no model call and no I/O."""
    from app.nodes.classifier import classify_unambiguous

    if not history:
        return None                                   # the existing cold-start clarify path covers this
    if classify_unambiguous(question, has_history=True) is not None:
        return None                                    # the keyword path already decided confidently
    if _life_areas(question):
        return None                                    # the question names its own topic; nothing to backfill
    if _has_unrecognised_subject(question):
        return None            # names an unrecognised subject (TSW2-004); defer rather than backfill
    words = _TOKEN.findall(question or "")
    if not words or len(words) > MAX_BARE_REFERENCE_WORDS:
        return None                                    # too long/empty to be a bare reference

    candidates = _recent_topics(history)
    if not candidates:
        return ResolvedReference(ambiguous=True, candidates=[])      # a reference with nothing to resolve it against

    if len(candidates) == 1:
        return ResolvedReference(ambiguous=False, resolved_topic=candidates[0], candidates=candidates)

    most_recent = candidates[0]
    if _PERSON_PRONOUN.search(question or "") and most_recent not in _RELATIONSHIP_TOPICS:
        # A person-pronoun with more than one candidate topic in reach, where the MOST RECENT one is
        # not itself a relationship topic (if it is, the pronoun is a normal continuation of it — see
        # the AMB2-005/AMB2-010 negative controls below): genuinely unclear which "he/she/it/uska" is
        # meant. Originally (Phase 2) this only fired when `earlier` was specifically a relationship
        # topic (brief Example E); Phase 5B (2026-12-04, AMB2-008) widened it to any case where the
        # most-recent candidate isn't a relationship topic, since two non-relationship candidates
        # ("career", "finance") plus a person-pronoun is exactly as unclear — verified this does not
        # regress AMB2-002 (no pronoun at all, still resolves confidently) or AMB2-005/AMB2-010 (the
        # most-recent candidate IS a relationship topic, so this branch still does not fire for them).
        return ResolvedReference(ambiguous=True, candidates=candidates)
    # Otherwise: the most recently discussed topic, not necessarily the immediately previous message
    # if that one was itself a bare reference already resolved to an earlier topic (brief Example D).
    return ResolvedReference(ambiguous=False, resolved_topic=most_recent, candidates=candidates)


__all__ = ["ResolvedReference", "resolve_reference"]
