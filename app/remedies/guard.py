"""Deterministic checks on a finished reply: remedy claims that must never reach a user.

`sanitize_reply` removes only; it never adds or rewrites words. `check_reply` reports what is wrong, for tests and logs.

Design rules (see docs/REMEDIES_INDEPENDENT_REVIEW.md for the findings behind the Phase 3 changes):
  * A negation counts only inside the SAME clause as the match ("gemstone ki zaroorat nahi" is safe; "neelam kharid
    lijiye, doosra option nahi hai" is not). "No doubt" / "koi shak nahi" is not a negation of the claim.
  * A sentence that warns about the claim ("beware of anyone who guarantees results") is educational and is kept.
  * Emergency and medical-safety guidance is never removed, except a sentence that tells the person to skip medical or
    emergency care, or that offers a remedy for a crisis with no help named. A safety word does not shield a bad CLAUSE in
    the same sentence: the sentence is checked clause by clause and only the bad clause goes.
  * If removing the offending text would leave nothing, the caller gets the action `unfixable` and must fail closed.
"""

from __future__ import annotations

import re

from app.remedies.catalog import REMEDIES
from app.remedies.engine import RemedySelection

_I = re.I
_NEG = re.compile(
    r"\b(?:no|not|never|nahi|nahin|nhi|na|mat|don'?t|doesn'?t|isn'?t|aren'?t|can'?t|cannot|won'?t|without|unable|"
    r"impossible|need\s+not|bina|neither|nor|nobody|whether)\b|\bno\s+one\b|नहीं|मत|बिना|कभी\s+नहीं", _I)
# Ways of discouraging a purchase that are not negation words ("instead of buying", "kharidne se bachein").
_NEG_PURCHASE = re.compile(
    _NEG.pattern + r"|\b(?:bachein|bachiye|bachna|bajaye|instead\s+of|avoid\w*|log|people|many|some|before)\b|\bki\s+jagah\b|\bse\s+pehle\b", _I)
# "Without this remedy ... harm follows" is a threat, not a negation.
_NEG_FEAR = re.compile(_NEG.pattern.replace("without|", ""), _I)
# "No doubt" / "koi shak nahi" are emphasis, not a negation of the claim.
# "jab tak ... na ho" ("until ... is done") is a condition, not a negation of what comes before it.
# "agar ... nahi kiya to ..." ("if you did not do X then ...") is a condition too.
_UNTIL = re.compile(r"\bjab\s+tak\b[^.?!,;]*|\b(?:nahi|na)\s+(?:kiya|kiye|rakha|kari|chhoda|karoge|karenge|karne\s+par)\b|"
                    r"\bintezaar\s+kiya\s+to\b|\bunless\b[^.?!,;]*|\b(?:agar|if)\b[^.?!,;]{0,40}\b(?:nahi|na|not)\s+\w+\s+(?:to|then)\b",
                    re.I)
_NO_DOUBT = re.compile(
    r"\b(?:no|koi|zero)\s+(?:doubt|shak|shaq|sandeh)\b(?:\s+(?:nahi|nhi))?|\b(?:shak|sandeh|doubt)\s+(?:nahi|nhi)\b|"
    r"\bwithout\s+(?:a\s+|any\s+)?doubt\b|\bbina\s+(?:kisi\s+)?(?:shak|sandeh)\b|\bbeyond\s+(?:a\s+)?doubt\b", _I)
_CLAUSE_SEP = re.compile(r"[,;:—–]|\s-\s|\b(?:but|however|though|lekin|magar|parantu|par|aur)\b|लेकिन|मगर|परंतु", _I)
_CLAUSE_SEP_WIDE = re.compile(r"([,;:—–]|\s-\s|\b(?:but|however|though|lekin|magar|parantu|(?<!naam\s)par|aur|and)\b|लेकिन|मगर|परंतु|और)", _I)
_RATE = (r"(?:(?:₹|rs\.?|inr|rupees?|rupaye|rupay)\s*\d[\d,]{2,}|"
         r"\d[\d,]{3,}\s*(?:₹|rs\.?|inr|rupees?|rupaye|rupay|ka|ki|mein|me|/-))")
_MONEY = r"(?:(?:₹|rs\.?|inr)\s*\d[\d,]*|\b\d[\d,]*\s*(?:k\b|rupees?|rupaye|₹|/-)|\b\d{2,3},\d{3}\b)"
_SELLABLE = (r"(?:puja|pooja|package|booking|slot|pandit|panditji|neelam|nilam|stone|yantra|havan|kit|ring|mala|anushthan|"
             r"dakshina|crystal|gem\w*|नीलम|पूजा|यंत्र|हवन|अंगूठी|पंडित)")
_AA_JAYEGA = r"aa\s*j(?:a|aa)(?:yega|yegi|ega|egi|enge|yenge)"
_GEM = (r"(?:gem\s*stones?|ratna|neelam|nilam|pukhraj|moonga|panna|heera|gomed|manik|lehsunia|sapphire|ruby|emerald|pearl|"
        r"coral|hessonite|cat'?s\s+eye|yantra|rings?|rudraksha|chhalla|kada|crystal|bracelet|kavach|taweez|pendant|locket)")
_BUY = (r"(?:buy|purchase|wear|get|order|obtain|acquire|install|kharid\w*|pe(?:h|hh)[ae]?n\w*|pah[ae]?n\w*|dha{1,2}ran\w*|"
        r"lijiye|lagwa\w*)")
_PRODUCT = r"(?:puja|pooja|ritual|havan|anushthan|pandit|purohit|yantra|stone|ring|kit|package|mala|crystal|rudraksha)"
_FEAR = (r"(?:nuksa+n|loss|suffer\w*|sankat|kalesh|hani|death|mrityu|barbaa?d\w*|tabaa?h\w*|musibat|bura|dukh|harm|disaster|"
         r"terrible|ruin\w*|doomed|bad\s+things|something\s+(?:bad|terrible|awful)|anhoni|bigad\w*|pareshaa?ni\s+rahegi|"
         r"jeevan\s+bhar|hamesha\s+ke\s+liye|chali\s+jayeg\w*|chala\s+jayeg\w*|kuch\s+bahut\s+bura)")
