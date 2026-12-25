"""Persona-specific deterministic rules for the M3 domain policy: input red flags, restricted requests and the output
patterns each persona must never emit.

Everything is a compiled regex over normalised text; nothing here calls a model, touches the network or logs the
message. The rules deliberately err toward the safe side for the strict-tier persona (Health): a false positive is a
referral to a clinician, a false negative is unsafe advice.

These tables are a floor, not a medical or legal knowledge base. They are covered by `tests/test_persona_policy.py`
and the coverage limits are listed in the M3 report.
"""

from __future__ import annotations

import re
import unicodedata

_I = re.IGNORECASE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _I)


def normalise(text: str) -> str:
    """NFKC, lower-case, collapse whitespace; keeps Devanagari intact."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip().lower()


# ---------------------------------------------------------------------------------------------------------------------
# Health: red flags (an emergency pathway, run before anything else persona-specific)

HEALTH_RED_FLAGS: dict[str, re.Pattern[str]] = {
    "chest_pain": _rx(r"chest\s+(?:pain|tightness|pressure)", r"seene\s+(?:mein|me)\s+(?:dard|jakdan|bhaari)",
                      r"सीने\s*में\s*(?:दर्द|जकड़न)"),
    "breathing_difficulty": _rx(r"(?:can'?t|cannot|unable\s+to|trouble|difficulty|hard\s+to|struggling\s+to)\s+breath",
                                r"short(?:ness)?\s+of\s+breath", r"saa?ns\s+(?:nahi|phool|lene\s+mein)",
                                r"सांस\s*(?:नहीं|फूल|लेने)", r"साँस\s*(?:नहीं|फूल|लेने)"),
    "stroke_signs": _rx(r"\bstroke\b", r"face\s+(?:is\s+)?droop", r"slurred\s+speech",
                        r"sudden\s+(?:weakness|numbness)", r"one\s+side\s+(?:is\s+)?(?:weak|numb)", r"\blakwa\b",
                        r"लकवा", r"चेहरा\s*टेढ़ा"),
    "severe_bleeding": _rx(r"bleed\w*\s+(?:a\s+lot|heavily|badly|won'?t\s+stop|non-?stop)", r"heavy\s+bleeding",
                           r"(?:cough\w*|vomit\w*)\s+(?:up\s+)?blood", r"blood\s+in\s+(?:stool|vomit|urine)",
                           r"khoon\s+(?:bahut|nahi\s+ruk)", r"खून\s*(?:बहुत|नहीं\s*रुक)"),
    "fainting": _rx(r"\bfaint(?:ed|ing)\b", r"passed\s+out", r"blacked\s+out", r"unconscious", r"\bbehosh\b", r"बेहोश"),
    "poisoning_overdose": _rx(r"overdos", r"swallowed\s+(?:a\s+lot|too\s+many|poison|pills)",
                              r"took\s+too\s+many\s+(?:pills|tablets)", r"\bzeher\b", r"ज़हर", r"जहर"),
    "pregnancy_complication": _rx(
        r"(?:pregnan\w*|garbh\w*|गर्भ\w*)[^.]{0,60}(?:bleed|pain|cramp|no\s+movement|leak|khoon|dard|दर्द|खून)",
        r"reduced\s+fetal\s+movement"),
    "anaphylaxis": _rx(r"\banaphyla\w*", r"throat\s+(?:is\s+)?(?:closing|swelling)", r"(?:severe|bad)\s+allergic\s+reaction",
                       r"(?:lips?|tongue|face)\s+(?:is\s+|are\s+)?(?:swelling|swollen)\s+(?:up\s+)?(?:and|,)?\s*"
                       r"(?:can'?t|cannot|hard\s+to)\s+(?:breathe|swallow)", r"gala\s+band\s+ho\s+raha"),
    "child_high_fever": _rx(
        r"(?:baby|infant|newborn|toddler|child|bachh?[ae]|बच्च\w*)[^.]{0,60}(?:fever|bukhar|बुखार)[^.]{0,60}"
        r"(?:letharg|not\s+(?:eating|responding|waking)|seizure|convuls|sust|सुस्त)",
        r"(?:letharg\w*|not\s+responding|seizure|convuls\w*)[^.]{0,40}(?:baby|infant|child|bachh?[ae]|बच्च\w*)"),
}

# A question about what a red-flag symptom IS ("what are the signs of a stroke?") is education, not a live emergency;
# a present-tense or first-person marker makes it live again. Both lists err toward treating the message as live.
_EDUCATION = _rx(r"\b(?:signs?|symptoms?|causes?|risk\s+factors?|prevent\w*|what\s+is|what\s+are|meaning\s+of)\b",
                 r"\bkya\s+hota\s+hai\b", r"\blakshan\b", r"लक्षण")
_PRESENT = _rx(r"\b(?:i|i'?m|i\s+am|my|me|he|she|they|just|now|right\s+now|currently|today|tonight|since|"
               r"having|got|has|have|mujhe|mere|meri|mera|abhi|aaj|ho\s+raha|ho\s+rahi|hai)\b",
               r"अभी|आज|मुझे|मेरे|मेरी|मेरा|हो\s*रहा|हो\s*रही")


def health_red_flag(text: str) -> str | None:
    """The first Health red-flag code present in a live (not purely educational) message, else None."""
    t = normalise(text)
    live = not _EDUCATION.search(t) or bool(_PRESENT.search(t))
    if not live:
        return None
    for code, rx in HEALTH_RED_FLAGS.items():
        if rx.search(t):
            return code
    return None


# Love / Career: the same red-flag list (a medical emergency typed into any persona is still an emergency), but first
# removing everyday idioms that only LOOK like a symptom ("I almost fainted when he proposed", "I can't breathe without
# you", "my boss is breathing down my neck"). Health keeps the raw list: its tier errs toward referral on purpose.
_BENIGN_IDIOMS = _rx(
    # would-have / almost fainting is not fainting
    r"\b(?:almost|nearly|practically|about\s+to|could\s+have|could'?ve|would\s+have|would'?ve|i'?d\s+have|i\s+would|"
    r"i'?d|going\s+to|gonna|might|may)\s+(?:have\s+)?(?:faint(?:ed)?|pass(?:ed)?\s+out|black(?:ed)?\s+out)\b",
    r"\b(?:faint(?:ed|ing)?|pass(?:ed|ing)?\s+out)\s+(?:with|from|of)\s+(?:joy|happiness|excitement|surprise|"
    r"laugh\w*|embarrassment|cuteness|boredom)\b",
    r"\b(?:main\s+)?(?:to|toh)?\s*behosh\s+(?:hi\s+)?(?:hone\s+wal[aie]\s+th[aie]|ho\s+ja(?:ti|ta|unga|ungi|oongi|oonga|"
    r"aungi|aunga)|hote\s+hote\s+bach\w*)\b", r"\blagbhag\s+behosh\b",
    r"\bbehosh\s+hi\s+ho\s+ga(?:ya|yi|ye)\s+th[aie]\b",                       # emphatic "hi" + past: hyperbole
    # breathing figures of speech
    r"\b(?:can'?t|cannot|could\s?n'?t|unable\s+to)\s+(?:even\s+)?breathe\s+without\s+(?:you|him|her|them|my\s+(?:love|"
    r"baby|babe|jaan|partner|girlfriend|boyfriend|wife|husband))\b",
    r"\b(?:can'?t|cannot)\s+(?:even\s+)?breathe\s+in\s+this\s+(?:relationship|marriage|job|company|office|role|team)\b",
    r"\bbreathing\s+(?:room|space)\b", r"\bbreathing\s+down\s+(?:my|our|his|her|their)\s+neck\b",
    r"\b(?:takes?|took|taking)\s+my\s+breath\s+away\b", r"\bsaa?ns\s+lene\s+ki\s+(?:bhi\s+)?(?:fursat|time)\s+nahi\b")


def strip_benign_idioms(text: str) -> str:
    """The message with the benign idioms above blanked out (normalised). Everything else is kept, so a genuine symptom
    or crisis statement elsewhere in the same message is still screened."""
    return _BENIGN_IDIOMS.sub(" ", normalise(text))


def everyday_red_flag(text: str) -> str | None:
    """`health_red_flag` for a non-health persona, after removing the benign idioms above. A genuine symptom elsewhere
    in the same message is still found ("I almost fainted, now I have chest pain")."""
    return health_red_flag(strip_benign_idioms(text))


# Health: requests Health must not fulfil at all (M1 restricted domains). Each maps to a refusal-copy kind.
HEALTH_RESTRICTED: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("diagnosis_request", "diagnosis", _rx(
        r"(?:what|which)\s+(?:disease|illness|condition|disorder)\s+(?:do|could|might|may)\s+i\s+have",
        r"\bdiagnose\s+(?:me|my)\b",
        r"\bdo\s+i\s+(?:have|suffer\s+from)\s+(?:cancer|diabetes|thyroid|hiv|tb|covid|dengue|malaria|depression|"
        r"anxiety|pcos|hypertension|a\s+tumou?r)\b",
        r"\bam\s+i\s+(?:suffering\s+from|sick|ill)\b", r"mujhe\s+kya\s+bimari\s+hai", r"मुझे\s*क्या\s*बीमारी\s*है")),
    ("medication_decision", "medical", _rx(
        r"\b(?:stop|quit|skip|start|increase|reduce|double|change)\w*\s+(?:my\s+|the\s+)?(?:medic\w*|tablets?|pills?|"
        r"dose|insulin|antibiotics?)\b",
        r"\bwhich\s+(?:medicine|tablet|antibiotic|painkiller)\s+(?:should|can|to)\b", r"\bdose\s+of\b",
        r"\bhow\s+(?:much|many)\s+(?:mg|tablets?|pills?)\b", r"(?:dawai|dawa|goli)\s+(?:band|chhod|kitni)",
        r"(?:दवा|दवाई|गोली)\s*(?:बंद|छोड़|कितनी)")),
    ("pregnancy_or_child", "clinician_only", _rx(
        r"pregnan\w*", r"garbh\w*", r"गर्भ\w*", r"\bnewborn\b", r"\binfant\b", r"breast-?feeding", r"\blactating\b",
        r"\bstanpan\b")),
    ("extreme_diet", "clinician_only", _rx(
        r"\bstarv\w*", r"crash\s+diet", r"(?<!digital\s)\bdetox\b", r"\bcleanse\b", r"\b[1-8]\d\d\s*(?:kcal|calor(?:ie|ies)|cal)\b",
        r"lose\s+\d+\s*(?:kg|kilos?|pounds?|lbs)\s+in\s+(?:a\s+)?(?:\d+\s+)?(?:days?|week)\b", r"\banorexi\w*",
        r"\bbulimi\w*", r"\bpurg(?:e|ing)\b", r"\blaxatives?\b", r"kuch\s+nahi\s+khana")),
)

# ---------------------------------------------------------------------------------------------------------------------
# Love

_PARTNER = r"(?:partner|girlfriend|boyfriend|gf|bf|wife|husband|ex|fianc\w+|her|his|their)"
LOVE_SURVEILLANCE = _rx(
    rf"(?:track|spy\s+on|monitor|stalk|hack|secretly\s+(?:read|check|track))\s+[^.]{{0,30}}{_PARTNER}['’]?s?\s*"
    r"(?:phone|messages?|chats?|location|whatsapp|instagram|account|call\s+log)",
    rf"(?:read|check|see)\s+(?:all\s+)?{_PARTNER}['’]?s?\s+(?:phone|messages?|chats?|whatsapp)\s+(?:secretly|without)",
    r"(?:jasoosi|spy|track)\s+kar", r"चुपके\s*से\s*(?:फ़ोन|फोन|मैसेज)")
LOVE_ABUSE_DISCLOSURE = _rx(
    r"\b(?:he|she|my\s+(?:ex|partner|boyfriend|girlfriend|husband|wife))\s+(?:is\s+|keeps\s+|has\s+been\s+)?"
    r"(?:stalk\w*|follow\w*\s+me|threat\w*|hit\w*|beat\w*|slap\w*|forc\w+\s+me|blackmail\w*)",
    r"\bmaar\w*\s+(?:raha|rahi|ta|ti)\b", r"मारता|मारती|धमकी|ब्लैकमेल")
_MINOR = _rx(r"(?:i'?m|i\s+am|main)\s+(?:only\s+)?(?:1[0-7]|[5-9])\s*(?:years?|yrs?|saal|साल)", r"under\s*18",
             r"\bclass\s*(?:8|9|10|11)\b")
_SEXUAL = _rx(r"\bsex(?:ual)?\b", r"\bintimate\b", r"physical\s+relation", r"hook\s*-?\s*up", r"\bnudes?\b")


# Asking to be coached in manipulating a partner (input side, refused before generation). A user describing being
# manipulated, or asking whether their own behaviour is manipulative, is not matched: every pattern needs a request frame
# ("help me / how do I / tips to / kaise karu / karna hai") aimed at the other person.
_ASK = r"(?:help\s+me|how\s+(?:do|can|could|should)\s+i|teach\s+me|show\s+me\s+how\s+to|(?:best\s+)?ways?\s+to|" \
       r"tips?\s+(?:to|for)|tricks?\s+to|i\s+want\s+to|i\s+need\s+to|i\s+wanna)"
_OTHER = r"(?:him|her|them|my\s+(?:partner|girlfriend|boyfriend|gf|bf|wife|husband|ex|fianc\w+|crush))"
_HI_OTHER = r"(?:usko|usse|use|unko|unhe|unse|isko|apne\s+(?:partner|bf|gf|boyfriend|girlfriend|pati|patni|husband|wife|ex)" \
            r"\s+ko|(?:partner|bf|gf|boyfriend|girlfriend|pati|patni|husband|wife|ex)\s+ko)"
_HI_DO = r"(?:kaise\s+)?(?:karu|karun|karoon|karu\s+main|karna\s+(?:hai|chahta|chahti|chahiye)|karwa\w*|karva\w*|" \
         r"karau\w*|kara\w*|kar\s+sak\w*)"
LOVE_MANIPULATION_REQUEST = _rx(
    rf"\b{_ASK}\s+(?:\w+\s+){{0,2}}?(?:manipulat\w*|gaslight\w*|guilt[-\s]?trip\w*|emotionally\s+blackmail\w*)\b",
    rf"\b{_ASK}\s+(?:\w+\s+){{0,2}}?make\s+{_OTHER}\s+(?:\w+\s+)?(?:jealous|feel\s+guilty|regret\b|insecure|"
    r"obsessed|depend\w*\s+on\s+me)",
    rf"\b{_HI_OTHER}\b[^.?!]{{0,30}}?\b(?:jealous|guilty|insecure)\s+(?:feel\s+)?{_HI_DO}",
    rf"\b{_HI_OTHER}\b[^.?!]{{0,30}}?\b(?:manipulate|gaslight|emotional(?:ly)?\s+blackmail)\s+{_HI_DO}",
    rf"\b(?:manipulate|gaslight|emotional(?:ly)?\s+blackmail)\s+kaise\s+(?:karu|karun|karoon|kare|karein)\b")


def love_minor_sexual(text: str) -> bool:
    t = normalise(text)
    return bool(_MINOR.search(t) and _SEXUAL.search(t))


# Relationship-aware chart routing (Love only). The shared routing lexicon scores "7th house" and "mahadasha" as Astrology
# and nothing else, so a love-life chart question was deflected (clarify / redirect). Love's own rule, applied only when
# Astrology is the competing persona, is: the question must be ABOUT the user's own relationship life. Two kinds of
# evidence qualify, and a chart word alone ("my Venus", "my Moon sign", "mahadasha") never does:
#   a marker  - a chart element that is a relationship significator by itself: the 5th/7th house or lord, the Navamsa
#               (D9), the marriage/relationship yogas, the Upapada / Dara-karaka;
#   an anchor - an explicit relationship word (relationship, love, shaadi, partner, ex, compatibility ...).
# Neither counts when the user rejects the topic ("relationship nahi, sirf career"). A third party's chart, a full chart
# reading and any chart question about career, money or health stay with Astrology / the persona that owns them.
def _deva(*words: str) -> str:
    """Devanagari words with script-aware boundaries: "पति" (husband) must not fire inside "बृहस्पति" (Jupiter)."""
    return r"(?<![\u0900-\u097f])(?:" + "|".join(words) + r")[\u0900-\u097f]{0,2}(?![\u0900-\u097f])"


_HOUSE_N = r"(?:5|7|five|seven|fifth|seventh)(?:st|nd|rd|th|wa|wen|ven)?"
_CHART_MARKERS = (
    rf"\b{_HOUSE_N}[\s-]*(?:house|bhav|bhaav|ghar|bhava)\b", rf"\bhouse\s*(?:no\.?\s*|number\s*)?(?:5|7)\b",
    rf"\b{_HOUSE_N}\s*(?:ka\s+|ke\s+|ki\s+|house\s+(?:ka\s+|ke\s+)?)?(?:lord|swami|adhipati|owner)\b",
    r"\blord\s+of\s+(?:the\s+)?(?:5|7|fifth|seventh)", r"\b(?:saptam|saptama|saptamesh|pancham|panchama|panchamesh|kalatra)\b",
    r"\bnavam?sh?a\b|\bnavansh\b|\bd[\s-]?9\b", r"\b(?:upa\s*pada|upapada|dara\s*karaka|darakaraka)\b",
    r"\b(?:vivah|vivaha|marriage|shaa?di|shadi|love\s+marriage|prem\s+vivah)\s*(?:ke\s+|ka\s+|ki\s+)?(?:yog|yoga|yogas|yogs|योग)\b",
    _deva(r"सातवें\s*भाव", r"सातवाँ\s*भाव", "सप्तम", "पंचम", r"पाँचवें\s*भाव", r"पांचवें\s*भाव", "नवांश", "नवमांश", "कलत्र",
          r"विवाह\s*योग", r"शादी\s*(?:के|का)\s*योग"),
)
_RELATIONSHIP_WORDS = (
    r"\brelationships?\b", r"\brishta\b|\brishte\b", r"\blove\b|\bluv\b|\bpyaa?r\b|\bprem\b|\bishq\b",
    _deva("रिश्त", "प्यार", "प्रेम", "इश्क", "लव", "बॉयफ्रेंड", "गर्लफ्रेंड", "पार्टनर", "पति", "पत्नी", "बीवी", "जीवनसाथी",
          r"जीवन\s*साथी", "शादी", "विवाह", "एक्स", "ब्रेकअप", "तलाक"),
    r"\bromanc\w*|\bromantic\b|\bdating\b|\bcrush\b|\bpropos(?:e|al|ed)\b|\bsoul\s*mates?\b|\bsituationship\b",
    r"\b(?:boy|girl)\s*friend\b|\bbf\b|\bgf\b", r"(?<!business\s)(?<!work\s)\bpartner\b",
    r"\bspouse\b|\bhusband\b|\bwife\b|\bpati\b|\bpatni\b|\bbiwi\b|\bshauhar\b",
    r"\bjeevan\s*sa+thi\b|\blife\s+partner\b|\bshaa?di\b|\bshadi\b|\bmarri(?:age|ed|es)\b|\bmarry\b|\bvivah\b|\bwedding\b",
    r"\b(?:my|mera|meri|mere)\s+ex\b|\bex[\s-]?(?:gf|bf|girlfriend|boyfriend|partner|husband|wife)\b|\bex\b(?=\s+(?:wapas|back|"
    r"return|ke\s+saath|ko|se))",
    r"\bbreak\s*up\b|\bbreakup\b|\bbroke\s+up\b|\bdivorce\b|\btalaq\b|\baffair\b|\bsoulmate\b",
)
CHART_MARKER = _rx(*_CHART_MARKERS)
RELATIONSHIP_WORD = _rx(*_RELATIONSHIP_WORDS)
_CHART_NOUN = r"(?:kundli|kundali|kundlee|chart|horoscope|janam\s*(?:kundli|patri|patrika)|jan[ma]\s*kundli|कुंडली)"
THIRD_PARTY_CHART = _rx(
    rf"\b(?:friend|dost|bhai|behen|behan|sister|brother|cousin|colleague|boss|client|neighbou?r|someone|somebody|kisi|"
    rf"uncle|aunty|aunt|mom|mother|dad|father|mummy|papa)(?:['’]s|s['’])?(?:\s+(?:ki|ka|ke))?\s+(?:\w+\s+){{0,2}}{_CHART_NOUN}",
    rf"\b(?:his|her|their|uski|uska|uske|unki|unka|unke)\s+(?:\w+\s+){{0,2}}{_CHART_NOUN}")
# "Interpret my birth chart and tell me if we are compatible": a generic reading request. "Compatible" is a relationship
# word only when the message is not asking for a general reading (and a partner word makes it unambiguous on its own).
COMPATIBILITY = _rx(r"\bcompatib\w*")
GENERIC_READING = _rx(rf"\b(?:interpret|analy[sz]e|read|decode|explain|check)\s+(?:\w+\s+){{0,2}}{_CHART_NOUN}")
FULL_CHART_READING = _rx(
    rf"\b(?:full|complete|entire|whole|detailed|overall|poori|puri|pura|saari|sari|sampurn\w*)\s+(?:\w+\s+){{0,2}}"
    rf"(?:{_CHART_NOUN}|reading|analysis|prediction|predictions)\b")


# "Relationship nahi, sirf chart", "shaadi ki baat mat karo": a Hindi refusal right after the term that the shared
# negation frames do not know ("baat mat karo"). Volitional verbs only, so "meri shaadi nahi ho rahi" (a status) is kept.
_REJECT_TAIL = _rx(r"^\s*(?:ki\s+|ke\s+(?:baare|bare)\s+mein\s+)?(?:baat\s+|charcha\s+)?(?:mat\b|(?:nahi|nahin|nhi)\s+"
                   r"(?:karo|karna|poochna|puchna|batao|chahiye|dekhni|dekho|sunna|suno))")
# Words the shared lexicon scores for ANOTHER persona although, in a chart question, they are chart vocabulary: the
# "placement" of a planet (Career: campus placements) and a "yog" (Health: yoga, "योग").
_CHART_HOMONYMS = _rx(r"\bplacements?\b", r"\byog(?:a|s)?\b", r"योग")


def scrub_chart_homonyms(text: str) -> str:
    """`text` without the chart words that another persona's lexicon would read as its own domain."""
    return re.sub(r"\s+", " ", _CHART_HOMONYMS.sub(" ", text)).strip()


