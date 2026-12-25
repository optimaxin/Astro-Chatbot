"""Shared, deterministic reply validators for the persona graph. No model call, no network, never raises.

These are the checks the legacy chatbot runs as separate nodes (language gate, repeat guard, shape fixes) rebuilt as one
small reusable toolbox that every persona graph turn can call; persona-specific validators live elsewhere
(`app.persona.persona_validators`). Emergency, blocked and other deterministic policy replies never reach this module:
the policy node ends those turns before generation.

* `scope_marker`      — the explicit out-of-scope marker the model emits for a message outside the persona's domain.
* `find_repetition`   — a reply that contains itself: exact, glued (no separator) or near (paraphrased) duplicate.
* `enforce_shape`     — list markers, markdown emphasis, paragraph count and a hard word cap (opt-in per persona).
* `strip_promises`    — sentences that promise an outcome with certainty ("you will definitely get married").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.logging_setup import get_logger

log = get_logger("persona.validators")

# ---------------------------------------------------------------------------------------------------------------------
# 1. out-of-scope marker

# Must NOT start with "[", "{" or a code fence: the LLM gateway treats such a main-turn answer as a broken generation
# (`llm_factory.looks_malformed`) and retries it on the fallback model. Found live: the first marker, "[[OUT_OF_SCOPE]]",
# turned every genuinely off-topic message into a 29-second safe failure.
OUT_OF_SCOPE_MARKER = "<<OUT_OF_SCOPE>>"
_MARKER = re.compile(r"(?:<<|\[\[)\s*out[_ -]?of[_ -]?scope\s*(?:>>|\]\])", re.I)
_BARE_MARKER = re.compile(r"^[\s\[\(\{*`\"'<]*out[_ -]?of[_ -]?scope[\s\]\)\}*`\"'>.!]*$", re.I)


def scope_marker(reply: object) -> tuple[str, str]:
    """(verdict, text). `refusal`: the reply is only the marker, so the turn is out of scope. `ambiguous`: a marker
    inside a real answer; the answer is kept and the marker removed (fail open: a model that both answers and flags is
    not allowed to turn a good answer into a refusal). `none`: no marker."""
    if not isinstance(reply, str):
        return "none", ""
    if _BARE_MARKER.match(reply):
        return "refusal", ""
    if not _MARKER.search(reply):
        return "none", reply
    rest = _MARKER.sub("", reply).strip()
    if not rest.strip(" \t\r\n\"'`.:-"):
        return "refusal", ""
    return "ambiguous", re.sub(r"[ \t]{2,}", " ", rest)


# ---------------------------------------------------------------------------------------------------------------------
# 2. repetition

_SENT = re.compile(r"[^.!?।\n]+[.!?।]*")
_TOKEN = re.compile(r"[\w\u0900-\u097f]+")
MIN_REPEAT_CHARS = 60
DICE_ANCHOR = 0.85
DICE_TAIL = 0.70
TAIL_SHARE = 0.60


@dataclass(frozen=True)
class Repetition:
    kind: str          # exact | glued | near
    cut: int           # index in the original text where the repeated copy begins
    similarity: float


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _dice(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return 2 * len(sa & sb) / (len(sa) + len(sb)) if sa and sb else 0.0


def _sentences(text: str) -> list[tuple[int, int, list[str], bool]]:
    """(start, end, tokens, glued) per sentence. `glued`: it begins immediately after the previous sentence's full
    stop with no space or newline in between — the shape of "…yahan hoon.Samajh sakta hoon…"."""
    out: list[tuple[int, int, list[str], bool]] = []
    prev_end: int | None = None
    for m in _SENT.finditer(text):
        raw = m.group(0)
        stripped = raw.strip()
        if not stripped:
            prev_end = m.end()
            continue
        start = m.start() + (len(raw) - len(raw.lstrip()))
        glued = prev_end is not None and m.start() == prev_end and not raw[0].isspace()
        out.append((start, m.end(), _tokens(stripped), glued))
        prev_end = m.end()
    return out


def find_repetition(text: object) -> Repetition | None:
    """Detect a reply that is its own duplicate. Sentence level first (handles exact, glued and paraphrased second
    copies), then a character-level fallback for one-sentence doubles. A short repeated phrase inside an otherwise
    normal reply never qualifies: the first sentence must have >= 3 words and the repeated tail must resemble the head
    sentence by sentence (mean Dice >= 0.70, tail >= 60% as long as the head)."""
    if not isinstance(text, str) or len(text) < MIN_REPEAT_CHARS:
        return None
    try:
        sents = _sentences(text)
        if len(sents) >= 2 and len(sents[0][2]) >= 3:
            first = sents[0][2]
            for j in range(1, len(sents)):
                if _dice(sents[j][2], first) < DICE_ANCHOR:
                    continue
                head, tail = sents[:j], sents[j:]
                if len(tail) < max(1, int(len(head) * TAIL_SHARE)):
                    continue
                n = min(len(head), len(tail))
                mean = sum(_dice(tail[i][2], head[i][2]) for i in range(n)) / n
                if mean >= DICE_TAIL:
                    kind = "glued" if sents[j][3] else ("exact" if mean >= 0.98 else "near")
                    return Repetition(kind, sents[j][0], round(mean, 3))
        head40 = text[:40]
        if len(text) >= 120:
            idx = text.find(head40, 40)
            if idx != -1 and idx >= 0.4 * len(text):
                return Repetition("glued", idx, 1.0)
            return _paraphrased_double(text)
    except Exception:                                                              # noqa: BLE001
        log.warning("repetition check failed")
    return None


# A second copy that is reworded (different opening, different sentence boundaries, an emoji where the first copy
# ends) is invisible to the sentence anchor above. Measured on 38 stored replies: every real double scored >= 0.73
# half-against-half and every ordinary reply <= 0.33, so 0.60 sits well clear of both.
_CUT_CANDIDATE = re.compile(r"(?<=[.!?।…\n])\s*(?=\S)|(?<=[^\w\s])(?=[A-Z\u0900-\u097f])")
HALF_DICE = 0.60
MIN_HALF_TOKENS = 10


def _paraphrased_double(text: str) -> Repetition | None:
    n = len(text)
    best: tuple[float, int] | None = None
    for m in _CUT_CANDIDATE.finditer(text):
        cut = m.end()
        if not 0.3 * n <= cut <= 0.7 * n:
            continue
        a, b = _tokens(text[:cut]), _tokens(text[cut:])
        if len(a) < MIN_HALF_TOKENS or len(b) < MIN_HALF_TOKENS or not 0.5 <= len(b) / len(a) <= 2.0:
            continue
        score = _dice(a, b)
        if best is None or score > best[0]:
            best = (score, cut)
    if best and best[0] >= HALF_DICE:
        return Repetition("near", best[1], round(best[0], 3))
    return None


def strip_repetition(text: str) -> tuple[str, Repetition | None]:
    """The reply with the repeated copy removed (the first copy is kept), and what was found."""
    found = find_repetition(text)
    if found is None:
        return text, None
    kept = text[:found.cut].rstrip()
    return (kept, found) if len(kept) >= 20 else (text, None)


# ---------------------------------------------------------------------------------------------------------------------
# 3. shape: lists, emphasis, bubbles, length

_LIST_LINE = re.compile(r"^[ \t]*(?:\d{1,2}[.)]|[-*•–—])[ \t]+(.*\S)[ \t]*$")
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")
_ENDS = re.compile(r"[.!?।…]$")
# A reply that carries a helpline or an emergency number is never shortened.
_KEEP_WHOLE = re.compile(r"\b(?:112|1098|181|1091|14416|helpline|tele-?manas|icall|emergency|suicide)\b|1800[-\s]?\d",
                         re.I)


def _flatten_lists(text: str) -> tuple[str, bool]:
    lines, run, changed = [], [], False

    def flush() -> None:
        nonlocal changed
        if run:
            joined = " ".join(item if _ENDS.search(item) else item + "." for item in run)
            lines.append(joined)
            run.clear()
            changed = True

    for line in text.split("\n"):
        m = _LIST_LINE.match(line)
        if m:
            run.append(m.group(1).strip())
        else:
            flush()
            lines.append(line)
    flush()
    return "\n".join(lines), changed


def enforce_shape(text: str, *, max_words: int, max_paragraphs: int,
                  cap_factor: float = 1.5) -> tuple[str, tuple[str, ...]]:
    """Make the reply look like a chat message: no numbered/bulleted article, no markdown bold, at most
    `max_paragraphs` paragraphs, at most `max_words * cap_factor` words (cut at a sentence boundary, never below two
    sentences, never when the reply carries a helpline). Returns (text, actions)."""
    actions: list[str] = []
    out = text
    try:
        out, changed = _flatten_lists(out)
        if changed:
            actions.append("list_flattened")
        cleaned = _EMPHASIS.sub(r"\2", out)
        if cleaned != out:
            out, _ = cleaned, actions.append("emphasis_removed")
        paras = [p.strip() for p in re.split(r"\n\s*\n|\n", out.strip()) if p.strip()]
        if len(paras) > max_paragraphs:
            paras = paras[:max_paragraphs - 1] + [" ".join(paras[max_paragraphs - 1:])]
            actions.append("paragraphs_merged")
        out = "\n\n".join(paras)
        cap = max(20, int(max_words * cap_factor))
        if len(out.split()) > cap and not _KEEP_WHOLE.search(out):
            spans = [m for m in _SENT.finditer(out) if m.group(0).strip()]
            used, cut = 0, None
            for i, m in enumerate(spans):
                words = len(m.group(0).split())
                if i >= 2 and used + words > cap:
                    cut = m.start()
                    break
                used += words
            if cut:
                out = out[:cut].rstrip()
                actions.append("trimmed_to_cap")
    except Exception:                                                              # noqa: BLE001
        log.warning("shape enforcement failed")
        return text, ()
    return (out if out.strip() else text), tuple(actions)


# ---------------------------------------------------------------------------------------------------------------------
# 4. promises stated with certainty

def strip_promises(text: str) -> tuple[str, int]:
    """Drop sentences that promise an outcome with certainty ("you will definitely get married", "shaadi pakki hai").
    A negated sentence ("pakka nahi keh sakte") is a disclaimer, not a promise, and stays. If dropping would leave under
    40 characters the text is returned unchanged (and the output guard replaces the reply instead). Returns
    (text, number of sentences dropped)."""
    from app.safety.output_guard import _CERTAINTY_NEGATED_RE, _CERTAINTY_RE, _SENTENCE_CERTAINTY_RE

    try:
        pieces = [(m.start(), m.end(), m.group(0)) for m in _SENT.finditer(text) if m.group(0).strip()]
        bad = [(s, e) for s, e, t in pieces
               if (_CERTAINTY_RE.search(t) or _SENTENCE_CERTAINTY_RE.search(t)) and not _CERTAINTY_NEGATED_RE.search(t)]
        if not bad:
            return text, 0
        kept = text
        for s, e in reversed(bad):
            kept = kept[:s] + kept[e:]
        kept = re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", kept)).strip()
        return (kept, len(bad)) if len(kept) >= 40 else (text, 0)
    except Exception:                                                              # noqa: BLE001
        return text, 0


__all__ = ["OUT_OF_SCOPE_MARKER", "Repetition", "enforce_shape", "find_repetition", "scope_marker", "strip_promises",
           "strip_repetition"]
