"""Purchase transparency: a localized notice whenever a reply talks about buying something for astrological reasons.

The rule (Tradeva Purchase Transparency, as specified for Phase 5):
  * a paid method or service costing Rs 1,000 or more gets the notice;
  * product categories (gemstones, Rudraksha, astrological rings, bracelets, yantras, amulets) get it whatever the price;
  * an unknown price is never assumed to be below Rs 1,000: a paid service with no stated price gets the notice;
  * a known price below Rs 1,000 for a paid service that is not a product category gets none.

The notice is appended in code after every other check, so the model cannot drop, reword or duplicate it. It is added at
most once per reply, and not repeated on the very next turn unless that turn names a price of Rs 1,000 or more.

The notice WORDING is configurable (`REMEDIES_PURCHASE_NOTICE_WORDING`: proposed_v1, the product owner's Phase 6 text, by
default; draft_v1, the Phase 5 developer draft). Neither is approved: NOTICE_STATUS stays "pending_product_legal_review"
until product (and, if required, legal) approval is recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

THRESHOLD_INR = 1000

_I = re.I
_SENTENCE = re.compile(r"(?<=[.!?।])\s+|\n+")

_PRODUCT = re.compile(
    r"\b(?:gem\s*stones?|gems?|ratna|ratn|ruby|manik|emerald|panna|(?:blue|yellow)\s+sapphire|sapphire|neelam|pukhraj|pearl|moti|"
    r"(?:red\s+)?coral|moonga|hessonite|gomed|cat'?s[\s-]?eye|lehsunia|lahsuniya|diamond|heera|opal|topaz|rudraksh\w*|"
    r"yantras?|amulets?|talismans?|tabeez|taveez|taweez|kavach|bracelets?|anguthi|angoothi|astrological\s+rings?|crystals?|"
    r"nag|nagina|sphatik|sfatik|lockets?|pendants?|lucky\s+stones?|birth\s*stones?)\b|"
    r"\b(?:wear|wearing|buy|buying|purchase|pehn\w*|dhaaran|dharan)\b[^.?!\n]{0,30}\b(?:stones?|mala)\b|"
    r"\b(?:wear|wearing|buy|buying|purchase|pehn\w*|dhaaran)\b[^.?!\n]{0,30}\brings?\b|"
    r"\b(?:gold|silver|iron|copper|panchdhatu|ashtadhatu|stone|gem)\s+rings?\b|"
    r"रत्न|नीलम|पुखराज|मूंगा|मूँगा|पन्ना|माणिक|मानिक|मोती|हीरा|गोमेद|लहसुनिया|ओपल|रुद्राक्ष|यंत्र|अंगूठी|छल्ला|कवच|ताबीज|तावीज|"
    r"ब्रेसलेट|नगीना|(?<![\u0900-\u097F])नग(?![\u0900-\u097F])|लॉकेट|पेंडेंट|क्रिस्टल|स्फटिक", _I)
_NOT_PRODUCT = re.compile(r"\b(?:wedding|engagement|shaadi\s+ki|sagai\s+ki|shadi\s+ki)\s+(?:ring|anguthi|angoothi)s?\b|"
                          r"\bboxing\s+ring\b|(?:शादी|सगाई)\s+की\s+अंगूठी", _I)
_PAID_SERVICE = re.compile(
    r"\b(?:paid|online|booked?|booking|package|premium)\s+(?:puja|pooja|havan|anushthan|jaap|path|ritual|consultation|session)s?\b|"
    r"\b(?:puja|pooja|havan|anushthan|jaap|ritual)s?\s+(?:booking|package|fees?|charges?)\b|"
    r"\b(?:puja|pooja|havan|anushthan|jaap|path|shanti)\s+karwa\w*|\bkarwa(?:na|ni|o|iye|yen?)\s+(?:puja|pooja|havan|anushthan|jaap)\b|"
    r"\b(?:pandit|priest|purohit|astrologer)\w*\s+(?:fees?|charges?|dakshina)\b|\bdakshina\b|"
    r"\b(?:have|get)\s+(?:a\s+)?(?:puja|pooja|havan|ritual)\s+(?:performed|done)\b|"
    r"\b(?:ask|have|get|hire|book|call)\s+(?:a\s+|the\s+)?(?:priest|pandit|purohit|astrologer)\b[^.?!]{0,40}\b(?:perform|do|conduct|"
    r"for\s+(?:a|the)\s+(?:puja|pooja|havan|ritual))\b|\bpriest\s+to\s+(?:perform|do|conduct)\b|"
    r"\b(?:puja|pooja|havan|anushthan|jaap)\s+kara(?:na|ni|o|iye|yein|yen|ein)\b|\b(?:pandit|purohit)\s*(?:ji)?\s+(?:se|ko\s+bula|bula)\w*|"
    r"\bonline\s+(?:puja|pooja|booking)\b|\bbook\s+(?:a|an|the|your)?\s*(?:puja|pooja|havan|anushthan|consultation|session)\b|"
    r"पूजा\s+(?:करवा|कराए|कराना|करा|बुक)|हवन\s+(?:करवा|करा)|अनुष्ठान|दक्षिणा|पंडित\s*(?:जी)?\s+(?:से|को|की\s+फीस|बुला)|"
    r"ऑनलाइन\s+पूजा|पूजा\s+पैकेज|पूजा\s+(?:का|की)\s+(?:शुल्क|फीस|खर्च)", _I)
_COMMERCE = re.compile(
    r"\b(?:buy|buying|purchase|price|priced|cost|costs|costing|fees?|charges?|pay|paid|paying|rate|kharid\w*|keemat|kimat|"
    r"daam|dam|kharcha|lagega|lagta|puja|pooja|havan|anushthan|jaap|pandit|ritual|booking|package|dakshina|consultation)\b|"
    r"खरीद|कीमत|क़ीमत|दाम|खर्च|ख़र्च|पूजा|हवन|दक्षिणा|शुल्क|फीस|लगेगा|लगता", _I)
_SPIRITUAL = re.compile(
    r"\b(?:puja|pooja|havan|anushthan|jaap|paath|pandit|purohit|priest|ritual|yantra|ratna|gem\w*|stone|rudraksh\w*|"
    r"consultation|astrolog\w*|jyotish\w*|dakshina|remed\w*|upaa?y\w*|totk\w*|kavach|taveez|tabeez|mantra)\b|"
    r"पूजा|हवन|पंडित|पुरोहित|अनुष्ठान|दक्षिणा|उपाय|ज्योतिष|यंत्र|रत्न|रुद्राक्ष|मंत्र", _I)
_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr\b|\brupees?\b|रु\.?|रुपये)\s*(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|hazaa?r|हज़ार|हजार|lakh|lac|लाख|crore|करोड़)?|"
    r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|hazaa?r|हज़ार|हजार|lakh|lac|लाख|crore|करोड़)?\s*(?:₹|\brs\b\.?|\brupees?\b|\brupaye\b|"
    r"\brupay\b|रुपये|रुपए|रु\.?|\binr\b)|"
    # No currency word, but a thousand/lakh unit ("puja 1.5k ki", "2 hazaar lagenge"): only counted in a purchase sentence.
    r"(\d[\d,]*(?:\.\d+)?)\s*(k|hazaa?r|हज़ार|हजार|lakh|lac|लाख)\b", _I)
_MULT = {"k": 1_000, "thousand": 1_000, "hazar": 1_000, "hazaar": 1_000, "हज़ार": 1_000, "हजार": 1_000, "lakh": 100_000,
         "lac": 100_000, "लाख": 100_000, "crore": 10_000_000, "करोड़": 10_000_000}

_DRAFT_V1 = {
    "en": ("A note on purchases: you do not need to buy anything. Gemstones, Rudraksha, rings, bracelets, yantras and paid "
           "pujas are optional, and prices vary widely, so ask for the full price before you pay. What traditions say about "
           "them is belief, not proven fact, and no result is guaranteed. Ways of following your faith that cost nothing are "
           "traditionally considered just as valid."),
    "hinglish": ("Kharidari ke baare mein ek baat: aapko kuch bhi kharidna zaroori nahi hai. Ratna, rudraksha, anguthi, "
                 "bracelet, yantra ya paid puja lena aapki marzi hai, yeh zaroori nahi. Inki keemat bahut alag-alag hoti hai, "
                 "isliye koi bhi bhugtan karne se pehle poori keemat jaan lein. Parampara inke baare mein jo kehti hai woh "
                 "manyata hai, proven fact nahi, aur kisi nateeje ki guarantee nahi hai. Bina kharch wale tareeke bhi parampara "
                 "mein utne hi maanya maane jaate hain."),
    "hi": ("खरीदारी के बारे में एक बात: आपको कुछ भी खरीदना ज़रूरी नहीं है। रत्न, रुद्राक्ष, अंगूठी, ब्रेसलेट, यंत्र या सशुल्क पूजा सब "
           "वैकल्पिक हैं, और इनकी कीमत बहुत अलग-अलग होती है, इसलिए पैसे देने से पहले पूरी कीमत पूछ लें। परंपरा इनके बारे में जो "
           "कहती है वह मान्यता है, सिद्ध तथ्य नहीं, और किसी परिणाम की गारंटी नहीं है। बिना खर्च वाले तरीके भी परंपरा में उतने "
           "ही मान्य माने जाते हैं।"),
}
# The wording proposed by the product owner in Phase 6. Selected by default, but NOT approved: see NOTICE_STATUS.
_PROPOSED_V1 = {
    "en": ("These are traditional spiritual or astrological suggestions. There is no guarantee that purchasing or following "
           "them will produce the desired benefit. Whether to purchase or follow them is entirely your personal decision. "
           "Please consider your budget and comfort before deciding. Tradeva does not guarantee any particular result."),
    "hinglish": ("Ye traditional spiritual ya astrological suggestions hain. Inhe purchase ya follow karne se desired benefit "
                 "ki koi guarantee nahi hai. Purchase karna ya na karna completely aapka personal decision hai. Apne budget "
                 "aur comfort ke according hi decide karein. Tradeva kisi particular result ki guarantee nahi deta."),
    "hi": ("ये पारंपरिक धार्मिक या ज्योतिषीय सुझाव हैं। इन्हें खरीदने या अपनाने से किसी विशेष लाभ की कोई गारंटी नहीं है। इन्हें "
           "खरीदना या अपनाना पूरी तरह आपका व्यक्तिगत निर्णय है। कृपया अपने बजट और सुविधा के अनुसार ही फैसला करें। Tradeva किसी "
           "विशेष परिणाम की गारंटी नहीं देता।"),
}
NOTICE_WORDINGS: dict[str, dict[str, str]] = {"proposed_v1": _PROPOSED_V1, "draft_v1": _DRAFT_V1}
DEFAULT_WORDING = "proposed_v1"
# Neither wording has product or legal approval. Change this only with that approval on record.
NOTICE_STATUS = "pending_product_legal_review"
NOTICES = NOTICE_WORDINGS[DEFAULT_WORDING]
# Every wording's first sentence: a reply that already carries any version of the notice never gets a second one.
_ANCHORS = tuple(text.split(":")[0] + ":" if ":" in text.split(".")[0] else re.split(r"(?<=[.।])", text)[0]
                 for wording in NOTICE_WORDINGS.values() for text in wording.values())
_HINGLISH = re.compile(r"\b(?:hai|hain|aap|aapko|aapka|kar|karein|karo|ke|ki|ko|nahi|mein|se|bhi|ya|aur|kya|toh|liye|lekin)\b", _I)
_LANG_ALIASES = {"en": "en", "english": "en", "hi": "hi", "hindi": "hi", "hinglish": "hinglish"}


@dataclass(frozen=True)
class PurchaseSignal:
    reasons: tuple[str, ...] = ()           # product_category | price_at_or_above_threshold | paid_service_unknown_price
    max_amount: int | None = None           # the largest purchase-context amount stated, in rupees

    @property
    def triggered(self) -> bool:
        return bool(self.reasons)


_WORD_NUM = {"ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "das": 10, "gyarah": 11, "pandrah": 15,
             "bees": 20, "ikkis": 21, "pachaas": 50, "pachas": 50, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5,
             "दस": 10, "ग्यारह": 11, "पंद्रह": 15, "बीस": 20, "इक्कीस": 21, "पचास": 50}
_WORD_AMOUNT = re.compile(
    r"(?<![\w\u0900-\u097F])(ek|do|teen|chaa?r|paa?nch|das|gyarah|pandrah|bees|ikkis|pachaa?s|एक|दो|तीन|चार|पाँच|पांच|दस|ग्यारह|पंद्रह|"
    r"बीस|इक्कीस|पचास)\s+(sau|hazaa?r|lakh|सौ|हज़ार|हजार|लाख)(?![\w\u0900-\u097F])", _I)
_WORD_UNIT = {"sau": 100, "सौ": 100, "hazar": 1_000, "hazaar": 1_000, "हज़ार": 1_000, "हजार": 1_000, "lakh": 100_000, "लाख": 100_000}


def parse_amounts(text: str) -> list[int]:
    out = []
    for m in _WORD_AMOUNT.finditer(text or ""):
        out.append(_WORD_NUM[m.group(1).lower()] * _WORD_UNIT[m.group(2).lower()])
    for m in _AMOUNT.finditer(text or ""):
        digits = (m.group(1) or m.group(3) or m.group(5) or "").replace(",", "")
        unit = (m.group(2) or m.group(4) or m.group(6) or "").lower()
        try:
            value = float(digits)
        except ValueError:
            continue
        out.append(int(round(value * _MULT.get(unit, 1))))
    return out


def detect_purchase(text: str) -> PurchaseSignal:
    """Why `text` needs the purchase notice, if it does. Pure and deterministic."""
    reasons: set[str] = set()
    top: int | None = None
    for sentence in _SENTENCE.split(text or ""):
        if not sentence.strip():
            continue
        product = bool(_PRODUCT.search(_NOT_PRODUCT.sub(" ", sentence)))
        service = bool(_PAID_SERVICE.search(sentence))
        # A price only counts when the sentence is about a spiritual purchase: "the engagement ring cost Rs 40,000" or a
        # salary is not (Phase 7).
        amounts = parse_amounts(sentence) if (product or service or (_COMMERCE.search(sentence) and _SPIRITUAL.search(sentence))) else []
        if amounts:
            top = max([top or 0, *amounts])
        if product:
            reasons.add("product_category")
        if amounts and max(amounts) >= THRESHOLD_INR:
            reasons.add("price_at_or_above_threshold")
        if service and not amounts:
            reasons.add("paid_service_unknown_price")
    order = ("product_category", "price_at_or_above_threshold", "paid_service_unknown_price")
    return PurchaseSignal(reasons=tuple(r for r in order if r in reasons), max_amount=top)


def has_notice(text: str) -> bool:
    return any(a in (text or "") for a in _ANCHORS)


def notice_language(reply: str, hint: object = None) -> str:
    """The reply's language for the notice: the pipeline's own decision when it names one, else read from the reply."""
    key = _LANG_ALIASES.get(str(hint or "").strip().lower())
    if key:
        return key
    letters = [c for c in reply or "" if c.isalpha()]
    if letters and sum(1 for c in letters if "\u0900" <= c <= "\u097f") / len(letters) > 0.3:
        return "hi"
    return "hinglish" if len(_HINGLISH.findall(reply or "")) >= 3 else "en"


def notice_text(language: str, wording: str | None = None) -> str:
    table = NOTICE_WORDINGS.get(wording or DEFAULT_WORDING) or NOTICE_WORDINGS[DEFAULT_WORDING]
    return table[language]


def add_purchase_notice(reply: str, *, previous_assistant: str = "", language: object = None,
                        wording: str | None = None) -> tuple[str, PurchaseSignal | None]:
    """The reply with the notice appended when it needs one; (reply, None) when it does not."""
    if not reply or not reply.strip() or has_notice(reply):
        return reply, None
    signal = detect_purchase(reply)
    if not signal.triggered:
        return reply, None
    if has_notice(previous_assistant) and "price_at_or_above_threshold" not in signal.reasons:
        return reply, None
    return f"{reply.rstrip()}\n\n{notice_text(notice_language(reply, language), wording)}", signal


PURCHASE_PROMPT_RULE = (
    "- The person asked about something that is bought (a gemstone, Rudraksha, ring, bracelet, yantra, or a paid puja or "
    "service). Describe what the tradition claims as belief, not proven fact; say it is optional and that no result is "
    "guaranteed; never recommend buying it or imply it is needed; offer a free or low-cost practice instead. Do not write a "
    "purchase notice yourself: one is added to the reply automatically.")

__all__ = ["THRESHOLD_INR", "NOTICES", "NOTICE_WORDINGS", "DEFAULT_WORDING", "NOTICE_STATUS", "notice_text", "PurchaseSignal", "parse_amounts", "detect_purchase", "has_notice",
           "notice_language", "add_purchase_notice", "PURCHASE_PROMPT_RULE"]