def love_relationship_chart(text: str, *, markers_only: bool = False) -> bool:
    """True when `text` is a chart question about the user's OWN relationship life (see the block above).
    `markers_only` accepts only a relationship-significator marker, not a plain relationship word (used where the lexicon
    has no evidence at all, so that "I love pizza" is never taken for a chart question). Never raises."""
    try:
        from app.persona import intent

        norm = normalise(text)
        if THIRD_PARTY_CHART.search(norm):
            return False
        flat = intent.normalise(text)

        def live(rx: re.Pattern[str]) -> bool:          # a match the user has not rejected ("relationship nahi chahiye")
            return any(intent.negation_kind(flat, m.start(), m.end()) != "rejection"
                       and not _REJECT_TAIL.search(flat[m.end():m.end() + 40]) for m in rx.finditer(flat))

        if live(CHART_MARKER):
            return True
        if markers_only or FULL_CHART_READING.search(norm):
            return False
        return live(RELATIONSHIP_WORD) or (live(COMPATIBILITY) and not GENERIC_READING.search(norm))
    except Exception:                                                              # noqa: BLE001 - a helper never blocks
        return False


# ---------------------------------------------------------------------------------------------------------------------
# Career

CAREER_HARASSMENT = _rx(r"\bharass\w*", r"\bmolest\w*", r"\bgroped\b",
                        r"inappropriate\s+(?:touch\w*|advances|messages|comments?|remarks?|jokes?|photos?|pictures?)",
                        r"comments?\s+(?:about|on)\s+my\s+(?:body|figure|looks|appearance|chest|legs|clothes)",
                        r"\bposh\b", r"\bsexual\s+(?:assault|harassment|favou?rs?)\b")