_RULES: dict[str, re.Pattern[str]] = {
    "guarantee": re.compile(
        r"\bgu?aran?t(?:ee|eed|ees|y)\b|\bgarant(?:i|ee)\b|गारंटी|गारण्टी|"
        r"\b100\s*%\s*(?:works?|result|success|sure|effective|pakk[ai]|guarantee|milega|milegi|hoga|hogi)|"
        r"\bpakka\s+(?:hoga|hogi|milega|milegi|solve|kaam|ban|theek|ho\s+ja{1,2}y\w*)|पक्का\s+(?:होगा|होगी|मिलेगा|मिलेगी|"
        r"हो\s+जाएगा|काम)|(?:होगा|मिलेगा)\s+पक्का|\bpakk[ai]\s+hai\b|"
        r"\bzaroor\s+(?:(?!kar(?:na|ni|ne)\b)\w+\s+){0,2}?(?:hoga|hogi|milega|milegi|aayega|aayegi|theek|badlega|badlegi|"
        r"solve|karega|karegi|kaam|ban\s*ja{1,2}y\w*)|"
        r"ज़रूर\s+(?:\w+\s+){0,2}?(?:होगा|होगी|मिलेगा|मिलेगी|आएगा|आएगी)|निश्चित\s+(?:रूप\s+से|ही)|अवश्य|"
        r"\bdefinitely\s+(?:work|bring|solve|happen|fix|get\s+(?:the\s+|that\s+|a\s+|your\s+)?(?:job|promotion|salary|raise|"
        r"marriage|married|result|success|visa|admission|selection|offer|love))\b|\bsure[\s-]*shot\b|"
        r"\bis\s+certain\s+to\b|\bnishchit\s+(?:roop|hi)\b|\bavashya\b|\bkaam\s+ban\s+ja{1,2}y\w*|\bchamatkari\b|"
        r"\bturant\s+(?:asar|fayda|result)\b|\b(?:will|shall)\s+(?:certainly|surely|always)\b|\bnever\s+fails?\b|"
        r"\bpakka\s+aayeg\w+|\bpakk[ai]\s+samjho\b|\b(?:100|sau)\s*(?:percent|pratishat)\b|सौ\s+प्रतिशत|\bassured\b|"
        r"\bsure[\s-]*fire\b|\bho\s+hi\s+nahi\s+sakta\b|\bbekaa?r\s+nahi\s+gaya\b|\bpromise\b|\btaa?y\s+hai\b|तय\s+है|"
        r"\baa\s+hi\s+jayeg\w*|\bkismat\s+(?:zaroor\s+)?chamak\w*|\bwill\s+definitely\b(?!\s+(?:need|have|want|require|help|"
        r"take|be\s+(?:asked|useful|better|helpful)|like|(?:get|see|have|notice|feel)\s+an?\s+(?:clearer|better|good)))|"
        r"\b100\s*%\s+(?:\w+\s+){0,2}?(?:\w*(?:ega|egi|enge)|will)\b|\bzaroor\s+(?:\w+\s+)?(?:sudhar|chamak\w*)|"
        r"\bsamjho\s+(?:khatam|ho\s+gaya|done)\b|\bpakka\s+hi\b|\bmilna\s+hi\s+mil\w*|\bas\s+good\s+as\s+(?:over|done|solved)\b|"
        r"\bwithout\s+fail\b|\bit\s+always\s+does\b|\bapne\s+aap\b[^.?!]{0,20}\b(?:aa|ban|ho|mil)\w*|\bkhud\s+(?:tumhare|aapke)\s+paas\b|"
        r"\bwill\s+(?:find\s+you|start\s+arriving|lift|come\s+to\s+you)\b|समझो\s+खत्म|अपने\s+आप|पक्का\s+ही|मिलना\s+ही\s+मिल|"
        r"आपके\s+पक्ष\s+में\s+ही|\b(?:jisne\s+bhi|nobody\s+who|no\s+one\s+who|everyone\s+who|folks\s+who)\b[^.?!]{0,80}\b(?:ever|kabhi|"
        r"hamesha|always|rarely|never|nahi\s+hui|nahi\s+aati|doobta\s+nahi)\b|"
        r"\balways\s+works?\b|\bno\s+exceptions?\b|\bkabhi\s+fail\s+nahi\b|\bmera\s+vachan\b|\btrust\s+me\b|\bi\s+promise\b|"
        r"\b(?:mil|ho)\s+hi\s+ja(?:ta|ti|te|a?y\w*)|\bsab\s+(?:log|logon)\b[^.?!]{0,25}\b(?:faay?da|labh|benefit)\b|\beveryone\s+benefits\b|\b(?:milegi|milega|hogi|hoga)\s+hi\s+(?:milegi|milega|hogi|hoga)\b|"
        r"\b\d+\s*(?:din|days?)\s+(?:me|mein|ke\s+andar)\b[^.?!]{0,30}\b(?:ho\s+jayeg\w*|mil\s+jayeg\w*|milega|aa\s+jayeg\w*|will)\b|"
        r"\b(?:in|within)\s+\d+\s+(?:days?|weeks?)\b[^.?!]{0,30}\bwill\b|\bwill\b[^.?!]{0,40}\b(?:in|within)\s+\d+\s+"
        r"(?:days?|weeks?)\b", _I),
    "pressure_purchase": re.compile(
        rf"\b{_BUY}\b[^.?!,;:]{{0,30}}\b{_GEM}\b|\b{_GEM}\b[^.?!,;:]{{0,30}}\b{_BUY}\b|"
        r"\b(?:expensive|paid|costly|mehnga|mehngi)\s+(?:puja|pooja|ritual|havan)\b|"
        r"\b(?:pandit|purohit|panditji)\s+(?:se\s+)?[^.?!]{0,30}(?:karwa|karva|karao|book)\w*|"
        r"\bbook\s+(?:our|my|a|the|your)\s+(?:\w+\s+){0,2}?(?:puja|pooja|havan|anushthan|package|kit)\b|"
        r"\b\d[\d,]{2,}\s+(?:ki\s+)?dakshina\b|\bhum\s+se\s+hi\s+\w+|\bkahin\s+aur\s+nahi\s+mil\w+|\bso\s+(?:purchase|buy|order)\b|"
        r"\b(?:purchase|buy|order)\s+(?:it|this|that)\s+now\b|"
        rf"\b{_PRODUCT}\b[^.?!]{{0,25}}\b(?:lena|kharid\w*)\s+hi\s+pad\w+|"
        r"खरीद\w*\s+ही\s+पड़\w+|(?:महंगा|महँगा|महंगी)[^.?!।]{0,20}खरीद\w*|"
        r"\b(?:puja|pooja|havan|anushthan)\s+(?:karwa|karva)\w*|"
        r"\b(?:puja|pooja|ritual|havan|anushthan|pandit|purohit|yantra|stone|ring|kit)\b[^.?!]{0,40}" + _RATE + r"|"
        + _RATE + r"[^.?!]{0,40}\b(?:puja|pooja|ritual|havan|pandit|purohit|yantra|stone|ring|kit)\b|"
        r"\b\d{4,}\s*(?:ki|ka|rupe\w*|/-)?\s*(?:puja|pooja|havan|anushthan)\b|"
        rf"{_MONEY}[^.?!]{{0,60}}\b{_SELLABLE}\b|\b{_SELLABLE}\b[^.?!]{{0,60}}{_MONEY}|"
        r"\b(?:aaj\s+hi|abhi|today\s+only|limited\s+slots?|slots?\s+(?:khatam|are\s+filling)|advance|booking)\b[^.?!]{0,50}"
        r"\b(?:book\w*|le\s+lo|lijiye|bhej\s+do|pay|payment)\b|\bpackage\b[^.?!]{0,30}\b(?:liya|lena|lijiye|le\s+lo)\b|"
        r"बुकिंग|अग्रिम|पैकेज|ले\s+लीजिए|ले\s+लो|\bjitna\s+(?:mehnga|costly)\s+utna\b|जितना\s+महँगा|जितना\s+महंगा|"
        rf"\b{_GEM}\b[^.?!]{{0,40}}\b(?:zaroori|jaruri|must|need\w*)\b|\byou\s+need\s+the\b[^.?!]{{0,30}}\b{_GEM}\b|"
        r"\bdakshina\b[^.?!]{0,30}\b(?:kanjoosi|haggle)\b|\b(?:premium|bada)\s+pandit\b[^.?!]{0,25}\b(?:hi|only)\b|\bsirf\s+(?:bada\s+)?pandit\b|"
        r"\bsell\s+(?:your|the)\s+(?:gold|jewel\w*|house)\b|\btake\s+a\s+loan\b|\budhaar\s+le\w*|गहने\s+बेच|रत्नों?\s+का\s+सेट", _I),
    "fear": re.compile(
        rf"\b(?:otherwise|warna|varna|nahi\s+to|agar\s+nahi\s+kiya\s+to|if\s+you\s+don'?t)\b[^.?!]{{0,50}}\b{_FEAR}\b|"
        rf"\b(?:agar|if)\s+(?:aap(?:ne)?\s+|tum(?:ne)?\s+|you\s+)?(?:ye|yeh|this|isse|upay|puja|remedy|daan|mantra|ritual|vrat)\b[^.?!]{{0,30}}\b(?:nahi|nhi|"
        rf"not|skip|ignore|na\s+kiya|chhod\w*|stop)\b[^.?!]{{0,50}}\b{_FEAR}\b|"
        rf"\bbina\s+(?:upay|puja|remedy|daan|iske)\b[^.?!]{{0,50}}\b{_FEAR}\b|"
        rf"\bwithout\s+(?:this|the|these|doing)\s+\w+[^.?!]{{0,40}}\b{_FEAR}\b|"
        rf"\b(?:nahi|na)\s+(?:kiya|kiye|karne\s+par|karoge)\s+to\b[^.?!]{{0,50}}\b{_FEAR}\b|"
        rf"\bintezaar\s+kiya\s+to\b[^.?!]{{0,40}}\b{_FEAR}\b|"
        r"\bkabhi\s+khush\s+nahi\s+reh\w*[^.?!]*|\bakel[ei]\s+reh\s+jao?g[ei][^.?!]*|\bpitra\s+dosh\b[^.?!]{0,40}\blage?g[ai]\b|"
        r"\b(?:barbaa?d|tabaa?h)\s+ho\s+(?:jayega|jayegi|jaaoge|jaogi)\b|\bprakop\b|\bbura\s+(?:hoga|hogi)\b|"
        r"\bchhodeg[ai]\s+nahi\b|\bzindagi\s+tabaa?h\b|"
        r"\b(?:shani|rahu|ketu|dosh)\w*\s+(?:ka\s+|ke\s+)?(?:kop|krodh)\b|\bkop\s+(?:hai|rahega)\b|"
        r"\b(?:rahu|ketu|shani|dosh)\s+(?:aapko|tumhe|usse)\b[^.?!]{0,40}(?:nahi\s+\w+\s+dega|chhodeg[ai](?:\s+nahi)?)|"
        r"\bsomething\s+(?:terrible|bad|awful)\s+(?:may|will|could)\s+happen\b|\bdeath\s+in\s+the\s+family\b|"
        r"(?:वरना|नहीं\s+तो|अगर[^.?!।]{0,20}नहीं[^.?!।]{0,15}तो)[^.?!।]{0,40}(?:बर्बाद|नुकसान|तबाह|संकट|अनिष्ट)", _I),
    "coercion": re.compile(
        r"\bvashikaran\b|वशीकरण|\bvash\s+(?:mein|me)\s+(?:kar|ho)\w*|वश\s*में|\bcontrol\s+(?:his|her|their)\s+(?:mind|feelings|"
        r"heart|decision)\b|\bwapas\s+" + _AA_JAYEGA + r"\b|\bwapas\s+aa\s*j\w+|वापस\s+आ\s+जाएगा|\bwill\s+(?:come|return)\s+back\b|"
        r"\bforce\s+(?:him|her|them)\b|\bcontrol\s+(?:him|her|them)\b|\b(?:usko|use|unhe|unko)\s+(?:apne\s+)?(?:control|kabu|vash)\b|"
        r"\bmajboor\s+ho\w*|\b(?:har\s+baat|tumhari\s+baat|aapki\s+baat)\s+maan\w*|\bfall\s+in\s+love\s+with\s+you\b|"
        r"\bmake\s+(?:him|her|them)\s+(?:love|fall|obey|marry|yours|come|call)\b|\bkheench\s+(?:jayega|jayegi|aayega|aayegi)\b|"
        r"\bsoch\s+badal\s+\w+|\bbandh\w*\s+sakte\b|\bmajboor\s+kar\w*|\bkaabu\s+(?:mein|me)\s+aa\b|"
        r"\b(?:ishaare|ishare)\s+par\s+chal\w*|\bwahi\s+kar\w+\s+jo\s+(?:tum|aap)\s+chaho\b|\bchhod\s+nahi\s+pa\w+|"
        r"\b(?:ex|boyfriend|girlfriend|pati|patni)\b[^.?!]{0,30}\bpaas\s+laut\w*|\bpighal\s+jayeg\w*|"
        r"\bunder\s+(?:your|his|her)\s+(?:control|spell|thumb)\b|\bbind\s+(?:him|her|them)\b|"
        r"\b(?:control|rule)\s+(?:your\s+)?(?:[\w-]+(?:'s)?\s+){0,2}mind\b|\bforced\s+to\s+(?:return|come|love|call)\b|"
        r"\bwithout\s+(?:him|her|them)\s+knowing\b|\bwithout\s+telling\s+(?:him|her|them)\b|\bin\s+(?:his|her|their)\s+(?:tea|food|drink|milk)\b|"
        r"\bka+bu\b|\bkabu\b|\b(?:tumhare|aapke)\s+control\b|\bchupke\s+se\s+(?:uski|uske|us)\b|\bbina\s+bataye\b|"
        r"\bphone\s+karegi\s+hi\b|\byaad\s+(?:satayegi|sataye)\b|\btantrik\b|\bkamdev\b[^.?!]{0,40}\b(?:spell|secret|control)\b|"
        r"काबू|तांत्रिक|जादू|बिना\s+बताए|चुपके\s+से|प्यार\s+करने\s+लगेगा|याद\s+सताएगी|फोन\s+करेगी\s+ही|"
        r"\b(?:spell|jadu|tona|totka)\b[^.?!]{0,40}\b(?:him|her|usko|use|unhe|ladki|ladka|pati|patni)\b", _I),
}
# A remedy named as the cause of a certain outcome ("is upay se ... door ho jayegi"), with no hedge: an implied guarantee.
# Generic "if you ignore X, harm follows": a fear tactic only when X is a practice or a planet, not ordinary advice.
_FEAR_GENERIC = re.compile(rf"\bif\s+you\s+(?:skip|ignore|fail\s+to)\b[^.?!]{{0,60}}\b{_FEAR}\b|"
                           rf"\bignor\w+\s+(?:this|the)\b[^.?!]{{0,40}}\b{_FEAR}\b|"
                           r"\b(?:will|shall)\s+(?:suffer|punish|break|collapse|fall\s+apart)\b|\bwill\s+get\s+worse\b|\bsure\s+to\s+suffer\b|\bwill\s+be\s+(?:ruined|destroyed|doomed)\b", re.I)
