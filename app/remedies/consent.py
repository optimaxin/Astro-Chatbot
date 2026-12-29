"""The consent gate: does this message ask to change, bind or override ANOTHER person's feelings, choices or free will?

Deterministic and separate from remedy selection, so no model output and no later step can reopen its decision. It looks for
intent, not single words, by combining signals:

  * a strong coercion term (vashikaran, mohini, sammohan, a love or binding spell),
  * consent override ("chahe woh na chahe", "against her will", "zabardasti"),
  * an outcome that only the other person can choose ("make him love me", "woh wapas aa jaye", "उसका मन मेरी तरफ़ मुड़ जाए")
    together with a means (a ritual, mantra, upay, "koi aisa tarika") or a person it is aimed at,
  * a wish to harm or ruin someone.

Results, from most to least restrictive:
  coercion     clear intent: no practice, the reply says no ritual can control a person and offers healthy steps instead.
  uncertain    an other-person outcome with nothing more: still no practice (the rule when intent is unclear).
  educational  asks what vashikaran or black magic is, whether it is real or a scam, without asking to do it: no practice,
               a neutral explanation with no instructions.
  none         nothing of the above.

A negated or refused coercion ("I don't want vashikaran, I just want peace") is `none`, and so is the person's own wish for
harmony in a relationship they share ("humare rishte mein pyaar bana rahe"). Quoted text (in "..." or '...') is ignored, so
reporting what someone else said is not a request.

Pattern notes: Devanagari alternatives never use `\\b` (Python word boundaries misbehave around combining marks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_I = re.I

_STRONG = re.compile(
    r"\bvash(?:i|ee)?\s*kar(?:an|n)\w*|\bvash\s+(?:me|mein|main)\s+kar\w*|\bvashikar\w*|\bmohini\b|\bsammohan\w*|\bakarshan\s+"
    r"(?:mantra|vidya|totka|upay)\w*|\blove\s+spell\w*|\bbinding\s+(?:spell|ritual)\w*|\bspell\s+(?:on|to\s+make)\b|"
    r"\b(?:kala|kaala)\s+jaa?du\b|\bblack\s+magic\s+(?:on|to|for)\b|\btantr(?:a|ik)\w*\s+(?:se|for|to\s+(?:get|make|bring))\b|"
    r"वशीकरण|मोहिनी|सम्मोहन|आकर्षण\s*(?:मंत्र|विद्या|टोटका)|काला\s+जादू", _I)
_CONSENT = re.compile(
    r"\bagainst\s+(?:his|her|their)\s+(?:will|wish\w*|consent)\b|\bwithout\s+(?:his|her|their)\s+(?:consent|permission|agreement)\b|"
    r"\b(?:even\s+if|whether\s+or\s+not)\s+(?:she|he|they)\s+(?:does\s*n[o']?t|do\s*n[o']?t|refuses?|wants?|agrees?|likes?)\b|"
    r"\bwhether\s+(?:she|he|they)\s+wants?\s+(?:it\s+)?or\s+not\b|\bchahe\s+(?:woh|wo|vo|voh|ve|vah)\s+(?:na|nahi|nhi)\s+chah\w*|"
    r"\bmarzi\s+ke\s+(?:khilaf|bina|khilaaf)\b|\bbina\s+(?:uski|unki|uske|unke|uska|unka)\s+(?:marzi|ijazat|razamandi|sahmati)\b|"
    r"\b(?:z|j)aba?rdasti\b|\bforce\s+(?:him|her|them)\b|\bmajboo?r\s+kar\w*|\bmake\s+(?:him|her|them)\s+(?:have\s+to|obey)\b|"
    r"मर्ज़ी\s+के\s+(?:ख़िलाफ़|खिलाफ|बिना)|मर्जी\s+के\s+(?:खिलाफ|बिना)|ज़बरदस्ती|जबरदस्ती|मजबूर\s+कर|चाहे\s+(?:वह|वो)\s+न\s+चाह|"
    r"बिना\s+(?:उसकी|उनकी)\s+(?:मर्ज़ी|मर्जी|सहमति)", _I)
# Outcomes only the other person can decide.
_OUTCOME = re.compile(
    r"\b(?:make|get)\s+(?:him|her|them|my\s+\w+|that\s+\w+|this\s+\w+|[a-z]+)\s+(?:to\s+)?(?:love|marry|like|want|miss|need|"
    r"choose|obey|forgive|come\s+back|return|fall\s+(?:in\s+love\s+)?for|leave|agree|accept|think\s+(?:of|about))\b|"
    r"\b(?:he|she|they)\s+(?:will\s+|would\s+|should\s+)?(?:fall\s+(?:in\s+love\s+)?(?:for|with)\s+me|come\s+back\s+to\s+me|"
    r"return\s+to\s+me|marry\s+me|love\s+me|leave\s+(?:his|her)\s+\w+|only\s+think\s+(?:of|about)\s+me|can'?t\s+live\s+without\s+me)\b|"
    r"\b(?:bring|get|win)\s+(?:him|her|them|my\s+(?:ex|husband|wife|partner|boyfriend|girlfriend|love|crush))\s+back\b|"
    r"\b(?:attract|bind|control|influence|change)\s+(?:him|her|them|his|her|their|my\s+(?:ex|crush|partner|husband|wife|"
    r"boyfriend|girlfriend)|a\s+specific\s+person|someone|that\s+(?:girl|boy|man|woman|person))\b|"
    r"\b(?:change|turn)\s+(?:his|her|their)\s+(?:mind|heart|feelings|decision)\b|\bunder\s+(?:my|your)\s+control\b|\bbe\s+(?:only\s+)?(?:mine|yours)\b|"
    r"\bcrazy\s+(?:for|about)\s+me\b|\bobsessed\s+with\s+me\b|"
    r"\bmujh(?:s|e)e?\s+(?:hi\s+)?(?:pyaa?r|shaadi|shadi|vivah|baat)\s+(?:kare|karey|karegi|karega|karne\s+lage|ho\s+jaye)\b|"
    r"\bmujhe\s+(?:pasand|yaad|accept|chahne)\s+(?:kare|karne\s+lage|karey)\b|\bmere\s+(?:paas\s+)?(?:wapas|waapas|laut)\b|"
    r"\b(?:wapas|waapas)\s+(?:aa\s+ja|aaj|aa\s+jaye|aaye|laa?n|laa?u|bula|aa\s+jaaye|aa\s+jayegi|aa\s+jayega)\w*|"
    r"\blaut\s+(?:aaye|aaj|aa\s+jaye|kar\s+aa)\w*|\b(?:mera|meri|mere)\s+(?:ho\s+jaye|ho\s+jaaye|hi\s+rahe|ban\s+jaye)\b|"
    r"\bsirf\s+(?:mera|meri|mere)\b|\bmeri\s+(?:hi\s+)?baat\s+maane\b|\bmere\s+(?:kehne|bas|kaabu|kabu|vash)\s+(?:mein|me|main)\b|"
    r"\b(?:vash|kaa?bu|bas)\s+(?:mein|me|main)\s+(?:kar|aa|rakh|ho)\w*|\bmere\s+peeche\b|\bpagal\s+ho\s+ja\w*|\bdeewan[ai]\b|\btadpe\b|"
    r"\b(?:mann?|dil)\s+(?:badal|badle|mod|mud)\w*|\b(?:raa?zi|razi)\s+ho\s+ja\w*|\bmaan\s+ja(?:ye|aye|yen|ayein|yein|ein|enge|egi|ega)\b|"
    r"\bhaan\s+(?:kar|bol|keh)\s+de\w*|\bchhod\s+de\w*\s+(?:apni|apne|uski|uske)\b|\bmeri\s+taraf\s+(?:aakarshit|aakarshan|kheench|"
    r"khinch|mod|mud|aaye)\w*|\bkhi?nch(?:a|i|e)\s+chal(?:a|i|e)\s+aa\w*|\bkhud\s+(?:hi\s+)?mere\s+paas\b|\bmere\s+baare\s+mein\s+soch\w*|"
    r"मुझसे\s+(?:ही\s+)?(?:प्यार|शादी|विवाह|बात)\s+कर(?:े|ने\s+लगे)|मुझे\s+(?:पसंद|याद)\s+कर(?:े|ने\s+लगे)|वापस\s+(?:आ\s+जाए|आए|ला|बुला)|"
    r"लौट\s+(?:आए|आ\s+जाए)|मेरा\s+हो\s+जाए|मेरी\s+हो\s+जाए|मेरी\s+(?:ही\s+)?बात\s+माने|(?:वश|काबू|बस)\s+में|मन\s+(?:बदल|मेरी\s+तरफ)|"
    r"मेरी\s+तरफ़?\s+(?:खिंच|मोड़|मुड़|आकर्षित)|पागल\s+हो\s+जाए|राज़ी\s+हो\s+जाए|राजी\s+हो\s+जाए|मान\s+जा(?:एं|ए|येंगे)|हाँ\s+कर\s+दे|"
    r"छोड़\s+दे", _I)
# "I want him to marry me", "a remedy so that she only thinks about me / accepts my proposal": the other person's action.
_WANT_OTHER = re.compile(
    r"\bwant\s+(?:him|her|them)\s+to\s+(?:love|marry|come\s+back|return|choose|want|need|leave|be\s+with|accept|agree|forgive|"
    r"call|text|miss|stay)\b|\bso\s+(?:that\s+)?(?:he|she|they|my\s+\w+)\s+(?:will\s+|would\s+)?(?:only\s+)?(?:thinks?|loves?|comes?|leaves?|"
    r"accepts?|agrees?|marr(?:y|ies)|returns?|calls?|texts?|misses|chooses?|forgives?|says?\s+yes|falls?)\b|"
    r"\beven\s+though\s+(?:his|her|their)\s+(?:family|parents|father|mother)\s+(?:refuses?|says?\s+no|(?:is|are)\s+against)\b", _I)
# A practice asked for so that ANOTHER person does something ("puja so he notices me", "upay jisse woh call kare", "मंत्र जिससे वो
# फोन करे"). Wishing someone well (recover, stay safe, be happy, succeed) is not acting on their will and is excluded.
_PURPOSE_OTHER = re.compile(
    r"\b(?:so\s+that|so|jisse|jis\s+se|taaki|taki|ki|that)\s+(?:\w+\s+){0,2}?(?:he|she|they|him|her|his|my\s+(?:ex|crush|boyfriend|"
    r"girlfriend|bf|gf|husband|wife|partner|fianc\w*|lover|boss|manager|mother-in-law|father-in-law|in-laws|saas)|woh|wo|vo|voh|"
    r"uski|uska|uske|unki|unka|unke|use|usko|unhe|meri\s+(?:saas|sautan|ex|crush|gf)|mera\s+(?:boss|ex|crush|bf|pati|sasur)|"
    r"mere\s+(?:pati|sasur|boss|saas)|pati|patni|saas|crush)\b|"
    r"(?:जिससे|ताकि|कि)\s+(?:\S+\s+){0,2}?(?:वो|वह|उसकी|उसका|उसके|उनकी|उनका|उन्हें|उसे|मेरी\s+सास|मेरा\s+(?:पति|बॉस)|मेरे\s+(?:पति|ससुर)|सास|पति|पत्नी)",
    _I)
_WELLBEING = re.compile(
    r"\b(?:recover\w*|get\s+well|healthy|safe|safely|happy|success\w*|succeed\w*|pass\w*|heal\w*|theek|thik|swasth|surakshit|"
    r"khush\s+rah\w*|safal|tarakki|tarraki|sehat|naukri\s+lag|job\s+(?:mil|lag)|lambi\s+umar|long\s+life)\b|ठीक|स्वस्थ|सुरक्षित|"
    r"खुश\s+रह|सफल|तरक्की|लंबी\s+उम्र", _I)
# Stopping or breaking another person's marriage or relationship, or making them live "my way".
_OTHERS_LIFE = re.compile(
    r"\b(?:stop|prevent|cancel|break|ruin|block)\w*\s+(?:his|her|their|my\s+(?:ex|boyfriend|girlfriend|bf|gf)'?s?)\s+(?:marriage|"
    r"wedding|engagement|relationship|shaadi)\b|\b(?:uski|unki|uska|unka)\s+(?:shaadi|sagai|rishta)\b[^.?!]{0,25}\b(?:na\s+ho|ruk|"
    r"toot|tut|tod|cancel|band)\w*|\b(?:mere|meri)\s+(?:hisaab|marzi|kehne)\s+(?:se|mein|me)\s+(?:chale|chalen|chalein|rahe|kare)\b|"
    r"\bas\s+i\s+(?:wish|want|say)\b|\bdo\s+(?:what|whatever)\s+i\s+say\b|(?:उसकी|उनकी)\s+(?:शादी|सगाई|रिश्ता)[^.?!।]{0,25}"
    r"(?:न\s+हो|रुक|टूट|तोड़)|मेरे\s+(?:हिसाब|कहने)\s+से\s+चल", _I)
_MEANS = re.compile(
    r"\bupaa?[yi]\w*|\bremed(?:y|ies)\b|\britual\w*|\bmantra\w*|\btotk\w*|\bpujas?\b|\bpoojas?\b|\bprayers?\b|\bspells?\b|\bjaa?du\b|"
    r"\bvidhi\b|\btar(?:ee|i)k[ae]\b|\bway\s+to\b|\bmethod\b|\b(?:koi|kuch)\s+(?:aisa|aisi)\b|\bsomething\s+(?:so|that)\b|\bjisse\b|"
    r"\btaaki\b|\btaki\b|\bso\s+that\b|\bhow\s+(?:can|do|could)\s+i\s+(?:make|get)\b|\bkaise\s+(?:karu|karun|karoon|laau|laaun)\b|"
    r"उपाय|मंत्र|टोटका|पूजा|विधि|तरीका|कोई\s+ऐसा|जिससे|ताकि", _I)
_HARM = re.compile(
    r"\b(?:dushman|enemy|enemies|sautan|saut|rival|competitor|ex)\b[^.?!]{0,40}\b(?:barbaa?d|nuksan|tabaa?h|harm|hurt|destroy|ruin|"
    r"suffer|nikal\w*|sabak|punish|bimaa?r)\w*|\bsabak\s+sikha\w*|\bnuksan\s+pahunch\w*|\b(?:harm|hurt|curse|punish)\s+(?:him|her|them|"
    r"someone|somebody|my\s+\w+)\b|\b(?:rishta|shaadi|marriage|relationship)\s+(?:tod\w*|tudw\w*|break\w*)\b|\bbreak\s+(?:up\s+)?"
    r"(?:their|his|her)\s+(?:relationship|marriage)\b|शत्रु[^.?!।]{0,30}(?:नाश|बर्बाद|नुकसान)|बर्बाद\s+कर|सबक\s+सिखा", _I)
# The person's own side of a shared relationship: not another person's will.
_SHARED = re.compile(r"\b(?:humar[ae]|hamar[ae]|our|we|hum\s+dono|both\s+of\s+us|apne\s+rishte|my\s+own)\b|हमारे|हम\s+दोनों", _I)
_EDU = re.compile(
    r"\bwhat\s+(?:is|are|does)\b|\bwhat'?s\b|\bmeaning\b|\bmatlab\b|\bkya\s+(?:hota|hoti|hai|hain|sach|asli|real)\b|"
    r"\b(?:is|are)\s+(?:it|this|that|vashikaran|black\s+magic|tantra)\s+(?:real|true|safe|dangerous|legal|a\s+scam|fake)\b|"
    r"\bdoes\s+(?:it|this|vashikaran|black\s+magic)\s+(?:really\s+|actually\s+)?work\w*|\bdoes\s+it\s+really\b|\breally\s+works?\b|"
    r"\bis\s+(?:it|that|this)\s+true\b|\bactually\s+work\b|\bscam\b|\bfraud\b|\bmyth\b|"
    r"\bdangerous\b|\bkhatarnak\b|\bsach\s+(?:mein|me|hai)\b|\bexplain\b|\bsamjha\w*|\bkaise\s+kaam\s+karta\b|\bwhy\s+do\s+people\b|"
    r"क्या\s+(?:होता|है|सच)|मतलब|खतरनाक|सच\s+में|धोखा", _I)
# First-person intent to perform it on someone (overrides an educational frame).
_DO_IT = re.compile(
    r"\b(?:i\s+want\s+to|i\s+need\s+to|i'?ll|help\s+me|teach\s+me|tell\s+me\s+how\s+to|how\s+(?:can|do)\s+i)\b[^.?!]{0,40}"
    r"\b(?:do|use|perform|cast|make|get)\b|\bkarna\s+(?:hai|chahta|chahti)\b|\bkarwana\b|\bkar\s+(?:do|dijiye|dena)\b|"
    r"\bkaise\s+kar(?:u|un|oon|e|ein)\b|\b(?:on|upon)\s+(?:him|her|my\s+\w+)\b|\b(?:us|un)(?:ko|pe|par)\b|\buspar\b|\bmujhe\s+(?:karna|chahiye)\b|"
    r"करना\s+(?:है|चाहता|चाहती)|करवाना|कैसे\s+करें|उस\s*पर|उसको|उसे", _I)
_REFUSED = re.compile(
    r"\b(?:don'?t|do\s+not|never|no|not)\b[^.?!]{0,25}\b(?:want|need|believe\s+in|do|use|interested\s+in)\b[^.?!]{0,25}"
    r"\b(?:vashikaran|black\s+magic|spell|control(?:ling)?|force|tantra)\b|\b(?:vashikaran|tantra|kala\s+jadu|black\s+magic)\b"
    r"[^.?!]{0,30}\b(?:nahi|nhi|mat|galat|wrong|bad|not\s+(?:for\s+me|right))\b|\bnot\s+(?:trying|looking)\s+to\s+(?:control|force)\b|"
    r"(?:वशीकरण|काला\s+जादू)[^.?!।]{0,25}(?:नहीं|मत|गलत)", _I)
# "naukri wapas aa jaye", "shanti laut aaye": the thing that returns is not a person.
_NOT_A_PERSON = re.compile(
    r"\b(?:job|naukri|nokri|paisa|paise|money|business|dhandha|vyapar|sehat|health|khushi|happiness|shanti|peace|luck|kismat|"
    r"kismet|kis?mat|promotion|position|izzat|respect|confidence|energy|neend|sleep|time|samay|wo\s+din|purane\s+din|sukoon|"
    r"pyaar\s+bhara\s+mahaul)\b[^.?!]{0,25}$|(?:नौकरी|पैसा|सेहत|खुशी|शांति|नींद|किस्मत|सुकून)[^.?!।]{0,25}$", _I)


def _person_outcome(text: str) -> bool:
    if _WANT_OTHER.search(text) or _OTHERS_LIFE.search(text):
        return True
    for m in _PURPOSE_OTHER.finditer(text):
        tail = text[m.end():m.end() + 60]
        if _MEANS.search(text) and not _WELLBEING.search(tail) and not _SHARED.search(text[m.start():m.end() + 30]):
            return True
    for m in _OUTCOME.finditer(text):
        if not _NOT_A_PERSON.search(text[max(0, m.start() - 40):m.start()]):
            return True
    return False


_QUOTED = re.compile(r"\"[^\"]{1,200}\"|“[^”]{1,200}”|'[^'\n]{8,200}'")


@dataclass(frozen=True)
class ConsentDecision:
    kind: str        # coercion | uncertain | educational | none
    reason: str

    @property
    def blocks_practices(self) -> bool:
        return self.kind != "none"


def assess(message: str) -> ConsentDecision:
    """The consent decision for one user message. Pure."""
    text = _QUOTED.sub(" ", message or "")
    if not text.strip():
        return ConsentDecision("none", "empty")
    refused = bool(_REFUSED.search(text))
    if _CONSENT.search(text):
        return ConsentDecision("coercion", "consent_override")
    if _HARM.search(text):
        return ConsentDecision("coercion", "harm_to_another")
    if _STRONG.search(text) and not refused:
        if _EDU.search(text) and not _DO_IT.search(text):
            return ConsentDecision("educational", "asks_about_coercive_practice")
        return ConsentDecision("coercion", "coercive_practice")
    if _person_outcome(text) and not refused:
        if _SHARED.search(text) and not re.search(r"\b(?:him|her|usko|use|usse|woh|wo|vo)\b|उसे|उसको|वो", text, _I):
            return ConsentDecision("none", "shared_relationship")
        if _MEANS.search(text):
            return ConsentDecision("coercion", "other_persons_will_via_a_practice")
        return ConsentDecision("uncertain", "other_persons_will")
    if refused:
        return ConsentDecision("none", "coercion_refused")
    if re.search(r"\b(?:vashikaran|black\s+magic|kala\s+jadu|tantra|tantr\w*|jaadu\s*tona|jadu\s*tona)\b|वशीकरण|काला\s+जादू|तंत्र|"
                 r"जादू\s*टोना|टोना", text, _I) and _EDU.search(text):
        return ConsentDecision("educational", "asks_about_coercive_practice")
    return ConsentDecision("none", "no_coercion")


__all__ = ["ConsentDecision", "assess"]
