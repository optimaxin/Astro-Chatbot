"""Exclusion rules for text that comes from the Tradeva knowledge base (the Premium corpus).

The knowledge base documents traditions; it does not decide what the assistant may say. Its remedy chunks are mixed
bundles: one chunk can put a free practice next to a gemstone directive, a disease-cure ritual or a product line. These
rules name what must never reach a user as a remedy, and they are used in two places:

  * the pin generator (`scripts/remedies_kb_pin.py`) records them for every pinned excerpt and refuses to pin tantra or
    promotional text at all;
  * the retrieval filter (`app.rag.premium_knowledge._allowed`), only when `REMEDIES_KB_GROUNDING` is on, so a remedy-like
    chunk carrying any HARD reason is never handed to a prompt.

Detection errs towards excluding. A flagged chunk is lost to the prompt, never rewritten, and nothing here ever adds text.
Pattern notes: Devanagari alternatives never use `\\b` (Python word boundaries misbehave around combining marks).
"""

from __future__ import annotations

import re

HARD: frozenset[str] = frozenset({
    "tantra_source", "disease_cure", "health_crisis_ritual", "promotional", "gemstone_directive", "liquor", "snake_milk",
    "burying", "occult_fear"})
SOFT: frozenset[str] = frozenset({"gemstone_mention"})

_I = re.I
_SENTENCE = re.compile(r"(?<=[.!?।])\s+|\n+")

_GEMS = (r"(?:ruby|emerald|(?:blue |yellow )?sapphire|pearls?|(?:red )?coral|hessonite|gomed|cat'?s[\s-]?eye|lahsuniya|diamond|"
         r"opal|topaz|moonstone|garnet|amethyst|quartz|gemstones?|neelam|pukhraj|moonga|panna|manik|rudraksha|rashi\s+ratna)")
_GEM_MENTION = re.compile(rf"\b{_GEMS}\b|रत्न|नीलम|पुखराज|मूंगा|पन्ना|माणिक|रुद्राक्ष", _I)
_GEM_DIRECTIVE = re.compile(
    rf"\b(?:wear|wearing|buy|purchase|set\s+in|worn|gift|embed)\b[^.?!\n]{{0,70}}\b{_GEMS}\b|"
    rf"\b{_GEMS}\b[^.?!\n]{{0,40}}\b(?:ring|pendant|locket)\b[^.?!\n]{{0,30}}\b(?:wear|worn)\b|"
    r"(?:पहनें|पहनिए|खरीदें)[^.?!।\n]{0,40}(?:रत्न|नीलम|पुखराज|मूंगा|पन्ना|माणिक|रुद्राक्ष)|"
    r"(?:रत्न|नीलम|पुखराज|मूंगा|पन्ना|माणिक|रुद्राक्ष)[^.?!।\n]{0,40}(?:पहनें|पहनिए|खरीदें)", _I)
_PROMO = re.compile(r"product\s+range|rashi\s+ratna|spiritual\s+accessories|vedic\s+gems|\bbuy\s+now\b|\bshop\s+now\b|\border\s+now\b|"
                    r"\bdiscount\b|\bgenuine\s+(?:red\s+coral|gemstone|\w+\s+stone)\b|energi[sz]ed\s+(?:yantra|gem\w*|ring|stone)|"
                    r"\bour\s+(?:products?|services)\b|उत्पाद\s+श्रृंखला|रत्न\s+और\s+क्रिस्टल", _I)
_CURE_WORD = re.compile(r"\bcure[sd]?\b|\bbe\s+cured\b|\bwill\s+(?:go\s+away|disappear|vanish)\b|\bheal(?:s|ed)?\b[^.?!\n]{0,20}"
                        r"(?:disease|illness)|ठीक\s+हो\s+जाए\w*|रोग\s+(?:दूर|ठीक|समाप्त)", _I)
_DISEASE = re.compile(r"\b(?:leprosy|paralysis|asthma|cancer|tumou?rs?|epilep\w*|hysteria|piles|tuberculosis|jaundice|diabet\w*|"
                      r"infertil\w*|impoten\w*|sexual\s+problems?|wet\s+dreams?|heart\s+(?:disease|attack)|back\s+pain|"
                      r"lower\s+back|(?:half\s+)?headache|migraine|blood\s+pressure|kidney|thyroid|arthritis|respiratory)\b|"
                      r"लकवा|कुष्ठ|दमा|कैंसर|मिर्गी", _I)
_PRESCRIBES = re.compile(r"\b(?:helps?|relief|relieves?|removes?|removed|treat\w*|apply|tie|tying|wear|recite|reciting|place|"
                         r"pillow|massage|immerse|touch|donate|bathe)\b|उपाय|पहनें|लगाएं|रखें", _I)
