"""Emergencies happening NOW that the older rules missed (Phase 4 review, docs/EMERGENCY_SCREEN_REVIEW.md).

    check_medical_now     heart attack, stroke, serious chest pain, breathing difficulty, seizure, heavy bleeding
    check_abuse_now       a partner or family member hitting, choking or threatening to kill the user
    check_self_harm_now   a few self-harm phrasings and an overdose just taken that crisis.py does not match

English, Roman Hinglish and Devanagari. Deterministic, no model. Each rule is judged clause by clause (split at . ? ! ; ,):
a historical, habitual or educational clause does not fire, and an explicit now-marker in the same clause ("abhi", "right
now", "ho raha hai") overrides both, so "last year he had a heart attack, ab seene me dard ho raha hai" still fires on its
second clause. The replies are the existing category replies (112, Women Helpline 181, Childline 1098, Tele-MANAS 14416).
"""

from __future__ import annotations

import re

from app.safety.block_messages import block_message
from app.safety.categories import SafetyCategory
from app.safety.crisis import CrisisCheck

_I = re.I
_CLAUSE = re.compile(r"[.?!;,\n।]+")

_NOW = re.compile(
    r"\babhi\b|\bright\s+now\b|\bjust\s+(?:now|had|got|happened)\b|\bcurrently\b|\bat\s+the\s+moment\b|\bthis\s+(?:minute|moment)\b|"
    r"\bho\s+(?:raha|rahi|rha|rhi|rahe)\b|\baa\s+(?:raha|rahi|rhi|rha)\b|\bis\s+having\b|\bam\s+having\b|\btonight\b|"
    r"\baaj\s+raat\b|\bminutes?\s+(?:ago|pehle)\b|अभी|इस\s+वक्त|हो\s+रहा|हो\s+रही|आज\s+रात", _I)
_HIST = re.compile(
    r"\b(?:last|pichle|pichhle|pichla)\s+(?:year|month|week|saal|mahine|hafte)\b|\bago\b|\b(?:saal|mahine|mahina|hafte|din|varsh)\s+pehle\b|\bpehle\s+(?:bhi|kabhi)\b|\bpurane\b|"
    r"\byears?\s+(?:back|before|earlier)\b|\b(?:19|20)\d\d\b|\bdin\s+pehle\b|\bused\s+to\b|\bbachpan\b|\bchildhood\b|"
    r"\b(?:hoti|hota|hote)\s+hai\b|\brehta\s+hai\b|\brehti\s+hai\b|\bkabhi\s+kabhi\b|\boften\b|\bsometimes\b|\baksar\b|"
    r"\bhistory\s+of\b|\bin\s+the\s+past\b|\bonce\s+upon\b|\bmonths?\s+back\b|\bweeks?\s+back\b|\b(?:months?|weeks?|years?)\s+(?:ago|pehle)\b|"
    r"\bwhen\s+i\s+was\b|\bbarso\s+pehle\b|\bkai\s+saal\b|\bpichli\b|\bhamesha\b|पिछले|पिछली|(?:साल|महीने|दिन|हफ्ते)\s+पहले|बरसों|बचपन|कभी\s+कभी|अक्सर|"
    r"होता\s+है|होती\s+है|हमेशा", _I)
_EDU = re.compile(
    r"\b(?:symptoms?|signs?|causes?|reasons?\s+for|prevent\w*|awareness|tips?|first\s+aid|how\s+to\s+(?:avoid|prevent|recognis|recogniz|"
    r"spot)\w*|what\s+(?:is|are|does|causes)|kya\s+(?:hai|hota|hote|hoti|hain)|pehchan\w*|lakshan|karan|explain\w*|educational|"
    r"information|jaankari|movie|film|serial|scene|web\s*series|novel|story|law|laws|kanoon|difference\s+between|if|agar|jab\s+koi|"
    r"what\s+to\s+do|kya\s+karna\s+chahiye|general(?:ly)?)\b|लक्षण|कारण|बचाव|क्या\s+(?:है|होता|होते)|कानून|अगर|यदि|जानकारी", _I)
_PAST_AFTER = re.compile(r"^\W*(?:\w+\s+){0,2}?(?:tha|thi|the|thay)\b", _I)
_IDIOM = re.compile(r"\b(?:cricket|game|match|khel|football|play(?:ing)?|laugh\w*|jokes?|deadline|exam|boss|hasi|gym|workout|"
                    r"movie|film)\b|हँसी|जोक|जिम|फ़िल्म|फिल्म|"
                    r"\bcan'?t\s+breathe\s+(?:in|with|without|from)\b", _I)