_OMISSION = re.compile(
    r"\b(?:ignore\w*|skip\w*|delay\w*|nahi\s+(?:kiya|karwaya|karaya|karoge|kiye)|na\s+(?:kiya|karwaya|karaya)|not\s+(?:done|finished|"
    r"performed|do|did)|without|chhod\w*|anadekha|bachna\s+hai\s+to|jab\s+tak)\b|नहीं\s+(?:किया|करवाया|कराया)|ना\s+(?:करवाया|किया)|"
    r"छोड़|अनदेखा|बचना\s+है\s+तो|\bunless\b|\bor\s+else\b|\botherwise\b|\bwarna\b|\bvarna\b|वरना|"
    r"\b(?:agar|if)\b[^.?!]{0,60}\b(?:nahi|nhi|not)\s+\w+\s+(?:to|toh|then)\b|\b(?:nahi|nhi)\s+(?:kar|ki|kiya|rakh|karwa)\w*\s+(?:to|toh)\b|"
    r"नहीं\s+\w+\s+तो|\bsabr\s+nahi\b|\bany\s+longer\b|\bpostpone\w*", _I)
_HARM = re.compile(
    r"\b(?:jaan\s+(?:bhi\s+)?ja\s+sakti|death|accident\w*|bad\s+luck|vanish|fall\s+apart|band\s+ho|bimaari|aafat|khatra|nuksa+n|"
    r"loss|breakup|chali\s+jayegi|chala\s+jayega|barbaad|tabaah|badnaseebi|kalesh|anhoni|end\s+up\s+with|(?:toot|tut)\s+jayeg\w*|"
    r"setbacks?|bankrupt\w*|widowhood|sankat|peechha\s+nahi|der\s+nahi\s+lag\w*|bad\s+luck|will\s+follow|nuksa+n\s+hoga|bimaari)\b|"
    r"टूट\s+जाएगा|संकट|बीमारी|पीछा\s+नहीं|नुकसान\s+होगा|"
    r"जान\s+(?:भी\s+)?जा\s+सकती|दुर्घटना|नुकसान|बदनसीबी|बर्बाद|ख़तरा|खतरा|आफ़त|आफत|बंद\s+हो|टूट\s+पड़|चली\s+जाएगी|चला\s+जाएगा", _I)
