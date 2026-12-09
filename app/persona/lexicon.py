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
# Negation (M2.1). A negator near a term can mean four different things, and only one of them is a rejection:
#   status     "I don't have a girlfriend", "mere paas job nahi hai"  - the user LACKS the thing and is asking for help:
#              the domain is exactly what they need, so the term keeps its full weight.
#   denial     "mujhe breakup nahi hua", "we didn't break up"          - the user denies a problem: weaker evidence.
#   rejection  "don't want astrology advice", "kundli nahi chahiye"   - the user declines the topic: strongly discounted.
#   none       everything else ("I don't trust my girlfriend", "I can't sleep", "I don't want to lose my job").
# Frames are checked in that order against the text BEFORE and AFTER the matched term, inside the same clause.
_FILLER = (r"(?:asking|talking|looking|wanting|want|need|needing|interested|about|for|in|any|the|a|an|me|my|your|more|some|"
           r"related|regarding|to|with|on|of|koi|ki|ka|ke|mere|meri|mera|apni|apna|mujhe|ko|se|"
           r"(?:to\s+)?(?:talk|hear|know|discuss|speak|read|think)\s+(?:about|on|of))")
# "kundli or horoscope", "career aur love": a coordinated topic shares the frame of the first one.
_COORD = r"(?:\S+\s+(?:or|and|nor|aur|ya|या|और)\s+){0,2}"
REJECTION_BEFORE = (
    rf"(?:\bnot|\bno|\bneither|\bnor|\bskip|\bforget|\bignore|\bbina|\bnahi|\bnahin|\bnhi|\bmat|\bna|बिना|नहीं|नही|मत)\s+(?:{_FILLER}\s+){{0,3}}(?:{_COORD})?$",
    # "don't want / need / care about / interested in X" and "don't tell me about X". Not "don't trust", "can't tell my ...".
    rf"(?:don'?t|dont|do not|doesn'?t|didn'?t|won'?t|will not|no longer)\s+(?:want|need|care about|care for|wish|require|expect|believe in|"
    rf"looking for|looking at|interested in|asking about|asking for|talk about|discuss|hear about|know about|read about|"
    rf"speak about|tell me about|tell me|show me|give me|bring up|mention)\s+(?:{_FILLER}\s+){{0,3}}(?:{_COORD})?$",
)
REJECTION_AFTER = (
    # "kundli nahi chahiye", "relationship advice nahi chahiye, bas ...": a Hindi negator, then a demand verb / contrast word /
    # end of text. "job nahi mil rahi" (cannot find a job) is deliberately NOT a rejection (see STATUS_AFTER).
    r"^\s*(?:(?:advice|tips?|help|guidance|suggestions?|salah|sujhav|related|wali|wala|ke baare mein|ke bare mein|ki|ka|ke|ko)\s+){0,2}"
    r"(?:nahi|nahin|nhi|nai|mat|नहीं|नही|मत)(?![\w\u0900-\u097f])\s*(?:chahiye|chahie|chaiye|dekhni|dekhna|batao|bataiye|poochna|pooch|poocho|puchna|"
    r"jaanna|janna|wala|bolo|bas|sirf|just|but|lekin|par|magar|aur|चाहिए|चाहिये|देखनी|देखना|बताइए|बताओ|पूछो|पूछना|जानना|बस|सिर्फ|लेकिन|$)",
    r"^\s*(?:is\s+|are\s+)?(?:isn'?t|aren'?t|not)\s+(?:needed|required|necessary|important|relevant|wanted)",
)
STATUS_BEFORE = (
    r"(?:don'?t|dont|do not|doesn'?t|didn'?t|haven'?t|hasn'?t|hadn'?t|never)\s+(?:have|has|had|got|get|find|found)\s+(?:\w+\s+){0,2}$",
    r"(?:\bhave|\bhas|\bhad|\bgot|\bthere is|\bthere'?s|\bwith|\bhaving)\s+(?:absolutely\s+|literally\s+|really\s+)?no\s+(?:\w+\s+){0,2}$",
)
STATUS_AFTER = (
    r"^\s*(?:nahi|nahin|nhi|nai|नहीं|नही)\s+(?:hai|hain|he|tha|thi|the|mil[\w\u0900-\u097f]*|है|हैं|था|थी|मिल[\w\u0900-\u097f]*)(?![\w\u0900-\u097f])",
)
DENIAL_BEFORE = (
    r"(?:didn'?t|did not|haven'?t|hasn'?t|hadn'?t|never|wasn'?t|isn'?t|no)\s+(?:(?:yet|really|actually|even|been|a|an|any|the|my|our)\s+){0,3}$",
)
DENIAL_AFTER = (
    r"^\s*(?:nahi|nahin|nhi|नहीं|नही)\s+(?:hua|hui|hue|ho raha|ho rahi|kiya|kiye|हुआ|हुई|हुए|हो रहा|हो रही)(?![\w\u0900-\u097f])",
    r"^\s*(?:is|are|was)\s*(?:not|n'?t)\s+(?:a\s+|an\s+)?(?:problem|issue)",
)

