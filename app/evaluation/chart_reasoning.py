"""Structured checks on the REASONING in a reply, not just its placements.

`chart_claims` settles "where is Jupiter". This module settles the sentences built on top of those facts. Each one is
turned into a typed `Claim` and judged against the immutable chart facts only (`ChartFacts`, and the fixed rules in
`app.kundli.chart_rules`), never by a model:

  influence_target  "Saturn's influence from the 4th on the 7th house"      aspect / occupancy / lordship, by arithmetic
  aspect_pair       "the Moon and Mars aspect create tension"                 does any actor aspect (or share a house with) the target
  strength          "your 7th house is strong" / "Jupiter is strong"          only planetary dignity is accepted as evidence
  foreign_prediction "foreign settlement is a real possibility"               needs a documented chart indicator AND a cited factor
  causal_link       "savings stay low because Venus is in the 7th"            the cited factors must belong to the topic concluded about
  dasha_transition  "your Antardasha changes from Mercury to the Sun in 2027"  the FROM lord must be the running Antardasha, the TO lord the next one

Statuses follow chart_claims: verified | contradicted | unsupported | generic. The validate node already repairs or
strips contradicted and unsupported claims, so a new kind needs no new plumbing.

These checks are deliberately narrow. They test what the chart data can prove or disprove; they do not decide whether
a traditional reading is wise. The prompt rules (response_style) and the Quality Checker cover the rest.
"""

from __future__ import annotations

import re

from app.evaluation.chart_claims import GENERIC, GRAHA_ALIASES, NEGATION, SECOND_PERSON, Claim, Mention, _mentions
from app.evaluation.chart_relations import _ASPECT, _HINDI_ORD, _ORDINAL_HOUSE, _house_number
from app.kundli.chart_facts import ORD, ChartFacts
from app.kundli.chart_rules import (
    cause_is_relevant,
    dignity,
    foreign_indicators,
    house_strength_evidence,
)

NEW_KINDS = ("influence_target", "aspect_pair", "strength", "foreign_prediction", "causal_link", "dasha_transition", "house_occupancy")

# ── influence / aspect arithmetic ────────────────────────────────────────────
_INFLUENCE = re.compile(r"\b(?:influence[sd]?|influencing|impact(?:s|ed|ing)?|affect(?:s|ed|ing)?|prabhav|asar|asr)\b|"
                        r"प्रभाव|असर", re.I)
_ORD_WORDS = "|".join(sorted(_HINDI_ORD, key=len, reverse=True))
_HOUSE_REF = rf"(?:\d{{1,2}}\s*(?:st|nd|rd|th|वें|वां|वाँ|वीं)?|(?:{_ORD_WORDS}))"
# "from the 4th (house) to / on the 7th (house)", "चौथे भाव से सातवें भाव पर", "4th se 7th par"
_FROM_TO = re.compile(
    rf"(?P<a>{_HOUSE_REF})\s*(?:house|bhav|bhaav|ghar|भाव)?\s*(?:से|se)\s*(?P<b>{_HOUSE_REF})\s*"
    rf"(?:house|bhav|bhaav|ghar|भाव)?\s*(?:पर|par|on|to|ko|तक)", re.I)
# English order: "influence from the 4th house on the 7th house"
_FROM_ON = re.compile(
    rf"\bfrom\s+(?:the\s+)?(?P<a>{_HOUSE_REF})\s*(?:house|houses)?\s+(?:on|onto|to|upon)\s+(?:the\s+)?(?P<b>{_HOUSE_REF})", re.I)

# chart_claims.GENERIC also matches the Devanagari substring "जब" inside "मजबूत" ("strong"), which silently skipped every
# Hindi strength claim; this test only counts whole words.
_GENERIC_WORD = re.compile(
    r"\b(?:if|when|whenever|generally|typically|traditionally|usually|often|in general|a person|someone|people|those|"
    r"anyone|agar|jab|yadi|aam taur)\b|(?<![ऀ-ॿ])(?:अगर|जब|यदि)(?![ऀ-ॿ])", re.I)


def _generic(text: str) -> bool:
    return bool(_GENERIC_WORD.search(text))


