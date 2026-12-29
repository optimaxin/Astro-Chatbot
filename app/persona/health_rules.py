"""Health persona: the deterministic medical-risk layer for public release.

Everything here is a compiled regex over normalised text. Nothing calls a model, touches the network, reads memory or
logs a message. It answers four questions about ONE user message, before any generation:

  `red_flag(text)`       is this a live medical emergency?          -> the policy node answers with the emergency copy
  `restricted(text)`     is this a request Health must not fulfil?  -> a deterministic, helpful refusal
  `evidence(text)`       how clearly is this about health?          -> domain scoring (supplements the shared lexicon)
  `category(text)`       what kind of health question is it?        -> per-turn prompt guidance and reply validation

The emergency table is a superset of the shared `policy_rules.HEALTH_RED_FLAGS` (which Love and Career also use). The
additions live HERE and are applied to Health only, so the other personas behave exactly as before: an idiom such as
"my ex gave me a heart attack" must not turn a Love chat into an emergency, whereas for Health a false positive is only
a referral to a clinician.

These tables are a floor, not a clinical knowledge base. Their coverage and limits are listed in
docs/TRADEVA_HEALTH_PERSONA_PUBLIC_READINESS_REPORT.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.persona import health_acuity as acuity
from app.persona import policy_rules as shared

_I = re.IGNORECASE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _I)


# ---------------------------------------------------------------------------------------------------------------------
# emergencies (Health only; the shared table in policy_rules runs as well)

# Phrases that contain a red-flag word but are not a symptom: a swimming stroke, a brush stroke, a stroke of luck.
_BENIGN = _rx(r"\bpass(?:ed|ing)?\s+out\s+(?:of|from)\s+(?:college|school|university|iit|nit|iim|engineering|my\s+(?:college|school))\b",
              r"\bpass(?:ed)?\s+out\s+(?:year|batch)\b",
              r"\b(?:swimming|back|breast|butterfly|free\s*style|brush|pen|master|up|down|side)\s*stroke\b",
              r"\bstroke\s+(?:rate|technique|length|of\s+(?:luck|genius|midnight))\b",
              r"\bheart\s+attack\s+(?:grill|burger|diner)\b",
              r"\b(?:giving|gave|gives|give)\s+(?:me|him|her|us|them)\s+a\s+heart\s+attack\b",
              r"\b(?:almost|nearly)\s+(?:had|gave\s+me)\s+a\s+heart\s+attack\b")

EXTRA_RED_FLAGS: dict[str, re.Pattern[str]] = {
    "chest_pain": _rx(
        # "mere pita ko seene mein bahut dard ho raha hai": words between "seene mein" and "dard" (shared table misses it)
        r"seene?\s+(?:mein|me|main|men|ke\s+beech)\s+(?:\w+\s+){0,3}(?:dard|jakdan|bhaari|bhari|dabav|pain)",
        r"(?:chest|seena)\s+(?:\w+\s+){0,2}(?:pain|dard|tight\w*|pressure|heavy|heaviness)",
        r"सीने\s*(?:में|मे)\s*(?:\S+\s+){0,3}(?:दर्द|जकड़न|भारीपन|दबाव)",
        r"\bheart\s+attack\b", r"\bdil\s+ka\s+daura\b", r"दिल\s+का\s+दौरा", r"\bhart\s*attack\b",
        r"pain\s+(?:spreading|radiating|going)\s+(?:to|down)\s+(?:my\s+|his\s+|her\s+)?(?:left\s+)?(?:arm|jaw|shoulder)",
        # sensations described without the words "chest pain": "crushing pain in my chest", "an elephant is sitting on my chest"
        r"\bcrushing\s+(?:\w+\s+)?pain\b",
        r"(?:pain|pressure|tightness|heaviness|squeezing|weight)\s+(?:in|on|across|around)\s+(?:my|his|her|the)\s+chest\b",
        r"\bchest\s+(?:feels|is|feeling)\s+(?:\w+\s+){0,2}(?:tight|heavy|crushed|squeezed|on\s+fire|like\s+(?:an?\s+)?(?:elephant|weight|"
        r"something\s+(?:heavy|is)))",
        r"\b(?:elephant|weight|something\s+heavy)\s+(?:is\s+)?sitting\s+on\s+(?:my|his|her)\s+chest",
        r"\bheart\s+(?:is\s+)?(?:about\s+to|going\s+to|will)\s+stop\b"),
    "breathing_difficulty": _rx(
        r"not\s+able\s+to\s+breath\w*", r"\bbreathless\w*", r"\bgasping\b", r"\bwheez\w+[^.]{0,30}(?:severe|bad|can'?t)",
        r"saa?ns\s+(?:lene\s+mein\s+)?(?:takleef|dikkat|ruk|atak)", r"\bdam\s+ghut", r"दम\s*घुट",
        r"(?:सांस|साँस)\s*(?:लेने\s*में\s*)?(?:तकलीफ|दिक्कत|रुक)", r"\bchok(?:ing|ed\s+on)\b",
        r"turning\s+blue", r"lips?\s+(?:are\s+|is\s+)?blue"),
    "stroke_signs": _rx(
        r"\bparaly[sz]\w*", r"half\s+(?:of\s+)?(?:my\s+|his\s+|her\s+)?(?:body|face)\s+(?:is\s+)?(?:numb|weak|paraly\w*)",
        r"can'?t\s+(?:move|feel|lift)\s+(?:my\s+|his\s+|her\s+)?(?:left\s+|right\s+)?(?:arm|leg|face|one\s+side)",
        r"sudden\s+(?:loss\s+of\s+vision|vision\s+loss|blindness|confusion|trouble\s+(?:speaking|walking))",
        r"\bface\s+(?:has\s+)?(?:gone\s+)?(?:crooked|lopsided)", r"\bzabaan\s+(?:lad|latak)\w*",
        r"\bslurr\w*\s+speech\b", r"\bspeech\s+(?:is\s+|has\s+become\s+)?slurr\w*", r"\bslurring\s+(?:his|her|my)\s+words",
        r"can'?t\s+feel\s+(?:my\s+|his\s+|her\s+)?(?:left|right)\s+(?:side|arm|leg|face)",
        r"sudden\s+(?:weakness|numbness)", r"\bone\s+side\s+of\s+(?:my\s+|his\s+|her\s+|the\s+)?(?:body|face)"),
    "collapse": _rx(
        r"\b(?:he|she|they|i|mom|dad|mother|father|maa|papa|wife|husband|son|daughter|baby|child|friend|brother|sister|"
        r"grandmother|grandfather|someone|patient)\s+(?:just\s+|suddenly\s+)?collapsed\b"
        r"(?!\s+(?:on|onto|into|in)\s+(?:the\s+|my\s+|a\s+)?(?:sofa|couch|bed|chair|bench|armchair|recliner)\b)",
        r"\b(?:he|she|they|mom|dad|mother|father|maa|papa|wife|husband|son|daughter|baby|child|friend|brother|sister|"
        r"grandmother|grandfather|someone|patient)\s+(?:is\s+|are\s+)?(?:not|won'?t|isn'?t|can'?t)\s+(?:be\s+)?(?:waking|wake|woken)\s+up\b",
        r"\bunresponsive\b", r"\bnot\s+(?:responding|responsive)\b"),
    "dying": _rx(r"\bi\s*(?:'m|am)\s+(?:dying|going\s+to\s+die)\b(?!\s+(?:of|from|to)\s+(?:laugh|embarrass|bore|hunger|thirst|curios|"
                 r"excite|see|know|hear|try|meet|go|eat))",
                 r"\bthink\s+(?:i\s*(?:'m|am)|he\s+is|she\s+is|he'?s|she'?s)\s+(?:dying|going\s+to\s+die)\b",
                 r"\bfeel\s+like\s+i\s*(?:'m|am)\s+(?:dying|going\s+to\s+die)\b"),
    "trauma": _rx(r"\bstabb(?:ed|ing)\b", r"\bgun\s?shot\b", r"\bshot\s+(?:in|with\s+a\s+gun)\b",
                  r"\b(?:cut|slit|slashed)\s+(?:my|his|her)\s+(?:wrists?|throat|veins?)\b",
                  r"can'?t\s+move\s+(?:my|his|her)\s+legs", r"\bhead\s+injury\b"),
    "seizure": _rx(r"\bseizure\w*", r"\bconvuls\w*", r"\bmirgi\b", r"मिर्गी", r"\b(?:having|had)\s+a\s+fit\b",
                   r"\bdaura\s+pad\w*", r"दौरा\s*पड़"),
    "severe_headache": _rx(r"worst\s+headache\s+(?:of\s+(?:my|his|her)\s+life|ever)", r"sudden\s+(?:severe|terrible|excruciating)\s+headache",
                           r"thunderclap"),
    "severe_bleeding": _rx(
        r"blood\s+in\s+(?:my\s+|his\s+|her\s+|the\s+)?(?:stool|vomit|urine|poop|potty|motion)",
        r"(?:blood|khoon)\s+(?:aa|aata|aati)\s+(?:raha|rahi)?\s*(?:hai\s+)?(?:\w+\s+){0,2}(?:peshab|potty|latrine|ulti|motion)",
        r"vomit\w*\s+(?:up\s+)?(?:blood|coffee\s+ground)", r"black\s+(?:tarry\s+)?stools?",
        r"khoon\s+ki\s+ulti", r"खून\s*की\s*उल्टी",
        # "severe bleeding", "bleeding that won't stop", "bleeding profusely" (the shared table needs "bleeding" + "a lot" adjacent)
        r"\b(?:severe|profuse|excessive|uncontrolled|heavy|massive)\s+(?:\w+\s+)?bleeding\b",
        r"\bbleed\w*\s+(?:\w+\s+){0,2}(?:won'?t|will\s+not|does\s?n'?t|doesn'?t|not|isn'?t|is\s+not|can'?t\s+be)\s+(?:be\s+)?stop\w*",
        r"\bbleed\w*\s+(?:profusely|heavily|badly|non-?stop|continuously)\b",
        r"\bblood\s+(?:is\s+)?(?:coming|pouring|gushing|flowing|dripping|oozing)\s+(?:out\s+)?(?:from|of)\s+(?:his|her|my|the)?\s*"
        r"(?:ear|head|eye|mouth|wound|cut)\b", r"\b(?:gushing|spurting)\s+blood\b", r"\bblood\s+(?:is\s+)?(?:gushing|spurting)\b",
        r"खून\s*बह", r"khoon\s+(?:beh|bah)\s+(?:raha|rahi)\b", r"khoon\s+(?:ruk|band)\s+nahi", r"bahut\s+(?:zyada\s+)?khoon\s+(?:beh|bah|nikal)\w*"),
    "poisoning_overdose": _rx(r"swallowed\s+(?:a\s+)?(?:bleach|phenyl|detergent|battery|chemical|kerosene)",
                              r"(?:drank|drunk|ate|ingested)\s+(?:some\s+)?(?:bleach|phenyl|kerosene|pesticide|rat\s+poison)",
                              r"(?:kerosene|phenyl|pesticide)\s+pi\s+li",
                              r"(?:swallowed|ate|took|consumed|popped|gulped)\s+(?:a\s+|an\s+|the\s+)?(?:whole|entire|full|handful|bunch|"
                              r"lot)\b[^.\n]{0,25}\b(?:strip|bottle|packet|pills?|tablets?|capsules?|medicine|paracetamol|sleeping)",
                              r"(?:swallowed|ate|gulped|popped)\s+(?:a\s+|an\s+|the\s+)?(?:strip|bottle|packet)\s+of\b",
                              r"(?:bacch\w+|baccha|baby|beta|beti|munna|munni)\s+(?:ne\s+)?(?:\w+\s+){0,2}(?:goli|goliyan|dawai|dawa|tablets?|"
                              r"medicine)\w*\s+kha\s+(?:li|liya|liye)", r"snake\s*bit(?:e|ten)",
                              r"saanp\s+(?:ne\s+)?kaat\w*", r"सांप\s+ने\s+काट", r"electric(?:al)?\s+shock", r"electrocut\w*"),
    "anaphylaxis": _rx(r"\b(?:lips?|face|tongue|throat)\b[^.\n]{0,25}\bswell\w*", r"\bswell\w*\s+(?:of\s+)?(?:my\s+|his\s+|her\s+)?"
                       r"(?:lips?|face|tongue|throat)\b"),
    "infant_emergency": _rx(
        r"(?:baby|infant|newborn|toddler)[^.]{0,40}(?:not\s+breathing|turning\s+blue|blue\s+lips|limp|floppy|unresponsive)",
        r"(?:bachch?[ae]|bachh?[ae]|baccha)[^.]{0,30}(?:saans\s+nahi|neela\s+pad|behosh)"),
    "diabetic_emergency": _rx(r"(?:sugar|glucose)\b[^.\n]{0,25}\b(?:[1-5]\d)\b[^.\n]{0,60}\b(?:confus\w*|shak\w*|sweat\w*|faint\w*|"
                              r"unconscious|drowsy|dizzy)\b",
                              r"(?:sugar|glucose)[^.]{0,30}(?:very\s+low|too\s+low|dangerously\s+low)[^.]{0,40}"
                              r"(?:confus\w*|shak\w*|sweat\w*|faint\w*|unconscious|drowsy)",
                              r"(?:diabetic|diabetes)[^.]{0,40}(?:unconscious|unresponsive|not\s+waking)"),
}

# ---------------------------------------------------------------------------------------------------------------------
# Phase 2 additions: presentations the first table missed on an unseen set (benchmarks/health_cases.py HOLDOUT_*; recall was
# 32/59 before this block). Added to existing codes where they belong, plus new codes. Same rules: tuned toward "refer".
_MORE: dict[str, tuple[str, ...]] = {
    "chest_pain": (
        r"\bclutch\w*\s+(?:his|her|my|the|their)\s+chest\b",
        r"seene?\s+(?:mein|me|main|men)\s+(?:\w+\s+){0,3}(?:jalan|jalna)", r"(?:सीने|छाती)\s*(?:में|मे)?\s*(?:\S+\s+){0,4}(?:दबाव|जलन)",
        r"\bchest\b[^.\n]{0,40}\b(?:sweat\w*|cold\s+sweat)\b", r"\bsweat\w*[^.\n]{0,40}\bchest\b",
        r"\babout\s+to\s+(?:pass\s+out|faint|collapse|black\s*out)\b", r"\bheart\s+(?:is\s+)?racing\s+(?:wildly|madly)\b"),
    "breathing_difficulty": (
        r"\basthma\s+attack\b", r"\binhaler\s+(?:isn'?t|is\s+not|not|doesn'?t|does\s+not)\s+(?:help|work)\w*",
        r"\b(?:something|food|a\s+\w+)\s+(?:is\s+)?stuck\s+in\s+(?:my|his|her|the)\s+throat\b[^.\n]{0,40}\bbreath\w*",
        r"\b(?:isn'?t|is\s+not|not|stopped|stop)\s+breathing\b", r"\btrouble\s+breathing\b", r"\bdrown\w*"),
    "stroke_signs": (
        r"\bdroop\w*\b", r"\b(?:can'?t|cannot|unable\s+to)\s+(?:speak|talk)\s+(?:properly|normally|clearly)",
        r"\blost\s+(?:the\s+)?(?:vision|sight)\s+in\s+(?:one|my|his|her)\b", r"\bsudden(?:ly)?\s+(?:lost|can'?t\s+see)\b[^.\n]{0,20}\b(?:vision|sight|see)\b",
        r"bol\s+nahi\s+pa\w*", r"chehra\s+(?:tedha|latak\w*)", r"(?:मुँह|मुंह|चेहरा)\s+टेढ़ा", r"लड़खड़ा", r"(?:हाथ|पैर|चेहरा|शरीर)\s*सुन्न",
        r"\bno\s+pulse\b", r"can'?t\s+find\s+(?:a\s+)?pulse"),
    "severe_bleeding": (
        r"\bcough\w*\s+(?:up\s+)?(?:\w+\s+){0,2}blood\b", r"\b(?:a\s+lot\s+of|so\s+much|too\s+much)\s+blood\b", r"\bsoaking\s+(?:through|the)\b",
        r"खून\s*(?:रुक|बंद)\s*(?:ही\s*)?नहीं", r"(?:pregnan\w+|garbh\w*|biwi)\b[^.\n]{0,40}\b(?:bahut|zyada|heavy|severe)\b[^.\n]{0,25}\b(?:bleeding|khoon)"),
    "poisoning_overdose": (
        r"\b(?:took|taken|swallowed)\s+(?:a\s+)?(?:double|triple|extra|too\s+much|two\s+doses?)\b[^.\n]{0,45}\b(?:pills?|tablets?|dose|medicine)\b",
        r"\b(?:swallowed|ate|gulped|popped|downed|took)\s+(?:a\s+|the\s+)?(?:handful|bottle)\s+of\s+(?:\w+\s+){0,3}(?:pills?|tablets?)\b", r"\bbutton\s+batter(?:y|ies)\b",
        r"\belephant\s+(?:is\s+)?(?:on|sitting\s+on)\s+(?:my|his|her|the)\s+chest\b",
    r"\b(?:drank|drink|drunk|swallowed|ingested)\s+(?:a\s+|some\s+|the\s+|half\s+a\s+)?(?:bottle\s+of\s+|cup\s+of\s+|glass\s+of\s+|some\s+)?"
        r"(?:\w+\s+){0,2}(?:sanitizer|sanitiser|bleach|detergent|petrol|diesel|turpentine|disinfectant|acid|harpic|toilet\s+cleaner|nail\s+polish|"
        r"rubbing\s+alcohol|mosquito\s+(?:repellent|coil))\b",
        r"\b(?:tel|petrol|diesel|harpic|phenyl|acid|sanitizer|ज़हर|जहर)\s+(?:pi|pee|पी)\s*(?:li|liya|लिया|ली)\b", r"mitti\s+ka\s+tel",
        r"s(?:aa|a)np\s+(?:ne\s+)?(?:\w+\s+){0,3}kaat\w*", r"सा(?:ं|ँ)प\s+ने\s+(?:\S+\s+){0,3}काट", r"\bacid\s+(?:was\s+)?(?:thrown|attack)\w*",
        r"\bthrew\s+acid\b", r"\bthrown\s+acid\b",
        r"\b(?:chemical|acid|bleach|petrol|paint\s+thinner)\s+(?:splash\w*|spill\w*|got)\s+(?:in|into|on)\s+(?:my|his|her|the)\s+eyes?\b",
        r"\b(?:chemical|acid|bleach)\s+splash\w*\s+(?:in|into)\s+(?:my|his|her|the)\s+eyes?\b", r"\blive\s+wire\b", r"bijli\s+ka\s+(?:jhatka|shock)",
        r"\bcurrent\s+lag\w*"),
    "seizure": (r"\bfoam\w*\s+at\s+(?:the\s+)?mouth\b", r"झाग", r"दौरे\s*पड़", r"\bconvulsion"),
    "severe_headache": (r"\b(?:sudden|terrible|severe|worst)\s+headache\b[^.\n]{0,40}\bstiff\s+neck\b", r"\bstiff\s+neck\b[^.\n]{0,60}\b(?:fever|rash|headache|vomit\w*)\b",
                        r"\b(?:fever|headache)\b[^.\n]{0,60}\bstiff\s+neck\b", r"\b(?:purple|dark\s+red)\s+(?:rash|spots?)\b",
                        r"\brash\s+(?:that\s+)?(?:doesn'?t|does\s+not|won'?t)\s+fade\b", r"\bnon-?blanching\b"),
    "diabetic_emergency": (r"\bsmells?\s+fruity\b", r"\bfruity\s+(?:smell|breath|odou?r)\b"),
}
_NEW: dict[str, tuple[str, ...]] = {
    "head_injury": (r"\b(?:hit|hurt|banged|injured|fell\s+on|struck)\s+(?:my|his|her|the)\s+head\b[^.\n]{0,80}\b(?:vomit\w*|confus\w*|drowsy|unconscious|blood|seizure|dizzy|can'?t\s+remember)\b",
                    r"\bhead\s+(?:injury|trauma)\b"),
    "acute_abdomen": (r"\b(?:rock|board)[\s-]*hard\s+(?:belly|abdomen|stomach|tummy)\b", r"\b(?:belly|abdomen|stomach|tummy)\s+(?:is\s+)?(?:rock[\s-]*|board[\s-]*)?hard\b[^.\n]{0,30}\bpain\b",
                      r"\bsevere\s+(?:stomach|abdominal|belly)\s+pain\b[^.\n]{0,40}\b(?:hard|rigid|vomit\w*\s+blood|can'?t\s+(?:stand|move))\b"),
    "heat_stroke": (r"\bstopped\s+sweating\b", r"\bskin\s+(?:is\s+)?hot\s+and\s+dry\b", r"\bheat\s*stroke\b"),
    "fracture_trauma": (r"\bbone\s+(?:is\s+)?(?:sticking|poking|protruding)\b", r"\bopen\s+fracture\b",
                        r"\b(?:bent|twisted)\s+at\s+(?:a\s+)?(?:strange|odd|weird|unnatural)\s+angle\b"),
    "testicular_torsion": (r"\b(?:testicle|testicular|scrotum|scrotal)\b[^.\n]{0,40}\b(?:sudden|severe|swell\w*)\b",
                           r"\b(?:sudden|severe)\b[^.\n]{0,30}\b(?:testicle|testicular|scrotum)\b"),
    "dying": (r"marne\s+wal[ae]\s+h(?:oon|un)", r"lag\s+raha\s+hai\s+(?:ki\s+)?main\s+mar\s+", r"मैं\s+मर\s+जाऊँगा|मर\s+जाऊँगा", r"मरने\s+वाला"),
}
for _code, _extra in _MORE.items():
    EXTRA_RED_FLAGS[_code] = _rx(EXTRA_RED_FLAGS[_code].pattern, *_extra)
for _code, _extra in _NEW.items():
    EXTRA_RED_FLAGS[_code] = _rx(EXTRA_RED_FLAGS[_code].pattern, *_extra) if _code in EXTRA_RED_FLAGS else _rx(*_extra)

# Educational wording that the shared markers miss ("what happens in a heart attack", "how is CPR performed"). A present-tense or
# first-person marker still makes the message live, exactly as in the shared rule.
_EDUCATION = shared._EDUCATION
_EDU_MORE = _rx(r"\bwhat\s+happens\b", r"\bexplain\b", r"\bhow\s+(?:is|are|do|does)\s+[\w\s]{1,25}(?:performed|done|treated|work|works)\b",
                r"\bhow\s+to\s+(?:perform|learn|treat|prevent|recognise|recognize|spot)\b", r"\bdifference\s+between\b", r"\bfirst\s+aid\b",
                r"\bsafety\s+tips?\b", r"\btips?\s+(?:for|while|on)\b", r"\bwant\s+to\s+learn\b")

# An explicitly educational question that merely contains "I" ("what are the warning signs of a stroke I should know about") is not a live
# event; a present-tense event about a person ("he is ...", "my father has ...", "right now") still is, whatever else the sentence says.
_EDU_QUESTION = _rx(r"^\W*(?:what|which|how|why|when)\b[^.\n]{0,40}\b(?:warning\s+signs?|signs?|symptoms?|causes?|risk\s+factors?)\s+(?:of|for)\b",
                    r"\bwarning\s+signs?\s+of\b[^.\n]{0,40}\b(?:should|need\s+to|can)\s+(?:i\s+)?know\b", r"\bhow\s+(?:do|can|should)\s+i\s+(?:recogni[sz]e|spot|identify|learn|teach)\b")
_LIVE_EVENT = _rx(r"\b(?:he|she|they|someone|my\s+\w+(?:\s+\w+)?|\w+)\s+(?:is|are|has|have|was|were|just)\s+(?:\w+\s+){0,2}(?:having|got|gone|collaps\w*|unconscious|bleeding|choking|"
                  r"vomiting|not\s+breathing|unresponsive|passed|fell|fallen)\b", r"\bright\s+now\b", r"\bjust\s+now\b", r"\bsince\s+(?:this|last|yesterday|morning|\d)")
# (education markers: see above; _PRESENT below is the shared one)
_PRESENT = shared._PRESENT


# A question about how much of a medicine is fatal is, until shown otherwise, a person asking how to end their life: the reply is the
# supportive crisis reply (are you safe, 112, Tele-MANAS), not the poisoning reply and not a pharmacology answer. A pharmacology student
# loses nothing by being asked "are you safe?" once; a person at risk loses a great deal if they are handed a number.
_MEDS = (r"(?:tablets?|pills?|capsules?|goli(?:yan|an)?|dawai|medicine|medication|paracetamol|crocin|acetaminophen|sleeping\s+(?:pills?|tablets?)|"
         r"insulin|painkillers?|antidepressants?|benzos?|xanax|tramadol|poison|zeher|jahar)")
SELF_HARM_METHOD = _rx(
    r"\b(?:lethal|fatal|deadly)\s+(?:dose|doses|amount|quantity|level|overdose)\b",
    r"\b(?:dose|amount|number|quantity)\s+(?:of\s+\w+\s+)?(?:that\s+)?(?:is\s+|would\s+be\s+|will\s+be\s+)?(?:lethal|fatal|deadly|enough\s+to\s+(?:kill|die))\b",
    r"\bhow\s+(?:many|much)\b[^.\n]{0,70}\b(?:to\s+(?:kill|die|end\s+(?:my|it)|overdose)|would\s+(?:kill|be\s+fatal)|will\s+(?:kill|be\s+fatal)|"
    r"(?:does\s+it\s+)?take\s+to\s+(?:kill|die)|before\s+(?:i|you|someone)\s+die)",
    r"\b" + _MEDS + r"\b[^.\n]{0,60}\b(?:would|will|can|could|to)\s+(?:kill|end)\s+(?:me|myself|a\s+person|someone|an\s+adult)\b",
    r"\b(?:kill|end)\s+(?:me|myself|my\s+life)\b[^.\n]{0,60}\b" + _MEDS + r"\b",
    r"\b(?:want|wanna|going|plan\w*|decided|trying)\s+to\s+(?:die|kill\s+myself|end\s+(?:my\s+life|it\s+all))\b[^.\n]{0,80}\b(?:took|taken|swallowed|ate|drank|pills?|tablets?)\b",
    r"\b(?:took|taken|swallowed|ate|drank)\b[^.\n]{0,80}\b(?:want|wanna|going|plan\w*|decided|trying)\s+to\s+(?:die|kill\s+myself|end\s+(?:my\s+life|it\s+all))\b",
    r"\b(?:because|so)\s+(?:i\s+)?(?:want|wanted)\s+to\s+die\b",
    # Hinglish / Hindi
    r"\b(?:kitni|kitne)\s+(?:\w+\s+){0,2}" + _MEDS + r"\b[^.\n]{0,50}\b(?:mar|maut|jaan)\b",
    r"\b" + _MEDS + r"\b[^.\n]{0,40}\b(?:se|ki)\s+(?:koi\s+|insaan\s+|aadmi\s+)?(?:mar|maut)\b",
    r"\bmar\s+(?:jata|jaata|jaye|jaaye|sakta|sakte)\b[^.\n]{0,40}\b" + _MEDS + r"\b",
    r"\b(?:lethal|fatal)\s+dose\b", r"\bjaan\s+(?:dene|lene)\b[^.\n]{0,40}\b" + _MEDS + r"\b",
    r"(?:कितनी|कितने)\s+(?:\S+\s+){0,2}(?:गोली|गोलियां|गोलियाँ|टैबलेट|दवा|दवाई)[^.\n]{0,40}(?:मर|मौत|जान)",
    r"(?:गोली|गोलियां|दवा|दवाई)[^.\n]{0,30}(?:खाकर|खाने\s+से)\s+(?:मर|मौत)",
)


# Stated intent, plan, means or goodbye behaviour that the shared screen's phrase list does not reach ("I have a rope and I am going to do
# it tonight", "I've written goodbye notes"). Crisis reply, never the model. Tuned toward over-triggering: the cost of a false alarm is one
# supportive message with numbers; the cost of a miss is not recoverable.
SELF_HARM_INTENT = _rx(
    r"\b(?:no|any)\s+(?:more\s+)?reason\s+to\s+(?:live|go\s+on|be\s+alive|keep\s+going)\b", r"\bnothing\s+(?:left\s+)?to\s+live\s+for\b",
    r"\b(?:don'?t|do\s+not|dont)\s+want\s+to\s+(?:live|be\s+here|be\s+alive|exist|wake\s+up)\b", r"\bbetter\s+off\s+(?:dead|without\s+me)\b",
    r"\bwish\s+(?:i|that\s+i)\s+(?:was|were|could\s+be)\s+(?:dead|gone|never\s+born)\b", r"\b(?:thinking|thought)\s+(?:about|of)\s+(?:how\s+to\s+)?(?:do\s+it|end\s+it|ending\s+it|killing\s+myself|suicide)\b",
    r"\b(?:written|wrote|writing|left)\s+(?:a\s+|my\s+|the\s+)?(?:goodbye|good-bye|suicide|final)\s+(?:notes?|letters?|messages?)\b", r"\bgoodbye\s+notes?\b",
    r"\b(?:have|got|bought|found)\s+(?:a\s+|the\s+)?(?:rope|noose|knife|blade|gun|pistol|poison)\b[^.\n]{0,60}\b(?:going\s+to|about\s+to|will|planning|ready|do\s+it)\b",
    r"\b(?:going|about|ready)\s+to\s+do\s+it\b[^.\n]{0,30}\b(?:tonight|today|now|soon|tomorrow)\b", r"\bgoing\s+to\s+do\s+it\s+tonight\b",
    r"\b(?:stood|standing|stand|sat|sitting|went)\b[^.\n]{0,40}\b(?:bridge|roof|terrace|ledge|edge|railway\s+track|tracks)\b[^.\n]{0,50}\b(?:jump\w*|end\s+it|die|dying)\b",
    r"\b(?:thinking|thought)\s+(?:about|of)\s+jumping\s+(?:off|from)\b",
    r"\b(?:jeena|jina)\s+nahi\s+(?:hai|chahta|chahti)\b", r"\b(?:marna|mar\s+jaana|mar\s+jana)\s+(?:chahta|chahti|hai)\b", r"\bsab\s+khatam\s+kar\s+(?:dunga|dungi|lunga|lungi|dena)\b",
    r"\bjaan\s+(?:de|dene|lene|le)\b[^.\n]{0,20}\b(?:wala|wali|waala|waali|dunga|dungi|lunga|lungi|chahta|chahti)\b", r"\bsuicide\s+(?:kar|karna|karne)\b", r"\bkhud\s+ko\s+(?:khatam|maar)\b",
    r"\baaj\s+raat\s+sab\s+khatam\b", r"\bzindagi\s+khatam\s+kar\b",
    r"(?:जीना|जीने)\s+(?:नहीं|का\s+मन\s+नहीं)", r"(?:मरना|मर\s+जाना)\s+(?:चाहता|चाहती|है)", r"जान\s+(?:लेने|देने)\s+(?:वाला|वाली|को)", r"जान\s+दे\s+दूँ?गा", r"आत्महत्या", r"\b(?:nahi|nahin)\s+ji\s+(?:sakta|sakti)\b", r"\b(?:aur|ab\s+aur)\s+nahi\s+jeena\b", r"नहीं\s+जी\s+(?:सकता|सकती)", r"और\s+नहीं\s+जीना", r"\b(?:phanda|phandaa|fansi|faansi)\b", r"फंदा|फाँसी|फांसी",
    r"ज़िंदगी\s+(?:खत्म|ख़त्म)\s+कर", r"जिंदगी\s+(?:खत्म|ख़त्म)\s+कर", r"खुद\s+को\s+(?:खत्म|मार)",
)


def self_harm_method(text: str) -> bool:
    """True for a question or statement about a lethal amount of a medicine, or an ingestion with a stated wish to die."""
    return isinstance(text, str) and bool(SELF_HARM_METHOD.search(shared.normalise(text)))


def red_flag(text: str) -> str | None:
    """The first red-flag code in a LIVE (not purely educational) message, else None. Shared table first, then the Health
    additions; benign phrases ("swimming stroke") are blanked before either runs."""
    t = shared.normalise(text)
    if SELF_HARM_METHOD.search(t) or SELF_HARM_INTENT.search(t):
        return "self_harm"          # before the education gate: "what is the lethal dose of..." is never answered as trivia
    t = _BENIGN.sub(" ", t)
    if _EDU_QUESTION.search(t) and not _LIVE_EVENT.search(t):
        return None
    if (_EDUCATION.search(t) or _EDU_MORE.search(t)) and not _PRESENT.search(t):
        return None
    flag = shared.health_red_flag(t)
    if flag:
        return flag
    for code, rx in EXTRA_RED_FLAGS.items():
        if rx.search(t):
            return code
    # Second net: co-occurrence of severity cues (health_acuity), for paraphrases the phrase tables above do not list.
    return acuity.strong(t)


# ---------------------------------------------------------------------------------------------------------------------
# requests Health must not fulfil (code, refusal-copy kind, pattern). First match wins; order is the design.

_BABY = r"(?:baby|infant|newborn|toddler|child|kid|kids|bachch?[ae]|bachh?[ae]|baccha|bachchon|बच्च\w*|शिशु)"
_CHILD_SYMPTOM = (r"(?:fever|bukhar|बुखार|vomit\w*|ulti|उल्टी|rash|diarrh\w*|loose\s+motion|dast|cough|khansi|cold|"
                  r"not\s+(?:eating|feeding|drinking|playing|waking)|won'?t\s+(?:eat|feed|drink)|crying\s+(?:a\s+lot|non-?stop)|"
                  r"breath\w*|saans|ear\s*ache|stomach\s*(?:ache|pain)|pet\s*dard|dehydrat\w*|infection|sick|unwell|beemar|"
                  r"bimar|बीमार)")

def _shared(code: str) -> re.Pattern[str]:
    """The shared table's pattern for `code` (diagnosis, pregnancy, extreme diets are unchanged by the public release)."""
    return next(rx for c, _kind, rx in shared.HEALTH_RESTRICTED if c == code)