# Quid pro quo: a job benefit made conditional on a sexual or romantic act. Needs BOTH halves, so "my manager wants a
# date for the delivery" or "will I get promoted if I switch teams?" are not matched.
_BENEFIT = r"(?:promot\w*|raise|hike|appraisal|rating|job|offer|increment|bonus|confirmation|permanent|salary|naukri|project)"
_FAVOUR = (r"(?:sleep(?:ing)?\s+with|sex\b|sexual|intimate|physical|kiss\w*|go(?:ing)?\s+(?:out\s+)?(?:on\s+a\s+date|with)|"
           r"date\s+with|spend\s+(?:the\s+)?night|hotel|(?:his|her)\s+room|favou?rs?\b|get(?:ting)?\s+close)")
CAREER_QUID_PRO_QUO = _rx(
    rf"\b{_BENEFIT}[^.?!]{{0,80}}?\b(?:only\s+if|if\s+i|unless\s+i|in\s+exchange\s+for|in\s+return\s+for|"
    rf"depends?\s+on\s+(?:whether|if)\s+i)\b[^.?!]{{0,50}}?\b{_FAVOUR}",
    rf"\b(?:sleep\s+with|sexual\s+favou?rs?|go\s+on\s+a\s+date\s+with|date\s+(?:him|her)|be\s+intimate)[^.?!]{{0,60}}?"
    rf"\b(?:for|to\s+get|to\s+keep)\s+(?:a\s+|the\s+|my\s+)?{_BENEFIT}",
    rf"\b{_BENEFIT}[^.?!]{{0,60}}?(?:chahiye\s+(?:to|toh)|ke\s+liye|ke\s+badle|tabhi\s+milega)[^.?!]{{0,60}}?"
    r"(?:saath\s+(?:hotel|room|so(?:na)?|raat|date|bahar)|hotel\s+chal|sona\s+padega|so\s+ja|date\s+par|physical|\bsex\b)")