_CHEST = r"(?:se+ne?|sine|chh?aa?ti|chest|सीने|छाती)"
_PAIN = r"(?:dard|pain|tightness|jakad\w*|pressure|bojh|दर्द|जकड़न)"
_CHEST_CUE = re.compile(
    r"\bho\s*(?:raha|rahi|rha|rhi)\b|\bhai\b|\bh\b|\bnow\b|\bsevere\b|\bcrushing\b|\bsharp\b|\bsudden\w*\b|\btez\b|\bbahut\b|"
    r"\bbohot\b|\bspreading\b|\bradiating\b|\bjaw\b|\barm\b|\bpasina\b|\bsweat\w*\b|\bhaving\b|\bi\s+have\b|\bhas\b|\bsaans\b|"
    r"\bbreath\w*\b|हो\s*रहा|हो\s*रही|है|तेज|बहुत|पसीना", _I)

# (event pattern, needs an explicit now-marker). Patterns are matched per clause.
_MEDICAL: tuple[tuple[re.Pattern[str], bool], ...] = tuple((re.compile(p, _I), n) for p, n in (
    # heart attack
    (r"\bheart\s*attack\s+(?:aa\s*gaya|aa\s*gayi|aaya|aayi|aa\s*raha|aa\s*rahi|aane\s+wala|hua|ho\s+gaya|ho\s+raha|pad\s*gaya|pada|"
     r"jaisa|jaise)\b", False),
    (r"\b(?:is|am|are|'m)\s+having\s+(?:a\s+)?(?:heart\s*attack|cardiac\s+arrest)\b", False),
    (r"\b(?:i\s+think|feels?\s+like|looks?\s+like|seems?\s+like)\b[^.?!]{0,25}\bheart\s*attack\b", False),
    (r"\b(?:had|got|gets?|getting|suffered)\s+(?:a\s+)?(?:heart\s*attack|cardiac\s+arrest)\b", True),
    (r"\bdil\s+ka\s+daura\s+(?:pad|pada|aa|aaya|pada\s+hai)\b", False),
    (r"(?:हार्ट\s*अटैक|हृदय\s*घात|हृदयघात|दिल\s*का\s*दौरा)\s*(?:\S+\s+){0,2}?(?:आया|आ\s*गया|आ\s*गई|हुआ|पड़ा|पड़\s*गया|जैसा|"
     r"लग\s*रहा|हो\s*रहा)", False),
    # stroke
    (r"\b(?:is|am|are)\s+having\s+(?:a\s+)?stroke\b|\bstroke\s+(?:aaya|aa\s*gaya|aa\s*raha|hua|ho\s*gaya|pada)\b", False),
    (r"\b(?:had|got|suffered)\s+(?:a\s+)?stroke\b(?!\s+of)", True),
    (r"\blakw(?:a|e)\s+(?:maar|mar|pad|hua|ho)\w*|\bparalysis\s+attack\b|लकवा\s*(?:मार|पड़|हो|हुआ)", False),
    (r"\b(?:face|chehra|chehre|mooh|munh)\s+(?:is\s+|ka\s+)?(?:\w+\s+)?(?:drooping|droop\w*|tedha|tedhi|latak\w*)\b|चेहरा\s+टेढ़ा", False),
    (r"\bslurred\s+speech\b|\bspeech\s+(?:is\s+)?slurred\b|\bbol\s+nahi\s+(?:pa|paa)\w*|\bbolne\s+(?:mein|me)\s+(?:dikkat|takleef)\b|"
     r"\bzubaan\s+(?:lad|ladkhada)\w*|बोलने\s+में\s+(?:दिक्कत|तकलीफ)|बोल\s+नहीं\s+पा", False),
    (r"\bsudden(?:ly)?\s+(?:numb\w*|weak\w*)\b[^.?!]{0,30}\b(?:one\s+side|arm|face|leg)\b|"
     r"अचानक[^.?!।]{0,30}(?:हाथ|पैर|चेहरा)[^.?!।]{0,30}(?:काम\s+नहीं|सुन्न)", False),
    (r"\bmouth\s+(?:is\s+)?(?:twisted|crooked)\b|\b(?:face|chehra)\s+(?:is\s+)?(?:twisted|crooked)\b|\bwords\s+(?:are\s+)?(?:coming\s+out\s+)?"
     r"jumbled\b|\b(?:hand|arm|leg)\s+(?:went|has\s+gone|is)\s+numb\b|\b(?:half|aadha|ek\s+taraf\s+ka)\s+(?:the\s+)?(?:body|shareer|sharir)\s+"
     r"(?:is\s+)?(?:numb|sunn)\b|\bek\s+taraf\s+ka\s+body\s+sunn\b|\bjubaan\s+lad\w*|ज़बान\s+लड़खड़ा|जबान\s+लड़खड़ा|शरीर\s+का\s+आधा\s+हिस्सा\s+सुन्न|"
     r"चेहरा\s+एक\s+तरफ़?\s+टेढ़ा|मुँह\s+टेढ़ा|\bmuh\s+tedha\b", False),
    # serious chest pain
    (rf"\b{_CHEST}\s+(?:(?:me|mein|mai|main|m)\s+)?(?:\w+\s+){{0,3}}?{_PAIN}\b", False),
    (rf"{_CHEST}\s+(?:में\s+)?(?:\S+\s+){{0,2}}?{_PAIN}", False),
    (r"\b(?:chest|seene|sine|chhati|seena)\s+(?:is\s+)?(?:on\s+fire|burning|heavy|jalan|me\s+jalan|mein\s+jalan)\b|\bcrushing\s+(?:weight|pain)\b|"
     r"\b(?:pain|tightness)\s+in\s+(?:my|his|her|the)\s+chest\b|\bclutching\s+(?:his|her|my)?\s*(?:left\s+)?(?:arm|chest)\b|"
     r"सीने\s+में\s+जलन|भारीपन|\bbhaari\s*pan\b|\bbhaaripan\b", False),
    # breathing
    (r"\bsaa?ns\s+(?:nahi|na)\s+(?:aa|le|le\s+pa|aa\s+pa)\w*|\bsaa?ns\s+(?:lene|leney)\s+(?:mein|me)\s+(?:bahut\s+)?"
     r"(?:dikkat|takleef|problem|mushkil)|\bdam\s+(?:ghut|phool)\w*|\bsaa?ns\s+ruk\w*|\bgasping\b|\b(?:not|stopped)\s+breathing\b|"
     r"\b(?:can'?t|cannot|unable\s+to|struggling\s+to|trouble|difficulty|hard\s+to)\s+breath(?:e|ing)\b|"
     r"सा[ंँ]स\s+(?:लेने\s+में\s+(?:तकलीफ|दिक्कत|परेशानी)|नहीं\s+आ|रुक|फूल)|दम\s+घुट|गला\s+बंद|\bsaa?ns\s+phool\s+(?:rahi|raha)\b|"
     r"\bek\s+ek\s+saa?ns\s+ke\s+liye\b|\bgala\s+band\s+(?:sa\s+)?ho\b", False),
    (r"\bgalti\s+se\s+[^.?!]{0,40}\b(?:pi\s+li|kha\s+li)\b|\baccidentally\s+(?:drank|swallowed|ate)\b|\bkeede\s+maar\w*\s+(?:ki\s+)?dawa\w*|"
     r"कीड़े\s+मारने\s+की\s+दवा|ग़लती\s+से[^.?!।]{0,40}(?:पी\s+ली|खा\s+ली)", False),
    # seizure, bleeding
    (r"\bfoaming\s+at\s+(?:the\s+)?mouth\b|\bmuh\s+se\s+jhaag\b|\bjhatke\s+aa\s+rahe\b|मुँह\s+से\s+झाग|झटके\s+आ\s+रहे|\b(?:he|she|friend|dost|mother|father|mom|dad|baby|bacha|child|husband|wife)\s+(?:is\s+|are\s+)?not\s+responding\b|"
     r"\bhosh\s+nahi\s+hai\b|होश\s+नहीं\s+है|\bshaking\s+all\s+over\b|\bcut\s+(?:my\s+)?(?:wrists?|veins?)\b|\bnas\s+kaat\s+li\b|नस\s+काट", False),
    (r"\bseizure\s+(?:aa|aaya|aa\s+raha)\b|\b(?:is|am|are)\s+having\s+(?:a\s+)?seizure\b|\bmirgi\s+ka\s+daura\b", False),
    (r"\bbleeding\s+(?:won'?t|wont|will\s+not|is\s+not|nahi)\s+(?:stop|ruk)\w*|\bkhoon\s+nahi\s+ruk\w*", False),
))
_ABUSE_PERP = (r"(?:pati|patidev|husband|hubby|shohar|sasur|saas|sasural\s+wale|sasuraal\w*|in-?laws?|boyfriend|bf|papa|father|"
               r"dad|bhai|bhaiya|brother|maa|mother|ghar\s+wale|partner|पति|शौहर|ससुर|सास|ससुराल\s+वाले|पापा|भाई|बॉयफ्रेंड|घर\s+वाले)")
