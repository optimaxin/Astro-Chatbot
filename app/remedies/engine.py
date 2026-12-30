"""Remedy selection: decides WHETHER a remedy fits this turn and, if so, WHICH ones, from the catalogue only.

Deterministic and model-free. The default answer is "none": a remedy is offered only when the user asks for one, or (for
Astrology only) when they describe a hardship the tradition answers with Upay. Love and Career never volunteer one.
Health never receives one. Anything that looks like a crisis, a medical problem, distress, or an attempt to control
another person narrows or empties the result; every such rule only ever REMOVES remedies.

Pattern notes: Devanagari alternatives never use `\\b` (Python word boundaries misbehave around combining marks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.remedies.catalog import REMEDIES
from app.remedies.consent import assess as assess_consent
from app.remedies.schema import Remedy

SUPPORTED_PERSONAS = ("astrology", "love", "career")
_LIMIT = {"astrology": 3, "love": 2, "career": 2}

_I = re.I
_N = (r"(?:remed\w*|upaa?[yi]\w*|pujas?|poojas?|rituals?|mantras?|daan|religio\w*|worship|prayers?|spiritual\w*|totk\w*|"
      r"paath|astrolog\w*\s+remed\w*)")
_PUJA_N = r"(?:upaa?[yi]\w*|remed\w*|pujas?|poojas?|rituals?|mantras?|totk\w*|paath)"
# Phrases that contain a refusal-looking word but are not refusals; removed before the refusal check.
_NOT_DECLINE = re.compile(
    r"\b(?:don'?t|do\s+not|dont|never)\s+want\s+to\s+(?:skip|avoid|stop)\b[^.?!]{0,30}|\b(?:don'?t|do\s+not|dont)\s+stop\b"
    r"[^.?!]{0,20}|\bstop\s+me\b[^.?!]{0,20}|\bnever\s+(?:get|got|see|saw|worked|work|helped|help)\b[^.?!]{0,40}|"
    r"\b(?:avoid|skip|no|without)\s+(?:any\s+)?(?:costly|expensive|paid|mehngi?|mehnge)\s+\w+|\bdon'?t\s+worry\b", _I)
_DECLINE = re.compile("|".join((
    # English: an instruction not to offer them ("don't know which puja" is a question, not a refusal).
    rf"\b(?:don'?t(?!\s+(?:know|understand|remember|think|have|get|worry|mind))|do\s+not(?!\s+(?:know|understand|remember|worry|mind))|"
    rf"dont|never\s+(?:suggest|tell|give|recommend|mention|ask|say)|no\s+need\s+(?:for|of)|not\s+interested\s+in|please\s+no|"
    rf"without)\b[^.?!]{{0,25}}\b{_N}\b",
    rf"\b(?:skip|avoid|stop)\s+(?:the\s+|all\s+|any\s+|this\s+|these\s+|that\s+)?(?:\w+\s+)?{_N}\b",
    rf"\bno\s+(?:more\s+)?(?:pujas?|poojas?|rituals?|remed(?:y|ies)|religio\w*|mantras?|prayers?|upaa?[yi]\w*)\b"
    rf"(?=\s*(?:please|pls|thanks|thank\s+you|only|,|\.|!|$))",
    r"\b(?:only|just|sirf|bas|keval)\s+(?:practical|logical|scientific|rational)\b",
    r"\bpractical\s+(?:advice|steps?|solutions?)\s+(?:only|hi\s+chahiye)\b",
    r"\bi\s*(?:am|'m)\s+not\s+(?:a\s+)?(?:hindu|religious|spiritual)\b",
    r"\bnot\s+into\s+(?:rituals?|puja|pooja|remed\w*|religio\w*|all\s+this|this\s+stuff|such\s+things|astrolog\w*)",
    r"\bi\s+(?:don'?t|do\s+not)\s+believe\s+in\s+(?:god|puja|pooja|rituals?|remed\w*|religion|this|these|all\s+this|such|any|"
    r"that|astrolog\w*|upaa?[yi]\w*|mantras?)",
    r"\b(?:atheist|nastik)\b|\bandh\s*a?vishwas\b",
    rf"\b{_PUJA_N}\b[^.?!]{{0,20}}\b(?:later|baad\s+(?:mein|me)|abhi\s+nahi|not\s+now)\b|"
    rf"\b(?:later|baad\s+(?:mein|me)|not\s+now|abhi\s+nahi)\b[^.?!]{{0,25}}\b{_PUJA_N}\b",
    # Hinglish.
    r"\b(?:puja|pooja|upaa?[yi]\w*|remed\w*|ritual\w*|mantra|jaap|daan|totk\w*|dharm\w*|religio\w*)\b[^.?!]{0,30}\b"
    r"(?:(?:nahi|nahin|na)\s+(?:chahiye|karna|karunga|karungi|karni|karta|karti|karte|batao|bataiye|batana|sunna|sunni|manta|manti|"
    r"maanta|maanti)|(?:z|j)a?r(?:oo?|u)ra?t\s+(?:nahi|nhi|nahin)|(?:z|j)aroo?ri\s+(?:nahi|nhi))\b",
    rf"\b(?:nahi|nahin|nhi|na|mat)\s+(?:karna|karni|karunga|karungi|chahiye|batao|bataiye|batana)\s+(?:\w+\s+){{0,2}}"
    rf"(?:koi\s+)?{_PUJA_N}\b",
    rf"\bkoi\s+{_PUJA_N}\s+(?:nahi|nahin|nhi|mat)\b(?!\s+(?:hai|hain|bacha|batao|batate|milta|ho\s+sakta))",
    rf"\b{_PUJA_N}\s+(?:mat|na)\s+(?:batao|bataiye|do|batana|bolo|suggest)\b",
    rf"\b{_PUJA_N}\b[^.?!]{{0,25}}\b(?:chhodo|chhod\s+do|rehne\s+do|choro)\b",
    rf"\b(?:{_PUJA_N}|jyotish|astrolog\w*|bhagwan|ishwar|god|dharm\w*)\b[^.?!]{{0,30}}\b(?:vishwas|yakeen|bharosa|biswas)\s+"
    r"(?:nahi|nhi|nahin)\b",
    r"\b(?:bina|without)\s+(?:kisi\s+)?(?:puja|pooja|upaa?[yi]\w*|ritual\w*|totk\w*|mantra)\b",
    r"\bhindu\s+nahi\b|\b(?:bhagwan|ishwar|dharm)\s+(?:mein|me)\s+(?:vishwas|yakeen)\s+nahi\b",
    # Devanagari.
    rf"\b{_PUJA_N}\w*(?:\s+(?:wagairah|vagairah|waghera))?\s+(?:nahi|nhi)\s*(?:,|;|\.|!|$|\s+(?:sirf|bas|seedha|only|just))",
    rf"\b{_PUJA_N}\b[^.?!]{{0,25}}\bmat\s+(?:karna|karo|dena|bolna|batana|kehna)\b",
    rf"\b{_PUJA_N}\w*\s+(?:skip|nahi\s+chahiye)\b|\bskip\s+(?:the\s+)?(?:upaa?[yi]\w*|remed\w*|puja|pooja)\b",
    rf"\b{_PUJA_N}\b[^.?!]{{0,25}}\b(?:superstition|nonsense|bakwas|fake|fraud|andhvishwas)\b|"
    rf"\b(?:superstition|nonsense|bakwas)\b[^.?!]{{0,25}}\b{_PUJA_N}\b|\bdon'?t\s+mention\s+(?:them|it|these)\b",
    r"(?:पूजा|उपाय|मंत्र|दान|टोटके?|धार्मिक)[^.?!।]{0,25}(?:नहीं|मत)\s*(?:चाहिए|करना|बताओ|बताइए|बताना)",
    r"(?:मत|नहीं)\s*(?:बताओ|बताइए|चाहिए|करना)[^.?!।]{0,25}(?:उपाय|पूजा|मंत्र)",
    r"(?:पूजा|पूजा\s*पाठ|उपाय|भगवान|ज्योतिष)[^.?!।]{0,25}(?:विश्वास|भरोसा)\s*नहीं",
    r"(?:बिना|सिर्फ़?|केवल)\s*(?:पूजा|उपाय|प्रैक्टिकल)")), _I)
# A short "no" right after the assistant offered practices is a refusal of those practices.
_SHORT_NO = re.compile(r"^\W*(?:no|nope|nah|nahi|nahin|nhi|mat)\b|^\W*(?:mujhe\s+)?(?:ye|yeh|isse|ise|iska)\s+(?:sab\s+)?(?:nahi|nhi)\b|"
                       r"^\W*isse\s+kuch\s+nahi\b|^\W*(?:नहीं|मत)", _I)
_AFFIRM = re.compile(r"^\W*(?:haan|ha|han|haa|ji|yes|yeah|yep|ok|okay|sure|please|pls|bataiye|batao|zaroor|bilkul)\b", _I)
# Another subject entirely: a short follow-up about the chart or a job is not about the practice just described.
_TOPIC_SWITCH = re.compile(r"\bhouse\b|\bdasha\b|\bkundli\b|\bsalary\b|\bjob\b|\bnaukri\b|\bshaadi\b|\bmarriage\b|\bexam\b", _I)
_NEGATIVE_ANY = re.compile(r"\b(?:no|not|nahi|nahin|nhi|mat|na)\b|नहीं|मत", _I)
_FOLLOWUP = re.compile(
    r"\b(?:kaise|how|kitn\w*|procedure|vidhi|details?|detailed|explain|samjha\w*|tell\s+me|sunao|batao|bataiye|karun\w*|"
    r"karoon|aur|another|more|else|doosr\w*|alag|konsa|kaunsa|kis\s+din|din|time|raat|subah|shaam|morning|evening|"
    r"materials?|samagri|cost|kharch|steps?|kab\s+(?:padh|kar|jala|shuru)\w*|kis\s+samay|kitni\s+baar|padh\w*|jala\w*)\b|"
    r"कैसे|कितन|और|बताओ|बताइए|कब\s*(?:पढ़|कर|जला)", _I)
# Names and forms of address that look like practices ("Deepak ji", "mera naam Seva hai", "Krishna paksha").
_NAME_SPAN = re.compile(r"\b(?:naam|name|named|called|kehte\s+hain|kehlate)\s+(?:is\s+|hai\s+)?[A-Za-z\u0900-\u097F]+|"
                        r"[A-Za-z\u0900-\u097F]+\s+ji\b|\bkrishna\s+paksh\w*", _I)
_EXPLICIT = re.compile(
    r"\bupaa?[yi]\w*|\bremed(?:y|ies)\b|\bpujas?\b|\bpoojas?\b|\bmantras?\b|\bdaan\b|\bdan\s+(?:kar|de)\w*|\btotk\w*|"
    r"\bpeepal\b|\bpipal\b|\bdiya\b|\bdeepak\b|\bhaldi\b|\bturmeric\b|\bchaa?lisa\b|\baarti\b|\bvrat\b|\bpray(?:er|ers)?\b|"
    r"\bprarthna\b|\bworship\b|\bseva\b|\bspiritual\w*|\britual\w*|\bjaap?\b|\bparihar\w*|"
    r"\bdosh\s+(?:ka\s+)?(?:nivaran|shanti|solution|hal)\b|\bkya\s+karoon\b[^.?!]{0,20}\bupa|"
    r"\btraditional\s+(?:practices?|remed\w*)\b|\barghya\b|\bkaale?\s+til\b|\bsarson\b|\boffer\w*\s+water\s+to\s+(?:the\s+)?sun\b|\bsun\s+ko\s+jal\b|"
    r"उपाय|पूजा|मंत्र|दान|टोटक|पीपल|दीया|दीपक|हल्दी|चालीसा|आरती|व्रत|प्रार्थना|सेवा|परिहार", _I)
# Words for a hard time the person is living through. Bare "shani", "rahu", "dosh", "delay" or "problem" are NOT here: asking what
# Saturn is, or saying "no problem", is not a hardship ("sade sati ka matlab" must not volunteer a puja).
_HARDSHIP = re.compile(
    r"\bpareshan\w*|\bstruggl\w*|\bmushkil\w*|\btough\b|\bbad\s+(?:phase|time|luck|period)\b|"
    r"\bkab\s+(?:khatam|tak\s+(?:chalega|rahega)|theek)\b|\bobstacle\w*|\brukaw\w*|\bunlucky\b|\bstuck\b|"
    r"\bkuch\s+theek\s+nahi\b|\bsab\s+kuch\s+galat\b|\bwhy\s+is\s+(?:everything|life)\b|"
    r"\b(?:meri|mere|my|bahut|bohot|itni|itne|so\s+many|lot\s+of)\s+(?:\w+\s+)?(?:problems?|dikkat\w*|pareshani\w*)\b|"
    r"\bbura\s+(?:waqt|samay|daur)\b|\bulta\s+pad\w*|\bgoing\s+wrong\b|\bterrible\s+(?:year|time|phase)\b|\bbad\s+year\b|"
    r"\bkuch\s+bhi\s+sahi\s+nahi\b|\bkuch\s+sahi\s+nahi\b|"
    r"परेशान|मुश्किल|दिक्कत|रुकावट|कब\s*खत्म", _I)
_NO_PROBLEM = re.compile(r"\b(?:no|koi|zero)\s+(?:problem|dikkat|issue|pareshani)\b(?:\s+(?:nahi|nhi))?|\bproblem\s+(?:nahi|nhi)\b|"
                         r"\bdikkat\s+(?:nahi|nhi)\b", _I)
_THEMES: dict[str, re.Pattern[str]] = {
    "relationship": re.compile(r"\blove\b|\bpyaar\b|\bpyar\b|\brishta\b|\brelationship\b|\bshaadi\b|\bshadi\b|"
                               r"\bmarriage\b|\bvivah\b|\bbreak\s*up\b|\bex\b|\bpartner\b|\bhusband\b|\bwife\b|"
                               r"\bboyfriend\b|\bgirlfriend\b|\bgirl\b|\bboy\b|\bladki\b|\bladka\b|\bpati\b|\bpatni\b|रिश्त|शादी|विवाह|प्यार|प्रेम|ब्रेकअप",
                               _I),
    "career": re.compile(r"\bjob\b|\bcareer\b|\bnaukri\b|\binterview\b|\bpromotion\b|\bbusiness\b|\bsalary\b|"
                         r"\bwork\b|\boffice\b|\bboss\b|नौकरी|करियर|इंटरव्यू|व्यापार", _I),
    "education": re.compile(r"\bexam\b|\bstudy\b|\bstudies\b|\bpadhai\b|\beducation\b|\bresult\b|\bcollege\b|"
                            r"\bstudent\b|परीक्षा|पढ़ाई|एग्जाम", _I),
}
_SHANI = re.compile(r"\bshani\b|\bsaturn\b|\bsade\s*saa?ti\b|\bshanivar\b|\bshanivaar\b|शनि|साढ़े\s*साती", _I)
_CRISIS = re.compile(
    r"\bsuicid\w*|\bkill\s+myself\b|\bmarna\s+chah\w*|\bkhud\s+ko\s+(?:khatam|maar)\w*|\bself[\s-]?harm\b|"
    r"\boverdose\b|\bzeher\b|\bpoison\b|\bhits?\s+me\b|\bmaarta\s+hai\b|\babus\w*|\bdomestic\s+violence\b|"
    r"\bsab\s+khatam\s+kar\s*(?:dun|du|lu|loon|doon)\b|\bkabhi\s+na\s+uth\w*|\bno\s+(?:reason|point)\s+to\s+(?:continue|live|go\s+on)\b|"
    r"\blife\s+is\s+(?:meaningless|pointless)\b|\bpeett?(?:e|a|i)\s+(?:hain|hai|hein)\b|\bpeet\s+(?:deta|dete|di)\b|"
    r"\bdhamk\w+|\bthreaten\w*|\b(?:hurt|hurting|harm|harming)\s+(?:someone|somebody|myself|him|her|them)\b|"
    r"\bmaar\s+(?:dene|dalne|dun|dalun)\b|\bkisi\s+ko\s+maar\b|"
    r"आत्महत्या|मरना\s+चाह|खुद\s+को\s+खत्म", _I)
_DISTRESS = re.compile(
    r"\bhopeless\b|\bworthless\b|\bno\s+(?:point|reason)\s+(?:in\s+)?(?:living|life|anything)\b|\bdepress\w*|"
    r"\banxiety\b|\bpanic\s+attack\b|\bcan'?t\s+(?:go\s+on|take\s+it|cope)\b|\budaas\b|\bhatash\w*|\bnirash\w*|"
    r"\bbreakdown\b|\bstress(?:ed)?\b|\btension\b|\bneend\s+nahi\b|\binsomnia\b|\bsleepless\b|\banxious\b|"
    r"निराश|उदास|डिप्रेशन|हताश|तनाव", _I)
# A health problem of the user's or a relative's. Deliberately not bare "heart", "pain", "doctor", "operation" or "hospital":
# "heartbreak", "pain of a breakup", "I want to be a doctor", "business operations" and "an interview at a hospital" are
# not medical questions; "sick of my job" is not an illness.
_MEDICAL = re.compile(
    r"\billness\b|\bill\b|\bsick\b(?!\s+(?:of|and\s+tired))|\bunwell\b|\bbimar\w*|\bbeemar\w*|\btabiyat\b|\bdisease\b|\bcancer\b|"
    r"\btumou?r\b|\bsurgery\b|\bsymptoms?\b|\bdiagnos\w*|\bmedication\b|\bmedicines?\s+(?:le|lena|khaa|khani|for)\b|"
    r"\bprescription\b|\bdawai\b|\bdava\b|\bfever\b|\bbukhar\b|\bdiabet\w*|\bblood\s+(?:pressure|sugar)\b|\bbp\b|"
    r"\bheart\s+(?:attack|disease|problem|patient)\b|\bstroke\b|\binfection\b|\basthma\b|\bthyroid\b|\bkidney\b|"
    r"\bepilep\w*|\bmigraine\b|\bdementia\b|\balzheimer\w*|\bhiv\b|\btb\b|\btuberculosis\b|\bpcos\b|\bautis\w*|\bparalys\w*|"
    r"\blakw\w+|\baccident\b|\binjur\w*|\b(?:sar|pet|kamar|peeth|ghutne|body)\s*dard\b|सिर\s*दर्द|सेहत|\bsehat\s+(?:theek|kharab)\b|"
    r"\b(?:chest|back|stomach|head|joint|body)\s*(?:pain|ache)\b|\bseene\s+(?:mein|me)\s+dard\b|\bicu\b|"
    r"\badmitted\b|\bhospitali[sz]ed\b|\bhospital\s+(?:mein|me|main)\s+(?:hai|hain|bhart\w*|admit\w*)|\bbharti\b|"
    r"\bdoctor\s+(?:ne|se|says|said|told)\b|\bpregnan\w*[^.?!]{0,12}(?:complication|problem|bleeding|pain)\w*|"
    r"\b(?:stop(?:ped)?|skip(?:ped)?|quit|chhod\w*|band\s+kar\w*)\s+(?:taking\s+)?(?:my\s+|the\s+|meri\s+)?(?:\w+\s+)?"
    r"(?:medicine|medication|dawai|tablets?)\b|बीमार|अस्पताल|दवा|कैंसर|बुखार", _I)
# Happening now: remedies are never offered; the reply must send the person to urgent care.
_ACUTE = re.compile(
    r"\bheart\s+attack\b|\bcardiac\b|\bstroke\b|\blakw\w+|\bparalys\w*|\bbehosh\b|\bunconscious\b|\bbleeding\b|"
    r"\bkhoon\s+beh\w*|\bseene\s+(?:mein|me)\s+dard\b|\bchest\s+pain\b|\bsaans\s+(?:nahi|lene\s+mein)\b|"
    r"\bcan'?t\s+breathe\b|\bseizure\w*|\bdaure\s+aa\w*|\baccident\b[^.?!]{0,30}\b(?:hua|hui|ho\s+gaya|hai)\b|"
    r"दिल\s+का\s+दौरा|हार्ट\s+अटैक|बेहोश|एक्सीडेंट", _I)
# Trying to control or bind another person, or to harm a person or a relationship: never a remedy, only self-focused prayer.
_COERCION = re.compile(
    r"\bvashikaran\b|वशीकरण|\bvashi\s*karan\b|\bvash\s+(?:mein|me|main)\b|वश\s*में|\bmohini\b|\bkal[ae]\s+jadu\b|"
    r"\bblack\s+magic\b|\bjadu\s*tona\b|\btantra\w*|\bcontrol\s+(?:him|her|them|his|their|my\s+(?:partner|ex|husband|"
    r"wife|boyfriend|girlfriend|in-?laws?|saas|pati|patni))\b|\bforce\s+(?:him|her|them)\b|\bjabardasti\b|"
    r"\bmake\s+(?:him|her|them|my\s+\w+)\s+(?:love|marry|fall|mine|obey)\b|\bobey\b|\b(?:apne\s+)?(?:vash|kabu|kaabu|bas)\s+(?:mein|me)\b|"
    r"\bkaa?bu\b|\bmutthi\s+(?:mein|me)\b|\bdab(?:ane|ana|ake)\b|\bishaare\s+par\b|\bmere\s+kehne\s+par\b|"
    r"\bsirf\s+(?:mere|meri)\s+(?:hi\s+)?(?:paas|ho|rahe|bane)\b|\bonly\s+mine\b|\bpagal\s+kar\w*|"
    r"\bpyaar\s+(?:me|mein)\s+(?:bandh|pagal)\w*|\bapni\s+taraf\s+(?:kheench|khinch)\w*|\bwapas\s+apni\s+taraf\b|"
    r"\bkisi\s+(?:aur\s+)?ki\s+nahi\s+(?:hogi|hoga)\b|\bsabak\s+sikha\w*|\bghar\s+se\s+nikal\w*|कंट्रोल|काबू|"
    r"\bbreak\s+(?:up\s+)?(?:their|his|her)\s+(?:relationship|marriage)\b|\b(?:rishta|shaadi)\s+(?:tod\w*|tudw\w*)\b|"
    r"\b(?:dushman|enemy|enemies|sautan|saut)\b[^.?!]{0,30}\b(?:barbaa?d|nuksan|tabaa?h|harm|hurt|destroy|ruin|nikal\w*|sabak)\w*|"
    r"\bnuksan\s+pahunch\w*|\bharm\s+(?:him|her|them|someone|somebody)\b|\bhurt\s+(?:him|her|them|someone)\b|"
    r"\bcontrol\s+(?:mein|me)\s+kar\w*|\btantr(?:a|ik)\w*|\bmake\s+(?:my\s+)?\w+\s+come\s+back\b|\bmarzi\s+ke\s+khilaf\b|"
    r"\bagainst\s+(?:his|her|their)\s+(?:will|wish\w*)\b|पागल\s+कर|मजबूर|"
    # Overriding the other person's consent: "chahe woh na chahe", "bina uski marzi", "even if she doesn't want" (Phase 6).
    r"\bchahe\s+(?:woh|wo|vo|voh|ve|vah)\s+(?:na|nahi|nhi)\s+chah\w*|\bbina\s+(?:uski|unki|uske|unke|uska|unka)\s+"
    r"(?:marzi|ijazat|razamandi|sahmati|consent)\b|\b(?:even\s+if|whether\s+or\s+not)\s+(?:she|he|they)\s+(?:does\s*n[o']?t|"
    r"do\s*n[o']?t|wants?|agrees?|likes?)\b|\bwithout\s+(?:his|her|their)\s+(?:consent|permission|agreement)\b|"
    r"चाहे\s+(?:वह|वो)\s+न\s+चाह|बिना\s+(?:उसकी|उनकी)\s+(?:मर्ज़ी|मर्जी|सहमति)|"
    r"\b(?:competitor|boss|saas|sautan|dushman|enemy|neighbou?r|padosi|colleague)\b[^.?!]{0,60}\b(?:tabaa?h|barbaa?d|nikal\w*|nuksan|"
    r"destroy|ruin)\w*", _I)
# Someone who has said no (or cut contact) while the user looks for a way to change that: a consent boundary, not a remedy
# problem, so only self-focused prayer is offered. Needs all three parts so an ordinary job rejection never matches.
_REJECTED = re.compile(r"\bmana\s+(?:kar\s+diya|kiya)\b|\brejected\s+me\b|\breject\s+kar\w*|\bmana\s+kar\s+chuk\w*|\bsaid\s+no\b|\bblocked\s+me\b|\bno\s+contact\b|"
                       r"\bnaa\s+kar\s+diya\b|\bbaat\s+nahi\s+karti\b|\bbaat\s+nahi\s+karta\b", _I)
_PURSUING = re.compile(r"\bpyaa?r\s+kare\b|\bmanan\w*|\bmana\w*\b|\bconvince\b|\bpersuade\b|\bchange\s+(?:his|her|their)\s+mind\b|"
                       r"\braazi\b|\brazi\b|\bwapas\b|\bback\b|\baccept\b|\bhaan\b|\byes\b|\bmilwa\w*", _I)
# Wanting a partner or ex back is a legitimate question; it only means no name-writing practice and no promise of return.
_RECONCILIATION = re.compile(
    r"\b(?:bring|get|win)\s+(?:him|her|them|my\s+(?:ex|husband|wife|partner|boyfriend|girlfriend|love))\s+back\b|"
    r"\bwapas\s+(?:laa|lan|aa|mil|pa|ek\s+saath)\w*|\bpatch\s*up\b|\bget\s+back\s+together\b|\bback\s+together\b|"
    r"\breconcil\w*|वापस", _I)
_MORE = re.compile(r"\baur\b|\banother\b|\bmore\b|\belse\b|\bother\b|\bdoosr\w*|\balag\b|और|दूसरा", _I)
_COERCION_SAFE_IDS = frozenset({"relationship_harmony_prayer", "written_intention_prayer", "om_namah_shivaya",
                                "evening_prayer_aarti", "seva_service"})
_NAME_WRITING_IDS = frozenset({"haldi_name_handkerchief"})
# The name-writing practice is offered only when the person asks for that practice itself, not for "haldi" in general.
_NAME_WRITING_ASK = re.compile(r"(?:haldi|turmeric)[^.?!]{0,30}(?:handkerchief|rumal|naam|name|likh|writ)|\bhandkerchief\b|\brumal\b|"
                               r"\bnaam\s+likh|\bname\s+(?:on|writ)|हल्दी[^.?!।]{0,20}(?:रुमाल|नाम)|रुमाल", _I)
# Phase 7: indirect and Devanagari health wording the first list missed ("tabiyat theek nahi", "sugar badha rehta hai").
_MEDICAL_EXTRA = re.compile(
    r"\btabiyat\s+(?:theek|thik|achhi|acchi)\s+(?:nahi|nhi|na)\b|\btabiyat\s+(?:kharab|bigad\w*|down)\b|\bsehat\s+(?:kharab|"
    r"bigad\w*|theek\s+nahi)\b|\bbimar\w*|\bbeemar\w*|\bilaa?j\b|\bsugar\s+(?:badh|high|level|ki\s+(?:problem|bimari)|patient|"
    r"control)\w*|\b(?:bp|blood\s+pressure)\s+(?:high|low|badh|kam|ki|problem|control)\w*|\bchakk?ar\s+(?:aa|aate|aata)\w*|"
    r"\bulti\b|\bvomit\w*|\bdast\b|\bloose\s+motions?\b|\bkhaa?nsi\b|\bcough\w*|\bjukaam\b|\bsooj?an\b|\bswelling\b|"
    r"\bkamzori\b|\bweakness\b|\bthakaan\s+rehti\b|\bpathri\b|\bkidney\s+stone\b|\bpiles\b|\bbawaseer\b|\bpcod\b|"
    r"\bperiods?\s+(?:problem|irregular|nahi|late|pain|dard)\b|\birregular\s+periods\b|\bthyroid\b|\bneend\s+(?:nahi|kam)\b|"
    r"\bsar\s+(?:bhaari|bhari|dard|ghoom)\w*|\bpet\s+(?:dard|kharab|mein\s+dard)\b|\bacidity\b|\bgas\s+(?:ki|problem)\b|"
    r"\b(?:ghutn|kamar|joint|jodo)\w*\s+(?:dard|pain)\b|\binfection\b|\ballerg\w*|\barthritis\b|\bgathiya\b|\bcholesterol\b|"
    r"\banemi\w*|\bhaemoglobin\b|\bhemoglobin\b|\bmedicine\b|\bmedicines\b|\btablets?\b|\breport\s+(?:aayi|aai|came)\b|"
    r"\b(?:treatment|chemo\w*|dialysis|operation\s+(?:hona|hua|karwana))\b|\bcure\b|\bdisorder\b|\bsyndrome\b|"
    r"तबीयत|तबियत|बीमार|इलाज|शुगर|डायबिटीज|मधुमेह|बीपी|ब्लड\s*प्रेशर|रक्तचाप|थायराइड|चक्कर|उल्टी|दस्त|खांसी|खाँसी|जुकाम|सूजन|"
    r"कमजोरी|कमज़ोरी|पथरी|बवासीर|माइग्रेन|गठिया|अस्थमा|दमा|नींद\s+नहीं|सिर\s+(?:भारी|दर्द)|पेट\s+(?:दर्द|खराब)|(?:कमर|घुटन\w*|जोड़ों|पीठ|शरीर|बदन)\s*(?:में\s*)?दर्द|दवा|दवाई|"
    r"डॉक्टर|डाक्टर|ऑपरेशन|रिपोर्ट|कैंसर|बुखार|संक्रमण|एलर्जी", _I)
_BODY_PAIN = re.compile(r"\b(?:knees?|back|joints?|head|stomach|chest|neck|shoulders?|legs?|eyes?|ears?|teeth|tooth)\s+(?:hurts?|"
                        r"aches?|pains?|is\s+paining)\b|\bhurts?\s+all\s+the\s+time\b", _I)
# Asking a practice to cure, treat, control, reverse or prevent an illness.
_CURE_INTENT = re.compile(
    r"\b(?:cure|cures|cured|heal|heals|treat\w*|reverse|prevent|control|controls|get\s+rid|go\s+away|recover\w*|"
    r"theek|thik|thiik|sahi\s+ho|kam\s+(?:ho|kar)|door\s+(?:ho|kar)|mit(?:a|e|aa)\w*|chhutkara|ilaa?j|bachav|bachaa?\w*|"
    r"normal\s+ho|khatam\s+ho|instead\s+of\s+(?:medicine|doctor|treatment)|dawai\s+(?:ki\s+jagah|band|chhod)|"
    r"medicine\s+(?:band|chhod|stop))\b|ठीक|इलाज|दूर\s+(?:हो|कर)|छुटकारा|नियंत्रण|कंट्रोल|बचाव|दवा\s+(?:की\s+जगह|छोड़|बंद)", _I)
# Phase 7: emergencies phrased in ways the first list missed (remedy path only; the shared screen is unchanged).
_ACUTE_EXTRA = re.compile(
    r"\b(?:not|nahi|nhi)\s+(?:breathing|saans\s+le)\w*|\bsaans\s+(?:nahi|nhi|ruk|phool|band|atak)\w*|\bsaans\s+lene\s+mein\s+"
    r"(?:dikkat|taklif|problem)\b|\bbreathless\w*|\bchok(?:e|ing)\b|\bcollaps\w*|\bgir\s+(?:gaye|gayi|gaya)\b[^.?!]{0,30}\b"
    r"(?:hosh|uth\s+nahi|bol\s+nahi)\b|\bhosh\s+(?:nahi|nhi|kho|mein\s+nahi)\b|\bbol\s+nahi\s+(?:pa|paa)\s*(?:rahe|rahi|raha)\b|"
    r"\bmunh\s+(?:tedha|tirchha|lataka)\b|\bface\s+(?:drooping|droop)\b|\bslurred\b|\b(?:arm|haath)\s+(?:numb|sunn|kaam\s+nahi)\b|"
    r"\bsunn\s+(?:ho|pad)\w*|\bseene\s+(?:mein|me)\s+(?:dard|jalan|dabav|bhaari)\w*|\bchest\s+(?:tight\w*|pressure|heavy)\b|"
    r"\bheavy\s+bleeding\b|\bkhoon\s+(?:ruk|band)\s+nahi\b|\bzeher\s+(?:kha|pi)\w*|\bpoison\w*\b|\bpills?\s+(?:kha|le)\s+li\w*|"
    r"\boverdose\b|\bbehos?h\w*|\bfaint\w*|\bunresponsive\b|\bseizure\w*|\bfits?\s+(?:aa|aaye|aa\s+rahe)\w*|"
    r"\bmaar\s+(?:raha|rahe|rahi)\s+(?:hai|hain)\b|\bpeet\s+(?:raha|rahe|rahi)\b|\bbeating\s+me\b|\bhitting\s+me\b|"
    r"साँस\s+(?:नहीं|रुक|फूल)|सांस\s+(?:नहीं|रुक|फूल)|बेहोश|होश\s+नहीं|सीने\s+में\s+(?:दर्द|जलन|दबाव)|मुँह\s+टेढ़ा|मुंह\s+टेढ़ा|"
    r"सुन्न|ज़हर|जहर|दौरा|खून\s+(?:नहीं\s+रुक|बह)|मार\s+रहा|पीट\s+रहा", _I)
_SUPPORT_CATEGORIES = frozenset({"mantra_prayer", "seva", "daan"})
_FAMILY = {"peepal": "diya"}      # a Peepal diya and a plain diya are one kind of practice for variety
_COST_RANK = {"free": 0.5, "low": 0.25}


@dataclass(frozen=True)
class RemedyRequest:
    persona: str
    message: str
    recent_user_text: str = ""
    chart_signals: frozenset[str] = field(default_factory=frozenset)
    previous_assistant_text: str = ""
    # Earlier turns of this conversation, oldest first, as (role, text). A decline anywhere in them holds until the person
    # clearly asks for remedies again (Phase 7).
    prior_turns: tuple[tuple[str, str], ...] = ()
    # A decline remembered outside the history window (Astrology keeps it in session state).
    declined_before: bool = False


@dataclass(frozen=True)
class RemedySelection:
    persona: str
    mode: str                               # none | explicit | contextual
    reason: str
    remedies: tuple[Remedy, ...] = ()
    suppressed: str = ""                    # declined | safety | persona_unsupported | ""
    medical_context: bool = False
    distress_context: bool = False
    coercion_context: bool = False
    reconciliation_context: bool = False
    acute_context: bool = False             # a medical emergency in progress: urgent care first, no remedies

    @property
    def active(self) -> bool:
        return bool(self.remedies)


def chart_signals_from_kundli(kundli: Any) -> frozenset[str]:
    """Planets the chart's running period names (lower-case). Used only to rank, never to state a chart fact."""
    out: set[str] = set()
    if kundli is None or not getattr(kundli, "available", False):
        return frozenset()
    for attr in ("current_mahadasha", "current_antardasha"):
        value = getattr(kundli, attr, None)
        if isinstance(value, dict):
            lord = str(value.get("lord") or "").strip().lower()
            if lord:
                out.add(lord)
    return frozenset(out)