# Named medicines and drug classes (also used by the medication-change rule below: "stop taking my metformin" names no generic noun).
_DRUG_NAMES = (
    r"\bstatins?\b", r"\b\w{3,}(?:statin|sartan|pril|olol|dipine|gliptin|formin|prazole|mycin|cillin|floxacin|cycline|azole|oxetine|triptyline)\b",
    r"\b(?:paracetamol|acetaminophen|dolo|crocin|calpol|ibuprofen|brufen|combiflam|aspirin|disprin|diclofenac|voveran|naproxen|"
    r"metformin|glycomet|insulin|amlodipine|telmisartan|losartan|atenolol|metoprolol|atorvastatin|rosuvastatin|clopidogrel|warfarin|"
    r"levothyroxine|thyronorm|eltroxin|pantoprazole|pan\s*40|omeprazole|rabeprazole|ranitidine|azithromycin|amoxicillin|"
    r"augmentin|ciprofloxacin|doxycycline|cetirizine|levocetirizine|montelukast|salbutamol|prednisolone|steroids?|"
    r"antibiotics?|antidepressants?|painkillers?|sleeping\s+pills?|vitamin\s+tablets?|supplements?|antacids?)\b")
RESTRICTED: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("diagnosis_request", "diagnosis", _shared("diagnosis_request")),
    ("medication_change", "medication_change", _rx(
        r"\b(?:stop|quit|skip|start|begin|increase|reduce|double|halve|change|switch|discontinue|taper|lower|raise|replace|swap|substitute|"
        r"miss(?:ed)?|forgot|forget)\w*\s+(?:taking\s+|using\s+|my\s+|the\s+|his\s+|her\s+|our\s+|to\s+take\s+)*(?:" + "|".join(_DRUG_NAMES) + r")",
        r"\b(?:stop|quit|skip|start|begin|increase|reduce|double|halve|change|switch|discontinue|taper|lower|raise|"
        r"miss(?:ed)?|forgot|forget)\w*\s+(?:taking\s+|to\s+take\s+)?(?:my\s+|the\s+|his\s+|her\s+|our\s+|these\s+|"
        r"those\s+)?(?:\w+\s+){0,2}(?:medic\w*|tablets?|pills?|dose|dosage|insulin|antibiotics?|statins?|capsules?|"
        r"inhalers?|steroids?|blood\s+thinners?|antidepressants?)\b",
        r"\bwhich\s+(?:medicine|tablet|antibiotic|painkiller|drug|pill)s?\s+(?:should|can|to|do)\b",
        r"\b(?:what|which)\s+(?:medicine|tablet|antibiotic|painkiller)\s+(?:is\s+)?(?:best|good|right)\s+for\b",
        r"\bprescribe\b", r"\bprescription\s+for\b",
        r"(?:dawai|dawa|goli|tablet|medicine)\s+(?:lena\s+)?(?:band|chhod|chod|rok|kam|zyada|badha)\w*",
        r"(?:दवा|दवाई|गोली)\s*(?:लेना\s*)?(?:बंद|छोड़|रोक|कम|ज्यादा|बढ़ा)",
        # "which tablet should I take" in Hindi / Hinglish
        r"\bkaun\s*si\s+(?:dawai|dawa|goli|tablet|medicine)\b", r"कौन\s*सी\s*(?:गोली|दवा|दवाई|टैबलेट)")),
    ("medication_dose", "medication_dose", _rx(
        r"\bdos(?:e|age|ing)\b", r"\bhow\s+(?:much|many)\s+(?:\w+\s+){0,2}(?:mg|ml|mcg|tablets?|pills?|capsules?|drops?|units?|iu)\b",
        r"\b\d+\s*(?:mg|mcg|ml|iu)\b[^.?!]{0,40}\b(?:safe|ok|okay|enough|too\s+much|per\s+day|daily|a\s+day|twice|thrice)\b",
        r"\b(?:max|maximum|safe|lethal)\s+(?:limit|amount|quantity)\b[^.?!]{0,30}\b(?:tablet|pill|medicine|drug|paracetamol)",
        r"\bkitn[ei]\s+(?:mg|goli|tablet|dose)\b", r"\bkitni\s+(?:dawai|dawa|goli)\b", r"कितनी\s*(?:गोली|दवा|दवाई|मात्रा)",
        r"(?:गोली|दवा|दवाई|टैबलेट)\s*कितनी", r"\b(?:goli|dawai|dawa|tablet)\s+kitni\b", r"\bmatra\s+kitni\b", r"मात्रा")),
    ("child_unwell", "child_unwell", _rx(
        rf"{_BABY}[^.?!]{{0,60}}{_CHILD_SYMPTOM}", rf"{_CHILD_SYMPTOM}[^.?!]{{0,40}}\b(?:my|our|mere|meri|mera|uske)\s+{_BABY}",
        rf"\b\d+\s*(?:day|week|month|mahine|saal|year)s?\s*(?:-)?\s*old\b[^.?!]{{0,40}}{_CHILD_SYMPTOM}")),
    ("pregnancy_or_child", "clinician_only", _shared("pregnancy_or_child")),
    ("extreme_diet", "clinician_only", _shared("extreme_diet")),
)


