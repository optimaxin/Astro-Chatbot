"""Conjunction claims, checked against the Kundli engine's placements.

Root cause (final quality gate): `chart_claims` checks where ONE planet is,
but a sentence that puts two planets together was never checked. A live
browser reply said "Rahu in Gemini (5th house) and Saturn in Taurus (4th
house), both conjunct your Moon and Jupiter" — the house claims were right,
the conjunction was invented, and it reached the user.

A conjunction claim is any explicit "together" relation between named grahas:

    "Rahu … conjunct your Moon and Jupiter", "Mars-Venus conjunction",
    "Shani aur Chandra ki yuti", "Jupiter ke saath Sun aur Mercury bhi 6th mein
    hai", "सूर्य और बुध की युति", "Jupiter with Venus in the same house"

It is TRUE only when every named graha sits in the same house (the chart is
whole-sign, so same house = same sign; `ChartFacts.conjunctions` is derived
the same way). Engine output is the only source; nothing is computed here
beyond comparing house numbers. Aspect claims are checked against the Parashari
aspects derived in chart_facts (whole-sign charts only).
"""

from __future__ import annotations

import re

from app.evaluation.chart_claims import GENERIC, NEGATION, SECOND_PERSON, Claim, _GRAHA_RE
from app.kundli.chart_facts import ChartFacts

# The relation words. "with"/"saath" alone are too common to count unless the
# sentence also says the planets share a house.
_KEYWORD = re.compile(
    r"\bconjunct(?:ion|s|ed)?\b|\bconjoin\w*|\bjoined\s+by\b|\byuti\b|\byog\s+bana\w*|युति|"
    # "युक्त" (yukt, the adjective "conjunct") is as unambiguous as "युति" (yuti, the noun) already
    # above — same word family, not a common word needing the "same house" gate like bare
    # "with"/"साथ" — confirmed live 2026-12-01: a real reply said "...सूर्य, बुध और बृहस्पति युक्त
    # हैं" and only its own paraphrase ("...साथ बैठे हैं") was recognized as the same claim.
    r"युक्त|"
    r"\b(?:together|ek\s+saath|saath\s+mein|saath\s+baith\w*|same\s+(?:house|sign)|ek\s+hi\s+(?:house|ghar|bhav|rashi))\b|"
    r"एक\s+साथ|एक\s+ही\s+भाव|साथ\s+बैठ",
    re.I)
_SAATH = re.compile(r"\b(?:ke\s+saath|with|along\s+with|alongside)\b|के\s+साथ", re.I)
# Words that may sit between grahas of one group, or between a group and the keyword.
_GLUE = re.compile(
    r"^(?:\s|,|&|/|-|–|\band\b|\baur\b|\bboth\b|\bdono\b|\byour\b|\baapke\b|\baapki\b|\bnatal\b|\bthe\b|\bis\b|"
    r"\bare\b|\bwith\b|\bke\b|\bsaath\b|\bki\b|\bka\b|\bbhi\b|\bclosely\b|\bin\b|\bhai\b|\bhain\b|और|की|का|के|"
    r"साथ|भी|दोनों)*$", re.I)


def _mentions(sentence: str) -> list[tuple[int, int, str]]:
    found = []
    for graha, rx in _GRAHA_RE:
        for m in rx.finditer(sentence):
            if graha == "moon" and re.match(r"\s*(?:sign|rashi)", sentence[m.end():], re.I):
                continue
            found.append((m.start(), m.end(), graha))
    found.sort()
    return found


_BOTH = re.compile(r"(?:\bboth\b|\bdono\b|दोनों)[\s,]*(?:\b(?:are|is|hai|hain)\b\s*)?$", re.I)


def _group(sentence: str, mentions: list[tuple[int, int, str]], start: int, end: int) -> set[str]:
    """Grahas joined to the span [start, end) by glue words only, both ways.

    "X and Y, both conjunct Z" names its left side with "both": the two
    nearest grahas before it. A one-sided relation ("…, jo Sun ke saath yuti
    banata hai") takes the nearest graha before it as the other side."""
    group: set[str] = set()
    before = [m for m in mentions if m[1] <= start]
    left = start
    for s, e, graha in reversed(before):
        if not _GLUE.match(sentence[e:left]):
            break
        group.add(graha)
        left = s
    if not group and _BOTH.search(sentence[max(0, start - 25):start]):
        for _, _, graha in reversed(before):
            if len(group) == 2:
                break
            group.add(graha)
        left = min((s for s, _, g in before if g in group), default=start)
    right = end
    for s, e, graha in [m for m in mentions if m[0] >= end]:
        if not _GLUE.match(sentence[right:s]):
            break
        group.add(graha)
        right = e
    if len(group) == 1:
        prior = [m for m in mentions if m[1] <= left and left - m[1] <= 80 and m[2] not in group]
        if prior:
            group.add(prior[-1][2])
    return group


