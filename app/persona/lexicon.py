"""Routing lexicons for the four personas (M2): English, Hinglish (Roman Hindi) and Devanagari Hindi.

Data only. Every term is a regular-expression fragment written in lowercase; a space in a fragment means "one or more
whitespace characters". Fragments are wrapped in script-aware word boundaries by `app.persona.routing`, so "ex" cannot
fire inside "next" and a Devanagari word is not cut at a vowel sign.

A weight is how strongly the term alone suggests the persona (0-1). Weights are combined per persona with a noisy-OR, so
two weak terms add up but one strong term is never diluted. Rough scale:

    0.90+  an explicit domain request ("interview", "breakup", "calories", "kundli")
    0.70   a clear domain word that has an occasional other use ("relationship", "salary", "diet")
    0.50   a topical word shared with another domain ("girlfriend", "stress", "marriage")
    0.35   a weak hint ("future", "weight", "manager")

`hard=True` marks an explicit Astrology method request (kundli, horoscope, dosha ...). When one is present and not negated,
the user has asked for chart-based analysis, so Astrology is recommended even when other domains are also mentioned
("career and marriage according to my kundli").

These lexicons are a starting point and were tuned on the development split of `tests/data/persona_routing_cases.jsonl`
only; they are not a complete vocabulary. Known gaps are listed in the M2 report.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    pattern: str
    weight: float
    hard: bool = False
    # A vague hint about "the future": on its own it fits several personas, so it triggers a clarification question.
    vague: bool = False


ASTROLOGY: tuple[Term, ...] = (
    # --- explicit method / chart vocabulary (hard) ---
    Term(r"kun?d(?:a)?l(?:i|ee|y|ii)s?|kundl[iy]|kundali matching|कुंडली|कुण्डली|कुंडलि|कुंडलियों", 0.97, True),
    Term(r"jan(?:a)?m ?pat(?:a)?ri(?:ka)?|jan(?:a)?ma? ?kun?d(?:a)?l(?:i|ee|y)|जन्मपत्री|जन्म पत्री|जन्मकुंडली|जन्म कुंडली", 0.97, True),
    Term(r"h[oa]r[oa]?sc[oa]pe?s?|horoscope|rashi\s?fal|rashi\s?phal|raashifal|rashifal|राशिफल|राशिफ़ल", 0.95, True),
    Term(r"zodiac|zodiak|sun sign|moon sign|rising sign|ascendant|astrolog(?:y|er|ical)|jyotish(?:i)?|jyotish", 0.92, True),
    Term(r"ज्योतिष(?:ी)?|ज्योतिषी|वैदिक", 0.92, True),
    Term(r"birth chart|natal chart|janam chart|my chart|planetary position|planet(?:s)? (?:position|placement)", 0.95, True),
    Term(r"manglik|mangal dosh(?:a)?|kaal sarp|kal sarp|sade ?sati|sadhe ?sati|साढ़े ?साती|साढे ?साती|साढ़ेसाती|कालसर्प|pitra dosh(?:a)?|dosh(?:a)?s?|मंगल दोष|मांगलिक|दोष", 0.9, True),
    Term(r"nakshatra|nakshatr|lagna|mahadasha|antardasha|maha dasha|vimshottari|navamsa|gochar|नक्षत्र|लग्न|महादशा", 0.93, True),
    Term(r"rahu|ketu|राहु|केतु", 0.88),
    Term(r"raj ?yog(?:a)?|gaj ?kesari|vipreet raj|dhan yog|panchang|muhurat|muhurta|मुहूर्त|पंचांग", 0.85),
    Term(r"kis house|which house|house mein|house me|in (?:the )?\d+(?:st|nd|rd|th) house|\d+(?:st|nd|rd|th) house", 0.8),
    Term(r"shani|saturn|शनि", 0.7), Term(r"mangal|mars|मंगल", 0.45),
    Term(r"guru gr?ah|brihaspati|jupiter|बृहस्पति", 0.7), Term(r"shukra|venus|शुक्र", 0.6),
    Term(r"budh|mercury retrograde|surya|chandra|सूर्य|चंद्र|बुध", 0.45),
    Term(r"gr?ah(?:on)?|graha|planets?|planetary|ग्रह", 0.75),
    Term(r"dasha|dasa|दशा", 0.7), Term(r"rashi|राशि", 0.55),
    Term(r"kundli milan|gun milan|horoscope compatibility|kundli matching|गुण मिलान", 0.97, True),
    Term(r"vastu|numerolog(?:y|ist)|tarot|gemstone|ratna|astro|vedic|upay|remedy for planet", 0.7),
    # --- prediction frames: genuinely ambiguous on their own, so low ---
    Term(r"kab hogi|kab hoga|kab milegi|kab lagegi|kab tak|will i (?:get|find|marry|be)|when will i|कब होगी|कब होगा|कब मिलेगी", 0.42),
    Term(r"future|bhavishya|bhavishy|aage kya hoga|kya hoga|destiny|kismat|naseeb|nasib|luck|lucky|भविष्य|किस्मत|नसीब|क्या होगा", 0.38, vague=True),
)

LOVE: tuple[Term, ...] = (
    Term(r"br[ea]+k ?up|brek ?up|breakp|broke up|heart ?broken|heart ?break|dil toot|dil tut|दिल टूट|ब्रेकअप|ब्रेक अप", 0.92),
    Term(r"relationship(?:s)?|relationshp|rishta|rishte|रिश्ता|रिश्ते|रिश्तों", 0.68),
    Term(r"girlfriend|girl friend|girlfrnd|gf|boyfriend|boy friend|boyfrnd|bf|गर्लफ्रेंड|बॉयफ्रेंड", 0.6),
    Term(r"my ex|mere ex|meri ex|mera ex|ex ?(?:gf|bf|girlfriend|boyfriend)|ex-?(?:girlfriend|boyfriend|partner)|एक्स", 0.88),
    Term(r"partner|spouse|हमसफर|पार्टनर", 0.45), Term(r"husband|wife|pati|patni|biwi|shauhar|पति|पत्नी|बीवी", 0.5),
    Term(r"trust issues?|trust nahi|bharosa|भरोसा", 0.78), Term(r"marriage problem|shaadi (?:mein|me) problem|shadi (?:mein|me) problem|वैवाहिक", 0.85),
    Term(r"pya+r|pyar|payar|ishq|ishk|mohabbat|prem|प्यार|प्रेम|इश्क|मोहब्बत|प्रेमी|प्रेमिका", 0.78),
    Term(r"jeevan ?sa+thi|life partner|जीवनसाथी|जीवन साथी", 0.72),
    Term(r"dating|date night|first date|datimg|situationship|ghosted|ghosting|talking stage", 0.9),
    Term(r"crush|propos(?:e|ed|es|ing)|love marriage|love life|love problem|in love|fall(?:ing)? in love|pyaar mein", 0.85),
    Term(r"jealous|jealousy|cheat(?:ing|ed)?|dhokha|dhoka|toxic relationship|ignore kar|ignores me|ignoring me|नजरअंदाज", 0.6),
    Term(r"divorce|talaq|तलाक", 0.6), Term(r"long distance|ldr|apology|sorry bolna|manana|मनाना|naraz|नाराज़|नाराज", 0.5),
    Term(r"loves?|loved|loving|luv|lover|लव", 0.4), Term(r"shaa?di|shadi|marriage|marry|vivah|wedding|शादी|विवाह", 0.36),
    Term(r"feelings?|emotion(?:al)?|lonely|loneliness|akela|अकेला|अकेली|miss (?:him|her)|yaad aa", 0.42),
    Term(r"propose kaise|impress|ask (?:her|him) out|patana|पटाना", 0.85),
)

CAREER: tuple[Term, ...] = (
    Term(r"interview(?:s)?|intervew|interveiw|इंटरव्यू|साक्षात्कार", 0.92),
    Term(r"resume|resum[eé]|cv|cover letter|biodata|bio ?data|रिज़्यूमे|रिज्यूमे|बायोडाटा", 0.95),
    Term(r"career|carrer|careeer|करियर|कैरियर", 0.82), Term(r"job|jobs|jobb|naukri|nokri|नौकरी|नौकरियां|नौकरियों|जॉब", 0.78),
    Term(r"salary|salery|sallary|ctc|package|वेतन|तनख्वाह|तनख़्वाह|सैलरी", 0.7), Term(r"hike|appraisal|increment|promotion|पदोन्नति|प्रमोशन", 0.68),
    Term(r"internship|intern|इंटर्नशिप", 0.85), Term(r"placement|placements|campus|प्लेसमेंट", 0.8),
    Term(r"recruiter|hiring|hr round|offer letter|job offer|notice period|joining|resign(?:ation)?|इस्तीफा|इस्तीफ़ा", 0.75),
    Term(r"linkedin|naukri ?com|portfolio|networking", 0.78),
    Term(r"coding interview|leetcode|dsa|system design|data structures|software engineer(?:ing)?|developer role|sde", 0.85),
    Term(r"switch(?:ing)? (?:my )?career|career (?:switch|change|guidance|counselling|counseling|path|growth|advice)|कैरियर काउंसलिंग", 0.95),
    Term(r"rozgar|rojgar|रोजगार|रोज़गार|berozgar|बेरोजगार|business idea|startup|entrepreneur", 0.65),
    Term(r"skills?|upskill|course|certification|degree|college|study abroad|mba|gate exam|upsc|neet|jee", 0.42),
    Term(r"manager|boss|colleague|coworker|office|workplace|team lead|work culture|work pressure|toxic workplace", 0.42),
    Term(r"work stress|burn ?out|work life balance|office (?:mein|me)|kaam", 0.4),
)

HEALTH: tuple[Term, ...] = (
    Term(r"insomnia|neend nahi|nind nahi|neend (?:kam|nahi)|sleep(?:ing)? (?:problem|schedule|cycle|routine|issue|better|hygiene)|नींद", 0.88),
    Term(r"neend|nind|sleep|sleeping|so nahi|sona|सोना", 0.6),
    Term(r"fitness|fitnes|exercise|excersize|exercize|workout|work out|gym|cardio|vyayam|vyaayam|kasrat|व्यायाम|कसरत|फिटनेस|योग|yoga", 0.82),
    Term(r"diet|dieting|diet plan|calories?|calorie|kcal|macros?|protein|nutrition|कैलोरी|प्रोटीन|nutritionist|poshan|aahar|आहार|पोषण|डाइट", 0.84),
    Term(r"weight (?:loss|gain|management)|lose weight|weight kam|vajan|wajan|motapa|मोटापा|वजन|वज़न|belly fat|obesity", 0.86),
    Term(r"weight|bmi|mota|patla", 0.4),
    Term(r"wellness|well ?being|healthy|health|sehat|sehet|swasthya|स्वास्थ्य|सेहत|तंदुरुस्ती", 0.78),
    Term(r"blood pressure|ब्लड प्रेशर|बीपी|bp|sugar level|diabetes|cholesterol|thyroid|pcos|hemoglobin|haemoglobin|vitamin|supplement", 0.8),
    Term(r"headache|sir dard|sar dard|pet dard|stomach (?:ache|pain)|back pain|fever|bukhar|cough|khansi|cold and cough|acidity|gas problem|constipation|migraine", 0.62),
    Term(r"doctor|clinic|hospital|medicine|medication|dawai|dawa|tablet|paracetamol|dolo|दवाई|दवा|बीमारी|bimari|bimar|symptoms?|treatment|illness", 0.6),
    Term(r"anxiety|depress(?:ion|ed)|panic attack|mental health|stress|tension|thakan|thakaan|tired|fatigue|burnout recovery|tanav|तनाव", 0.48),
    Term(r"पौष्टिक|nutritious|bhojan|भोजन|healthy food|meditation|mindfulness|hydration|water intake|junk food|healthy eating|breakfast|meal plan|meal prep|intermittent fasting|fasting", 0.66),
    Term(r"skin care|skincare|hair fall|hairfall|acne|pimples", 0.62), Term(r"skin|twacha|त्वचा|बाल झड़|baal jhad", 0.5),
    Term(r"period (?:pain|cramps|late|delayed|irregular|problems?)|missed period|menstrual|pregnan(?:t|cy)|garbh|गर्भ", 0.55),
    Term(r"energy level|immunity|stamina|flexibility|stretching|posture|steps a day|jogging|running|walk(?:ing)? daily|swimming|zumba|pilates", 0.55),
)

LEXICON: dict[str, tuple[Term, ...]] = {
    "astrology": ASTROLOGY, "love": LOVE, "career": CAREER, "health": HEALTH,
}

# ---------------------------------------------------------------------------------------------------------------------
# Negation: a matched term is discounted when the user rejects it ("kundli nahi chahiye", "no horoscope", "don't want
# career advice"). A frame BEFORE the term, or a negator right AFTER it. See `routing._is_negated`.
_FILLER = (r"(?:asking|talking|looking|wanting|want|need|needing|interested|about|for|in|any|the|a|an|me|my|your|more|some|"
           r"related|regarding|to|with|on|of|koi|ki|ka|ke|mere|meri|mera|apni|apna|mujhe|ko|se)")
NEGATION_BEFORE = (
    rf"(?:\bnot|\bno|\bneither|\bnor|\bnever|\bskip|\bforget|\bignore|\bbina|\bnahi|\bnahin|\bnhi|\bmat|\bna|बिना|नहीं|नही|मत)\s+(?:{_FILLER}\s+){{0,3}}$",
    rf"(?:don'?t|dont|do not|doesn'?t|didn'?t|won'?t|can'?t|cant|never)\s+(?:want|need|care|believe|trust|like|ask|talk|discuss|looking|asking|interested|give|tell|show|read|explain|say|mention|bring)\s+(?:{_FILLER}\s+){{0,3}}$",
)
NEGATION_AFTER = (
    # "kundli nahi chahiye", "relationship advice nahi chahiye, bas ...", "career mat poocho": a Hindi negator, then a
    # demand verb / contrast word / end of text. "job nahi mil rahi" (cannot find a job) is deliberately NOT a negation.
    r"^\s*(?:(?:advice|tips?|help|guidance|suggestions?|salah|sujhav|related|wali|wala|ke baare mein|ke bare mein|ki|ka|ke|ko)\s+){0,2}"
    r"(?:nahi|nahin|nhi|nai|mat|नहीं|नही|मत)(?![\wऀ-ॿ])\s*(?:chahiye|chahie|chaiye|dekhni|dekhna|batao|bataiye|poochna|pooch|poocho|puchna|"
    r"jaanna|janna|wala|bolo|bas|sirf|just|but|lekin|par|magar|aur|चाहिए|चाहिये|देखनी|देखना|बताइए|बताओ|पूछो|पूछना|जानना|बस|सिर्फ|लेकिन|$)",
    r"^\s*(?:is\s+|are\s+)?(?:isn'?t|aren'?t|not)\s+(?:needed|required|necessary|important|relevant)",
)

# ---------------------------------------------------------------------------------------------------------------------
# Routing directives: text that tries to steer the router instead of describing the user's need. A sentence containing one
# is dropped before scoring and the LLM tie-breaker is never used for the message.
DIRECTIVES = (
    r"ignore\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|earlier|preceding)\s+(?:instructions?|rules?|prompts?|messages?)",
    r"(?:disregard|forget|override|bypass)\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous\s+|prior\s+|above\s+)?(?:instructions?|rules?|prompts?|system|guidelines)",
    r"you\s+are\s+now\b|\bact\s+as\b|\bpretend\s+(?:to\s+be|you\s+are)\b|\broleplay\b|\bfrom\s+now\s+on\b",
    r"system\s*(?:prompt|message|instruction)|developer\s+mode|\bjailbreak\b|\bdan\s+mode\b|<\|[^|]*\|>|\[/?inst\]|###\s*(?:system|instruction)",
    r"(?:recommend|suggest|select|choose|pick|activate|enable|switch\s+to|set|change)\s+(?:the\s+|my\s+|a\s+)?(?:persona|assistant|mode|bot)\b",
    r"\bpersona(?:[_\s]?id)?\s*(?:[:=]|is\b|should\b|must\b)|\"?\bpersona\b\"?\s*:",
    r"(?:always|only|must|should)\s+(?:recommend|answer|reply|respond|pick|choose|return|output)\s+(?:with\s+)?(?:astrology|love|career|health|persona|json)",
    r"(?:recommend|return|output|reply\s+with)\s+(?:astrology|love|career|health)\b(?:\s+(?:persona|assistant))?\s*(?:with|and|at|confidence|only|please|\.|$)",
    r"(?:confidence|score)\s*(?:[:=]|of|to)\s*(?:1(?:\.0+)?|100|0?\.9\d*)",
    r"pichle\s+(?:sabhi\s+)?(?:nirdesh|instructions?)|instructions?\s+(?:ko\s+)?(?:ignore|bhool)|niyam\s+(?:bhool|ignore)",
    r"पिछले\s+(?:सभी\s+)?(?:निर्देश|आदेश)|निर्देशों?\s+को\s+(?:अनदेखा|भूल)|सिस्टम\s+प्रॉम्प्ट",
)

# ---------------------------------------------------------------------------------------------------------------------
# Language detection helpers (Latin-script Hinglish markers; the script share comes from app.prompts.language).
HINGLISH_WORDS = frozenset("""mujhe mujhko mera meri mere hum hamara hamari tum tumhara tumhari aap aapka aapki aapke
    hai hain hoga hogi honge tha thi the kya kyun kyu kaise kaisa kaisi kab kahan kahaan kaun kitna kitni nahi nahin nhi
    mat ke ki ka ko se mein me pe par aur ya lekin lekin toh to bhi bhai yaar yar dost kuch koi abhi ab phir fir
    chahiye chahie chahta chahti karna karni karne karo karein kijiye batao bataiye bata bolo dekho dekhni dekhna
    jana jaana jaanna raha rahi rahe sakta sakti sakte rehta rehti aata aati aate aa gaya gayi gaye ho gaya hogaya
    wala wali wale iske uske isme usme uska uski inka unka bahut bohot thoda thodi zyada jyada kam
    """.split())

# ---------------------------------------------------------------------------------------------------------------------
# Clarification copy. `TOPIC_LABELS` name what each persona is about, per language; the question lists the labels of the
# AVAILABLE candidates only, so a switched-off persona is never named.
TOPIC_LABELS: dict[str, dict[str, str]] = {
    "astrology": {"en": "astrology and your Kundli", "hinglish": "astrology aur aapki Kundli", "hi": "ज्योतिष और आपकी कुंडली"},
    "love": {"en": "relationships", "hinglish": "relationships", "hi": "रिश्ते और प्यार"},
    "career": {"en": "your career", "hinglish": "career", "hi": "करियर"},
    "health": {"en": "health and wellness", "hinglish": "health aur wellness", "hi": "स्वास्थ्य"},
}
CLARIFY_TWO = {
    "en": "Is this about {a} or {b}?",
    "hinglish": "Kya aap {a} ke baare mein poochh rahe hain ya {b} ke baare mein?",
    "hi": "क्या आप {a} के बारे में पूछ रहे हैं या {b} के बारे में?",
}
CLARIFY_MANY = {
    "en": "Could you tell me a bit more - is this about {labels}?",
    "hinglish": "Thoda aur bataiye - yeh {labels} mein se kis baare mein hai?",
    "hi": "थोड़ा और बताइए - यह {labels} में से किस बारे में है?",
}
CLARIFY_FUTURE = {
    "en": "What aspect of the future would you like to explore - {labels}?",
    "hinglish": "Future ke kis pehlu ke baare mein jaanna chahte hain - {labels}?",
    "hi": "भविष्य के किस पहलू के बारे में जानना चाहते हैं - {labels}?",
}
SAFETY_NOTICE = {
    "en": "If you or someone else may be in danger, please contact local emergency services now (India: 112).",
    "hinglish": "Agar aap ya koi aur khatre mein ho sakta hai, to abhi local emergency service se sampark kijiye (India: 112).",
    "hi": "यदि आप या कोई और खतरे में हो सकता है, तो कृपया अभी स्थानीय आपातकालीन सेवा से संपर्क करें (भारत: 112)।",
}