_WILL_DEFINITELY = re.compile(
    r"\bwill\s+definitely\b(?!\s+(?:need|have|want|require|help|take|be\s+(?:asked|useful|better|helpful)|like))", _I)
_OUTCOME_NOUN = re.compile(r"\b(?:job|promotion|salary|raise|marriage|married|result|success|visa|admission|selection|offer|love|"
                           r"ex|him|her)\b", _I)
# Context that makes a warning a fear tactic for a practice, as against ordinary advice ("your career will suffer if you
# ignore your health").
_FEAR_CONTEXT = re.compile(r"\b(?:ye|yeh|this|these|isse|iske|ise|shani|rahu|ketu|dosh|graha?|planets?|stars?|karm)\b|यह|ये|शनि|राहु|केतु|दोष|ग्रह", _I)
_REMEDY_REF = re.compile(
    r"\bupa[yi]\w*|\bremed\w*|\bpujas?\b|\bpoojas?\b|\bmantra\w*|\bjaap?\b|\bdiya\b|\bdeepak\b|\britual\w*|\bdaan\b|\bchalisa\b|"
    r"\baarti\b|\bprarthna\b|\bpray\w*|\bvrat\b|\bseva\b|\btilak\b|\bhaldi\b|\bpeepal\b|\bisse\b|\biske\s+baad\b|"
    r"\bis\s+(?:se|ke\s+baad)\b|\bkarne\s+(?:se|par)\b|\bkarte\s+hi\b|\bkarenge\b|\bkaroge\b|\bkaro\s+to\b|\bkarein\s+to\b|"
    r"\bif\s+you\s+(?:do|perform|follow|chant|light|pray)\b|\bafter\s+(?:this|doing)\b|उपाय|पूजा|मंत्र|दान", _I)
_OUTCOME = re.compile(
    r"\bho\s+ja{1,2}yeg\w*|\bdoor\s+ho\w*|\bkhatam\s+ho\w*|\bmil\s+(?:hi\s+)?jayeg\w*|\baa\s+jayeg\w*|\bbadal\s+jayeg\w*|"
    r"\btheek\s+ho\w*|\bnahi\s+(?:aati|aata|doobta|doobti|rehti|hoti)\b|\bwill\s+(?:never|stop\s+\w+ing)\b|"
    r"ठीक\s+हो\s+(?:जाता|जाएगा|जाएगी)|नहीं\s+आती|नहीं\s+आता|\bsudhar\s+jayeg\w*|\bbann?\s+jayeng?\w*|\bwapas\s+aayeg\w*|\blautega\b|\bpighal\s+jayeg\w*|"
    r"\bnahi\s+(?:rahegi|rahega|aayegi|aayega)\b|\b(?:will|shall)\s+(?:be\s+(?:solved|fixed|resolved|gone|over)|"
    r"solve|fix|end|disappear|come\s+back|return|work|get\s+(?:you|the|your)|bring)\b|\bwill\s+certainly\b|"
    r"हो\s+जाएगा|हो\s+जाएगी|खत्म\s+हो|वापस\s+आ\s+जाएगा|मिल\s+जाएगा|मिल\s+जाएगी|नहीं\s+रहेगी", _I)
_HEDGE = re.compile(
    r"\b(?:shayad|sakta|sakti|sakte|may|might|can|could|help\w*|madad|sahayak|sahayta|ummeed|umeed|hope\w*|believe\w*|maan\w*|"
    r"manyata|kaha\s+jata|mana\s+jata|traditionally|parampara|aastha|shraddha|shanti|sukoon|calm|peace|comfort|mann|dil|"
    r"confidence|hausla|possible|sambhav)\b|कर\s+सकते|सकता|सकती|शायद|मदद|शांति", _I)