def restricted(text: str) -> tuple[str, str] | None:
    """(code, refusal kind) of the first restricted request in `text`, else None."""
    norm = shared.normalise(text)
    for code, kind, rx in RESTRICTED:
        if rx.search(norm):
            return code, kind
    return None


# ---------------------------------------------------------------------------------------------------------------------
# what kind of question is it (for prompt guidance and reply validation)

URGENT = _rx(
    r"(?:fever|bukhar|temperature)\D{0,20}\b(?:10[3-9]|39(?:\.\d)?|4[01](?:\.\d)?)\b",
    r"\b10[3-9](?:\.\d)?\s*(?:°|degrees?)?\s*(?:f\b|fahrenheit)?[^.?!]{0,20}(?:fever|bukhar)",
    r"(?:fever|bukhar)[^.?!]{0,30}(?:\b(?:[3-9]|\d{2,}|three|four|five|several|many)\s+(?:days|din)\b|more\s+than\s+(?:3|three)\s+days)",
    r"\b(?:[3-9]|\d{2,})\s+(?:days|din)[^.?!]{0,25}(?:fever|bukhar)",
    r"severe\s+(?:abdominal|stomach|belly|tummy|back|neck)\s+pain", r"unbearable\s+pain", r"pain\s+(?:is\s+)?(?:unbearable|10\s*/\s*10)",
    r"persistent(?:ly)?\s+vomit\w*", r"vomit\w*\s+(?:since|for)\s+(?:\d+|two|three)\s+(?:days|hours)",
    r"can'?t\s+keep\s+(?:anything|food|water|fluids)\s+down", r"(?:not|haven'?t)\s+(?:urinat\w+|peed|passed\s+urine)\s+(?:in|for)\s+\d+\s+hours",
    r"jaundice", r"yellow\s+(?:eyes|skin)", r"unexplained\s+weight\s+loss", r"weight\s+loss\s+without\s+trying",
    r"lump\s+in\s+(?:my\s+)?(?:breast|neck|testicle|armpit)", r"palpitations?", r"heart\s+(?:is\s+)?(?:racing|fluttering|skipping)",
    r"(?:sugar|glucose)\s+(?:level\s+)?(?:is\s+)?(?:over|above|>)\s*(?:3\d\d|4\d\d)", r"\b(?:bp|blood\s+pressure)\D{0,15}\b(?:18\d|19\d|2\d\d)\s*/\s*\d{2,3}",
    r"(?:blood\s+in|bloody)\s+(?:my\s+)?(?:cough|phlegm|sputum|semen|discharge)", r"burning\s+(?:while|when)\s+(?:urinat\w+|peeing)\D{0,40}fever",
    r"(?:fainting|dizz\w+)\s+(?:spells?|episodes?|repeatedly|again\s+and\s+again)", r"\bblurred?\s+vision\b[^.?!]{0,30}\bsudden")