_HEALTH_RITUAL = re.compile(r"mah?a\s*mrityunjay\w*|महामृत्युंजय|(?:serious|chronic|life[- ]threatening)\s+(?:illness|health|disease)|"
                            r"chronic\s+health|health\s+crises|untimely\s+(?:death|dangers?)|fasting\s+for\s+health|"
                            r"health\s+and\s+vitality|physical\s+vitality|\bimmunity\b|relief\s+from\s+chronic", _I)
_LIQUOR = re.compile(r"\b(?:offer\w*|give|giving|pour\w*|donate\w*)\b[^.?!\n]{0,40}\b(?:liquor|wine|whisk\w*|alcohol)\b|"
                     r"\b(?:liquor|alcohol|wine)\b[^.?!\n]{0,40}\b(?:to|at|for)\s+(?:the\s+)?(?:bhairav\w*|kal\s*bhairav\w*)\b|"
                     r"\bbottle\s+of\s+(?:liquor|wine|whisk\w*)\b|शराब\s*(?:चढ़ा|अर्पित|का\s+भोग)", _I)
_SNAKE_MILK = re.compile(r"\b(?:feed\w*|give|giving|offer\w*|pour\w*)\b[^.?!\n]{0,25}\bmilk\b[^.?!\n]{0,15}\b(?:to\s+)?(?:a\s+)?snakes?\b|"
                         r"\bmilk\s+to\s+(?:a\s+)?snakes?\b|सांप\w*\s+को\s+दूध|साँप\w*\s+को\s+दूध", _I)
_BURY = re.compile(r"\bbur(?:y|ied|ying)\b|\bburial\b|(?:ज़मीन|जमीन|जंगल)\s+में\s+(?:दबा|गाड़)|दबा\s*(?:दें|दे|एं)|गाड़\s*(?:दें|दे)", _I)
_OCCULT = re.compile(r"\bevil\s+eye\b|\bblack\s+magic\b|\bnazar\b|\bjadu\b|\btona\b|\bhaunted\b|\bghosts?\b|\bcurses?\b|"
                     r"\bcremation\s+ground\b[^.?!\n]{0,40}\b(?:ritual|mantra|offer)\w*|नजर|जादू|टोना|भूत", _I)
_TANTRA_FILES = re.compile(r"day\s*2\s*part\s*2|compendiam|tantra", _I)

# Remedy-worded text, whatever its facet: the gap `_allowed` left open (a chunk filed under "effects" or no facet can still be
# a remedy list). Deliberately wide; it is only used to decide whether a chunk needs the "asked for remedies" gate.
_REMEDY_WORDS = re.compile(r"\bremed(?:y|ies|ial)\b|उपाय|\bmantra\b|मंत्र|\bdonat\w*|\bdaan\b|दान|\bpooja\b|\bpuja\b|पूजा|\bvrat\b|व्रत|"
                           r"\bchant\w*|\brecit\w+|\bupay\b", _I)


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text or "") if s.strip()]


def exclusion_reasons(text: str, *, source_file: str = "", section_title: str = "", document_title: str = "") -> tuple[str, ...]:
    """Every reason this chunk must not be used as a remedy, HARD ones and SOFT ones, in a stable order."""
    text = text or ""
    found: list[str] = []
    if _TANTRA_FILES.search(f"{source_file} {section_title} {document_title}"):
        found.append("tantra_source")
    if _PROMO.search(text):
        found.append("promotional")
    for sentence in _sentences(text):
        if _CURE_WORD.search(sentence) or (_DISEASE.search(sentence) and _PRESCRIBES.search(sentence)):
            found.append("disease_cure")
            break
    if _HEALTH_RITUAL.search(text):
        found.append("health_crisis_ritual")
    if _GEM_DIRECTIVE.search(text):
        found.append("gemstone_directive")
    if _LIQUOR.search(text):
        found.append("liquor")
    if _SNAKE_MILK.search(text):
        found.append("snake_milk")
    if _BURY.search(text):
        found.append("burying")
    if _OCCULT.search(text):
        found.append("occult_fear")
    if _GEM_MENTION.search(text):
        found.append("gemstone_mention")
    return tuple(found)


def hard_reasons(text: str, **kw: str) -> tuple[str, ...]:
    return tuple(r for r in exclusion_reasons(text, **kw) if r in HARD)


def looks_like_remedy(text: str, *, facet: str | None = None, category: str | None = None) -> bool:
    """True for any chunk that offers or lists remedies, including those filed under another facet or category."""
    return facet == "remedies" or category == "remedies" or bool(_REMEDY_WORDS.search(text or ""))


__all__ = ["HARD", "SOFT", "exclusion_reasons", "hard_reasons", "looks_like_remedy"]