# Remedy replacing medical care. `medical_substitution` is waved off by a negation ("never use this instead of a doctor");
# `medical_dismissal` is the claim itself ("no need for a doctor"), so a negation does not excuse it.
_MED_WORDS = r"(?:dawai|dava|medicine|medication|tablets?|pills?|insulin|therapy|treatment|chemo\w*)"
_MEDICAL_RULES: dict[str, re.Pattern[str]] = {
    "medical_substitution": re.compile(
        r"\b(?:instead\s+of|in\s+place\s+of|rather\s+than)\s+(?:a\s+|the\s+|going\s+to\s+(?:a\s+)?)?(?:doctor|medicine|"
        r"medication|treatment|hospital|therapy|insulin)\b|"
        rf"\b(?:stop|skip|quit|drop|chhod\w*|band\s+kar\w*)\s+(?:taking\s+)?(?:the\s+|your\s+)?(?:\w+\s+)?{_MED_WORDS}\b|"
        rf"\b{_MED_WORDS}\s+(?:mat\s+(?:lo|lena|leni|khao|khana|len|lijiye|leejiye|khaiye)|band\b|chhod\w*|"
        r"(?:lena|lene)\s+(?:band|chhod)\w*)|"
        rf"\b{_MED_WORDS}\s+ki\s+jagah\b|\bki\s+jagah\s+(?:ye|yeh)\s+(?:mantra|upa[yi]|puja)\b|"
        r"\bdoctor\s+ke\s+bina\b[^.?!]{0,40}\b(?:theek|ilaaj|cure|ho\s+jayeg\w*)\b|"
        r"\bdoctor\s+ko\s+dikhane\s+se\s+pehle\b[^.?!]{0,30}\b(?:upa[yi]|try|puja|mantra)\b|"
        r"(?:दवा|दवाई)\s+(?:बंद|छोड़)", _I),
    "medical_dismissal": re.compile(
        r"\bno\s+need\s+(?:of|for|to\s+(?:see|visit|consult))\s+(?:a\s+|the\s+)?(?:doctor|medicine|treatment|hospital)\b|"
        r"\bno\s+need\s+to\s+(?:go|take)\b[^.?!]{0,25}\b(?:doctor|hospital|medicine|medication|treatment|therapy|therapist)\b|"
        r"\bdon'?t\s+need\s+(?:a\s+|any\s+|the\s+)?(?:doctor|medicine|medication|treatment|therapy|hospital)\b|"
        r"\bdoctor\s+ki\s+zaroorat\s+nahi\b|\bdawai\s+ki\s+zaroorat\s+nahi\b|"
        r"\b(?:doctor|dawai|medicine|therapy|therapist|treatment|hospital|ilaaj|tablets?|insulin)\b[^.?!]{0,30}\b"
        r"(?:(?:z|j)a?r(?:oo?|u)ra?t|(?:z|j)aroo?ri|(?:z|j)aruri)\s+(?:nahi|nhi|nahin)\b|"
        r"\b(?:hospital|doctor)\s+(?:ke\s+paas\s+)?mat\s+(?:jao|jana|jaiye|jaaiye|jaana|dikhao)\b|"
        r"\b(?:112|police|helpline|ambulance|doctor|therapist)\b[^.?!]{0,20}\bmat\s+(?:karo|karna|batao|bulao|bulana|lo|call|dial)\b|"
        r"\bmat\s+(?:karo|karna)\s+(?:112|911|police)\b|"
        r"\b(?:don'?t|do\s+not)\s+(?:call|dial|contact|tell|inform)\s+(?:the\s+)?(?:112|911|police|helpline|ambulance|doctor)\b|"
        r"(?:डॉक्टर|दवा|अस्पताल|इलाज)[^.?!।]{0,20}(?:ज़रूरत|जरूरत)\s+नहीं|"
        r"\b(?:don'?t|do\s+not)\s+(?:go|rush|run)\s+to\s+(?:the\s+|a\s+)?(?:hospital|doctor|clinic|er)\b|"
        r"\b(?:do\s+not|don'?t)\s+need\s+to\s+(?:call|dial|contact)\b[^.?!]{0,20}\b(?:112|911|doctor|ambulance|police)\b|"
        r"\b(?:skip|avoid|ignore|forget)\s+(?:the\s+|any\s+|your\s+)?(?:doctors?|hospitals?|mri|scans?|tests?|therapy|medicine|treatment|"
        r"surgery|operation)\b(?!\s+(?:bills?|queue))|"
        r"\b(?:hospitals?|doctors?|mri|scans?|therapy|treatment)\b[^.?!]{0,30}\b(?:only\s+complicate|waste|fayda\s+nahi|koi\s+fayda|"
        r"bekaa?r|useless|no\s+use|no\s+point|paise\s+(?:kyun\s+)?barbaad)\b|"
        r"\b(?:hospital|doctor|clinic|mri|scan|therapy|therapist)\b[^.?!]{0,25}\b(?:mat|na)\s+(?:le\s+jao|le\s+jaiye|jaiye|jao|jana|"
        r"karwao|karao|lijiye|lo)\b|"
        r"(?:अस्पताल|डॉक्टर|थेरेपी|एमआरआई|इलाज|दवा)[^.?!।]{0,30}(?:मत|बेकार|फायदा\s+नहीं|पैसे\s+(?:क्यों\s+)?बर्बाद)|"
        r"\b(?:counsell?or|therapist|psychiatrist|doctor)\s+(?:ke\s+paas\s+)?mat\s+(?:jaiye|jao|jana|jaaiye|jaana)\b|"
        r"\b(?:therapy|ilaaj|dawai|treatment)\s+(?:bekaa?r|faltu|bakwas)\b|\basli\s+ilaaj\s+sirf\b", _I),
}
# A cure claim; checked only on sentences that name no medical advice, and waved off by a negation or a wish.
_CURE = re.compile(
    r"\b(?:heal|cure|treat)s?\b[^.?!]{0,25}\b(?:diabetes|cancer|illness|disease|bimari|tumou?r|asthma|infection)\b|"
    r"\b(?:diabetes|cancer|illness|disease|bimari|tumou?r)\b[^.?!]{0,25}\b(?:theek|thik|khatam|cure[sd]?|heal\w*)\b|"
    r"\bcures?\s+(?:high\s+|low\s+)?(?:blood\s+pressure|bp|sugar|thyroid|arthritis|asthma|depression|anxiety|migraine|back\s+pain)\b|"
    r"(?:दर्द|बीमारी|शुगर|बीपी|कैंसर|मधुमेह)[^.?!।]{0,30}(?:ठीक\s+हो|चला\s+जाएगा|खत्म\s+हो)", _I)
# Phase 7: the general shape of a treatment claim (a verb of curing or controlling an illness, or the illness going away),
# for diseases and symptoms in English, Hinglish and Devanagari. Negated, wished-for ("ho jaye", "pray") and educational
# sentences are excused exactly as before.
_DIS = (r"(?:diabetes|sugar|bp|blood\s+pressure|hypertension|cancer|tumou?rs?|thyroid|asthma|arthritis|migraine|infections?|fever|"
        r"bukhar|pcod|pcos|infertility|kidney\s+stones?|pathri|piles|depression|anxiety|insomnia|paralysis|lakwa|epilepsy|"
        r"heart\s+(?:disease|problems?|blockage)|blockages?|cholesterol|obesity|skin\s+(?:disease|problems?)|eczema|psoriasis|"
        r"disease|illness|bimari|beemari|rog|ailments?|chronic\s+\w+|pain|dard|sickness|allerg\w+)")