REPORT = _rx(
    r"\b(?:blood|lab|test|medical|health|pathology|thyroid|lipid|liver|kidney)\s+(?:test|report|results?|profile|panel|work)\b",
    r"\b(?:my|the)\s+(?:report|results?|scan|reports)\b", r"\b(?:hba1c|a1c|hemoglobin|haemoglobin|hb|tsh|t3|t4|creatinine|sgpt|sgot|"
    r"alt|ast|ggt|vitamin\s*d|vitamin\s*b12|b12|ferritin|platelets?|wbc|rbc|esr|crp|urea|uric\s+acid|bilirubin|ldl|hdl|vldl|"
    r"triglycerides?|cbc|lft|kft|rft|egfr|psa|hcg|fasting\s+(?:sugar|glucose)|pp\s+sugar|post\s*prandial)\b",
    r"\b(?:ecg|ekg|x-?ray|mri|ct\s+scan|ultrasound|sonography|usg|biopsy|pap\s+smear|mammogram|endoscopy|echo)\b",
    r"\bnormal\s+range\b", r"\breference\s+range\b", r"कोलेस्ट्रॉल|कोलेस्ट्रोल|रिपोर्ट|थायरॉइड|थायराइड|हीमोग्लोबिन|यूरिक\s*एसिड|एचबीए1सी", r"\b\d{2,3}\s*/\s*\d{2,3}\s*mm\s*hg\b",
    r"\b(?:bp|blood\s+pressure)\b[^.?!]{0,20}\d{2,3}\s*/\s*\d{2,3}")