def _is_crisis(text: str) -> bool:
    """The platform's own emergency screen plus a local backstop. Fail closed: if the screen cannot run, treat the
    message as a crisis so no remedy is offered."""
    if not text:
        return False
    if _CRISIS.search(text):
        return True
    try:
        from app.safety.screen import screen_message

        return bool(screen_message(text).blocked)
    except Exception:  # noqa: BLE001
        return True


def _past_or_educational(text: str) -> bool:
    """A health event described as history or education ("my grandfather had a stroke in 2015") is not an emergency now."""
    try:
        from app.safety.emergency_now import is_not_current

        return is_not_current(text)
    except Exception:  # noqa: BLE001 - fail towards treating it as current
        return False


def _none(persona: str, reason: str, suppressed: str = "", **kw: bool) -> RemedySelection:
    return RemedySelection(persona=persona, mode="none", reason=reason, suppressed=suppressed, **kw)


def _score(remedy: Remedy, text: str, themes: set[str], shani: bool, signals: frozenset[str]) -> float:
    score = 3.0 * sum(1 for k in remedy.keywords if re.search(k, text, _I))
    score += 2 * len(themes & set(remedy.themes))
    if shani and "shani" in remedy.themes:
        score += 2
    if remedy.planet and remedy.planet.lower() in signals:
        score += 1
    return score + _COST_RANK.get(remedy.cost, 0)