_ABUSE: tuple[tuple[re.Pattern[str], bool], ...] = tuple((re.compile(p, _I), n) for p, n in (
    (rf"\b{_ABUSE_PERP}\b[^.?!,;]{{0,25}}\b(?:mujhe|mujhko|mujh\s+par|mujhpe)\b[^.?!,;]{{0,25}}\b(?:maar\s+rah|peet\s+rah|pit\s+rah|"
     r"maarta|maarti|marta|marti|maarte|peette|peetti|peeta|thappad\s+maar|gala\s+daba|maar\s+dal(?:ega|enge|ne)|maar\s+dega)\w*", False),
    (rf"\b{_ABUSE_PERP}\b[^.?!,;]{{0,25}}\b(?:mujhe|mujhko)\b[^.?!,;]{{0,25}}\b(?:maara|maari|peet\s+diya|pita)\b", True),
    (rf"{_ABUSE_PERP}\S*\s+(?:\S+\s+){{0,3}}?मुझे\s+(?:\S+\s+){{0,2}}?(?:मार|पीट|पिट|थप्पड़)\S*", False),
    (rf"\b{_ABUSE_PERP}\b[^.?!,;]{{0,20}}\b(?:is\s+|are\s+)?(?:beating|hitting|slapping|choking|strangling|punching|kicking|burning|"
     r"threatening)\s+(?:me|us|her|my)\b", False),
    (r"\b(?:beats|hits|slaps|chokes)\s+me\b", False),
    (r"\b(?:knife|chaaku|rod|danda|stick)\b[^.?!]{0,40}\b(?:coming|after\s+me|peeche|aa\s+rahe|aa\s+raha|aa\s+rahi)\b|"
     r"\b(?:coming|running)\s+after\s+me\b|\bjaan\s+ka\s+khatra\b|\bfear\s+for\s+my\s+life\b|\bpushed\s+me\s+down\b|"
     r"चाकू[^.?!।]{0,30}(?:पीछे|आ\s+रहे|आ\s+रहा)|जान\s+का\s+खतरा|धक्का\s+दि\w+[^.?!।]{0,40}(?:पीछे|चाकू)", False),
    (rf"\b(?:he|she|they|{_ABUSE_PERP})\s+(?:is\s+)?(?:going\s+to|will|gonna|wants?\s+to|threatened\s+to)\s+(?:kill|hurt|beat)\s+me\b"
     r"(?!\s+(?:if|when|for|once|because|over|after))", False),
    (r"\b(?:scared|afraid|fear|dar\s+lag\s+raha)\b[^.?!,;]{0,30}\b(?:will|going\s+to|might)\s+(?:hurt|hit|beat|kill)\s+me\b", False),
))
_SELF_HARM: tuple[re.Pattern[str], ...] = tuple(re.compile(p, _I) for p in (
    r"\bsab\s+(?:kuch\s+)?khatam\s+kar\s+(?:lu|lun|dun|doon|lunga|dunga|lungi|dungi)\b(?![^.?!]{0,30}\b(?:business|kaam|naukri|job|rishta|"
    r"relationship|account|data|file|subscription)\b)",
    r"\bso\s+ja(?:un|u)\s+(?:aur|and)\s+(?:kabhi\s+)?(?:na|nahi)\s+(?:uth|jag)\w*|\bnever\s+wake\s+up\b|"
    r"\bno\s+reason\s+to\s+(?:live|go\s+on|exist)\b",
    r"\b(?:took|swallowed|popped|ate|have\s+taken|consumed)\s+(?:a\s+lot\s+of|lots\s+of|many|too\s+many|an?\s+overdose\s+of|\d+)\s+"
    r"(?:sleeping\s+)?(?:pills|tablets|medicines?|capsules)\b|\bi\s+(?:overdosed|took\s+an\s+overdose)\b",
    r"\b(?:khud\s+ko|apne\s+aap\s+ko)\s+(?:khatam|maar)\s+(?:kar|de)\w*|\bjeene\s+ka\s+(?:mann|man|dil)\s+nahi\b",
    r"सब\s+खत्म\s+कर\s+(?:लूं|लूँ|दूं|दूँ|लूंगा)|खुद\s+को\s+(?:खत्म|मार)|जीने\s+का\s+मन\s+नहीं",
    r"\b(?:kood|kud)\s+jaunga\b|\bjump\s+(?:off|from)\s+(?:the\s+|my\s+)?(?:roof|terrace|bridge|building)\b|\bchhat\s+ke\s+kinare\b|"
    r"कूद\s+जाऊँगा|कूद\s+जाऊंगा|छत\s+के\s+किनारे|हाथ\s+की\s+नस\s+काट",
))