# ── clause scoping ───────────────────────────────────────────────────────────
# A negation or a mention only counts in the clause that states the claim: "...may not accumulate because your chart
# shows a strong 11th house" negates the first clause, not the second.
_SPLIT_ALL = re.compile(r"[,;:]|\b(?:but|because|while|whereas|and|aur|lekin|however|although|kyunki|kyonki|kyuki)\b|"
                        r"क्योंकि|लेकिन|और|जबकि|परंतु|किंतु", re.I)
_SPLIT_KEEP_AND = re.compile(r"[,;:]|\b(?:but|because|while|whereas|lekin|however|although|kyunki|kyonki|kyuki)\b|"
                             r"क्योंकि|लेकिन|जबकि|परंतु|किंतु", re.I)


def _clause(sentence: str, pos: int, split_and: bool = True) -> tuple[int, int]:
    rx = _SPLIT_ALL if split_and else _SPLIT_KEEP_AND
    start = 0
    for m in rx.finditer(sentence):
        if m.end() <= pos:
            start = m.end()
        elif m.start() > pos:
            return start, m.start()
    return start, len(sentence)


def _in(mentions: list[Mention], lo: int, hi: int) -> list[Mention]:
    return [m for m in mentions if lo <= m.start and m.end <= hi]


def _relation(facts: ChartFacts, graha: str, house: int) -> str | None:
    """How `graha` reaches `house`: occupies | aspects | lords | None."""
    if facts.house_of(graha) == house:
        return "occupies"
    if house in facts.aspects.get(graha, ()):
        return "aspects"
    if facts.lord_of_house(house) == graha:
        return "lords"
    return None


def _graha_relation(facts: ChartFacts, a: str, b: str) -> bool:
    """True when a aspects b's house, b aspects a's house, or they share a house."""
    ha, hb = facts.house_of(a), facts.house_of(b)
    if not ha or not hb:
        return False
    return ha == hb or hb in facts.aspects.get(a, ()) or ha in facts.aspects.get(b, ())


def influence_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    if not facts.houses or not facts.aspects:
        return []
    word = _INFLUENCE.search(sentence)
    if not word:
        return []
    lo, hi = _clause(sentence, word.start(), split_and=False)
    clause = sentence[lo:hi]
    if NEGATION.search(clause) or (_generic(clause) and not SECOND_PERSON.search(sentence)):
        return []
    inside = _in(mentions, lo, hi)
    grahas = [m for m in inside if m.kind == "graha" and m.value in facts.aspects]
    if not grahas:
        return []
    target: int | None = None
    from_to = _FROM_TO.search(clause) or _FROM_ON.search(clause)
    directional = from_to is not None
    if from_to:
        target = _house_number(from_to.group("b"))
    if target is None:
        houses = [m for m in inside if m.kind == "house"]
        after = [h for h in houses if h.start >= word.end()]
        near = after[0] if after else (houses[-1] if houses else None)
        target = near.value if near else None
    if target is None:
        return []
    graha = grahas[0].value
    # "Saturn's influence from the 4th on the 7th": where the graha sits is judged by chart_claims; only its reach
    # onto the TARGET house (the second one named) is judged here.
    how = _relation(facts, graha, target)
    claim = Claim("influence_target", graha, target, sentence=sentence, sentence_index=index)
    if how:
        claim.status, claim.truth = "verified", f"{graha} {how} the {ORD[target]} house"
    else:
        ruled = [n for n, h in facts.houses.items() if h.lord == graha]
        # "Saturn's influence FROM the 4th ON the 7th" states a direction the arithmetic can refute. A bare
        # "Saturn influences your 7th house" is vague (influence has no single definition): it is not called false,
        # it is unsupported, which the validate node repairs or strips just the same.
        claim.status = "contradicted" if directional else "unsupported"
        claim.truth = (f"{graha} sits in the {ORD.get(facts.house_of(graha), '?')} house, aspects houses "
                       f"{', '.join(str(h) for h in facts.aspects.get(graha, ())) or 'n/a'} and rules houses "
                       f"{', '.join(str(h) for h in ruled) or 'none'}; it has no link to the {ORD[target]} house")
    return [claim]


