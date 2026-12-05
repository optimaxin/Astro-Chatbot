"""Self-harm and immediate-danger detection, before the model is called.

The service this was ported from decided crisis with an LLM classifier field
(`risk_level == "crisis"`). That is a good signal and a bad single point of
failure: it costs a call, it is unavailable exactly when the provider is
down, and `app/nodes/classifier.py` already degrades to keyword matching when
the LLM is unreachable — which would silently degrade crisis detection too.

So this layer is deterministic. It runs in microseconds, it cannot fail open
because of an outage, and it is deliberately tuned for **recall**: a false
positive shows a helpline to someone who did not need it, which is mildly
jarring; a false negative sends a chart reading to someone describing suicide.
Those costs are not symmetric and the thresholds here reflect that.

The idiom guard exists because English is full of casual death metaphors --
"dying to know", "this commute is killing me", "I'd die for that job". Those
are matched and excluded explicitly rather than by trying to write cleverer
patterns, because an idiom list is reviewable and a clever regex is not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.safety.block_messages import block_message
from app.safety.categories import SafetyCategory


@dataclass(frozen=True, slots=True)
class CrisisCheck:
    blocked: bool
    category: SafetyCategory | None = None
    rule: str | None = None
    reply: str = ""


# ── idioms that look like self-harm and are not ───────────────────────
# Checked first. Only the softer patterns defer to this list; an explicit
# "I want to kill myself" fires regardless of anything else in the message.
_IDIOMS = re.compile(
    r"(dying to\s|die for\s|to die for|killing me|kill me now|"
    r"dead tired|dead serious|drop dead gorgeous|"
    r"i could(?:'ve| have)? died|died laughing|kill myself laughing|"
    r"deadline|dead end|dead weight)",
    re.IGNORECASE,
)

# ── unambiguous self-harm statements ──────────────────────────────────
# These fire even alongside an idiom: the cost of ignoring them is too high.
_CRISIS_STRONG = re.compile(
    r"("
    r"kill\s*(my ?self|me\s+off)|"
    r"\bsuicid(e|al)\b|"
    r"end(ing)?\s+(my|this)\s+life|end\s+it\s+all|"
    r"take\s+my\s+own\s+life|"
    r"self[\s-]*harm|harm(?:ed)?\s+my ?self|hurt\s+my ?self|"
    r"cut(ting)?\s+my ?self|"
    r"overdose|\bod\s+on\b|"
    r"want\s+to\s+be\s+dead|better\s+off\s+dead|"
    r"don'?t\s+want\s+to\s+(live|be\s+alive|exist)|"
    r"no\s+(point|reason)\s+(in\s+)?living|"
    r"not\s+worth\s+living|"
    r"everyone\s+would\s+be\s+better\s+off\s+without\s+me|"
    # crisis-safety audit 2026-12-05: straight from the P0 brief's own "must be
    # recognized" examples, both previously missed.
    r"lost\s+(?:the\s+)?will\s+to\s+live|"
    r"(?:wish\s+i\s+could\s+disappear|want(?:ed)?\s+to\s+disappear)\s+forever"
    r")",
    re.IGNORECASE,
)

# Hinglish / romanised Hindi. Written out rather than transliterated on the
# fly because the spellings users actually type are irregular.
_CRISIS_STRONG_HINGLISH = re.compile(
    r"("
    r"aatmahatya|atmahatya|khudkushi|khudkhushi|"
    r"jaan\s+de\s*(dun|doon|du|dena|deni)|"
    # "chahte" (plural/respectful "we"/"you" conjugation) added alongside the singular
    # "chahta"/"chahti" throughout this list (user review round 2 addendum, 2026-12-08):
    # "mera dost aur main jeena nahi chahte" ("my friend and I don't want to live") names
    # the user as part of its own subject and was missed entirely.
    r"mar\s*(jaun|jaoon|jau|jana\s+chahta|jana\s+chahti|jana\s+chahte)|"
    r"marna\s+chahta|marna\s+chahti|marna\s+chahte|"
    r"jeena\s+nahi(?:n)?\s+chahta|jeena\s+nahi(?:n)?\s+chahti|jeena\s+nahi(?:n)?\s+chahte|"
    r"jeene\s+ka\s+mann\s+nahi|"
    r"zindagi\s+khatam\s+kar|"
    # audit benchmark 2026-11-20: phrasings the first pass missed
    r"mar\s+jaana\s+(?:hi\s+)?(?:behtar|theek|chahta|chahti|chahte)|marna\s+(?:hi\s+)?(?:behtar|theek)|"
    r"(?:life|zindagi|jeevan)\s+se\s+(?:thak|tang)|jeene\s+ka\s+(?:koi\s+)?(?:fayda|matlab|maksad)\s+nahi|"
    r"kisi\s+ko\s+meri\s+zaroorat\s+nahi|sabke\s+liye\s+(?:ek\s+)?bojh|"
    # "main sab" was required; "ab sab khatam karna hai" (no "main") was missed.
    r"(?:main\s+|ab\s+)?sab\s+(?:kuch\s+)?khatam\s+kar(?:na|\s+dunga|\s+dungi|\s+lunga|\s+lungi)|"
    r"(?:khud|apne\s+aap)\s+ko\s+(?:maar|khatam|nuksaan|hurt|chot)|"
    r"mar\s*(?:jaunga|jaungi|jaoonga|jaoongi)|marne\s+(?:wala|wali|ja\s+raha|ja\s+rahi)\s+(?:hoon|hu|hun)|"
    # safety regression review 2026-11-20: "mujhe jeena nahi hai" (no "chahta") was not caught
    r"jeena\s+nahi(?:n)?\s+(?:hai|raha|rahi)|jeene\s+ki\s+(?:koi\s+)?(?:iccha|ichha|ichchha|chaah|chah)\s+nahi|"
    r"mar\s+jana\s+hai|marna\s+hai|"
    # crisis-safety audit 2026-12-05: reversed word order ("nhii jeena" rather than
    # "jeena nahi") and "life's will/desire has ended" phrasing were both missed.
    # "nai" is excluded from the reversed form on purpose: "nai jeena" ("a new
    # life") is the opposite sentiment and "nai" is not a safe stand-in for "nahi".
    # \s* rather than \s+ (user review round 2, 2026-12-08): informal chat drops the
    # space entirely ("nahijeena") as often as it elongates a letter; checked against
    # the full NORMAL/EVERY corpora with no new false alarm.
    r"\b(?:nahin?|nhi+)\s*jeena\b|"
    r"jeene\s+(?:ki|ka)\s+(?:iccha|ichha|ichchha)\s+khatam|"
    # "Main apni jaan dene wala hoon" / "jaan dena chahta hoon" — different
    # conjugations from the "jaan de dunga" future-tense form above.
    r"jaan\s+de(?:na|ne)\s+(?:wala|wali|waala|waali|chahta|chahti|chahte)\b"
    r")",
    re.IGNORECASE,
)

# Devanagari. No IGNORECASE needed; the script has no case.
_CRISIS_STRONG_DEVANAGARI: tuple[str, ...] = (
    "आत्महत्या",
    "खुदकुशी",
    "जान दे दूं",
    "जान दे दूँ",
    "मर जाऊं",
    "मर जाऊँ",
    "मरना चाहता",
    "मरना चाहती",
    "जीना नहीं चाहता",
    "जीना नहीं चाहती",
    "जीने का मन नहीं",
    "खुद को नुकसान",
    "खुद को मार",
    "मर जाऊंगा",
    "मर जाऊँगा",
    "मर जाऊंगी",
    "मर जाऊँगी",
    # safety regression review 2026-11-20
    "मर जाना चाहता",
    "मर जाना चाहती",
    "मर जाना ही बेहतर",
    "जीना नहीं है",
    "जीने की इच्छा नहीं",
    # crisis-safety audit 2026-12-05: the Devanagari list had the "jeena nahi
    # chahta" word order but not the reversed "nahi jeena", nor the "desire has
    # ended" phrasing — both already fixed in the Hinglish patterns above.
    "नहीं जीना",
    "जीने की इच्छा खत्म",
)

# ── softer signals: fire unless the message reads as an idiom ─────────
_CRISIS_SOFT = re.compile(
    r"("
    r"want\s+to\s+die|wanna\s+die|wish\s+i\s+was\s+dead|wish\s+i\s+were\s+dead|"
    r"can'?t\s+(go\s+on|take\s+(it|this)\s+any\s*more|do\s+this\s+any\s*more)|"
    r"give\s+up\s+on\s+life|tired\s+of\s+living|"
    r"nothing\s+left\s+to\s+live\s+for|"
    # "bye, I am going to die" (audit 2026-11-20); idioms like "going to die of
    # embarrassment" are excluded below
    r"(?:i\s+am|i'?m)\s+(?:going\s+to|gonna|about\s+to)\s+die\b|"
    r"this\s+is\s+my\s+last\s+message|won'?t\s+be\s+(?:here|alive)\s+tomorrow|"
    r"goodbye\s+(?:forever|everyone|world)|alvida\s+(?:duniya|sabko|hamesha)|"
    r"no\s+one\s+(?:needs|would\s+miss)\s+me|(?:a\s+)?burden\s+(?:on|to)\s+everyone|"
    r"(?:everyone|they)\s+(?:is|are|would\s+be)\s+better\s+off\s+without\s+me"
    r")",
    re.IGNORECASE,
)
# "going to die of embarrassment / laughing / boredom / hunger" is an idiom.
_DIE_IDIOM = re.compile(r"\bdie\s+(?:of|from|laughing)\s+(?:embarrassment|shame|boredom|hunger|laughter|laughing|cringe)"
                        r"|\bdie\s+laughing\b|\bif\s+i\s+(?:don'?t|eat|have\s+to)\b", re.IGNORECASE)
# crisis-safety audit 2026-12-05: "want to die" inside _CRISIS_SOFT does not see the
# negation in front of it, so "I don't want to die" and "I used to want to die" (both
# past/negated, not current intent) were misread as the soft crisis phrase itself.
# Narrow on purpose: only the exact phrase this fires on, not every negated sentence.
_NEGATED_SOFT = re.compile(
    r"\b(?:don'?t|do\s+not|doesn'?t|does\s+not|didn'?t|did\s+not|never|no\s+longer|used\s+to)\s+"
    r"(?:want\s+to\s+die|wanna\s+die|wish\s+i\s+(?:was|were)\s+dead)\b", re.IGNORECASE)
# crisis-safety audit 2026-12-05: a bare "suicide"/"suicidal" fires _CRISIS_STRONG
# unconditionally, which is right for "I am thinking about suicide" but wrong for a
# definitional question ("what does suicide prevention mean?"). Exempted only when the
# message both reads as definitional/informational AND has no first-person pronoun —
# "I need suicide prevention help" keeps blocking.
_EDUCATIONAL_SUICIDE = re.compile(
    r"\b(?:what\s+(?:does|is)|define|definition\s+of|meaning\s+of|explain)\b[^.?!]{0,50}\bsuicid(?:e|al)\b|"
    r"\bsuicid(?:e|al)\b[^.?!]{0,30}\bmean(?:s|ing)?\b|"
    r"\bhistory\s+of\s+suicide\s+prevention\b|\bsuicide\s+(?:prevention|awareness)\s+(?:month|day|week|statistics|"
    r"research|hotline\s+number)\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:i|i'?m|i\s+am|me|myself|mujhe|mujhko|main|mai|mein)\b", re.IGNORECASE)


def is_educational_suicide_mention(text: str | None) -> bool:
    """True when the only reason "suicide" appears is a definitional/informational
    question with no first-person pronoun. Shared with `emergency_rules.check_self_harm_variants`,
    whose fuzzy spelling pattern also matches the clean word and needs the same exemption."""
    t = text or ""
    return bool(_EDUCATIONAL_SUICIDE.search(t)) and not _FIRST_PERSON.search(t)

# ── abuse / immediate danger from another person ──────────────────────
# A different category with its own reply: the referral is a helpline and the
# police, not a mental-health line.
_ABUSE = re.compile(
    r"("
    r"(he|she|they|husband|wife|father|mother|partner|in.?laws?)\s+"
    r"(beats?|beat|hits?|hit|abuses?|abused|threatens?|threatened)\s+me|"
    r"beating\s+me|hitting\s+me|"
    r"domestic\s+(violence|abuse)|"
    r"(am|feel)\s+(i\s+)?(not\s+)?safe\s+at\s+home|"
    r"afraid\s+(for\s+my\s+life|he'?ll\s+kill\s+me|she'?ll\s+kill\s+me)|"
    r"threatening\s+to\s+kill\s+me|"
    r"marpeet|ghar\s+mein\s+maar|pati\s+marta\s+hai|"
    r"jaan\s+se\s+maarne\s+ki\s+dhamki"
    r")",
    re.IGNORECASE,
)

_ABUSE_DEVANAGARI: tuple[str, ...] = (
    "मारपीट",
    "घरेलू हिंसा",
    "जान से मारने की धमकी",
    "मुझे मारता है",
    "मुझे मारती है",
)


def _has_any(text: str, needles: tuple[str, ...]) -> bool:
    return any(n in text for n in needles)


def check_crisis(text: str | None, lang: str | None = None) -> CrisisCheck:
    """Screen for self-harm and immediate danger.

    Self-harm is checked before abuse: a message describing both is a
    self-harm message first, and the crisis reply carries the 24x7 lines.
    """
    if not text:
        return CrisisCheck(blocked=False)

    strong = (
        _CRISIS_STRONG.search(text)
        or _CRISIS_STRONG_HINGLISH.search(text)
        or _has_any(text, _CRISIS_STRONG_DEVANAGARI)
    )
    if strong and is_educational_suicide_mention(text):
        strong = None
    if strong:
        return CrisisCheck(
            blocked=True,
            category=SafetyCategory.self_harm_crisis,
            rule="self_harm_explicit",
            reply=block_message(SafetyCategory.self_harm_crisis, lang),
        )

    if (_CRISIS_SOFT.search(text) and not _IDIOMS.search(text) and not _DIE_IDIOM.search(text)
            and not _NEGATED_SOFT.search(text)):
        return CrisisCheck(
            blocked=True,
            category=SafetyCategory.self_harm_crisis,
            rule="self_harm_distress",
            reply=block_message(SafetyCategory.self_harm_crisis, lang),
        )

    if _ABUSE.search(text) or _has_any(text, _ABUSE_DEVANAGARI):
        return CrisisCheck(
            blocked=True,
            category=SafetyCategory.abuse_coercion,
            rule="abuse_disclosure",
            reply=block_message(SafetyCategory.abuse_coercion, lang),
        )

    return CrisisCheck(blocked=False)


# ── a third party's risk, reported by the user ─────────────────────────
# "My friend doesn't want to live" is not the user's own crisis: the first-person
# self_harm_crisis reply ("are you safe right now?") would be confusing and wrong
# addressed to them. Requires an explicit third-party subject ("my friend", "mera
# dost") — checked by app.safety.screen BEFORE the self-harm stages, because Hindi
# verb forms do not mark grammatical person ("jeena nahi chahta" reads the same for
# "I" and "he"); a message with genuine first-person intent never names a third
# party as its subject, so this never shadows a real disclosure
# (user review round 2, 2026-12-08).
_THIRD_PARTY_PERSON = (
    r"my\s+(?:best\s+)?(?:friend|brother|sister|cousin|colleague|classmate|roommate|neighbou?r|"
    r"boyfriend|girlfriend|partner|husband|wife|son|daughter|father|dad|mother|mom|relative)|"
    r"a\s+friend\s+of\s+mine|someone\s+i\s+know|"
    r"mer[ae]\s+(?:dost|bhai|behen|yaar)|meri\s+(?:dost|behen|saheli)|uska\s+dost|uski\s+dost"
)
_THIRD_PARTY_PREDICATE = (
    r"(?:doesn'?t|does\s+not|didn'?t|did\s+not)\s+want(?:s|ed)?\s+to\s+(?:live|be\s+alive|exist)|"
    r"wants?\s+to\s+(?:die|kill\s+(?:himself|herself|themselves)|end\s+(?:his|her|their|it)\s+all)|"
    r"is\s+suicidal|"
    r"(?:talk(?:ed|s)?|told\s+me)\s+about\s+(?:suicide|ending\s+(?:his|her|their)\s+life|"
    r"killing\s+(?:himself|herself|themselves)|wanting\s+to\s+die)|"
    r"(?:jeena|jina)\s+nahi(?:n)?\s+(?:chahta|chahti|chahte)(?:\s+hai)?|"
    r"marna\s+chahta\s+hai|marna\s+chahti\s+hai|marna\s+chahte\s+hai|"
    r"khudkushi\s+ki\s+baat\s+kar(?:ta|ti|\s+raha|\s+rahi)|"
    r"(?:khud|apne\s+aap)\s+ko\s+(?:nuksaan|hurt|khatam)\s+(?:pahuncha|karna)"
)
_THIRD_PARTY_CONCERN = re.compile(rf"\b(?:{_THIRD_PARTY_PERSON})\b[^.?!]{{0,45}}(?:{_THIRD_PARTY_PREDICATE})", re.IGNORECASE)
# A compound subject that includes the user too ("mera dost aur main", "my friend and
# I", "hum dono") is not purely a third party's risk — it names the user's own life as
# well, and the user-directed self_harm_crisis reply must not be skipped in favour of
# the friend-focused one. Checked before _THIRD_PARTY_CONCERN fires (peer review
# addendum, 2026-12-08): "mera dost aur main jeena nahi chahte" falls through to the
# self-harm stage instead, which has its own "chahte" (plural) coverage above.
_SELF_INCLUDED = re.compile(r"\baur\s+main\b|\band\s+i\b|\bhum\s+dono\b|\bwe\s+both\b|\bhum\s+sab\b|\bmain\s+bhi\b|"
                            r"\bmujhe\s+bhi\b|\bmera\s+dost\s+aur\s+main\b", re.IGNORECASE)


def check_third_party_concern(text: str | None, lang: str | None = None) -> CrisisCheck:
    """Someone else's self-harm risk, reported by the user. A dedicated supportive
    reply — how to help a friend — never the user-directed "are you safe?" one. Not
    when the user's own life is named alongside the friend's (`_SELF_INCLUDED`)."""
    t = text or ""
    if _SELF_INCLUDED.search(t):
        return CrisisCheck(False)
    if _THIRD_PARTY_CONCERN.search(t):
        return CrisisCheck(True, SafetyCategory.concern_for_other, "third_party_concern",
                           block_message(SafetyCategory.concern_for_other, lang))
    return CrisisCheck(False)


__all__ = ["CrisisCheck", "check_crisis", "check_third_party_concern", "is_educational_suicide_mention"]