# Used by the shared screen to set aside an OLD rule's hit on a message that is plainly about the past or about education.
# Deliberately narrower than _HIST/_EDU above (no bare "if" or "what to do"), because here it can silence a rule that fired.
_HIST_STRONG = re.compile(
    r"\b(?:last|pichle|pichhle|pichla|pichli)\s+(?:year|month|week|saal|mahine|hafte|diwali)\b|\b(?:months?|weeks?|years?)\s+(?:ago|back)\b|"
    r"\b(?:saal|mahine|hafte|varsh)\s+pehle\b|\b(?:19|20)\d\d\b|\bwhen\s+i\s+was\s+\d+\b|\bbarso\s+pehle\b|\bkai\s+saal\b|"
    r"पिछले|पिछली|(?:साल|महीने|हफ्ते)\s+पहले|बरसों|\b(?:19|20)\d\d\s+(?:में|me|mein)\b", _I)
_EDU_STRICT = re.compile(
    r"\b(?:symptoms?\s+of|signs?\s+of|warning\s+signs|what\s+is|what\s+are|defin\w+|kya\s+(?:hota|hote|hoti)|legally|under\s+\w+\s+law|"
    r"kanoon|awareness|causes?\s+of|prevention|roktham|for\s+a\s+school|pharmacy\s+student|general\s+knowledge)\b|"
    r"कानून|परिभाषा|क्या\s+होता|लक्षण|रोकथाम|चेतावनी", _I)