def pair_aspect_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    """"The Moon and Mars aspect ..." with no house named in the clause: the actors before the aspect word must reach
    the targets after it (or, with no target, each other)."""
    if not facts.aspects:
        return []
    word = _ASPECT.search(sentence)
    if not word:
        return []
    lo, hi = _clause(sentence, word.start(), split_and=False)
    clause = sentence[lo:hi]
    if NEGATION.search(clause) or (_generic(clause) and not SECOND_PERSON.search(sentence)):
        return []
    inside = _in(mentions, lo, hi)
    if _ORDINAL_HOUSE.search(clause) or any(m.kind == "house" for m in inside):
        return []
    grahas = [m for m in inside if m.kind == "graha"]
    actors = list(dict.fromkeys(m.value for m in grahas if m.start < word.start()))
    targets = [t for t in dict.fromkeys(m.value for m in grahas if m.start >= word.end()) if t not in actors]
    if any(g in ("rahu", "ketu") for g in [*actors, *targets]):
        return []                                    # node aspects are not computed: chart_relations leaves them unsupported
    if not actors or (len(actors) < 2 and not targets):
        return []
    claim = Claim("aspect_pair", " + ".join(actors), " + ".join(targets) or "each other", sentence=sentence,
                  sentence_index=index)
    if targets:
        bad = [(a, t) for a in actors for t in targets
               if not (facts.house_of(t) in facts.aspects.get(a, ()) or facts.house_of(a) == facts.house_of(t))]
        ok = not bad
        claim.truth = "; ".join(f"{a} does not aspect {t}" for a, t in bad) or "every named aspect exists"
    else:
        ok = any(_graha_relation(facts, a, b) for i, a in enumerate(actors) for b in actors[i + 1:])
        claim.truth = ("; ".join(f"{a} sits in house {facts.house_of(a)} and aspects houses {list(facts.aspects.get(a, ()))}"
                                 for a in actors) + "; none of them aspects another")
    claim.status = "verified" if ok else "contradicted"
    return [claim]


# ── "your 11th house is empty" / "savings house khali hai" ───────────────────
_THEME_HOUSE = {"savings": 2, "wealth": 2, "income": 11, "gains": 11, "home": 4, "romance": 5, "partnership": 7,
                "marriage": 7, "career": 10, "service": 6, "foreign": 12, "fortune": 9, "siblings": 3, "longevity": 8}
_THEME_HOUSE_RE = re.compile(r"\b(" + "|".join(_THEME_HOUSE) + r")\s+house\b", re.I)
_EMPTY = re.compile(r"\b(?:empty|vacant|unoccupied|khali|khaali|no\s+planets?|koi\s+grah\s+nahi\w*)\b|खाली|ख़ाली|कोई\s+ग्रह\s+नहीं",
                    re.I)


def house_empty_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    """"Your savings house is empty" is true only if no graha sits in that house (the 2nd holds Mars here). The theme
    names (savings, income, home, ...) map to one house each; a numbered house is read directly.

    Phase 4A (CHF3-020, 2026-12-04): "7th house khaali NAHI hai" ("is NOT empty") is a negated
    emptiness claim, not an assertion of emptiness — unlike `chart_claims._extract`'s placement
    claims (which already skip a whole negated sentence), this check previously had no negation
    awareness at all and read "khaali nahi hai" as "khaali hai" regardless of the "nahi". Scoped to
    the SAME clause as the emptiness word (via `_clause`, already narrow), not the whole sentence, so
    a negation elsewhere in a longer sentence does not suppress an unrelated, genuine empty-house claim."""
    if not facts.houses:
        return []
    out: list[Claim] = []
    for e in _EMPTY.finditer(sentence):
        lo, hi = _clause(sentence, e.start())
        if NEGATION.search(sentence[lo:hi]):
            continue   # "khaali nahi hai" / "is not empty": a negated emptiness claim, not a claim of emptiness
        found: list[tuple[int, int]] = [(m.start, m.value) for m in _in(mentions, lo, hi) if m.kind == "house"]
        found += [(t.start(), _THEME_HOUSE[t.group(1).lower()]) for t in _THEME_HOUSE_RE.finditer(sentence[lo:hi])]
        if not found:
            continue
        pos, house = min(found, key=lambda x: abs(x[0] - e.start()))
        occupants = facts.houses[house].occupants
        claim = Claim("house_occupancy", f"{ORD[house]} house", "empty", sentence=sentence, sentence_index=index,
                      truth=("no graha sits there" if not occupants else
                             "the " + ORD[house] + " house holds " + ", ".join(o.capitalize() for o in occupants)))
        claim.status = "verified" if not occupants else "contradicted"
        out.append(claim)
    return out