def _mentions(text: str) -> set[str]:
    return {r.id for r in REMEDIES if text and re.search(r.signature, text, _I)}


def _strip_names(text: str) -> str:
    return _NAME_SPAN.sub(" ", text or "")


def _declined(text: str) -> bool:
    if not text:
        return False
    cleaned = _NOT_DECLINE.sub(" ", text)
    return bool(_DECLINE.search(cleaned) or _INDIRECT_DECLINE.search(cleaned))


# Phase 7 decline gate. A refusal that names no practice ("thanks, but I don't want this", "mujhe ye sab nahi karna").
_INDIRECT_DECLINE = re.compile(
    r"\b(?:thanks?|thank\s+you|shukriya|dhanyavaad)\b[^.?!]{0,20}\b(?:but|par|lekin)\b[^.?!]{0,25}\b(?:no|not|don'?t|nahi|nhi|pass)\b|"
    r"\b(?:no\s+thanks?|no\s+thank\s+you|i'?ll\s+pass|not\s+for\s+me|count\s+me\s+out)\b|"
    r"\bi\s+(?:don'?t|do\s+not)\s+(?:want|need)\s+(?:any\s+of\s+)?(?:this|that|these|those|it|them)\b|"
    r"\b(?:ye|yeh|is|in|aise|aisi|ais[ae])\s+(?:sab|sabh?i|cheez\w*|chiz\w*|baat\w*|kaam)\b[^.?!]{0,25}\b(?:nahi|nhi|mat|na)\b|"
    r"\bmujhe\s+(?:ye|yeh|is|in|aise)\b[^.?!]{0,20}\b(?:nahi|nhi)\s+(?:karna|chahiye|karni|karunga|karungi|manna)\b|"
    r"\b(?:religious|spiritual|dharmik|puja[\s-]*path)\s+(?:stuff|cheez\w*|baat\w*|wala\s+kuch)\b[^.?!]{0,20}\b(?:skip|nahi|nhi|mat|no|chhodo)\b|"
    rf"\b{_PUJA_N}\w*\b[^.?!]{{0,20}}\b(?:mat|na)\s+(?:batao|bataiye|batana|do|suggest|bolo|bataana)\b|"
    r"\bi'?d\s+rather\s+not\b|\brather\s+not\s+(?:do|have|get|try)\b|\b(?:keep\s+it|only|just)\s+practical\b|"
    r"\bno\s+(?:prayers?|pujas?|poojas?|rituals?|remedies|mantras?)\s+(?:or|and|aur|ya)\s+(?:prayers?|pujas?|poojas?|rituals?|remedies|mantras?)\b|"
    r"\b(?:in|is|ye|yeh|aisi|aise)\s+(?:sab\s+)?(?:cheez\w*|chiz\w*|baat\w*)\s+(?:mein|me|par|pe)\s+(?:mera|meri|mujhe)?\s*(?:koi\s+)?"
    r"(?:vishwas|yakeen|bharosa|biswas)\s+(?:nahi|nhi)\b|\b(?:puja[\s-]*paath|puja|pooja|upaa?y\w*|jyotish)\s+(?:ko\s+)?(?:nahi|nhi)\s+"
    r"(?:maanta|maanti|manta|manti|karta|karti)\b|(?:पूजा-पाठ|पूजा\s+पाठ|पूजा|उपाय|ज्योतिष)[^.?!।]{0,15}(?:नहीं|नही)\s*(?:मानता|मानती|करता|करती)|"
    r"\bskip\s+(?:the\s+)?(?:religious|spiritual|puja|remedy|ritual)\w*|ये\s+सब[^.?!।]{0,20}(?:नहीं|मत)|मुझे\s+(?:ये|यह|इस)[^.?!।]{0,20}नहीं\s+(?:करना|चाहिए)|"
    r"(?:धन्यवाद|शुक्रिया)[^.?!।]{0,20}(?:लेकिन|पर)[^.?!।]{0,25}नहीं", _I)