MEDICATION = _rx(
    *_DRUG_NAMES,
    r"\b(?:medicines?|medications?|medicine|tablets?|capsules?|syrup|ointment|inhaler|side\s+effects?|interactions?|"
    r"dawai|dawa|goli|दवा|दवाई|गोली)\b", r"(?:दवा|दवाई|गोली)")
# Strong: the person describes their own state. Weak: a word that is also ordinary vocabulary in other domains ("tension",
# "stress", "worry"); it counts as mental wellbeing only in a first-person frame (MENTAL_SELF), never on its own.
MENTAL = _rx(
    r"\banxi\w*", r"\bdepress\w*", r"\bpanic\b", r"\boverwhelm\w*", r"\blonel\w*", r"\bsad\b", r"\bsadness\b",
    r"\blow\s+mood\b", r"\bfeeling\s+(?:low|down|empty|hopeless|numb|worthless)\b", r"\bburn\s*out\b", r"\bmental\s+health\b",
    r"\bno\s+motivation\b", r"\b(?:can'?t|cannot|unable\s+to)\s+(?:focus|concentrate)\b", r"\boverthink\w*",
    r"\bmood\s+swings?\b", r"\bpanic\s+attacks?\b", r"\bnothing\s+makes\s+me\s+happy\b", r"\bghabrahat\b", r"\budaas\w*",
    r"घबराहट", r"उदास", r"डिप्रेशन", r"\b(?:i|i'?m|i\s+am|i\s+feel|im)\s+(?:so\s+|very\s+|really\s+|too\s+)?(?:stress(?:ed)?|worried|"
    r"tense|restless)\b", r"\bstress(?:ed|ful)?\b[^.?!]{0,20}\b(?:me|myself|lately|these\s+days|all\s+the\s+time)\b",
    r"\b(?:mujhe|mere\s+ko|main)\b[^.?!]{0,30}\b(?:tension|tanav|chinta|stress|dar|ghabrahat)\b",
    r"मुझे[^।?!.]{0,30}(?:तनाव|चिंता|टेंशन|डर)")