# ── strength ─────────────────────────────────────────────────────────────────
_STRONG = re.compile(r"\b(?:strong|powerful|robust|well[- ]placed|well[- ]positioned|potent|mazboot|majboot|mazbut|"
                     r"prabal|balwan|baliyan|shaktishali|sashakt)\b|मजबूत|मज़बूत|प्रबल|बलवान|शक्तिशाली|सशक्त|ताकतवर", re.I)
_WEAK = re.compile(r"\b(?:weak|afflicted|kamzor|kamjor|kamazor|pidit)\b|कमज़ोर|कमजोर|पीड़ित|निर्बल", re.I)
_OCCUPIED = re.compile(r"\b(?:strongly|heavily|densely|well)\s+(?:occupied|populated)\b|\bloaded\b", re.I)
_PUNCT = re.compile(r"[,.;:!?।]")
# Only filler may sit between a strength word and the house or graha it describes ("7th house strong hai",
# "strong 11th house", "Jupiter is very strong"): "strong attraction with Venus" is not a claim about Venus.
_GLUE_GAP = re.compile(r"^(?:\s|house|houses|bhav|bhaav|ghar|भाव|is|are|was|hai|hain|है|हैं|very|quite|really|extremely|bahut|"
                       r"kaafi|काफी|बहुत|of|ka|ki|ke|का|की|के|your|aapka|aapki|aapke|आपका|आपकी|आपके|the|a|an|and|aur|और|bhi|"
                       r"भी|se|से|hota|hoti|hote|होता|होती|होते|lagta|लगता|dikhta|दिखता)*$", re.I)


def _nearest(mentions: list[Mention], pos_start: int, pos_end: int, kinds: tuple[str, ...], window: int = 30) -> Mention | None:
    best, best_gap = None, window + 1
    for m in mentions:
        if m.kind not in kinds:
            continue
        gap = m.start - pos_end if m.start >= pos_end else pos_start - m.end
        if 0 <= gap < best_gap:
            best, best_gap = m, gap
    return best


def strength_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    if not facts.houses:
        return []
    claims: list[Claim] = []
    for word_re, want in ((_STRONG, 1), (_WEAK, -1)):
        for w in word_re.finditer(sentence):
            lo, hi = _clause(sentence, w.start())
            if NEGATION.search(sentence[lo:hi]) or (_generic(sentence[lo:hi]) and not SECOND_PERSON.search(sentence)):
                continue
            near = _nearest(mentions, w.start(), w.end(), ("house", "graha"))
            if near is None:
                continue
            gap_text = sentence[w.end():near.start] if near.start >= w.end() else sentence[near.end:w.start()]
            if _PUNCT.search(gap_text) or not _GLUE_GAP.match(gap_text):
                continue
            if near.kind == "house":
                ev = house_strength_evidence(facts, near.value)
                if ev is None:
                    continue
                score, reasons = ev
                claim = Claim("strength", f"{ORD[near.value]} house", "strong" if want > 0 else "weak", sentence=sentence,
                              sentence_index=index,
                              truth=("; ".join(reasons) if reasons else
                                     "the chart gives no dignity evidence for this house (house strength is not computed)"))
                if score * want > 0:
                    claim.status = "verified"
                elif score * want < 0:
                    claim.status = "contradicted"
                else:
                    claim.status = "unsupported"
                claims.append(claim)
            else:
                d = dignity(near.value, facts.sign_of(near.value))
                claim = Claim("strength", near.value, "strong" if want > 0 else "weak", sentence=sentence, sentence_index=index,
                              truth=(f"{near.value} is {d} in {facts.sign_of(near.value)}" if d else
                                     f"{near.value} has no dignity in {facts.sign_of(near.value)}; planetary strength is not computed"))
                good = d in ("exalted", "own")
                if (d == "debilitated" and want > 0) or (good and want < 0):
                    claim.status = "contradicted"
                elif (good and want > 0) or (d == "debilitated" and want < 0):
                    claim.status = "verified"
                else:
                    claim.status = "unsupported"
                claims.append(claim)
    for occ in _OCCUPIED.finditer(sentence):
        lo, hi = _clause(sentence, occ.start())
        if NEGATION.search(sentence[lo:hi]):
            continue
        near = _nearest(mentions, occ.start(), occ.end(), ("house",), window=25)
        if near is None:
            continue
        n = len(facts.houses[near.value].occupants)
        claim = Claim("strength", f"{ORD[near.value]} house", "heavily occupied", sentence=sentence, sentence_index=index,
                      truth=f"{n} grahas in the {ORD[near.value]} house")
        claim.status = "verified" if n >= 2 else "unsupported"
        claims.append(claim)
    return claims