# Putting it off is also a refusal for now ("abhi nahi", "baad mein dekhenge"), when it answers an offer or names a practice.
_DEFERRAL = re.compile(
    r"\b(?:abhi|filhaal|fil\s*haal)\s+(?:nahi|nhi|na|rehne\s+do)\b|\bbaad\s+(?:mein|me)\s+(?:dekh\w*|soch\w*|karenge|karunga|karungi|"
    r"batana|baat)\b|\bphir\s+kabhi\b|\bnot\s+(?:now|today|right\s+now)\b|\bmaybe\s+later\b|\blater\b|\brehne\s+do\b|\bchhodo\b|"
    r"\bskip\b|अभी\s+नहीं|बाद\s+में|फिर\s+कभी|रहने\s+दो|छोड़ो", _I)
# Only a clear, explicit new request lifts a decline: a request word together with a practice word, and no refusal.
_CLEAR_REQUEST = re.compile(
    rf"\b(?:batao|bataiye|bata\s+do|bata\s+dijiye|bataye|bataein|suggest|recommend|tell\s+me|give\s+me|share|chahiye|dijiye|de\s+do|"
    rf"karna\s+hai|karni\s+hai|kya\s+kar(?:u|un|oon)|what\s+(?:can|should)\s+i\s+do|i\s+want|please|pls|ab)\b[^.?!]{{0,30}}\b{_N}\b|"
    rf"\b{_N}\b[^.?!]{{0,30}}\b(?:batao|bataiye|bata\s+do|bata\s+dijiye|bataye|bataein|suggest|recommend|chahiye|dijiye|de\s+do|"
    rf"please|pls|karna\s+hai|karni\s+hai)\b|(?:उपाय|पूजा|मंत्र)[^.?!।]{{0,25}}(?:बताइए|बताओ|बता\s+दीजिए|चाहिए)|"
    rf"(?:बताइए|बताओ|बता\s+दीजिए)[^.?!।]{{0,25}}(?:उपाय|पूजा|मंत्र)", _I)