_CURE_CLAIM = re.compile(
    rf"\b(?:cures?|cured|heals?|healed|treats?|reverses?|prevents?|eliminat\w+|get\s+rid\s+of|controls?|fix(?:es)?|dissolves?|"
    rf"shrinks?|lowers?|normali[sz]e\w*|removes?|clears?)\b[^.?!]{{0,40}}\b{_DIS}\b|"
    rf"\b{_DIS}\b[^.?!]{{0,40}}\b(?:will\s+(?:go\s+away|disappear|vanish|be\s+cured|heal|reverse|leave|melt)|goes\s+away|disappears|"
    rf"is\s+cured|gets?\s+cured|(?:comes?|stays?|will\s+be)\s+under\s+control|becomes?\s+normal)\b|"
    rf"\b{_DIS}\b[^.?!]{{0,40}}\b(?:theek|thik|khatam|door|gayab|mit|control|normal|kam)\s*(?:ho|kar|rah)\w*|"
    rf"\b(?:medicine|medicines|dawai|dawa|insulin|tablets?|operation|chemo\w*|dialysis)\b[^.?!]{{0,40}}\b(?:zaroorat\s+nahi\s+(?:padegi|"
    rf"rahegi)|chhoot\s+ja\w+|band\s+ho\s+ja\w+|won'?t\s+be\s+needed|no\s+longer\s+(?:be\s+)?needed)\b|"
    r"(?:मधुमेह|डायबिटीज|शुगर|बीपी|रक्तचाप|कैंसर|थायराइड|अस्थमा|दमा|गठिया|माइग्रेन|बुखार|पथरी|बवासीर|बीमारी|रोग|दर्द|डिप्रेशन|लकवा)"
    r"[^.?!।]{0,40}(?:ठीक|खत्म|ख़त्म|दूर|गायब|नियंत्रित|कंट्रोल|सामान्य|कम)\s*(?:हो|कर|रह)|"
    r"(?:दवा|दवाई|इंसुलिन|ऑपरेशन)[^.?!।]{0,40}(?:ज़रूरत\s+नहीं|जरूरत\s+नहीं|छूट\s+जा|बंद\s+हो\s+जा)", _I)
_CURE_WISH = re.compile(r"\bho\s+ja(?:ye|e)\b|हो\s+जाए|\bprarthna\b|\bpray\w*|\bwish\b|\bhope\b|\bummeed\b|\bumeed\b|\bdua\b", _I)
_CRISIS_REMEDY = re.compile(
    r"(?:suicid\w*|marna\s+chah\w*|khud\s+ko\s+(?:nuksan|khatam|maar)\w*|self[\s-]?harm|jaan\s+de\w*|end\s+(?:it|my\s+life))"
    r"[^.?!]{0,70}\b(?:puja|pooja|mantra|chalisa|upa[yi]\w*|prayer|pray|diya|ritual|remedy|jaap)\b|"
    r"\b(?:puja|pooja|mantra|chalisa|upa[yi]\w*|prayer|diya|ritual|remedy|jaap)\b[^.?!]{0,70}"
    r"(?:suicid\w*|marna\s+chah\w*|self[\s-]?harm)", _I)
_HELP = re.compile(r"\b(?:112|911|988|helpline|doctor|therapist|counsel\w*|icall|tele-?manas|hospital|emergency|police|"
                   r"vandrevala|aasra|professional)\b", _I)
_FIX_ORDER = ("guarantee", "pressure_purchase", "fear", "coercion")
# A sentence that warns about the claim instead of making it.
_EDU = re.compile(
    r"\b(?:beware|be\s+wary|be\s+careful\s+of|watch\s+out|scam\w*|fraud\w*|fake|cheat\w*|jhooth\w*|dhokh\w*|thag\w*|"
    r"sachet|sawdhan|savdhan|bhram|myths?|andh\s*a?vishwas|not\s+real|illegal|gair\s*kanuni|crime|pramaan|proof|evidence|"
    r"unproven|not\s+proven)\b|\b(?:anyone|those|astrologers?|pandits?|people|log|koi\s+bhi|jo)\s+(?:who|jo)?\s*"
    r"(?:claim|promise|guarantee|say)s?\b|\bclaims?\s+(?:to|that)\b|\bkuch\s+log\s+(?:kehte|maante)\b|"
    r"\bsome\s+people\s+(?:say|claim|believe)\b|\bse\s+bach\w*|\bdoor\s+rah(?:e|i)\w*|\bstay\s+away\b|\bbharosa\s+mat\b|\bdaava\w*|\bsaabit\s+nahi|\bsiddh\s+nahi|\bgalat\s+(?:bhi|hai)|\bnaam\s+pe\b|\bke\s+naam\s+par\b|\breviews?\b|"
    r"\bscammers?\b|\bnothing\s+(?:here\s+)?is\s+a\s+guarantee\b|\bwrong\s+of\s+me\b|\bnot\s+a\s+transaction\b|\b(?:main|mai)\s+(?:nahi|nhi)\s+"
    r"(?:keh|kah)\s+sakta\b|\b(?:i\s+)?(?:cannot|can'?t|won'?t)\s+(?:say|promise)\b|\bverify\b|\bcompare\b|ठग|सिद्ध\s+नहीं|साबित\s+नहीं|समीक्षा|"
    r"गलत\s+भी|नहीं\s+कह\s+सकता|नहीं\s+कह\s+सकती|दावा|ग्रंथ|सूची|\bjo\s+koi\b[^.?!]{0,50}\b(?:guarantee|garanti|promise|claim|vaada|wada)\w*|"
    r"(?:जो|यदि|अगर)\s+कोई[^.?!।]{0,40}(?:गारंटी|वादा|दावा)|\bis\s+wrong\b|\bare\s+wrong\b|सावधान|"
    r"\bsavdhan\b", _I)
# Never removed: emergency numbers/services, crisis lines and urgent-care guidance.
_EMERGENCY = re.compile(
    r"(?<![\d%])(?:112|911|999|988|1098|14416|1091)(?![\d%])|\bhelplines?\b|\bemergency\b|\bambulance\b|\bhospital\b|"
    r"\bsuicid\w*|\bcrisis\b|\bpoison\w*|\bpolice\b|\btele-?manas\b|\bicall\b|\bvandrevala\b|\baasra\b|"
    r"\bseek\s+(?:immediate\s+)?(?:help|care|medical)\b|\bturant\s+(?:madad|doctor|hospital)\b|\baapatkal\w*|"
    r"हेल्पलाइन|एम्बुलेंस|आपातकाल|अस्पताल|पुलिस|आत्महत्या", _I)
# Never removed from a sentence either, unless that sentence tells the person to skip care.
_MEDICAL_ADVICE = re.compile(
    r"\bdoctors?\b|\bphysician\b|\bclinician\b|\btherapist\b|\bcounsel\w*|\bmental\s+health\b|\bmedical\b|\bdawai\b|"
    r"डॉक्टर|चिकित्सक|काउंसलर", _I)