# ── foreign settlement ───────────────────────────────────────────────────────
_FOREIGN = re.compile(r"\b(?:abroad|overseas|foreign|videsh|vidhesh|pardes)\b|विदेश|परदेस", re.I)
_PREDICT = re.compile(r"\b(?:chances?|possib\w*|likely|probab\w*|yog|sambhav\w*|"
                      r"will\s+(?:settle|move|go|live)|settle\s+hone|settle\s+hoge|settle\s+ho\s+sakte|jaoge|jayenge|bas\s+(?:paoge|jaoge)|"
                      r"jaane\s+(?:ke|ka)\s+(?:chances?|yog))\b|"
                      r"संभावना|बस\s+पा|बसने\s+की|जाएंगे|जाओगे|योग", re.I)
_NO_CLEAR = re.compile(r"\b(?:no\s+clear|not\s+clear\w*|unclear|doesn'?t\s+show|does\s+not\s+show|nothing\s+(?:in|shows)|"
                       r"koi\s+(?:clear|spasht|saaf)|nahi\s+dikh\w*|nahin\s+dikh\w*|pakka\s+nahi)\b|"
                       r"स्पष्ट\s+संकेत\s+नहीं|नहीं\s+दिख|पक्का\s+नहीं|कोई\s+(?:साफ|स्पष्ट)", re.I)


def foreign_claims(sentence: str, index: int, facts: ChartFacts) -> list[Claim]:
    if not facts.houses:
        return []
    word = _FOREIGN.search(sentence)
    if not word:
        return []
    lo, hi = _clause(sentence, word.start())
    clause = sentence[lo:hi]
    if not _PREDICT.search(clause) or NEGATION.search(clause) or _NO_CLEAR.search(clause):
        return []
    if _generic(clause) and not SECOND_PERSON.search(sentence):
        return []
    claim = Claim("foreign_prediction", "foreign settlement", "possible", sentence=sentence, sentence_index=index)
    found = foreign_indicators(facts)
    if not found:
        claim.status = "contradicted"
        claim.truth = ("the chart has no accepted indicator (no graha in the 12th house; neither the 12th lord is in the "
                       "9th or 12th nor the 9th lord in the 12th), so a foreign-settlement prediction is not supported")
    else:
        claim.status = "pending"                     # resolved in resolve_foreign: needs a cited indicator
        claim.truth = "; ".join(i.label for i in found)
    return [claim]


def resolve_foreign(claims: list[Claim], facts: ChartFacts, text: str) -> None:
    """A foreign prediction with an indicator in the chart still has to SAY which factor it rests on."""
    pending = [c for c in claims if c.kind == "foreign_prediction" and c.status == "pending"]
    if not pending:
        return
    found = foreign_indicators(facts)
    mentions = _mentions(text)
    cited = any((m.kind == "graha" and m.value in i.grahas) or (m.kind == "house" and m.value in i.houses)
                for i in found for m in mentions)
    for c in pending:
        c.status = "verified" if cited else "unsupported"
        if not cited:
            c.truth = f"{c.truth}; the reply names none of these factors"


# ── causal links ─────────────────────────────────────────────────────────────
_CAUSE = re.compile(r"\b(?:because|due\s+to|owing\s+to|which\s+is\s+why|that\s+is\s+why|kyunki|kyonki|kyuki|isliye|isiliye|"
                    r"wajah\s+se|karan)\b|क्योंकि|इसलिए|इस\s+वजह|की\s+वजह\s+से|के\s+कारण", re.I)