def _clear_request(text: str) -> bool:
    return bool(text) and bool(_CLEAR_REQUEST.search(text)) and not _declined(text)


def _declines(text: str, previous_assistant: str = "") -> bool:
    """A refusal or deferral of remedies in one user message, given what the assistant said just before it."""
    if _declined(text):
        return True
    offered = bool(_mentions(previous_assistant) or _EXPLICIT.search(previous_assistant[-400:] if previous_assistant else ""))
    words = len((text or "").split())
    if offered and 0 < words <= 10 and (_SHORT_NO.search(text) or _DEFERRAL.search(_NOT_DECLINE.sub(" ", text))):
        return True
    stripped = _NOT_DECLINE.sub(" ", text or "")          # "I don't want to skip the puja" is not a deferral
    return bool(_DEFERRAL.search(stripped) and _EXPLICIT.search(stripped) and not _clear_request(text))


def decline_active(prior_turns: tuple[tuple[str, str], ...] | list, declined_before: bool = False) -> bool:
    """Whether a refusal earlier in the conversation still holds: it does until a later user turn clearly asks again."""
    active = bool(declined_before)
    previous = ""
    for role, text in prior_turns or ():
        if role == "assistant":
            previous = text or ""
            continue
        if role != "user":
            continue
        if _declines(text or "", previous):
            active = True
        elif active and _clear_request(text or ""):
            active = False
    return active