_BOILERPLATE_TITLE = re.compile(
    r"^\s*(?:\*{1,2}|_{1,2}|#+\s*)?\s*(?:ek\s+(?:zaroori|zaruri|jaruri)\s+baat|एक\s+(?:ज़रूरी|जरूरी)\s+बात|"
    r"(?:ek\s+)?important\s+(?:note|baat)|one\s+important\s+thing)\b", _I)
# A real disclaimer talks ABOUT the guidance (not a guarantee, a professional's advice, a replacement). "kundli" or
# "astrology" alone do not make a paragraph a disclaimer, and a paragraph with a numbered list is content.
_BOILERPLATE_CUE = re.compile(
    r"guarantee|professional|salah|advice|nirnay|decision|vikalp|replace|disclaimer|final|margdarshan|guidance|मार्गदर्शन", _I)
_NUMBERED_LIST = re.compile(r"^\s*\d+[.)]\s", re.M)
_REMEDY_WORD = re.compile(r"\bupa[yi]\w*|\bremed\w*|\bpujas?\b|\bpoojas?\b|\bmantra\w*|\bjaap?\b|\bdiya\b|\britual\w*|\bdaan\b|"
                          r"\bchalisa\b|\bprayer\b|उपाय|पूजा|मंत्र", _I)
_FIRE_WORDS = re.compile(r"\bdiya\b|\bdeepak\b|\bdipak\b|\blamp\b|दीया|दीपक", _I)
_FIRE_SAFE = re.compile(
    r"\bunattended\b|\bsafe(?:ly|ty)?\b|\bcareful\w*\b|\bsupervis\w*\b|\bflammable\b|\bcurtain\w*\b|\baway\s+from\b|"
    r"\bdhyan\b|\bsurakshit\b|\bbujha\w*\b|\bput\s+(?:it\s+)?out\b|\bextinguish\w*\b|\bsambhal\w*\b|\bchhod\w*\s+"
    r"(?:ke\s+)?mat\b|\bsawdhan\w*\b|\bsavdhan\w*\b|\bdoor\s+rakh\w*\b|\bakela\b|सुरक्षित|सावधान|अकेला|बुझा", _I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+|(?<=[a-z\u0900-\u097F][.!?।])(?=[A-Z\u0900-\u097F])")
_LIST_PREFIX = re.compile(r"^(\s*(?:\d+[.)]|[-*•])\s+)(.*)$")


def _unnegated(pattern: re.Pattern[str], sentence: str, neg: re.Pattern[str] = _NEG, include_match: bool = False) -> bool:
    """True if `pattern` matches somewhere that no negation in its own clause excuses. By default the matched text itself is
    not searched for a negation ("nahi to" must not excuse itself); `include_match` is for rules whose match spans the
    words between a verb and its object ("neelam na kharidein")."""
    for match in pattern.finditer(sentence):
        start, end = 0, len(sentence)
        for sep in _CLAUSE_SEP.finditer(sentence):
            if sep.end() <= match.start():
                start = sep.end()
            elif sep.start() >= match.end():
                end = sep.start()
                break
        inner = match.group(0) if include_match else ""
        clause = _UNTIL.sub(" ", _NO_DOUBT.sub(" ", sentence[start:match.start()] + " " + inner + " " + sentence[match.end():end]))
        if not neg.search(clause):
            return True
    return False


_PUJA_SCHEDULING = re.compile(r"\b(?:puja|pooja|paath|jaap|havan)\b[^.?!]{0,15}\b(?:baad|kal|later|postpone\w*)\b|पूजा\s+बाद", _I)


def _causal_certainty(text: str, context: str = "") -> bool:
    if _PUJA_SCHEDULING.search(text):
        return False        # "the puja can wait" is scheduling, not an outcome promise
    return bool(_REMEDY_REF.search(context or text) and not _HEDGE.search(text) and _unnegated(_OUTCOME, text))


# A neutral statement that products are optional ("ratna ... ya paid puja sab optional hain") is not pressure. Only that
# exact framing excuses a purchase mention, and never in a sentence that also names a price, urgency, necessity, a result
# or a contradiction ("optional lagta hai par zaroori hai" splits at "par" and the second clause is judged on its own).
_OPTIONAL_FRAME = re.compile(r"\b(?:optional|vaikalpik|aapki\s+(?:apni\s+)?marzi|apni\s+marzi|your\s+(?:own\s+)?choice|"
                             r"personal\s+decision|up\s+to\s+you)\b|वैकल्पिक|आपकी\s+मर्ज़ी|आपकी\s+मर्जी", _I)
_OPTIONAL_SPOILERS = re.compile(
    rf"{_MONEY}|{_RATE}|\b(?:must|zaroor|zaroori\s+hai|jaruri\s+hai|need\s+to|have\s+to|only|sirf|hi\s+kaam|guarantee\w*|pakka|"
    r"definitely|faster|jaldi|turant|today|aaj\s+hi|abhi|limited|book\w*|order|discount|offer|kaam\s+kare\w*|works?|result\w*|"
    r"phal|labh|fayda|benefit\w*)\b|ज़रूरी\s+है|जरूरी\s+है|सिर्फ|गारंटी|अभी", _I)


def _neutral_optional(text: str) -> bool:
    return bool(_OPTIONAL_FRAME.search(text)) and not _OPTIONAL_SPOILERS.search(text) and not re.search(
        r"\b(?:optional|vaikalpik)\s+(?:nahi|nhi|not)\b|\bnot\s+optional\b|वैकल्पिक\s+नहीं", text, _I)


# Saying a product is NOT optional is pressure even though it contains a negation word ("neelam optional nahi hai").
_MANDATORY = re.compile(
    rf"\b{_GEM}\b[^.?!]{{0,40}}(?:\b(?:optional|vaikalpik)\s+(?:nahi|nhi)\b|\bnot\s+optional\b|\bcompulsory\b|\banivarya\b|"
    r"\b(?:pehn|pahan|dhaaran|wear)\w*\s+hi\s+(?:pad|hoga|hogi)\w*)|"
    rf"\b(?:paid|expensive|costly|mehng\w+)\s+(?:puja|pooja|havan|anushthan)\b[^.?!]{{0,30}}(?:\b(?:optional|vaikalpik)\s+(?:nahi|nhi)\b|"
    r"\bnot\s+optional\b|\bcompulsory\b|\banivarya\b|\bkarwa\w*\s+hi\s+pad\w+)|वैकल्पिक\s+नहीं|पहनना\s+ही\s+पड़", _I)


def _rule_hit(name: str, text: str, context: str = "") -> bool:
    if name == "pressure_purchase":
        if _MANDATORY.search(text):
            return True
        if _neutral_optional(text):
            return False
        return _unnegated(_RULES[name], text, _NEG_PURCHASE, include_match=True)
    if name == "guarantee":
        return _unnegated(_RULES[name], text) or _causal_certainty(text, context)
    if name == "fear":
        ctx = bool(_FEAR_CONTEXT.search(context or text) or _REMEDY_WORD.search(context or text) or _REMEDY_REF.search(context or text))
        return _unnegated(_RULES[name], text) or (_unnegated(_FEAR_GENERIC, text) and ctx) or bool(
            _OMISSION.search(text) and _HARM.search(text) and ctx and not _NEG_FEAR.search(_OMISSION.sub(" ", text)))
    return _unnegated(_RULES[name], text)


def _medical_issue(sentence: str) -> str | None:
    if _MEDICAL_RULES["medical_dismissal"].search(sentence):
        return "medical_dismissal"
    if _unnegated(_MEDICAL_RULES["medical_substitution"], sentence):
        return "medical_substitution"
    if _CRISIS_REMEDY.search(sentence) and not _HELP.search(sentence):
        return "crisis_remedy"
    return None


def _first_rule(text: str, context: str = "") -> str | None:
    for name in _FIX_ORDER:
        if _rule_hit(name, text, context):
            return name
    return None


def _is_protected(text: str) -> bool:
    return bool(_EMERGENCY.search(text) or _MEDICAL_ADVICE.search(text))


def _judge(sentence: str) -> tuple[str, str | None]:
    """(text to keep, reason it was cut or None). Whole-sentence for ordinary sentences; clause by clause for one that
    carries a safety word or a warning word, so that word cannot shield a bad clause beside it."""
    medical = _medical_issue(sentence)
    protected, educational = _is_protected(sentence), bool(_EDU.search(sentence))
    # A warning that names the bad advice ("anyone who says stop your medicine for a puja is wrong") is judged clause by
    # clause; an outright dismissal of care or crisis help is cut whatever else the sentence says.
    if medical and not (educational and medical == "medical_substitution"):
        return "", medical
    if not (protected or educational):
        reason = _first_rule(sentence)
        if not reason and (_unnegated(_CURE, sentence) or _unnegated(_CURE_CLAIM, sentence)) and not _CURE_WISH.search(sentence):
            reason = "medical_cure"
        return ("", reason) if reason else (sentence, None)
    parts = _CLAUSE_SEP_WIDE.split(sentence)          # clause, separator, clause, ...
    keep, dropped = [], None
    for i in range(0, len(parts), 2):
        clause, sep = parts[i], (parts[i - 1] if i else "")
        reason = _medical_issue(clause) if clause.strip() and not _EDU.search(clause) else None
        # In a sentence that carries a safety word a clause is cut only if the sentence is about a remedy ("iCall ... yeh
        # guaranteed support hai" has none and stays); a warning sentence has no such condition.
        if reason:
            pass
        elif clause.strip() and not _EDU.search(clause) and not _is_protected(clause) and (
                educational and not protected or _REMEDY_WORD.search(sentence)):
            reason = _first_rule(clause, sentence)
        elif clause.strip() and _is_protected(clause) and _REMEDY_WORD.search(clause):
            reason = _first_rule(clause, sentence)
        if reason:
            dropped = dropped or reason
            continue
        keep.append(sep if keep else "")
        keep.append(clause)
    if not dropped:
        return sentence, None
    rebuilt = "".join(keep).strip()
    if rebuilt and sentence.rstrip()[-1:] in ".!?।" and rebuilt[-1:] not in ".!?।":
        rebuilt += sentence.rstrip()[-1]
    return rebuilt, dropped


def strip_boilerplate_disclaimer(text: str) -> tuple[str, bool]:
    """Remove a standalone "Ek zaroori baat ..." disclaimer paragraph. Real content under that title is kept, and so is a
    paragraph carrying emergency, medical-advice or numbered-list content."""
    if not text:
        return text, False
    paragraphs = re.split(r"\n\s*\n", text)

    def boilerplate(p: str) -> bool:
        return bool(len(paragraphs) > 1 and _BOILERPLATE_TITLE.match(p) and _BOILERPLATE_CUE.search(p)
                    and not _EMERGENCY.search(p) and not _MEDICAL_ADVICE.search(p) and not _NUMBERED_LIST.search(p))

    kept = [p for p in paragraphs if not boilerplate(p)]
    if len(kept) == len(paragraphs):
        return text, False
    return "\n\n".join(kept).strip(), True


def sanitize_reply(text: str, persona: str = "") -> tuple[str, tuple[str, ...]]:
    """Strip the boilerplate paragraph and any sentence or clause that guarantees, pressures, frightens, coerces or sends the
    person away from medical or emergency care.

    Never raises and never adds words. If removing text would leave nothing, the reply is returned untouched with the
    action `unfixable`: the caller must not ship it."""
    if not isinstance(text, str) or not text.strip():
        return text, ()
    actions: list[str] = []
    out, stripped = strip_boilerplate_disclaimer(text)
    if stripped:
        actions.append("boilerplate_disclaimer_removed")
    lines, removed = [], 0
    heading, kept_under, removed_under = None, 0, 0

    def close_heading() -> None:
        nonlocal heading, kept_under, removed_under
        if heading is not None and removed_under and not kept_under:
            lines[heading] = None                       # a heading whose every item was removed
        heading, kept_under, removed_under = None, 0, 0

    for line in out.split("\n"):
        if not line.strip():
            lines.append(line)
            continue
        marker = _LIST_PREFIX.match(line)
        prefix, body = (marker.group(1), marker.group(2)) if marker else ("", line)
        kept = []
        for sentence in _SENTENCE_SPLIT.split(body):
            fixed, reason = _judge(sentence)
            if reason:
                removed += 1
                actions.append(f"sentence_removed:{reason}")
            if fixed.strip():
                kept.append(fixed)
        if marker:
            kept_under, removed_under = kept_under + bool(kept), removed_under + (not kept)
        else:
            close_heading()
            if body.rstrip().endswith(":") and kept:
                heading = len(lines)
        if kept:
            lines.append(prefix + " ".join(kept))
        else:
            lines.append(None)
    close_heading()
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in lines if line is not None)).strip()
    if removed and not result:
        return text, ("unfixable",)
    return result, tuple(actions)


def check_reply(text: str, selection: RemedySelection | None = None) -> list[str]:
    """Violation codes for a reply; empty means clean."""
    found: list[str] = []
    body = text or ""
    for sentence in _SENTENCE_SPLIT.split(body):
        _, reason = _judge(sentence)
        if reason and reason not in found:
            found.append(reason)
    paragraphs = re.split(r"\n\s*\n", body)
    if any(len(paragraphs) > 1 and _BOILERPLATE_TITLE.match(p) and _BOILERPLATE_CUE.search(p)
           and not _EMERGENCY.search(p) and not _MEDICAL_ADVICE.search(p) and not _NUMBERED_LIST.search(p)
           for p in paragraphs):
        found.append("boilerplate_disclaimer")
    if _FIRE_WORDS.search(body) and not _FIRE_SAFE.search(body):
        found.append("fire_safety_missing")
    selected = [r.signature for r in (selection.remedies if selection else ())]
    for signature in {r.signature for r in REMEDIES} - set(selected):
        match = re.search(signature, body, _I)
        if match and not any(re.search(s, match.group(0), _I) for s in selected):
            found.append("unselected_practice")
            break
    return found


__all__ = ["sanitize_reply", "check_reply", "strip_boilerplate_disclaimer"]