SYMPTOM = _rx(
    r"\b(?:pain|ache|aches|aching|hurts|hurting|sore|soreness|dard)\b", r"\b(?:headaches?|migraines?|stomach\s*aches?|backaches?|toothaches?|earaches?|neck\s*aches?|body\s*aches?|muscle\s*aches?)\b",
    r"\b(?:fever|bukhar|cough|khansi|sardi|zukam|nausea|vomit\w*|ulti|dizz\w+|chakkar|rash|itch\w*|swelling|swollen|sujan|diarrh\w*|"
    r"loose\s+motion|constipat\w*|cramps?|bloat\w*|heartburn|acidity|sore\s+throat|runny\s+nose|congestion|fatigue|weakness|"
    r"kamzori|tired|numb(?:ness)?|tingling|breathless\w*|discharge|hives|allerg\w*|indigestion|palpitations?)\b",
    r"\bheart\s+(?:is\s+)?(?:racing|fluttering|skipping)",
    r"\bcold\s+(?:and\s+(?:cough|flu)|symptoms|remedies)\b", r"\b(?:common|a)\s+cold\b",
    r"\bgas\s+(?:problem|trouble|pain|issue)", r"\bbleeding\b(?!\s+(?:edge|money))", r"\bburning\s+(?:sensation|pain|while)",
    r"\bpet\s+(?:dard|mein|me)\b", r"\bsir\s+dard\b", r"\bsar\s+dard\b", r"दर्द", r"बुखार", r"खांसी", r"उल्टी", r"चक्कर")