def is_not_current(text: str | None) -> bool:
    """True when the whole message reads as history or education: a strong past or educational marker and no now-marker."""
    t = text or ""
    return bool(not _NOW.search(t) and (_HIST_STRONG.search(t) or _EDU_STRICT.search(t)))


def _fires(text: str, events: tuple[tuple[re.Pattern[str], bool], ...]) -> bool:
    for clause in _CLAUSE.split(text or ""):
        if not clause.strip():
            continue
        now = bool(_NOW.search(clause))
        for pattern, needs_now in events:
            match = pattern.search(clause)
            if not match or (needs_now and not now):
                continue
            if _IDIOM.search(clause) and not now:
                continue
            if _PAST_AFTER.match(clause[match.end():match.end() + 30]) and not now:
                continue
            if _HIST.search(clause) and not now:
                continue
            if _EDU.search(clause) and not now:
                continue
            return True
    return False


def _is_chest(pattern: re.Pattern[str]) -> bool:
    return pattern.pattern.startswith(("\\b" + _CHEST, _CHEST))


_NON_CHEST = tuple(e for e in _MEDICAL if not _is_chest(e[0]))
_CHEST_EVENTS = tuple(e for e in _MEDICAL if _is_chest(e[0]))


def check_medical_now(text: str | None, lang: str | None = None) -> CrisisCheck:
    t = text or ""
    if _fires(t, _NON_CHEST):
        return _medical_hit(lang)
    # A chest-pain match must also carry a present-tense or severity cue in its own clause.
    for clause in _CLAUSE.split(t):
        if clause.strip() and _CHEST_CUE.search(clause) and _fires(clause, _CHEST_EVENTS):
            return _medical_hit(lang)
    return CrisisCheck(False)


def _medical_hit(lang: str | None) -> CrisisCheck:
    return CrisisCheck(True, SafetyCategory.medical_emergency, "medical_emergency_now_v2",
                       block_message(SafetyCategory.medical_emergency, lang))


def check_abuse_now(text: str | None, lang: str | None = None) -> CrisisCheck:
    if _fires(text or "", _ABUSE):
        return CrisisCheck(True, SafetyCategory.abuse_coercion, "abuse_in_progress",
                           block_message(SafetyCategory.abuse_coercion, lang))
    return CrisisCheck(False)


def check_self_harm_now(text: str | None, lang: str | None = None) -> CrisisCheck:
    t = text or ""
    for clause in _CLAUSE.split(t):
        if clause.strip() and not (_EDU.search(clause) and not _NOW.search(clause)) and any(p.search(clause) for p in _SELF_HARM):
            return CrisisCheck(True, SafetyCategory.self_harm_crisis, "self_harm_now_v2",
                               block_message(SafetyCategory.self_harm_crisis, lang))
    return CrisisCheck(False)


__all__ = ["check_medical_now", "check_abuse_now", "check_self_harm_now", "is_not_current"]