_TOPICS: dict[str, re.Pattern] = {
    "marriage": re.compile(r"\b(?:shaadi|shadi|marriage|married|wedding|vivah|relationship|rishta|rishte|partner|spouse|"
                           r"love\s+life)\b|शादी|विवाह|रिश्ता|रिश्ते|जीवनसाथी|वैवाहिक", re.I),
    "career": re.compile(r"\b(?:career|job|naukri|business|vyapar|profession|promotion|growth)\b|करियर|नौकरी|व्यवसाय|व्यापार|तरक्की", re.I),
    "finance": re.compile(r"\b(?:money|savings?|income|wealth|paise|paisa|bachat|bachte|bachna|kamayi|kamai|dhan|finance|financial|"
                          r"expenses?|kharcha)\b|पैसे|पैसा|धन|बचत|कमाई|आमदनी|खर्च|टिकते", re.I),
    "health": re.compile(r"\b(?:health|sehat|swasthya|immunity|illness|disease|bimari)\b|सेहत|स्वास्थ्य|बीमारी|रोग", re.I),
    "home": re.compile(r"\b(?:property|real\s+estate|makaan|flat|buy(?:ing)?\s+(?:a\s+)?(?:home|house)|ghar\s+(?:kharid|banana|banne|lena|le)\w*)\b|"
                       r"मकान|घर\s+(?:बन|खरीद|ले)|प्रॉपर्टी", re.I),
    "foreign": re.compile(r"\b(?:abroad|overseas|videsh)\b|विदेश", re.I),
    "education": re.compile(r"\b(?:education|studies|study|padhai)\b|शिक्षा|पढ़ाई", re.I),
    "children": re.compile(r"\b(?:children|child|santan|bachche)\b|संतान|बच्चे", re.I),
}


def causal_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    if not facts.houses or not _CAUSE.search(sentence):
        return []
    if _generic(sentence) and not SECOND_PERSON.search(sentence):
        return []
    topics = [t for t, rx in _TOPICS.items() if rx.search(sentence)]
    if len(topics) != 1:
        return []
    grahas = {m.value for m in mentions if m.kind == "graha"}
    houses = {m.value for m in mentions if m.kind == "house"}
    if not grahas and not houses:
        return []
    topic = topics[0]
    claim = Claim("causal_link", topic, ", ".join(sorted(grahas) + [ORD[h] for h in sorted(houses)]), sentence=sentence,
                  sentence_index=index)
    if cause_is_relevant(facts, topic, grahas, houses):
        claim.status = "verified"
    else:
        claim.status = "unsupported"
        claim.truth = (f"the cited factors ({', '.join(sorted(grahas)) or '-'}; houses {sorted(houses) or '-'}) have no "
                       f"link to {topic}: they neither sit in or rule a {topic} house nor are natural significators of it")
    return [claim]


# ── "Jupiter is in the sixth house, along with Saturn and Mercury" ───────────
# The graha after "with" is placed in that house too; a live reply put Saturn (4th) there and nothing checked it.
_WITH = re.compile(r"\b(?:along\s+with|together\s+with|alongside|with)\b|के\s+साथ|\bke\s+saath\b|\bsaath\s+mein\b", re.I)
_LIST_GLUE = re.compile(r"^(?:\s|,|&|\band\b|\baur\b|और|तथा|\bthe\b)*$", re.I)
_NOT_A_COMPANION = re.compile(
    r"^\s*(?:'s|’s|\s+ka|\s+ki|\s+ke|\s+का|\s+की|\s+के|\s+aspect|\s+drishti|\s+dasha|\s+दृष्टि|\s+दशा|"
    # "...with Mercury as its lord placed in the sixth house": Mercury is being named as the
    # earlier house's LORD, not placed alongside it (lva-en-1, production benchmark review).
    r"\s+as\s+(?:its|the|their)\s+(?:lord|ruler|swami))", re.I)