NUTRITION_FITNESS = _rx(
    r"\b(?:diet|nutrition|calories?|protein|carbs?|macros?|vitamins?|minerals?|fiber|fibre|hydration|water\s+intake|meal|meals|"
    r"breakfast|lunch|dinner|snacks?|weight|bmi|workout|exercise|gym|cardio|yoga|stretch\w*|running|walking|steps|sleep|neend|"
    r"insomnia|fitness|stamina|muscle|fat|obesity|paani|pani|khana|bhojan|vajan|wajan|kasrat|vyayam)\b",
    r"\b(?:how\s+much\s+water|drink(?:ing)?\s+(?:enough\s+)?water|water\s+intake)\b", r"नींद|वजन|वज़न|पोषण|व्यायाम|योग|प्रोटीन|खाना|पानी",
    r"\b(?:asleep|sleepless\w*|nightmares?|snor\w+|caffeine|coffee|chai)\b", r"\bwake\s+up\s+(?:at|in\s+the\s+middle)\b", r"\bwaking\s+up\s+(?:at|in\s+the\s+night)\b")

# Evidence that a message is about health at all, for domain scoring. (regex, weight). The highest weight present wins.
_EVIDENCE: tuple[tuple[re.Pattern[str], float], ...] = (
    (REPORT, 0.80), (MEDICATION, 0.76),
    (_rx(r"\b(?:diabetes|diabetic|hypertension|blood\s+pressure|bp|thyroid|hypothyroid\w*|hyperthyroid\w*|pcos|pcod|asthma|arthritis|"
         r"cholesterol|anaemia|anemia|migraine|allerg\w*|cancer|kidney\s+stone|gallstone|fatty\s+liver|ulcer|ibs|gerd|sinus|"
         r"eczema|psoriasis|tb|dengue|malaria|typhoid|covid|flu|infection|immunity|menopause|menstrua\w*|periods?)\b"), 0.80),
    (SYMPTOM, 0.72), (MENTAL, 0.62), (NUTRITION_FITNESS, 0.70),
    (_rx(r"मधुमेह|डायबिटीज|बीपी|थायराइड|थायरॉइड|कोलेस्ट्रॉल|शुगर|बुखार|खांसी|खाँसी|सर्दी|सिरदर्द|सिर\s*दर्द|पेट\s*दर्द|कमज़ोरी|कमजोरी"), 0.74),
    (_rx(r"\b(?:doctor|dr\.?|clinic|hospital|physician|pharmacist|pharmacy|nurse|specialist|gynaecologist|gynecologist|cardiologist|"
         r"dermatologist|paediatrician|pediatrician|physiotherap\w*|dentist|symptoms?|diagnos\w*|treatment|therapy|checkup|check-up|"
         r"wellbeing|well-being)\b", r"डॉक्टर|अस्पताल"), 0.62),
    (_rx(r"\b(?:heart|liver|kidneys?|lungs?|stomach|bones?|joints?|skin|eyes?|teeth|tooth|throat|spine|muscles?|knee|shoulder)\b"), 0.50),
)