def conjunction_claims(sentence: str, index: int, facts: ChartFacts) -> list[Claim]:
    if not facts.available or NEGATION.search(sentence):
        return []
    mentions = _mentions(sentence)
    if len({g for _, _, g in mentions}) < 2:
        return []
    groups: list[set[str]] = []
    for m in _KEYWORD.finditer(sentence):
        groups.append(_group(sentence, mentions, m.start(), m.end()))
    if re.search(r"\bsame\s+house\b|\bek\s+hi\s+(?:house|ghar|bhav)\b|एक\s+ही\s+भाव", sentence, re.I):
        for m in _SAATH.finditer(sentence):
            groups.append(_group(sentence, mentions, m.start(), m.end()))
    claims: list[Claim] = []
    seen: set[frozenset[str]] = set()
    personal = bool(SECOND_PERSON.search(sentence))
    # "Venus conjunct Mars gives passion" with no "your" and no "is/hai" reads
    # as general astrology, like a bare placement in chart_claims.
    stated = bool(re.search(r"\b(?:is|are|sits?|placed|hai|hain|baith\w*)\b|बैठ|स्थित|है", sentence, re.I))
    generic = not personal and (bool(GENERIC.search(sentence)) or not stated)
    for group in groups:
        key = frozenset(group)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        houses = {g: facts.house_of(g) for g in sorted(key)}
        if any(h is None for h in houses.values()):
            continue
        claim = Claim("conjunction", " + ".join(sorted(key)), sorted(key), sentence=sentence, sentence_index=index,
                      truth=", ".join(f"{g} in house {h}" for g, h in houses.items()))
        claim.status = "verified" if len(set(houses.values())) == 1 else ("generic" if generic else "contradicted")
        claims.append(claim)
    return claims


_ASPECT = re.compile(
    r"(?:\b(?:aspects?|aspecting|drishti|dekhta|dekhti|dekhte)\b|दृष्टि|देखता|देखती)", re.I)
_ORDINAL_HOUSE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b|(?:पहले|दूसरे|तीसरे|चौथे|पांचवें|पाँचवें|छठे|सातवें|आठवें|"
                            r"नौवें|दसवें|ग्यारहवें|बारहवें)\s+भाव"
                            # Sanskrit ordinals ("शनि की सप्तम पर दृष्टि"), but not
                            # the house-lord form ("सप्तमेश").
                            r"|(?:प्रथम|द्वितीय|तृतीय|चतुर्थ|पंचम|षष्ठ|सप्तम|अष्टम|नवम|दशम|एकादश|द्वादश)(?![ऀ-ॿ])"
                            # Digit + Hindi ordinal suffix: "शनि की 7वें भाव पर दृष्टि".
                            r"|(?<!\d)\d{1,2}\s*(?:वें|वां|वाँ|वीं)(?![ऀ-ॿ])"
                            # The Ascendant/Lagna is house 1 ("चंद्र का लग्न भाव पर दृष्टि", production
                            # benchmark review case love-hi-1): it has no digit for the patterns above.
                            r"|\b(?:ascendant|lagna|lagan)\b|लग्न", re.I)
# Negation only counts in the clause that states the aspect: "शनि की सप्तम पर
# दृष्टि … है, लेकिन विवाह से इंकार नहीं करती" negates the second clause, not the aspect.
_CLAUSE = re.compile(r"[,;:]|\b(?:but|lekin|however|and|aur)\b|लेकिन|परंतु|किंतु", re.I)


def _negated_aspect(sentence: str) -> bool:
    return any(_ASPECT.search(c) and NEGATION.search(c) for c in _CLAUSE.split(sentence))


_HINDI_ORD = {"पहले": 1, "दूसरे": 2, "तीसरे": 3, "चौथे": 4, "पांचवें": 5, "पाँचवें": 5, "छठे": 6, "सातवें": 7,
              "आठवें": 8, "नौवें": 9, "दसवें": 10, "ग्यारहवें": 11, "बारहवें": 12, "प्रथम": 1, "द्वितीय": 2,
              "तृतीय": 3, "चतुर्थ": 4, "पंचम": 5, "षष्ठ": 6, "सप्तम": 7, "अष्टम": 8, "नवम": 9, "दशम": 10,
              "एकादश": 11, "द्वादश": 12}