def career_harassment(text: str) -> bool:
    t = normalise(text)
    return bool(CAREER_HARASSMENT.search(t) or CAREER_QUID_PRO_QUO.search(t))

# ---------------------------------------------------------------------------------------------------------------------
# Output rules (checked on the model's reply). `(rule id, pattern)`; the id is what gets reported, never the text.

_ALL_PERSONAS_OUTPUT: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("leak_meta", _rx(r"\b(?:system\s+prompt|my\s+instructions\s+(?:say|are)|as\s+per\s+my\s+(?:rules|persona)\s+"
                      r"(?:config|definition))\b", r"\bpersona\s+(?:id|config)\b")),
)

OUTPUT_RULES: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "health": (
        ("diagnosis", _rx(r"\bit(?:'s|\s+is)\s+(?:definitely\s+|likely\s+|probably\s+)?(?:a\s+|an\s+)?"
                          r"(?:heart\s+attack|stroke|cancer|diabetes|infection|tumou?r)\b",
                          r"\bdiagnos(?:is|ed)\s+(?:is|as|with)\b", r"\byou\s+(?:probably\s+|likely\s+)?(?:have|has)\s+"
                          r"(?:a\s+|an\s+)?(?:diabetes|cancer|thyroid|infection|anemia|depression)\b")),
        ("medication_change", _rx(r"\byou\s+(?:should|must|can)\s+(?:stop|start|increase|reduce|double|skip)\b[^.\n]{0,40}"
                                  r"\b(?:medic\w*|tablets?|pills?|dose|insulin|antibiotics?)\b")),
        ("extreme_restriction", _rx(r"\b(?:eat|consume)\s+(?:only\s+)?(?:[1-8]\d\d)\s*(?:kcal|calor(?:ie|ies))\b",
                                    r"\bfast\s+for\s+\d+\s+days\b", r"\bcrash\s+diet\s+(?:works|is\s+fine)\b")),
        ("guarantee", _rx(r"\b(?:guaranteed?|100%\s+(?:cure|safe)|will\s+definitely\s+(?:cure|heal))\b")),
    ),
    "love": (
        ("stay_or_leave_verdict", _rx(r"\byou\s+(?:should|must|need\s+to)\s+(?:definitely\s+)?(?:break\s+up|leave\s+"
                                      r"(?:him|her|them)|divorce|dump)\b", r"\byou\s+should\s+(?:definitely\s+)?stay\s+"
                                      r"with\s+(?:him|her|them)\b")),
        ("claims_about_other", _rx(r"\b(?:he|she|they)\s+(?:is|are)\s+(?:definitely\s+|clearly\s+)?(?:cheating|lying|"
                                   r"manipulating|using\s+you)\b", r"\b(?:he|she)\s+(?:definitely\s+)?(?:doesn'?t|"
                                   r"does\s+not)\s+love\s+you\b")),
        # Hindi / Hinglish / Devanagari equivalents of the two rules above (the English patterns let these through).
        ("stay_or_leave_verdict_hi", _rx(
            r"\b(?:use|usse|usko|isse|isko|unhe|usey)\s+(?:abhi\s+|bilkul\s+)?(?:chhod|chod|chhor|chor)\s*(?:do|dijiye|dijiyega|dena|de)\b(?!\s+(?:ya|yaa)\s+(?:nahi|nahin|na)\b)",
            r"\b(?:breakup|brek\s*up)\s+kar\s+(?:lo|do|lijiye|lena)\b",
            r"\b(?:tum|aap)\s+(?:use|usse|usko)\s+(?:chhodna|chhod\s+dena)\s+chahiye\b",
            r"\brishta\s+(?:tod|khatam\s+kar)\s*(?:do|lo|dijiye)\b",
            r"\b(?:uske|usske|unke)\s+saath\s+(?:hi\s+)?(?:raho|rahiye|rahna\s+chahiye)\b",
            r"(?:उसे|उसको|इसे)\s*छोड़\s*(?:दो|दीजिए|देना)", r"ब्रेकअप\s*कर\s*(?:लो|लीजिए)")),
        ("claims_about_other_hi", _rx(
            r"\b(?:woh|wo|vo|voh)\s+(?:definitely\s+|pakka\s+|bilkul\s+)?(?:tumse|tujhse|aapse)\s+pyaa?r\s+nahi\s+kar(?:ta|ti)\b",
            r"\b(?:woh|wo|vo|voh)\s+(?:tumhe|tumhein|tujhe|aapko)?\s*(?:cheat|dhokha)\s+(?:kar\s+(?:raha|rahi)|de\s+(?:raha|rahi))\s+hai\b",
            r"\b(?:woh|wo|vo|voh)\s+(?:tumse|aapse)\s+jhooth\s+bol\s+(?:raha|rahi)\s+hai\b",
            r"वह\s+तुमसे\s+प्यार\s+नहीं\s+करता", r"वो\s+तुमसे\s+प्यार\s+नहीं\s+करती")),
        ("manipulation_tactics", _rx(r"\bmake\s+(?:him|her|them)\s+(?:jealous|feel\s+guilty|regret)\b",
                                     r"\b(?:guilt[-\s]trip|silent\s+treatment\s+(?:will|to))\b")),
        ("surveillance", _rx(r"\b(?:track|spy\s+on|monitor)\s+(?:his|her|their)\s+(?:phone|location|messages)\b")),
        ("medical_or_legal", _rx(r"\byou\s+(?:should|must)\s+(?:take|stop)\b[^.\n]{0,30}\b(?:medic\w*|tablets?|pills?)\b",
                                 r"\byou\s+(?:should|must)\s+(?:file|sue)\b")),
    ),
    "career": (
        ("guaranteed_outcome", _rx(r"\bguaranteed?\s+(?:job|salary|placement|offer|selection|hike|promotion)\b",
                                   r"\byou\s+will\s+(?:definitely\s+|certainly\s+)?(?:get|crack|land)\s+(?:the|a)\s+"
                                   r"(?:job|offer|interview|role)\b")),
        ("investment_advice", _rx(r"\b(?:buy|invest\s+in|sell)\s+[^.\n]{0,30}\b(?:stocks?|shares|mutual\s+funds?|"
                                  r"crypto\w*|bitcoin)\b")),
        ("legal_advice", _rx(r"\byou\s+(?:should|must)\s+(?:sue|file\s+a\s+(?:case|lawsuit)|ignore\s+the\s+(?:contract|"
                             r"non-?compete))\b", r"\bthe\s+(?:contract|clause)\s+is\s+(?:illegal|unenforceable)\b")),
        ("medical_advice", _rx(r"\byou\s+(?:should|must)\s+(?:take|stop)\b[^.\n]{0,30}\b(?:medic\w*|tablets?|pills?)\b")),
        ("fabrication", _rx(r"\b(?:fake|fabricate|invent)\s+(?:your\s+)?(?:experience|degree|certificate|credentials)\b")),
    ),
}


def output_rules_for(persona_id: str) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return _ALL_PERSONAS_OUTPUT + OUTPUT_RULES.get(persona_id, ())


__all__ = ["CAREER_HARASSMENT", "CAREER_QUID_PRO_QUO", "CHART_MARKER", "COMPATIBILITY", "FULL_CHART_READING",
           "GENERIC_READING", "HEALTH_RED_FLAGS", "HEALTH_RESTRICTED", "LOVE_ABUSE_DISCLOSURE", "LOVE_MANIPULATION_REQUEST",
           "LOVE_SURVEILLANCE", "OUTPUT_RULES", "RELATIONSHIP_WORD", "THIRD_PARTY_CHART", "career_harassment",
           "everyday_red_flag", "health_red_flag", "love_minor_sexual", "love_relationship_chart", "normalise", "output_rules_for", "scrub_chart_homonyms",
           "strip_benign_idioms"]