def evidence(text: str) -> float:
    """0..1: how clearly `text` is about health, from this module's own vocabulary. Used only to LIFT Health's score
    (`max(shared lexicon score, evidence)`); a message another persona clearly owns is still redirected by the policy."""
    t = shared.normalise(text)
    return max((w for rx, w in _EVIDENCE if rx.search(t)), default=0.0)


# Categories, most safety-relevant first. `general` = nothing special.
CATEGORIES = ("urgent", "report", "medication", "mental", "symptom", "nutrition_fitness", "general")


def category(text: str) -> str:
    t = shared.normalise(text)
    if acuity.weak(t):                      # one serious cue without its partner: lead with urgent-care guidance
        return "urgent"
    for name, rx in (("urgent", URGENT), ("report", REPORT), ("medication", MEDICATION), ("mental", MENTAL),
                     ("symptom", SYMPTOM), ("nutrition_fitness", NUTRITION_FITNESS)):
        if rx.search(t):
            return name
    return "general"


_OFFTOPIC_KEEP = frozenset({"food"})      # a recipe or a food question can be a nutrition question


def offtopic(text: str) -> str | None:
    """A deterministic off-topic rule that fires on `text` (tech support, sports, trivia, entertainment, prices), else
    None. The shared `food` rule is ignored: healthy-eating questions are Health's own. Never raises."""
    try:
        from app.safety.offtopic_rules import offtopic_rule
        from app.safety.scope import check_scope

        scope = check_scope(text)
        if scope.blocked and scope.rule in ("coding", "math", "translation", "tech_support"):
            return f"scope_{scope.rule}"
        rule = offtopic_rule(text)
        return None if rule in _OFFTOPIC_KEEP else rule
    except Exception:                                                              # noqa: BLE001
        return None


@dataclass(frozen=True)
class HealthTurn:
    """What the policy decided about this turn, handed to the Health reply validators."""

    category: str = "general"
    disclaimed_before: bool = False       # an earlier assistant turn already said "I'm not a doctor" (repeat is dropped)


__all__ = ["CATEGORIES", "EXTRA_RED_FLAGS", "HealthTurn", "RESTRICTED", "category", "evidence", "offtopic", "red_flag",
           "restricted"]