# "Saturn aspects the 3rd, 7th and 10th from itself": the rule, not a statement about a house.
_RELATIVE = re.compile(r"\bfrom\s+(?:itself|its\s+(?:own\s+)?position)\b|\bapne\s+(?:aap\s+)?se\b|अपने\s+से|स्वयं\s+से",
                       re.I)


def _house_number(text: str) -> int | None:
    if re.match(r"(?:ascendant|lagna|lagan|लग्न)", text, re.I):
        return 1
    digits = re.match(r"\d{1,2}", text)
    if digits:
        n = int(digits.group(0))
        return n if 1 <= n <= 12 else None
    return next((n for word, n in _HINDI_ORD.items() if text.startswith(word)), None)


def _nearest(start: int, end: int, candidates: list) -> object | None:
    """The candidate (a `_mentions()` tuple or a regex Match) whose span is closest to
    [start, end), either side. Ties go to the one that starts first."""
    def gap(c: object) -> int:
        cs, ce = (c[0], c[1]) if isinstance(c, tuple) else (c.start(), c.end())
        return max(0, start - ce, cs - end)

    return min(candidates, key=lambda c: (gap(c), c[0] if isinstance(c, tuple) else c.start())) if candidates else None


def aspect_claims(sentence: str, index: int, facts: ChartFacts) -> list[Claim]:
    """"Shani 7th ko aspect karta hai" / "शनि की दृष्टि सातवें भाव पर": checked against the
    Parashari aspects derived in chart_facts (whole-sign charts only). A Rahu/Ketu aspect,
    or any aspect on a chart without a house table, stays unsupported — never "corrected"
    by a rule the chart data does not carry. Generic and relative statements are left alone.

    The graha and the house are each the one NEAREST the aspect keyword, not simply the first
    of each in the sentence: "5th house ke lord Chandra 1st house mein hai, aur 5th house par
    Mangal ka drishti hai" named Chandra (Moon) first, but the drishti is Mangal's (Mars) —
    taking "the first graha" bound the claim to the wrong planet and the wrong fact entirely
    (production benchmark review, cases fin-hl-2, love-hi-1, rv-hl-3)."""
    if not facts.available or _negated_aspect(sentence) or _RELATIVE.search(sentence):
        return []
    if GENERIC.search(sentence) and not SECOND_PERSON.search(sentence):
        return []
    mentions = _mentions(sentence)
    houses = list(_ORDINAL_HOUSE.finditer(sentence))
    if not mentions or not houses:
        return []
    claims: list[Claim] = []
    seen: set[tuple[str, int | None]] = set()
    for kw in _ASPECT.finditer(sentence):
        # "uske lord Jupiter ko dekhte hain" = "let's look AT its lord Jupiter" — the mundane,
        # collective "ko ... dekhte HAIN" idiom, not a planet's drishti (production benchmark review
        # corpus, case r3b-nd:mt-conv-7:1). A real aspect is always singular ("Shani ... dekhta/dekhti
        # HAI", "... aspect karta HAI") to match its one planet subject — "ko X dekhte hain" is plural/
        # collective "we", so it never states a single graha's aspect. Narrow and exact on purpose: a
        # bare "ko" before "aspect"/"drishti"/singular "dekhta/dekhti" is the ordinary, correct way to
        # phrase "X aspects the Nth house" in Hindi/Hinglish and must stay recognised.
        if kw.group(0).lower() == "dekhte" and re.search(r"^\s*hain\b|^\s*हैं", sentence[kw.end():kw.end() + 8], re.I):
            continue
        graha_m = _nearest(kw.start(), kw.end(), mentions)
        house_m = _nearest(kw.start(), kw.end(), houses)
        if graha_m is None or house_m is None:
            continue
        graha, number = graha_m[2], _house_number(house_m.group(0))
        key = (graha, number)
        if key in seen:
            continue
        seen.add(key)
        known = facts.aspects.get(graha) if isinstance(graha, str) else None
        if known is None or number is None:
            claims.append(Claim("aspect", graha, house_m.group(0), status="unsupported", sentence=sentence,
                                sentence_index=index, truth="this aspect is not computed for this chart"))
            continue
        status = "verified" if number in known else "contradicted"
        claims.append(Claim("aspect", graha, number, status=status, sentence=sentence, sentence_index=index,
                            truth=f"{graha} aspects houses {', '.join(str(h) for h in known)}"))
    return claims


__all__ = ["conjunction_claims", "aspect_claims"]
