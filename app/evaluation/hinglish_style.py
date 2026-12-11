"""Measure-only Hinglish style checks (audit follow-up 2026-11-20).

`hinglish_grammar.py` finds grammar slips and fixes some of them. This module
only MEASURES what that layer does not, and never returns changed text — so it
cannot touch a chart fact, and a better language score can never be bought by
editing one:

    user_gender          assumes the user's or their partner's gender (the chart has none):
                         "aap thaki hui hain", "aapke pati", English "he / she / his / her"
    unnatural            word-for-word English constructions: "hai hai", "ke dwara",
                         "Aapka career is strong", "will be" inside a Hindi sentence,
                         a sentence of 40+ words
    generic_advice       the same chart-free advice ("dhairya rakhein, positive rahein")
                         repeated inside one reply or from an earlier reply
    repeated_explanation the same planet-in-house placement explained twice in one reply, or
                         restated from an earlier reply
    repeated_opener      a sentence opening with the same words as one in an earlier reply

English-sentence leakage is `app.prompts.language.has_english_sentence`; grammar
and agreement are `hinglish_grammar.detect`. `assess()` runs all of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.evaluation.chart_claims import _mentions, split_sentences

_I = re.IGNORECASE
LONG_SENTENCE_WORDS = 40


@dataclass(frozen=True)
class Finding:
    category: str
    span: str
    hint: str


# ── the user's / partner's gender is unknown ──────────────────────────
# `user_gender_assumptions` (below) already calls this per SENTENCE (via `split_sentences`), so a
# match can never span two sentences; the first branch used to additionally cap the gap at 40
# characters, which is well inside one real sentence ("Kya aap partner ki nature ya shaadi ki
# timing ke baare mein bhi jaanna chahengi?" has 67 — confirmed live, 2026-12-01: a closing
# question like this missed its own gendered verb entirely because of this extra cap). The
# sentence boundary is the only scope that's needed; the 40-char cap added nothing but false
# negatives, so it is removed.
_ASSUMED_USER_GENDER = re.compile(
    r"\baap\b[^.?!]*\b(?:rahengi|karengi|paengi|chahengi|sakti\s+hain|thaki|akeli|hongi)\b|"
    r"\baap\s+ek\s+(?:ladki|ladka|aurat|aadmi|mahila|purush|girl|boy|woman|man)\b|"
    r"\b(?:beta|beti|bhaiya|didi|madam|sir)\b", _I)
_ASSUMED_PARTNER_GENDER = re.compile(
    r"\baap(?:ke|ki|ka)\s+(?:pati|patni|biwi|husband|wife|boyfriend|girlfriend|bf|gf)\b", _I)
_ENGLISH_PRONOUN = re.compile(r"\b(?:he|she|his|her|hers|him)\b", _I)
_HINDI_WORD = re.compile(r"\b(?:hai|hain|ka|ki|ke|mein|se|aap|aapka|aapki|aapke|ko|par|aur|nahi|ho|hoga|hogi)\b", _I)

# ── stilted / textbook Hindi inside Roman Hinglish ─────────────────────
# Words people do not use in WhatsApp-style Hinglish, with what they would say instead.
# Detected and reported (the Humanizer gets them as hints); never auto-replaced, because a
# swap changes grammatical gender ("achha sujhav" -> "achhi salah").
STILTED_GLOSSARY: dict[str, str] = {
    "rozmarra": "roz / daily", "dainik jeevan": "roz ki life", "sujhav": "salah / suggestion",
    "dheel": "relaxed / halki", "vyavsayik": "business / kaam ka", "aajeevika": "kamai / job",
    "vaivahik jeevan": "shaadi ke baad ki life / married life", "atyadhik": "bahut zyada",
    "kintu": "lekin", "parantu": "par / lekin", "avashya": "zaroor", "nishchit roop se": "pakka",
    "uprokt": "upar wali", "nimnalikhit": "ye", "sambandhit": "se juda", "pratiyogita": "competition",
}
_STILTED = re.compile(r"\b(?:rozmarr?a|dainik\s+jeevan|sujh?aa?v\w*|dheel(?:a|e|ay|ey)\s+sujh?aa?v\w*|"
                      r"vyavsay?ik|aajeevika|vaivahik\s+jeevan|atyadhik|kintu|parantu|avashya|"
                      r"nishchit\s+roop\s+se|uprokt|nimnalikhit|sambandhit|pratiyogita)\b", _I)


def stilted_vocabulary(text: str) -> list["Finding"]:
    """Textbook-Hindi words inside Roman Hinglish ("Rozmarra ki zindagi mein", "dheelay sujhav")."""
    out = []
    for m in _STILTED.finditer(text or ""):
        word = m.group(0).lower()
        key = next((k for k in STILTED_GLOSSARY if word.startswith(k.split()[0][:5])), word)
        out.append(Finding("stilted", m.group(0), f"say {STILTED_GLOSSARY.get(key, 'it the everyday way')}"))
    return out


# ── unnatural constructions ───────────────────────────────────────────
_DOUBLED_FUNCTION_WORD = re.compile(r"\b(hai|hain|ka|ki|ke|mein|se|par|ko|aur|ho|hoga|hogi|raha|rahi)\s+\1\b", _I)
_LITERAL_TRANSLATION = re.compile(r"\b(?:ke\s+dwara|dwara|ke\s+andar\s+mein|ke\s+upar\s+par|ke\s+saath\s+mein\s+ke|"
                                  r"ke\s+baare\s+mein\s+mein)\b", _I)
_ENGLISH_COPULA = re.compile(r"\b(?:is|are|was|were|will\s+be|would\s+be|should\s+be|can\s+be)\b", _I)
# Hindi "is" is the demonstrative "this" ("Is period mein", "ke is dauraan", "Mercury is baat ka sanket"), not the English
# verb: it opens a sentence, follows a postposition or conjunction, or precedes a noun such as samay / period / baat.
_HINDI_IS_PREV = frozenset("ke ki ka ko se mein me par tak aur toh to jab tab agar kyunki lekin ho hai hain".split())
_HINDI_IS_NEXT = frozenset("samay period dauraan waqt baat cheez tarah tarike kaaran wajah dasha mahadasha antardasha placement "
                           "house bhav sthiti sthan kaam dino mahine saal combination yog".split())

# ── generic advice / planet explanations ──────────────────────────────
_ADVICE_VERB = re.compile(r"\b(?:rakhein|rakhiye|rakhen|karte\s+rahein|banaye\s+rakhein|karein|kijiye|kariye|"
                          r"be\s+patient|stay\s+positive|keep\s+(?:working|trying)|avoid|try\s+to)\b", _I)
_ADVICE_TOPIC = re.compile(r"\b(?:dhairya|sabr|patience|patient|positive|himmat|hausla|mehnat|hard\s*work|meditation|"
                           r"yoga|puja|prarthna|mantra|daan|charity|vishwas|faith|calm|shaant|focus)\b", _I)
_CHART_FACT = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\b|\b\d{4}\b|\b(?:mahadasha|antardasha|dasha|lagna)\b", _I)
_WORD = re.compile(r"[a-z]{3,}", _I)
_STOP = frozenset("aap aapka aapki aapke hai hain ho hoga hogi mein se ke ka ki ko par aur bhi yeh woh iss kuch "
                  "liye tak the and the for you your with that this are will have".split())
GENERIC_OVERLAP = 0.4
PLANET_OVERLAP = 0.5
OPENER_WORDS = 4


def _content(sentence: str) -> frozenset[str]:
    return frozenset(w.lower() for w in _WORD.findall(sentence) if w.lower() not in _STOP)


def _is_generic_advice(sentence: str) -> bool:
    return (bool(_ADVICE_VERB.search(sentence)) and len(_content(sentence)) >= 4
            and not _mentions(sentence) and not _CHART_FACT.search(sentence))


def user_gender_assumptions(text: str, language: str | None = "hinglish") -> list[Finding]:
    out: list[Finding] = []
    for sentence in split_sentences(text):
        for rx, hint in ((_ASSUMED_USER_GENDER, "the user's gender is unknown: use gender-neutral forms"),
                         (_ASSUMED_PARTNER_GENDER, "say 'life partner / jeevansathi' unless the user said who")):
            out += [Finding("user_gender", m.group(0), hint) for m in rx.finditer(sentence)]
        if language == "hinglish" and _HINDI_WORD.search(sentence):
            out += [Finding("user_gender", m.group(0), "English gendered pronoun inside Hinglish")
                    for m in _ENGLISH_PRONOUN.finditer(sentence)]
    return out


def _english_copulas(sentence: str) -> list[re.Match]:
    """The English verbs in a sentence, leaving out Hindi "is" (= this)."""
    found = []
    for m in _ENGLISH_COPULA.finditer(sentence):
        if m.group(0).lower() == "is":
            before, after = sentence[:m.start()].split(), sentence[m.end():].split()
            prev = before[-1].lower().strip(",;:()") if before else ""
            nxt = after[0].lower().strip(",;:()?.!") if after else ""
            if not prev or prev in _HINDI_IS_PREV or nxt in _HINDI_IS_NEXT:
                continue
        found.append(m)
    return found


def unnatural_constructions(text: str) -> list[Finding]:
    out: list[Finding] = []
    for sentence in split_sentences(text):
        out += [Finding("unnatural", m.group(0), "doubled function word") for m in _DOUBLED_FUNCTION_WORD.finditer(sentence)]
        out += [Finding("unnatural", m.group(0), "word-for-word translation") for m in _LITERAL_TRANSLATION.finditer(sentence)]
        if _HINDI_WORD.search(sentence):
            out += [Finding("unnatural", m.group(0), "English verb inside a Hindi sentence")
                    for m in _english_copulas(sentence)]
        if len(sentence.split()) >= LONG_SENTENCE_WORDS:
            out.append(Finding("unnatural", sentence[:30], f"{len(sentence.split())}-word sentence: split it"))
    return out


def repeated_generic_advice(text: str, previous: tuple[str, ...] | list[str] = ()) -> list[Finding]:
    """Chart-free advice sentences that restate one already given in this reply or in `previous`."""
    seen: list[frozenset[str]] = [_content(s) for p in previous for s in split_sentences(p) if _is_generic_advice(s)]
    out: list[Finding] = []
    for sentence in split_sentences(text):
        if not _is_generic_advice(sentence):
            continue
        words = _content(sentence)
        if words and any(len(words & old) / len(words | old) >= GENERIC_OVERLAP for old in seen):
            out.append(Finding("generic_advice", sentence[:40], "the same advice again"))
        seen.append(words)
    return out


def _placements(sentence: str) -> set[tuple]:
    mentions = _mentions(sentence)
    grahas = {m.value for m in mentions if m.kind == "graha"}
    places = {(m.kind, m.value) for m in mentions if m.kind in ("house", "sign")}
    return {(g, p) for g in grahas for p in places}


def repeated_planet_explanations(text: str, previous: tuple[str, ...] | list[str] = ()) -> list[Finding]:
    """A planet-in-house / planet-in-sign placement explained twice in one reply, or restated
    with mostly the same words as an earlier reply."""
    seen: dict[tuple, list[tuple[int, frozenset[str]]]] = {}
    for n, earlier in enumerate(previous, start=1):
        for sentence in split_sentences(earlier):
            for key in _placements(sentence):
                seen.setdefault(key, []).append((-n, _content(sentence)))
    out: list[Finding] = []
    for i, sentence in enumerate(split_sentences(text)):
        words = _content(sentence)
        for key in _placements(sentence):
            for where, old in seen.get(key, []):
                same_reply = where >= 0 and where != i
                restated = where < 0 and words and len(words & old) / len(words | old) >= PLANET_OVERLAP
                if same_reply or restated:
                    out.append(Finding("repeated_explanation", f"{key[0]} {key[1][1]}",
                                       "this placement was already explained"))
                    break
            seen.setdefault(key, []).append((i, words))
    return out


def repeated_openers(text: str, previous: tuple[str, ...] | list[str] = ()) -> list[Finding]:
    """A sentence that opens with the same words as a sentence in an earlier reply
    ("Rozmarra ki zindagi mein iska matlab hai ki ..."): a template, not an answer."""
    def opener(sentence: str) -> tuple[str, ...] | None:
        words = tuple(w.lower() for w in re.findall(r"[A-Za-z]+", sentence)[:OPENER_WORDS])
        return words if len(words) == OPENER_WORDS and len(set(words) - _STOP) >= 2 else None

    earlier = {o for p in previous for s in split_sentences(p) if (o := opener(s))}
    return [Finding("repeated_opener", " ".join(o), "the same opening as an earlier reply")
            for s in split_sentences(text) if (o := opener(s)) and o in earlier]


@dataclass(frozen=True)
class StyleReport:
    findings: tuple[Finding, ...]

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.category] = out.get(f.category, 0) + 1
        return out

    @property
    def clean(self) -> bool:
        return not self.findings


def assess(text: str, language: str | None = "hinglish", previous: tuple[str, ...] | list[str] = ()) -> StyleReport:
    """Every measure-only check on one reply. Pure: `text` is never changed."""
    from app.evaluation.hinglish_grammar import detect
    from app.prompts.language import has_english_sentence

    findings = [*user_gender_assumptions(text, language), *unnatural_constructions(text),
                *repeated_generic_advice(text, previous), *repeated_planet_explanations(text, previous),
                *repeated_openers(text, previous)]
    if language in ("hinglish", "hindi"):
        findings += [Finding(f"grammar:{i.category}", i.span, i.hint) for i in detect(text, language)]
    if language == "hinglish":
        findings += stilted_vocabulary(text)
    if language == "hinglish" and has_english_sentence(text):
        findings.append(Finding("english_leak", "", "an English sentence inside Hinglish"))
    return StyleReport(tuple(findings))


__all__ = ["Finding", "STILTED_GLOSSARY", "StyleReport", "assess", "stilted_vocabulary", "repeated_generic_advice",
           "repeated_openers",
           "repeated_planet_explanations", "unnatural_constructions", "user_gender_assumptions"]