# ---------------------------------------------------------------------------------------------------------------------
# Clause structure (M2.1). The message is split into clauses; each clause is classified so that an explicit request outweighs
# a passing mention.
CLAUSE_SPLIT = (
    r"(?<=[.!?;\u0964\n])",
    r"[,\uff0c]",
    r"(?=(?<![\w\u0900-\u097f])(?:but|however|although|though|whereas|lekin|magar|parantu|because|kyunki|kyuki|isliye|so that|"
    r"\u0915\u094d\u092f\u094b\u0902\u0915\u093f|\u0932\u0947\u0915\u093f\u0928|\u092e\u0917\u0930|\u092a\u0930\u0902\u0924\u0941|\u0915\u093f\u0902\u0924\u0941|\u0907\u0938\u0932\u093f\u090f)(?![\w\u0900-\u097f]))",
    r"(?=(?<![\w\u0900-\u097f])par\s+(?:abhi|ab|mujhe|main|meri|mera)(?![\w\u0900-\u097f]))",
)
# A clause that gives a reason ("because I am preparing for a sports career") is background, not the request.
REASON_START = (r"^(?:because|kyunki|kyuki|isliye|so that|\u0915\u094d\u092f\u094b\u0902\u0915\u093f|\u0907\u0938\u0932\u093f\u090f)(?![\w\u0900-\u097f])",)
# The clause asks for something: an imperative, a question, "according to", "I want / need", "mujhe ... chahiye", a trailing "batao".
REQUEST_CUES = (
    r"^(?:(?:please|plz|pls|kindly|zara|ek baar|mujhe|mereko)\s+)*(?:check|tell|show|read|explain|analy[sz]e|predict|calculate|find|give|share|see|"
    r"look|suggest|describe|interpret|decode|help|guide|advise|recommend|prepare|batao|bataiye|bata|dekho|dekhiye|dekh|samjhao|samjhaiye|bataye|btao)(?![\w\u0900-\u097f])",
    r"^(?:(?:and|aur|so|to|toh|also)\s+)?(?:what|which|when|where|how|why|who|whom|whose|does|do|did|is|are|am|will|would|should|could|can|may|"
    r"kya|kab|kaun|kaise|kaisa|kaisi|kitna|kitni|kis|kahan|kyun|kyu|\u0915\u094d\u092f\u093e|\u0915\u092c|\u0915\u094c\u0928|\u0915\u0948\u0938\u0947|\u0915\u0948\u0938\u093e|"
    r"\u0915\u0948\u0938\u0940|\u0915\u093f\u0924\u0928\u093e|\u0915\u093f\u0924\u0928\u0940|\u0915\u093f\u0938|\u0915\u0939\u093e\u0901|\u0915\u094d\u092f\u094b\u0902)(?![\w\u0900-\u097f])",
    r"(?:according to|as per|based on|based upon|ke\s+(?:hisaab|hisab|anusar)\s+se?|ke anusar|\u0915\u0947 \u0905\u0928\u0941\u0938\u093e\u0930|\u0915\u0947 \u0939\u093f\u0938\u093e\u092c \u0938\u0947|\u0915\u0947 \u092e\u0941\u0924\u093e\u092c\u093f\u0915)",
    r"(?<![\w\u0900-\u097f])(?:i|we)\s*(?:want|need|wish|would like|'?d like|have to|must|am looking|'?m looking|am trying|'?m trying|would love)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:can|could|would|will)\s+you(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:mujhe|mereko|hamein|humein)(?![\w\u0900-\u097f]).*?(?:chahiye|chahie|chaiye|dekhni|dekhna|dekhne|samajhna|samajhni|samajhne|jaanna|janna|jaanni|pata karna|pata lagana|batana|puchna)(?![\w\u0900-\u097f])",
    r"\u092e\u0941\u091d\u0947.*?(?:\u091a\u093e\u0939\u093f\u090f|\u091a\u093e\u0939\u093f\u092f\u0947|\u0926\u0947\u0916\u0928\u0940|\u0926\u0947\u0916\u0928\u093e|\u0938\u092e\u091d\u0928\u093e|\u0938\u092e\u091d\u0928\u0940|\u091c\u093e\u0928\u0928\u093e|\u092a\u0942\u091b\u0928\u093e|\u092a\u0924\u093e \u0915\u0930\u0928\u093e|\u0915\u0930\u0928\u0940|\u0915\u0930\u0928\u093e)",
    r"(?<![\w\u0900-\u097f])(?:mujhe|mereko|hamein|humein)(?![\w\u0900-\u097f]).*?(?:karna|karni|karne|banana|banani|banane|sudharna|sudharni|badhana|badhani)\s+(?:hai|h|hoga)(?![\w\u0900-\u097f])",
    r"(?:batao|bataiye|bataye|btao|\u092c\u0924\u093e\u0913|\u092c\u0924\u093e\u0907\u090f|\u092c\u0924\u093e\u0907\u092f\u0947|\u092c\u0924\u093e\u090f\u0902)(?![\w\u0900-\u097f])",
)
# The clause states a hobby or liking ("I enjoy reading my horoscope", "kundli dekhna pasand hai", "ज्योतिष पढ़ना पसंद है"): the user
# is describing an interest, not asking for it, so a plain request cue elsewhere in the clause ("mujhe ... dekhna") does not
# make it a request. Only reading / following / watching frames count: "mujhe ek ladki pasand hai" or "I love my girlfriend" are
# not interests in a topic. A question mark still makes the clause a request.
INTEREST_CUES = (
    r"(?<![\w\u0900-\u097f])(?:i|we)\s+(?:really\s+|also\s+|just\s+|always\s+)?(?:like|love|enjoy|adore)\s+(?:reading|following|watching|checking|looking at|studying)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:hobby|hobbies|fan of)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:padh(?:na|ne|ta|ti)|dekh(?:na|ne)|follow\s+kar(?:na|ne))\s+(?:ka\s+)?(?:pasand|shauk|shouk|mann|achha lagta|accha lagta|acha lagta)(?![\w\u0900-\u097f])",
    r"(?:पढ़ना|पढ़ने|पढना|पढने|देखना|देखने)\s+(?:का\s+)?(?:पसंद|शौक|मन)",
)
# The clause only MENTIONS a domain: something the user read or heard, or something a third party follows. Such a mention is
# discounted only when ANOTHER persona is clearly requested elsewhere in the message (see intent.analyse).
INCIDENTAL_CUES = (
    r"(?<![\w\u0900-\u097f])(?:i|we)\s+(?:just\s+|also\s+|recently\s+|once\s+|only\s+)?(?:read|saw|heard|watched|came across|was reading|have read|had read|used to read|used to follow|stumbled)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:my|a|his|her|our)\s+(?:friend|friends|mom|mother|dad|father|sister|brother|cousin|colleague|roommate|neighbou?r|aunt|uncle|grandmother|grandma|grandfather)\w*\s+(?:\w+\s+){0,2}(?:follows?|believes?|reads?|loves?|likes?|is into|are into|swears by|talks? about|mentioned|told me|says?|said|keeps? talking)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])someone\s+(?:told|said|mentioned|suggested)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:maine|humne|main ne)\s+(?:\w+\s+){0,4}(?:padha|padhi|padhe|suna|dekha|dekhi|padh liya|padh rakha)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])padh(?:ne|na)\s+(?:ka\s+)?(?:shauk|shouk|mann)(?![\w\u0900-\u097f])|(?<![\w\u0900-\u097f])(?:shauk|shouk)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])(?:mere\s+)?(?:dost|friend|bhai|behen|behan|mummy|papa|maa|didi|bhabhi)\s+(?:\w+\s+){0,3}(?:follow|maan(?:ta|ti|te)|padh(?:ta|ti)|bataya|kehta|kehti)(?![\w\u0900-\u097f])",
    r"(?<![\w\u0900-\u097f])kisi ne\s+(?:\w+\s+){0,2}(?:bataya|kaha|bola)(?![\w\u0900-\u097f])",
    r"\u092e\u0948\u0902\u0928\u0947\s+(?:\S+\s+){0,4}(?:\u092a\u0922\u093c\u093e|\u092a\u0922\u093c\u0940|\u092a\u0922\u093c\u0947|\u092a\u0922\u093e|\u0938\u0941\u0928\u093e|\u0926\u0947\u0916\u093e|\u0926\u0947\u0916\u0940)",
    r"\u0936\u094c\u0915",
    r"(?:\u0926\u094b\u0938\u094d\u0924|\u092d\u093e\u0908|\u092c\u0939\u0928|\u092e\u092e\u094d\u092e\u0940|\u092a\u093e\u092a\u093e|\u092e\u093e\u0901|\u0926\u0940\u0926\u0940)\s+(?:\S+\s+){0,3}(?:\u092e\u093e\u0928\u0924\u093e|\u092e\u093e\u0928\u0924\u0940|\u092e\u093e\u0928\u0924\u0947|\u092b\u0949\u0932\u094b|\u092a\u0922\u093c\u0924\u093e|\u092a\u0922\u093c\u0924\u0940|\u092c\u0924\u093e\u092f\u093e|\u0915\u0939\u093e|\u0915\u0939\u0924\u093e|\u0915\u0939\u0924\u0940)",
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