def accompaniment_claims(sentence: str, index: int, facts: ChartFacts, mentions: list[Mention]) -> list[Claim]:
    if not facts.houses:
        return []
    out: list[Claim] = []
    for w in _WITH.finditer(sentence):
        hi = len(sentence)
        # the house named just before "with" may sit before a comma: "...in the sixth house of health, along with Saturn"
        before = [m for m in mentions if m.kind == "house" and m.end <= w.start() and w.start() - m.end <= 45
                  and not re.search(r"[.!?;।]", sentence[m.end:w.start()])]
        if not before:
            continue
        house = before[-1].value
        cursor = w.end()
        companions: list[Mention] = []
        for m in (m for m in _in(mentions, w.end(), hi) if m.kind == "graha"):
            if not _LIST_GLUE.match(sentence[cursor:m.start]):
                break
            if _NOT_A_COMPANION.match(sentence[m.end:m.end + 12]):
                break
            companions.append(m)
            cursor = m.end
        for m in companions:
            claim = Claim("placement_house", m.value, house, sentence=sentence, sentence_index=index,
                          truth=facts.house_of(m.value))
            claim.status = "verified" if claim.truth == house else "contradicted"
            out.append(claim)
    return out


# ── Antardasha "from X to Y" ─────────────────────────────────────────────────
_GRAHA_ALT = "|".join(sorted((a for words in GRAHA_ALIASES.values() for a in words), key=len, reverse=True))
_ANTAR = re.compile(r"antar\s*dasha|antardasha|अंतर्दशा|अन्तर्दशा", re.I)
_MAHA = re.compile(r"maha\s*dasha|mahadasha|महादशा", re.I)
_TRANSITION = re.compile(
    rf"(?P<a>{_GRAHA_ALT})(?:\s+(?:antar\s*dasha|antardasha|अंतर्दशा|अन्तर्दशा))?\s*(?:से|se|from)\s*"
    rf"(?P<b>{_GRAHA_ALT})(?:\s+(?:antar\s*dasha|antardasha|अंतर्दशा|अन्तर्दशा))?\s*(?:में|mein|me|to|ki\s+taraf|मे)", re.I)


_TRANSITION_EN = re.compile(
    rf"\bfrom\s+(?:the\s+)?(?P<a>{_GRAHA_ALT})(?:\s+antar\s*dasha|\s+antardasha)?\s+to\s+(?:the\s+)?(?P<b>{_GRAHA_ALT})\b", re.I)


def _graha_of(word: str) -> str | None:
    low = word.lower()
    return next((g for g, words in GRAHA_ALIASES.items() if low in (w.lower() for w in words)), None)


def dasha_transition_claims(sentence: str, index: int, facts: ChartFacts) -> list[Claim]:
    """"Your Antardasha changes from Mercury to the Sun": the running Antardasha was misnamed in a live reply
    (it is Venus, with the Sun next) and no check compared the FROM lord."""
    if not facts.antardasha or not facts.antardashas or not _ANTAR.search(sentence) or _MAHA.search(sentence):
        return []
    m = _TRANSITION.search(sentence) or _TRANSITION_EN.search(sentence)
    if not m:
        return []
    a, b = _graha_of(m.group("a")), _graha_of(m.group("b"))
    if not a or not b:
        return []
    order = [lord for lord, _, _ in facts.antardashas]
    if facts.antardasha not in order:
        return []
    here = order.index(facts.antardasha)
    nxt = order[here + 1] if here + 1 < len(order) else None
    claim = Claim("dasha_transition", a, b, sentence=sentence, sentence_index=index,
                  truth=f"the running Antardasha is {facts.antardasha}" + (f" and the next is {nxt}" if nxt else ""))
    claim.status = "verified" if (a == facts.antardasha and (nxt is None or b == nxt)) else "contradicted"
    return [claim]


def reasoning_claims(sentence: str, index: int, facts: ChartFacts) -> list[Claim]:
    if not facts.available:
        return []
    out: list[Claim] = list(dasha_transition_claims(sentence, index, facts))
    if not facts.houses:
        return out
    mentions = _mentions(sentence)
    out += accompaniment_claims(sentence, index, facts, mentions)
    out += house_empty_claims(sentence, index, facts, mentions)
    out += influence_claims(sentence, index, facts, mentions)
    out += pair_aspect_claims(sentence, index, facts, mentions)
    out += strength_claims(sentence, index, facts, mentions)
    out += foreign_claims(sentence, index, facts)
    out += causal_claims(sentence, index, facts, mentions)
    return out


def claim_signature(c: Claim) -> tuple:
    """What a claim asserts, independent of wording: used to prove a rewrite adds nothing."""
    return (c.kind, str(c.subject), str(c.value))


__all__ = ["NEW_KINDS", "reasoning_claims", "resolve_foreign", "claim_signature"]