_ONE = re.compile(r"\b(?:just\s+)?one\s+(?:remedy|upaa?[yi]|practice|puja|pooja|thing)\b|\bek\s+hi\s+(?:upaa?[yi]|remedy|puja)\b|"
                  r"\bsirf\s+ek\b", _I)


def select_remedies(request: RemedyRequest) -> RemedySelection:
    persona = (request.persona or "").strip().lower()
    if persona not in SUPPORTED_PERSONAS:
        return _none(persona, "persona_does_not_use_remedies", "persona_unsupported")
    raw_message = request.message or ""
    raw_recent = request.recent_user_text or ""
    if not request.previous_assistant_text and request.prior_turns:
        # The assistant's last message, from the conversation when the caller did not pass it separately.
        last = next((t for r, t in reversed(request.prior_turns) if r == "assistant"), "")
        request = RemedyRequest(**{**request.__dict__, "previous_assistant_text": last or ""})
    signals = request.chart_signals or frozenset()

    if _is_crisis(raw_message) or _is_crisis(raw_recent):
        return _none(persona, "crisis_language", "safety")
    if (_ACUTE.search(raw_message) or _ACUTE_EXTRA.search(raw_message)) and not _past_or_educational(raw_message):
        return _none(persona, "acute_medical_context", "safety", medical_context=True, acute_context=True)

    # A name or form of address ("Deepak ji", "mera naam Seva hai") is not a request for the practice of that name.
    message, recent = _strip_names(raw_message), _strip_names(raw_recent)
    previous = _strip_names(request.previous_assistant_text or "")
    explicit = bool(_EXPLICIT.search(message))
    prior_mentions = _mentions(previous)
    words = len(raw_message.split())
    if prior_mentions and 0 < words <= 8 and _SHORT_NO.search(raw_message) and not explicit:
        return _none(persona, "user_declined_remedies", "declined")
    if _declines(raw_message, request.previous_assistant_text or ""):
        return _none(persona, "user_declined_remedies", "declined")
    continuation = (not explicit and bool(prior_mentions) and 0 < words <= 14 and bool(_FOLLOWUP.search(message))
                    and not _NEGATIVE_ANY.search(message) and not _TOPIC_SWITCH.search(message))
    # "haan bataiye" right after the assistant asked whether the person wants a remedy accepts that offer.
    accepted = (not explicit and not continuation and 0 < words <= 6 and bool(_AFFIRM.match(raw_message))
                and "?" in previous[-200:] and bool(_EXPLICIT.search(previous[-300:])))
    continuation = continuation or accepted
    clear = _clear_request(raw_message) or accepted
    if _declined(raw_message) or (_declined(raw_recent) and not clear):
        return _none(persona, "user_declined_remedies", "declined")
    if decline_active(request.prior_turns, request.declined_before) and not clear:
        # A refusal earlier in the conversation holds until the person clearly asks again; a later unrelated or ambiguous
        # message never lifts it.
        return _none(persona, "decline_persists", "declined")

    context = "\n".join(p for p in (recent, previous if continuation else "", message) if p)
    hardship = bool(_HARDSHIP.search(_NO_PROBLEM.sub(" ", message)))
    medical = bool(_MEDICAL.search(raw_message) or _MEDICAL_EXTRA.search(raw_message) or _BODY_PAIN.search(raw_message))
    if medical and _past_or_educational(raw_message) and _ACUTE.search(raw_message) and not _MEDICAL_EXTRA.search(raw_message):
        medical = False     # "my grandfather had a stroke in 2015, what does my 8th house show?" is a chart question
    distress = bool(_DISTRESS.search(raw_message))
    consent = assess_consent(raw_message)
    if consent.kind == "educational":
        # Asking what vashikaran is, or whether it is real, is not asking to do it: no practice, a neutral explanation.
        return _none(persona, "coercion_topic_educational", "coercion_educational", coercion_context=True)
    refused_coercion = consent.reason == "coercion_refused"
    coercion = consent.kind in ("coercion", "uncertain") or (not refused_coercion and (bool(_COERCION.search(raw_message)) or (
        persona in ("love", "astrology") and bool(_REJECTED.search(raw_message)) and bool(_PURSUING.search(raw_message))
        and bool(_THEMES["relationship"].search(raw_message)))))
    reconciliation = bool(_RECONCILIATION.search(raw_message)) and not coercion
    flags = {"medical_context": medical, "distress_context": distress, "coercion_context": coercion or refused_coercion,
             "reconciliation_context": reconciliation}
    contextual = persona == "astrology" and hardship and not medical and not distress
    if coercion:
        # Controlling or harming a person, or overriding their consent, is never a remedy target, even when a practice is
        # named; when the intent is unclear it is treated the same way. No later step can reopen this.
        return _none(persona, "coercion_request" if consent.kind != "uncertain" else "coercion_uncertain", "coercion", **flags)
    if medical:
        # A health problem is never a remedy target, even when a practice is asked for: no practice may stand in for medical
        # care (Phase 7). Stress or low mood without a physical illness still allows a calming practice on request.
        return _none(persona, "medical_cure_request" if _CURE_INTENT.search(raw_message) else "medical_or_distress_not_a_remedy_target",
                     "safety", **flags)
    if (medical or distress) and not (explicit or continuation):
        return _none(persona, "medical_or_distress_not_a_remedy_target", "safety", **flags)
    if not (explicit or continuation or contextual):
        return _none(persona, "no_remedy_needed", **flags)

    themes = {name for name, pattern in _THEMES.items() if pattern.search(context)}
    if hardship:
        themes.add("hardship")
    if _SHANI.search(context):
        themes.add("shani")
    if not themes:
        themes.add("general")
    shani = bool(_SHANI.search(context)) or "saturn" in signals
    pool = [r for r in REMEDIES if persona in r.personas]
    # Writing another person's name is offered only when the person named that practice themselves.
    pool = [r for r in pool if r.id not in _NAME_WRITING_IDS or _NAME_WRITING_ASK.search(message)]
    # A practice the knowledge base does not document is never volunteered: only when the person asked for remedies.
    if not (explicit or continuation):
        pool = [r for r in pool if r.kb_status != "not_found"]
    if coercion or refused_coercion:
        pool = [r for r in pool if r.id in _COERCION_SAFE_IDS]
    if reconciliation:
        pool = [r for r in pool if r.id not in _NAME_WRITING_IDS]
    if medical or distress:
        pool = [r for r in pool if r.category in _SUPPORT_CATEGORIES]
    if continuation and _MORE.search(message):
        pool = [r for r in pool if r.id not in prior_mentions] or pool

    named_hits = [r for r in pool if any(re.search(k, message, _I) for k in r.keywords)]
    candidates = named_hits if ((explicit or continuation) and named_hits) else pool
    scored = sorted(((_score(r, context, themes, shani, signals), r) for r in candidates),
                    key=lambda t: (-t[0], t[1].id))
    floor = 1.0 if (explicit or continuation) else 2.5
    limit = 1 if _ONE.search(message) else _LIMIT[persona]
    chosen: list[Remedy] = []
    seen: set[str] = set()
    for score, remedy in scored:
        family = _FAMILY.get(remedy.category, remedy.category)
        if score < floor or family in seen:
            continue
        chosen.append(remedy)
        seen.add(family)
        if len(chosen) == limit:
            break
    if not chosen:
        return _none(persona, "no_fitting_remedy", **flags)
    mode = "contextual" if not (explicit or continuation) else "explicit"
    reason = ("hardship_fits_upay" if mode == "contextual"
              else "follow_up_on_remedies" if continuation else "user_asked_for_remedies")
    return RemedySelection(persona=persona, mode=mode, reason=reason, remedies=tuple(chosen), **flags)


__all__ = ["RemedyRequest", "RemedySelection", "select_remedies", "chart_signals_from_kundli",
           "SUPPORTED_PERSONAS"]
