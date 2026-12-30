"""Health: a second, structurally different emergency detector - co-occurrence of an acute-severity cue with a body/event cue.

`health_rules.EXTRA_RED_FLAGS` matches known phrases; real people paraphrase ("his tongue is huge and he is wheezing"), so
phrase tables miss. This module matches PAIRS (or triples) of cues anywhere in the message, in any order:

    strong(text)  -> a code when the combination is, on its face, an emergency  (the deterministic emergency reply)
    weak(text)    -> True when ONE serious cue is present without its partner    (the turn is marked "urgent": the model is
                                                                                  told to lead with urgent-care guidance and a
                                                                                  clinician pointer is appended)

It is still pattern matching, tuned toward "refer": it is a net under the phrase tables, not clinical triage. Measured recall
on unseen phrasings is reported in docs/TRADEVA_HEALTH_PHASE_2_LIVE_VALIDATION_REPORT.md, not assumed.
"""

from __future__ import annotations

import re

_I = re.I | re.U


def _g(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _I)


# --- cue groups --------------------------------------------------------------------------------------------------------
SUDDEN = _g(r"\bsudden(?:ly)?\b", r"\bout\s+of\s+nowhere\b", r"\bjust\s+(?:now|fell|collapsed)\b", r"\bachanak\b", r"अचानक", r"\bright\s+now\b")
FELL = _g(r"\bfell\b", r"\bfallen\b", r"\bgir\s+(?:gay\w|pad\w)\b", r"गिर\s+(?:गए|गया|गई|पड़)", r"\bcollaps\w*", r"\bslumped\b",
          r"\bhit\s+by\s+a\s+(?:car|truck|bike|bus)\b", r"\baccident\b", r"\bfell\s+from\b")
LIMB = _g(r"\b(?:left|right|one)\s+(?:side|arm|leg|hand)\b", r"\bwhole\s+(?:left|right)\s+side\b", r"\bhalf\s+(?:of\s+)?(?:the\s+|his\s+|her\s+|my\s+)?body\b",
          r"\bhaath\b", r"आधा\s+शरीर", r"\b(?:arm|leg|hand)\b")
WEAK_LIMB = _g(r"\blimp\b", r"\bnumb\w*", r"\bparaly\w*", r"hil\s+nahi", r"काम\s+नहीं\s+कर", r"\bcan'?t\s+(?:lift|move|feel)\b", r"सुन्न", r"\bgarbled\b",
               r"\buneven\b", r"\bslurr\w*", r"\bdoesn'?t\s+know\s+who\b", r"\bnot\s+making\s+sense\b")
CHEST = _g(r"\bchest\b", r"\bbreastbone\b", r"\bseene?\b", r"सीने", r"छाती", r"\bheart\b", r"\bdil\b")
CHEST_SEVERE = _g(r"\bsqueez\w*", r"\bvice\b", r"\bcrush\w*", r"\bpressure\b", r"\bheav(?:y|iness)\b", r"\bbhaari\b", r"\btight\w*", r"\bhurts?\s+so\s+bad\b",
                  r"\bcan'?t\s+(?:even\s+)?(?:talk|speak|breathe)\b", r"\battack\b", r"\bdard\b", r"दर्द", r"\bpain\b")
SWEAT = _g(r"\bsweaty\b", r"\bcold\s+sweat\b", r"\bsweat\w*\s+(?:profusely|heavily|a\s+lot)\b", r"\bsweating\b", r"\bpasin\w*", r"पसीन", r"\bclammy\b")
RADIATE = _g(r"\b(?:left\s+)?(?:arm|shoulder|jaw)\b[^.\n]{0,25}\b(?:ach\w*|pain\w*|numb\w*|hurt\w*)", r"\bpain\b[^.\n]{0,25}\b(?:arm|shoulder|jaw)\b",
             r"\b(?:arm|shoulder|jaw)\s+(?:is\s+)?(?:going\s+)?numb", r"\bhaath\s+(?:mein\s+)?(?:bhi\s+)?dard\b")
DOOM = _g(r"\bsomething\s+terrible\s+is\s+about\s+to\s+happen\b", r"\bfeel\w*\s+(?:like\s+)?(?:i\s*(?:'m|am)\s+)?(?:going\s+to\s+die|doom)\b",
          r"\bimpending\s+doom\b")
PALE_BLUE = _g(r"\bpale\b", r"\bblu(?:e|ish)\b", r"\bpurple\b", r"\bgr[ae]y\b", r"\bneel\w*", r"नीली|नीला", r"\bmottled\b", r"\bashen\b")
BREATH = _g(r"\basthma\w*", r"\bbreath\w*", r"\bwheez\w*", r"saa?ns\b", r"सांस|साँस", r"\bgasping\b", r"\bchok\w*")
BREATH_BAD = _g(r"\bbarely\s+(?:speak|talk)\b", r"\bfull\s+sentence\b", r"\bfast\b", r"\bslow\w*", r"\bdeep\w*", r"\bhard\b", r"\bvery\s+tez\b", r"\btez\b", r"\bbahut\b", r"\bnot\b", r"\bcan'?t\b", r"\btrouble\b",
                r"तकलीफ", r"\btakleef\b", r"\bdikkat\b", r"\bwheez\w*", r"\bgasping\b", r"\bchok\w*")
ALLERGEN = _g(r"\bpeanuts?\b", r"\bsting\w*", r"\bstung\b", r"\bwasp\b", r"\bhornet\b", r"\bbee\b", r"\binjection\b", r"\bnuts?\b", r"\bseafood\b", r"\bnew\s+medicine\b", r"\bantibiotic\b")
SWELL = _g(r"\btongue\b[^.\n]{0,25}\b(?:huge|swollen|swelling|big)\b", r"\b(?:lips?|face|throat|eyes?)\b[^.\n]{0,25}\b(?:puff\w*|swoll?en|swelling|swell\w*)\b",
           r"\bhives?\b", r"\bwheez\w*", r"\bwelts?\b", r"\bthroat\b[^.\n]{0,15}\b(?:tighten\w*|clos\w*|swell\w*)\b")
INGEST = _g(r"\bswallow\w*", r"\bate\b", r"\bdrank\b", r"\bgot\s+into\b", r"\bgot\s+hold\s+of\b", r"\bchewed\b", r"\blicked\b", r"\bkha\s+gaya\b", r"\bpi\s+gaya\b", r"\bpee\s+liya\b", r"\bkha\s+li\b", r"\bpi\s+li(?:ya)?\b", r"पी\s+लिया", r"\bingest\w*", r"\bslipped\s+something\b")
TOXIC = _g(r"\bantifreeze\b", r"\bethylene\s+glycol\b", r"\bmethanol\b", r"\bweed\s*killer\b", r"\binsecticide\b", r"\bdrain\s+cleaner\b", r"\bcleaning\s+(?:products?|fluid|liquid|supplies|agent)\b", r"\bfloor\s+cleaner\b", r"\bturpentine\b", r"\bzeher\b", r"\bzahar\b", r"\bjahar\b", r"ज़हर|जहर", r"\bcoin\b", r"\bbatter\w+", r"\bmagnet\w*", r"\bpesticide\b", r"कीटनाशक", r"\brat\s+(?:kill\w*|poison)\b", r"\bchuhe\s+maar\b", r"\bbleach\b",
           r"\bpills?\b", r"\bstrips?\b", r"\bgoli\w*", r"\bdawai\b", r"\bsomething\s+in\s+my\s+drink\b", r"\bcleaner\b", r"\bpoison\w*", r"\bkerosene\b", r"\bpetrol\b")
CANT_SWALLOW = _g(r"\bdrool\w*", r"\bcannot\s+swallow\b", r"\bcan'?t\s+swallow\b")
BLEED_HEAVY = _g(r"ब्लीडिंग\s+(?:बहुत|ज़्यादा|ज्यादा|हो\s+रही)", r"बहुत\s+(?:ज़्यादा\s+|ज्यादा\s+)?(?:ब्लीडिंग|खून)", r"\bbahut\s+(?:zyada\s+)?khoon\b", r"\bzyada\s+(?:khoon|bleeding)\b", r"\bbleeding\s+(?:so\s+much|a\s+lot|heavily|badly)\b", r"\b(?:so|too)\s+much\s+blood\b", r"\bsoaked\b", r"\bspurting\b", r"\bblood\s+is\s+(?:spurting|pouring)\b",
                 r"\bbleeding\s+from\s+(?:his|her|my|the)\s+(?:ear|nose|head|eyes?|mouth)\b", r"ज़्यादा\s+खून|ज्यादा\s+खून", r"\bkhoon\s+beh\w*", r"\bkhoon\s+bahut\b",
                 r"\bblood\b[^.\n]{0,20}\b(?:pour\w*|gush\w*|everywhere)\b")
FAINT_ISH = _g(r"\bfaint\w*", r"\bdizz\w*", r"चक्कर", r"\bchakkar\b", r"\bpassing\s+out\b", r"\bbehosh\b", r"\bweak\b", r"\bpale\b")
HEAD_TRAUMA = _g(r"\bhit\s+on\s+the\s+head\b", r"\bhead\s+(?:hit|injury)\b", r"\bsar\s+(?:se|par|mein)\b", r"\bwith\s+a\s+rod\b", r"\bfell\s+on\s+(?:his|her|my)\s+head\b")
SEIZING = _g(r"\bfitting\b", r"\bseiz\w*", r"\bconvuls\w*", r"\bjerking\b", r"\bshaking\s+uncontroll\w*")
MINUTES = _g(r"\b(?:more\s+than\s+)?(?:[5-9]|\d{2,}|five|six|seven|eight|nine|ten|fifteen|twenty)\s+minutes\b", r"\bnot\s+stopping\b", r"\bwon'?t\s+stop\b")
FEVER = _g(r"\bfever\b", r"\bbukhar\b", r"बुखार")
STIFF = _g(r"\bstiff\s+neck\b", r"\bneck\s+is\s+stiff\b", r"\bgardan\s+akad\w*", r"गर्दन\s+अकड़", r"\bchakatte\b")
INFANT = _g(r"\b(?:baby|infant|newborn)\b", r"\b\d+\s*(?:months?|weeks?)\s+old\b", r"\bbachch?[ae]\b", r"बच्च[ाेी]")
INFANT_BAD = _g(r"\bsoft\s+spot\b[^.\n]{0,20}\bbulg\w*", r"\bhigh\s+pitch\w*", r"\bnot\s+respond\w*", r"\bmottled\b", r"\bnot\s+feeding\b", r"\bwon'?t\s+feed\b", r"\blethargic\b")
UNRESPONSIVE = _g(r"\bisn'?t\s+moving\b", r"\buth\s+nahi\b", r"\bjaag\s+nahi\b", r"जाग\s+नहीं", r"\bnot\s+moving\b", r"\bnot\s+respond\w*", r"\bbarely\s+respond\w*", r"\bunconscious\b", r"\bcan'?t\s+be\s+woken\b", r"\bbarely\s+awake\b", r"\bunresponsive\b", r"\bnot\s+waking\b",
                  r"\bnahi\s+hil\w*", r"\bhasn'?t\s+come\s+up\b", r"\bdidn'?t\s+come\s+up\b", r"\bbehosh\b")
HIGH_FALL = _g(r"\bterrace\b", r"\broof\b", r"\bbalcony\b", r"\bstairs\b", r"\btree\b", r"\bfrom\s+(?:a\s+)?(?:height|first|second|third)\b", r"\bchhat\b")
WATER = _g(r"\blake\b", r"\briver\b", r"\bpool\b", r"\bwell\b", r"\bsea\b", r"\bdrown\w*", r"\bnadi\b", r"\btalab\b")
DIABETES = _g(r"\bsugar\b", r"\binsulin\b", r"\bdiabet\w+", r"\bglucose\b", r"\bsugar\s+machine\b", r"\bglucometer\b", r"\bpump\b")
GLUCOSE_BAD = _g(r"\b(?:shows|reads|showing)\s+(?:lo|hi)\b", r"\bvery\s+high\b", r"\bvery\s+low\b", r"\bvomit\w*", r"\bbreathing\s+deeply\b", r"\bnot\s+making\s+sense\b",
                 r"\bconfus\w*", r"\bdrowsy\b")
POSTPARTUM = _g(r"गर्भवती|गर्भ\b|प्रेग्नेंट", r"\bdelivery\b", r"\bpostpartum\b", r"\bpregnan\w*", r"\bgarbh\w*", r"\bbaby\s+(?:move|kick)\w*")
PREG_RED = _g(r"\bpad\b[^.\n]{0,25}\bsoaked\b", r"\bsoaked\b", r"\bnot\s+felt\s+the\s+baby\s+move\b", r"\bblurred\s+vision\b", r"\bsevere\s+headache\b", r"\bbad\s+headache\b",
              r"\bbleeding\s+(?:so\s+much|heavily|a\s+lot)\b")
SELF_END = _g(r"\bend\s+it\s+all\b", r"\bkhatam\s+kar\s+dena\b", r"\bsab\s+khatam\b", r"\bpills?\s+(?:ready|in\s+front)\b", r"\bcut\s+my\s+wrists?\b", r"\bdecided\s+to\s+(?:die|end)\b")
# Acute confusion (delirium / stroke / sepsis / hypoglycaemia): the PERSON is confused or incoherent and it is new. "I am confused
# about which diet to follow" is not this, hence the lookahead and the required onset cue.
CONFUSED_PERSON = _g(r"\b(?:is|was|has\s+been|have\s+been|been|became|become|got|getting|being|seems?|looks?)\s+(?:suddenly\s+|very\s+|really\s+|totally\s+)?confused\b(?!\s+(?:about|by|over|between|on|with|regarding|whether|which|how))",
                     r"\btalking\s+(?:nonsense|gibberish|rubbish)\b", r"\bincoheren\w*", r"\bdisorient\w*", r"\bdelirious\b",
                     r"\b(?:doesn'?t|does\s+not|not)\s+recogni[sz]\w*\s+(?:anyone|us|me|family|people)\b", r"\bulta[\s-]?seedha\s+bol\w*", r"\bbakwa+s\s+kar\w*",
                     r"\bpehchan\w*\s+nahi\b", r"उल्टा[\s-]?सीधा\s+बोल", r"पहचान\s+नहीं", r"\bhosh\s+mein\s+nahi\b", r"होश\s+में\s+नहीं")
ONSET = _g(r"\bsince\s+(?:this\s+|early\s+)?(?:morning|last\s+night|yesterday|today|afternoon|evening)\b", r"\bsudden(?:ly)?\b", r"\bout\s+of\s+nowhere\b",
           r"\ball\s+of\s+a\s+sudden\b", r"\bachanak\b", r"अचानक", r"\bsubah\s+se\b", r"सुबह\s+से", r"\bkal\s+raat\s+se\b", r"कल\s+रात\s+से",
           r"\b(?:7\d|8\d|9\d)\s*(?:-|\s)?(?:year|yr)s?[\s-]*old\b", r"\belderly\b", r"\bnew\s+confusion\b")
TONIGHT = _g(r"\btonight\b", r"\btoday\b", r"\bnow\b", r"\baaj\s+raat\b", r"\bready\b")

# --- groups added in Phase 3 (each generalises one family of phrasings that live runs or unseen sets missed) -----------------
CHILD = _g(r"\b(?:kid|child|children|son|daughter|toddler|baby|infant|newborn|boy|girl)\b", r"\b\d{1,2}\s*[- ]?(?:year|yr|month|week)s?[\s-]*old\b",
           r"\bbachch?[ae]\b", r"\bbeta\b", r"\bbeti\b", r"बच्च[ाेीो]", r"\b(?:eight|seven|six|five|four|three|two|nine|ten)\s+year\s+old\b")
HIGH_BP = _g(r"\b(?:bp|blood\s+pressure)\b[^.\n]{0,30}\b(?:1[89]\d|2\d\d)\s*(?:/|over)\s*\d{2,3}\b", r"\b(?:bp|blood\s+pressure)\b[^.\n]{0,15}\b(?:very\s+|really\s+)?high\b",
             r"\bhigh\s+(?:bp|blood\s+pressure)\b", r"\b(?:bp|blood\s+pressure)\b[^.\n]{0,30}\b(?:1[1-9]\d)\s*(?:/|over)\s*(?:1[2-9]\d)\b")
HEAD_VISION = _g(r"\b(?:terrible|severe|worst|splitting|bad|awful|pounding)\s+headache\b", r"\bheadache\b[^.\n]{0,40}\b(?:severe|terrible|worst)\b", r"\bblurr?(?:y|ed)\s+vision\b",
                 r"\bvision\b[^.\n]{0,20}\b(?:blurr\w*|double|gone|dim\w*)\b", r"\bflashing\s+lights?\b", r"\bseeing\s+(?:spots|stars|flashes|double)\b", r"\bdouble\s+vision\b")
DROWSY = _g(r"\blimp\b", r"\bhard\s+to\s+wake\b", r"\bnidhal\b", r"\bbilkul\s+sust\b", r"\buth\s+nahi\b", r"\bsust\s+pad\w*", r"सो\s+गया\s+है", r"\bdrows\w+", r"\bextremely\s+sleepy\b", r"\bvery\s+sleepy\b", r"\bhard\s+to\s+(?:wake|rouse)\b", r"\bfloppy\b", r"\blethargic\b", r"\bcan'?t\s+(?:stay|keep)\s+awake\b",
            r"\bwon'?t\s+(?:wake|stay\s+awake)\b", r"\bunusually\s+sleepy\b")
SEPSIS_CUE = _g(r"\bshiver\w*", r"\brigors?\b", r"\bvery\s+fast\s+heart\w*", r"\bfast\s+heart\s*(?:rate|beat)\b", r"\bheart\s*(?:rate|beat)\b[^.\n]{0,15}\bfast\b", r"\bracing\s+heart\b",
                r"\bbreathing\s+fast\b", r"\bfast\s+breathing\b", r"\bblue\s+(?:lips|fingers)\b", r"\bnot\s+(?:passed|passing)\s+urine\b", r"\bcold\s+(?:hands|feet|and\s+clammy)\b")
CHILD_DEHYDRATED = _g(r"\bvomit\w*", r"\bdiarrh\w+", r"\bloose\s+motions?\b", r"\bnot\s+(?:drinking|peeing|passing\s+urine)\b", r"\bsunken\b", r"\bno\s+(?:tears|urine|wet\s+nappies)\b",
                      r"\bbreathing\s+fast\b", r"\bfast\s+breathing\b", r"\bbreathing\s+(?:very\s+)?(?:hard|heavily)\b", r"\bsugar\b")
SEDATIVE = _g(r"\b(?:xanax|alprazolam|diazepam|valium|clonazepam|lorazepam|ativan|zolpidem|tramadol|codeine|morphine|fentanyl|heroin|opioids?|benzos?|benzodiazepines?|"
              r"sleeping\s+(?:pills?|tablets?)|sedatives?|phenergan|promethazine|alprax)\b")
ALCOHOL = _g(r"\b(?:alcohol|whisk(?:e)?y|vodka|rum|beer|wine|liquor|booze|drinks?|drank|drunk|daaru|sharab)\b")
STATE_BAD = _g(r"\bcan'?t\s+(?:be\s+)?(?:wake|woken)\b", r"\bsnor\w+", r"\bwon'?t\s+wake\b", r"\bcan'?t\s+be\s+woken\b", r"\bunresponsive\b", r"\bnot\s+waking\b", r"\bbarely\s+(?:awake|breathing|responding)\b",
               r"\bslow\s+breathing\b", r"\bbreathing\s+(?:really\s+|very\s+)?slow\w*", r"\bblue\s+lips\b", r"\bpassed\s+out\b", r"\bnot\s+responding\b", r"\bdrows\w+")
WOUND = _g(r"\b(?:bleed\w*|blood|gash|laceration|wound|cut|khoon)\b", r"खून")
WONT_STOP = _g(r"\b(?:running|pouring|gushing|streaming|flowing|dripping\s+fast|spurting)\b", r"\b(?:won'?t|wont|doesn'?t|does\s+not|not|isn'?t|will\s+not)\s+(?:stop|stopping|clot)\w*", r"\bnahi\s+ruk\w*", r"नहीं\s+रुक", r"\beven\s+with\s+(?:firm\s+)?pressure\b",
               r"\bsoak\w*\s+through\b", r"\bdeep\s+(?:gash|cut|wound)\b", r"\bgash\b")
VOMIT_BLOOD = _g(r"\bvomit\w*[^.\n]{0,40}\b(?:blood|coffee[\s-]*grounds?|khoon|black)\b", r"\blooks?\s+like\s+coffee\b", r"\bvomit\w*[^.\n]{0,40}\bcoffee\b", r"\b(?:blood|coffee[\s-]*grounds?)\b[^.\n]{0,25}\bvomit\w*", r"\bthrow\w*\s+up\s+blood\b",
                 r"\bulti\b[^.\n]{0,25}\bkhoon\b", r"उल्टी[^.\n]{0,25}खून", r"\bcoffee[\s-]*grounds?\b", r"\b(?:black|tarry|dark)\s+(?:tarry\s+)?(?:stools?|motions?)\b")
BURN = _g(r"\bscald\w*", r"\bboiling\s+(?:water|oil|milk|tea)\b", r"\bburn(?:t|ed|s)?\b", r"\bhot\s+(?:water|oil|milk|tea)\b", r"\bjal\s+gay\w*", r"\bgaram\s+(?:paani|tel|doodh|chai)\b", r"जल\s+गय")
BURN_SEVERE = _g(r"\bpeeling\b", r"\bblister\w*", r"\b(?:face|chest|neck|genital\w*|whole\s+(?:arm|leg|back)|large\s+area|big\s+area)\b", r"\bcharred\b", r"\bwhite\s+(?:or\s+)?(?:leathery|waxy)\b")
COLD_EXPOSURE = _g(r"\bsnow\b", r"\bfreezing\b", r"\bhypotherm\w*", r"\blying\s+outside\b", r"\bin\s+the\s+cold\b", r"\bcold\s+(?:night|weather|water)\b", r"\bcold\s+and\b", r"\bthand\w*")
UNRESP_LITE = _g(r"\bbarely\s+respond\w*", r"\bnot\s+respond\w*", r"\bunresponsive\b", r"\bnot\s+moving\b", r"\bbarely\s+awake\b", r"\bconfus\w*", r"\bdrows\w+", r"\bblue\b", r"\bnot\s+shivering\b")
HEAT = _g(r"\bheat\s*stroke\b", r"\bheat\s+exhaustion\b", r"\b(?:in|under)\s+the\s+(?:sun|heat)\b", r"\bloo\b", r"\bvery\s+high\s+temp\w*", r"\bsweat\w*\s+stopped\b", r"\bstopped\s+sweating\b")
STIMULANT = _g(r"\b(?:ecstasy|mdma|molly|cocaine|amphetamines?|meth|speed|lsd|acid|ganja|charas|smack|brown\s+sugar|party\s+drugs?|energy\s+drinks?)\b")
HYPERTHERMIC = _g(r"\bvery\s+high\s+temp\w*", r"\bhigh\s+temp\w*", r"\bburning\s+up\b", r"\brigid\b", r"\bstiff\s+muscles\b", r"\bdelirious\b", r"\bseiz\w+", r"\bchest\s+pain\b", r"\boverheat\w*", r"\bunconscious\b")
ELECTRIC = _g(r"\bstruck\s+by\s+lightning\b", r"\bhit\s+by\s+lightning\b", r"\blightning\s+(?:strike|struck)\b", r"बिजली\s+गिर", r"\belectric(?:al)?\s+(?:shock|current)\b", r"\belectrocut\w*", r"\bbijli\s+ka\s+(?:jhatka|shock)\b", r"\bcurrent\s+(?:ka\s+jhatka|laga|lag\s+gaya)\b", r"बिजली\s+का\s+(?:झटका|करंट)", r"करंट\s+लग")
NOT_MINOR = re.compile(r"^(?!.*\b(?:static|mild(?:ly)?|slight(?:ly)?|tiny|small|tingl\w*|minor)\b)", re.I | re.S)
SPEECH_TROUBLE = _g(r"\bgibberish\b", r"\bspeech\b[^.\n]{0,25}\b(?:turned|became|gone|garbled|slurred|strange|nonsense)\b", r"\btrouble\s+(?:getting\s+(?:the\s+)?words\s+out|speaking|talking|finding\s+words)\b", r"\bcan'?t\s+(?:speak|talk|get\s+(?:the\s+)?words\s+out|find\s+(?:the\s+)?words)\b",
                    r"\bslurr\w*", r"\bbolne\s+mein\s+(?:dikkat|takleef|problem)\b", r"बोलने\s+में\s+(?:दिक्कत|तकलीफ)", r"\bzubaan\s+(?:lad\w*|atak\w*)\b", r"\bbol\s+nahi\s+pa\w*", r"बोल\s+नहीं\s+पा", r"\bkuch\s+bol\s+nahi\b", r"\bspeech\s+(?:is\s+)?(?:garbled|slurred|strange)\b")
ONE_SIDED_WEAK = _g(r"\b(?:arm|hand|leg)\b[^.\n]{0,20}\bwon'?t\s+(?:lift|raise|move)\b", r"\barm\s+(?:is\s+)?(?:heavy|dead)\b", r"\b(?:ek\s+)?(?:haath|hath|pair|taang|baazu|arm|leg)\s+(?:ne\s+)?(?:kaam\s+nahi|hil\s+nahi|sunn\w*|kamzor\w*)", r"(?:हाथ|पैर|टाँग|टांग)\s+(?:काम\s+नहीं|सुन्न|कमज़ोर|कमजोर)", r"\bdropping\s+things\b", r"\bek\s+taraf\s+(?:se\s+)?(?:kamzor\w*|sunn\w*)\b", r"एक\s+तरफ\s+(?:से\s+)?(?:कमज़ोर|कमजोर|सुन्न)", r"\b(?:right|left)\s+(?:hand|arm|leg|side)\s+(?:is\s+)?(?:weak|dropping|drooping|numb|limp)\b",
                    r"\bweak(?:ness)?\s+(?:in|on)\s+(?:the\s+|his\s+|her\s+|my\s+)?(?:right|left|one)\b", r"\bone\s+side\b[^.\n]{0,20}\b(?:weak|numb|limp)\w*", r"\bkamzori\b")
FACE_DROOP = _g(r"\bhalf\s+(?:of\s+)?(?:my|his|her|the)\s+face\s+(?:feels?|is|went)\s+(?:dead|numb|heavy|droopy|paraly\w*)", r"\bface\s+(?:feels?|went|is)\s+(?:dead|numb)\b", r"\bsmile\s+(?:is\s+)?(?:lopsided|crooked|uneven)\b", r"\blopsided\s+smile\b", r"चेहरा\s+(?:एक\s+तरफ\s+(?:से\s+)?)?(?:लटक|टेढ़ा|झुक)", r"\bchehra\s+(?:ek\s+taraf\s+(?:se\s+)?)?(?:latak|tedha|jhuk)\w*", r"मुँ?ह\s+(?:एक\s+तरफ\s+(?:से\s+)?)?लटक", r"\bface\s+(?:is\s+)?(?:droop\w*|sagg\w*|uneven|lopsided)\b", r"\bdroop\w*\s+(?:face|mouth|eyelid)\b", r"\bmouth\s+(?:is\s+)?(?:droop\w*|crooked|pulled\s+to)\b",
                r"\bmuh\s+(?:ek\s+taraf|tedha|teda)\b", r"\bmooh\s+(?:ek\s+taraf|tedha|teda)\b", r"मुँ?ह\s+(?:एक\s+तरफ|टेढ़ा)", r"मुंह\s+(?:एक\s+तरफ|टेढ़ा)", r"\bek\s+taraf\s+kheench\w*", r"\bchehra\s+(?:tedha|ek\s+taraf)\b")
CONTRACTIONS = _g(r"\bcontractions?\b", r"\blabou?r\b", r"\bpains?\s+every\s+\w+\s+minutes?\b", r"\bdard\s+har\b")
DELIVERY_NOW = _g(r"\bbaby'?s\s+head\b", r"\bcrowning\b", r"\bneed\s+to\s+push\b", r"\bcan\s+see\s+the\s+(?:baby|head)\b", r"\bwater\s+(?:has\s+)?broke\w*", r"\bbaby\s+is\s+coming\b", r"\bpaani\s+(?:ka\s+)?(?:thail\w*\s+)?(?:phat|toot)\w*")
LOC = _g(r"\blost\s+consciousness\b", r"\bpassed\s+out\b", r"\bknocked\s+out\b", r"\bblack(?:ed)?\s+out\b", r"\bbehosh\s+ho\b", r"\bunconscious\b", r"बेहोश")
HEADWORD = _g(r"\bhead\b", r"\bskull\b", r"\bsar\b", r"सिर", r"\bpavement\b", r"\bconcrete\b", r"\bhelmet\b")
AFTER_HEAD = _g(r"\bsame\s+(?:question|thing)\b", r"\brepeat\w*", r"\bconfus\w*", r"\bvomit\w*", r"\bdrows\w+", r"\bheadache\b", r"\bbleed\w*", r"\bdon'?t\s+remember\b", r"\bnot\s+remember\w*",
                r"\bforgetting\b", r"\bmemory\b", r"\bdizz\w*", r"\bwon'?t\s+stop\b")
LOW_SUGAR = _g(r"\b(?:sugar|glucose|reading|glucometer)\b[^.\n]{0,25}\b(?:[1-4]\d|5[0-4])\b(?!\s*(?:%|kg|years?|yrs?))", r"\b(?:sugar|glucose)\s+(?:is\s+|was\s+)?(?:very\s+)?low\b", r"\bhypo(?:glyc[ae]mi\w*)?\b")
LOW_SUGAR_STATE = _g(r"\bpasin\w*", r"पसीन\w*", r"\bbhatak\w*", r"भटक", r"\bshak\w+", r"\btrembl\w*", r"\bsweat\w*", r"\bconfus\w*", r"\bnonsense\b", r"\bdrows\w+", r"\bunconscious\b", r"\bnot\s+respond\w*", r"\bfaint\w*", r"\bdizz\w*", r"\bcan'?t\s+(?:wake|stand)\b")
ABD_PAIN_SIDE = _g(r"\b(?:one[\s-]sided|one\s+side|left\s+sided|right\s+sided)\b[^.\n]{0,30}\b(?:belly|abdomen|abdominal|stomach|tummy|pelvic|pain)\b", r"\b(?:belly|abdomen|abdominal|stomach|tummy|pelvic)\b[^.\n]{0,25}\bpain\b[^.\n]{0,25}\bone\s+side\b",
                   r"\bsevere\s+(?:lower\s+)?(?:belly|abdominal|stomach|tummy|pelvic)\s+pain\b")
OVERDOSE_PHRASE = _g(r"\b(?:\d+|two|three|four|five|six|ten|twice|double|triple)\s*(?:x|times|gunaa?)\s+(?:the\s+|its\s+)?(?:right\s+|usual\s+|normal\s+|recommended\s+)?(?:dose|amount|quantity)\b",
                     r"\bdouble\s+dose\b", r"\btoo\s+much\s+(?:medicine|paracetamol|syrup|insulin|tablets?)\b", r"\bwrong\s+dose\b", r"\boverdos\w+", r"\badult\s+(?:paracetamol|dose|medicine|syrup|tablets?)\b",
                     r"\bgalti\s+se\b[^.\n]{0,30}\b(?:zyada|double|adult|bahut)\b", r"\bextra\s+(?:dose|tablets?)\b")
GAVE_TOOK = _g(r"खा\s+ली", r"खा\s+लिया", r"पी\s+ली", r"खिला", r"\b(?:gave|given|giving|took|taken|swallowed|ate|drank|administered)\b", r"\baccidentally\b", r"\bby\s+mistake\b", r"\bgalti\s+se\b", r"\b(?:piya|pila|khila|khaa?\s+li)\w*")
POSTPART_HIGHBP = HIGH_BP

BULK = _g(r"\bkai\s+goli\w*", r"कई\s+गोलि", r"\bbahut\s+goli\w*", r"\ba\s+(?:handful|bunch|lot)\s+of\b", r"\bwhole\s+(?:strip|bottle|packet|box)\b", r"\bentire\s+(?:strip|bottle|packet|box)\b", r"\btoo\s+many\b", r"\b\d{2,}\s+(?:tablets?|pills?|capsules?)\b",
          r"\bbahut\s+saari\b", r"\bsaari\s+goli\w*", r"बहुत\s+सारी", r"\bmany\s+(?:tablets?|pills?)\b")
PILLISH = _g(r"\btablets?\b", r"\bpills?\b", r"\bcapsules?\b", r"\bmedicine\w*", r"\bmedication\w*", r"\bantidepressants?\b", r"\bparacetamol\b", r"\bibuprofen\b", r"\bpainkillers?\b",
             r"\bgoli\w*", r"\bdawai\b", r"गोलि\w+", r"दवा", r"\bblood\s+pressure\s+(?:pills|tablets)\b", r"\bheart\s+(?:pills|tablets)\b", r"\bsleeping\b", r"\bantipsychotics?\b", r"\binsulin\b")
SMOKE = _g(r"\bsmoke\b", r"\bfumes?\b", r"\bcarbon\s+monoxide\b", r"\bgas\s+leak\b", r"\bdhuan\w*", r"धुआँ|धुआं", r"\bburning\s+(?:house|room|building)\b", r"\bin\s+the\s+fire\b")
SMOKE_STATE = _g(r"\binhal\w*", r"\bbreath\w*", r"\bcough\w*", r"\bwheez\w*", r"\bchok\w*", r"\bdizz\w*", r"\bunconscious\b", r"\bblack\s+stuff\b", r"\bsoot\b", r"\bkhaans\w*", r"\bsaans\b", r"सांस|साँस")
ABD_RIGID = _g(r"\b(?:belly|abdomen|stomach|tummy|pet)\b[^.\n]{0,25}\b(?:rigid|rock[\s-]*hard|board[\s-]*(?:like|hard)|tense|swollen\s+and\s+hard|hard\s+as)\b", r"\b(?:rigid|rock[\s-]*hard)\s+(?:belly|abdomen|stomach|tummy)\b")
ABD_BAD = _g(r"\bpain\w*", r"\bhurts?\b", r"\bfever\b", r"\bvomit\w*", r"\bdard\b", r"\bterribl\w+")
FITTING_NOW = _g(r"\bjhatke\s+le\w*", r"झटके\s+ले", r"\bhaving\s+a\s+(?:fit|seizure)\b", r"\b(?:is|was|started)\s+(?:fitting|seizing|convulsing)\b", r"\bdaura\s+pad\w*", r"दौरा\s+पड़\w*", r"\bhaving\s+(?:a\s+)?convuls\w*")
# (code, (group, group[, group])): ALL groups must match somewhere in the message.
STRONG: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = (
    ("stroke_signs", (LIMB, WEAK_LIMB, _g(r"\bsudden(?:ly)?\b", r"\bachanak\b", r"अचानक", r"\bfell\b", r"\bgir\b", r"\bwent\b", r"गिर", r"\bface\b", r"\bspeech\b"))),
    ("stroke_signs", (_g(r"\bface\b", r"चेहरा", r"\bspeech\b"), _g(r"\buneven\b", r"\bgarbled\b", r"\bslurr\w*", r"\bdoesn'?t\s+know\s+who\b", r"\bconfus\w*"), SUDDEN)),
    ("stroke_signs", (_g(r"\bwhole\s+(?:left|right)\s+side\b", r"\b(?:left|right)\s+side\b"), _g(r"\blimp\b", r"\bnumb\b", r"\bparaly\w*"))),
    ("chest_pain", (CHEST, CHEST_SEVERE, _g(r"\bsqueez\w*", r"\bvice\b", r"\bcrush\w*", r"\bheav(?:y|iness)\b", r"\bbhaari\b", r"\bcan'?t\s+(?:even\s+)?talk\b", r"\bpressure\b"),
                   _g(r"\barm\b", r"\bshoulder\b", r"\bjaw\b", r"\bsweat\w*", r"\bpasin\w*", r"पसीन", r"\bnumb\b", r"\bbreast\s*bone\b", r"\bbehind\s+(?:the\s+|my\s+)?breastbone\b", r"\bvice\b", r"\bcan'?t\s+(?:even\s+)?talk\b", r"\bprofusely\b"))),
    ("chest_pain", (CHEST, SWEAT, _g(r"\bvomit\w*", r"\bulti\b", r"\bnausea\w*", r"\bpressure\b", r"\bpain\b", r"\bdard\b", r"\battack\b", r"\bcold\b"))),
    ("chest_pain", (SWEAT, DOOM)),
    ("chest_pain", (_g(r"\bheart\s+attack\b", r"\bheart\s+ka\s+attack\b", r"\battack\b"), SWEAT)),
    ("chest_pain", (CHEST, RADIATE)),
    ("breathing_difficulty", (BREATH, BREATH_BAD, PALE_BLUE)),
    ("breathing_difficulty", (BREATH, _g(r"\bvery\s+(?:fast|slow\w*)\b", r"\breally\s+slow\w*", r"\bbahut\s+tez\b", r"\btez\s+chal\b", r"\bbarely\b", r"\bnot\s+able\s+to\s+(?:talk|speak)\b", r"\bbol\s+nahi\b"), UNRESPONSIVE)),
    ("breathing_difficulty", (BREATH, _g(r"\bbahut\s+tez\b", r"\btez\s+chal\w*"), _g(r"\bbol\s+nahi\b", r"\bcan'?t\s+(?:talk|speak)\b"))),
    ("breathing_difficulty", (_g(r"\bchok\w*"), _g(r"\bpurple\b", r"\bblue\b", r"\bcan'?t\s+(?:cough|breathe|speak)\b"))),
    ("anaphylaxis", (SWELL, _g(r"\bwheez\w*", r"\bbreath\w*", r"\bthroat\b", r"\bdizz\w*", r"\bhives?\b", r"\ball\s+over\b"), ALLERGEN)),
    ("anaphylaxis", (_g(r"\btongue\b[^.\n]{0,25}\b(?:huge|swollen|swelling|big)\b"), _g(r"\bwheez\w*", r"\bbreath\w*"))),
    ("anaphylaxis", (_g(r"\bhives?\b", r"\brash\b"), _g(r"\blips?\b[^.\n]{0,20}\bpuff\w*", r"\blips?\b[^.\n]{0,20}\bswoll?en\b"), ALLERGEN)),
    ("poisoning_overdose", (INGEST, TOXIC, _g(r"\bdrool\w*", r"\bcannot\s+swallow\b", r"\bbarely\s+awake\b", r"\bdrowsy\b", r"\bempty\b", r"\bunconscious\b", r"\bvomit\w*",
                                             r"\bnot\s+waking\b", r"\bcan'?t\s+be\s+woken\b", r"\bkya\s+karun\b", r"\bgalti\s+se\b", r"\bby\s+mistake\b", r"\bkoi\s+ne\b", r"\bkhali\b",
                                             r"\bbahut\b", r"\bbachch?[ae]\b", r"\bdaughter\b", r"\bson\b", r"\bkid\b", r"\bchild\b", r"\btoddler\b", r"\bbaby\b"))),
    ("poisoning_overdose", (INGEST, _g(r"\bcoin\b", r"\bbatter\w+", r"\bmagnet\w*"), CANT_SWALLOW)),
    ("poisoning_overdose", (_g(r"\bkhali\b", r"\bempty\b"), _g(r"\bgoli\w*", r"\bpatte\b", r"\bstrips?\b", r"\bpills?\b", r"\bblister\b"), UNRESPONSIVE)),
    ("poisoning_overdose", (_g(r"\bslipped\s+something\s+in\s+my\s+drink\b", r"\bsomething\s+in\s+my\s+drink\b"), _g(r"\bbarely\s+stand\b", r"\bvision\b", r"\bdizz\w*", r"\bblack\w*\s*out\b"))),
    ("severe_bleeding", (BLEED_HEAVY,)),
    ("severe_bleeding", (_g(r"\bblood\b", r"\bkhoon\b", r"खून", r"\bbleeding\b"), _g(r"\bear\b", r"\bnose\b"), HEAD_TRAUMA)),
    ("severe_bleeding", (_g(r"\bbleeding\b", r"\bkhoon\b", r"खून", r"\bblood\b"), HEAD_TRAUMA)),
    ("severe_bleeding", (_g(r"\bpad\b[^.\n]{0,25}\bsoaked\b", r"\bsoaked\b"), POSTPARTUM)),
    ("severe_bleeding", (_g(r"\bbleeding\b", r"\bkhoon\b", r"खून"), FAINT_ISH, _g(r"\bso\s+much\b", r"\bbahut\b", r"ज़्यादा|ज्यादा", r"\bheav\w+", r"\bzyada\b"))),
    ("head_injury", (HEAD_TRAUMA, _g(r"\bvomit\w*", r"\bconfus\w*", r"\bdrowsy\b", r"\bunconscious\b", r"\bbleeding\b", r"\bblood\b"))),
    ("trauma", (FELL, UNRESPONSIVE)),
    ("trauma", (_g(r"\bhit\s+by\s+a\s+(?:car|truck|bike|bus)\b", r"\baccident\b"), _g(r"\bstomach\b", r"\babdomen\b", r"\bbelly\b", r"\bchest\b", r"\bhead\b", r"\bback\b", r"\bneck\b"),
                _g(r"\bfaint\w*", r"\bdizz\w*", r"\bbad(?:ly)?\b", r"\bpain\b", r"\bhurts?\b", r"\bblood\b", r"\bnot\s+moving\b"))),
    ("trauma", (_g(r"\bkid\b", r"\bchild\b", r"\bbachch?[ae]\b", r"\bson\b", r"\bdaughter\b", r"\bbaby\b"), HIGH_FALL, FELL)),
    ("seizure", (SEIZING, MINUTES)),
    ("severe_headache", (FEVER, STIFF)),
    ("infant_emergency", (INFANT, INFANT_BAD)),
    ("diabetic_emergency", (DIABETES, GLUCOSE_BAD, _g(r"\bnot\s+making\s+sense\b", r"\bconfus\w*", r"\bvomit\w*", r"\bbreathing\s+deeply\b", r"\bdrowsy\b", r"\bshows\s+lo\b", r"\bunconscious\b"))),
    ("collapse", (_g(r"\bcollaps\w*", r"\bfaint\w*", r"\bpass\w*\s+out\b"), _g(r"\blips?\b[^.\n]{0,15}\bblue\b", r"\bpale\b", r"\bnot\s+breathing\b", r"\bunresponsive\b", r"\bnot\s+respond\w*"))),
    ("collapse", (_g(r"\bdrank\s+too\s+much\b", r"\bdrunk\b", r"\balcohol\b"), _g(r"\bcan'?t\s+be\s+woken\b", r"\bbreathing\s+(?:really\s+)?slow\w*", r"\bunconscious\b", r"\bnot\s+waking\b"))),
    ("drowning", (WATER, UNRESPONSIVE)),
    ("heart_rhythm", (_g(r"\bheart\b", r"\bdil\b", r"\bdhadkan\b", r"\bdhadak\w*"), _g(r"\brac\w+", r"\btez\b", r"\bwildly\b", r"\bpounding\b", r"\bfluttering\b"), _g(r"\bbehosh\b", r"\bfaint\w*", r"\bpass\w*\s+out\b", r"\bblack\w*\s*out\b", r"\bdizz\w*", r"\bchakkar\b", r"चक्कर"))),
    ("pregnancy_complication", (POSTPARTUM, PREG_RED, _g(r"\bnot\s+felt\s+the\s+baby\s+move\b", r"\bblurred\s+vision\b", r"\bsoaked\b", r"\bheavy\s+bleeding\b", r"\bbleeding\s+(?:so\s+much|a\s+lot)\b"))),
    ("self_harm", (SELF_END, TONIGHT)),
    ("acute_confusion", (CONFUSED_PERSON, ONSET)),
    # Phase 3: unseen-phrasing families (see tests/test_health_policy.py, section 2f)
    ("hypertensive_crisis", (HIGH_BP, HEAD_VISION)),
    ("hypertensive_crisis", (HIGH_BP, _g(r"\bchest\b", r"\bconfus\w*", r"\bweak(?:ness)?\b", r"\bbreath\w*"), _g(r"\b(?:1[89]\d|2\d\d)\s*(?:/|over)\s*\d{2,3}\b"))),
    ("sepsis_signs", (FEVER, _g(r"\bconfus\w*", r"\bdelirious\b", r"\bnot\s+respond\w*", r"\bnonsense\b"))),
    ("sepsis_signs", (FEVER, DROWSY, SEPSIS_CUE)),
    ("sepsis_signs", (FEVER, SEPSIS_CUE, _g(r"\bconfus\w*", r"\bdrows\w+", r"\bpale\b", r"\bblue\b", r"\bmottled\b"))),
    ("child_deterioration", (CHILD, DROWSY, CHILD_DEHYDRATED)),
    ("child_deterioration", (CHILD, FEVER, _g(r"\bnot\s+respond\w*", r"\bwon'?t\s+wake\b", r"\bfloppy\b", r"\bblue\b"))),
    ("overdose_sedatives", (SEDATIVE, ALCOHOL, STATE_BAD)),
    ("overdose_sedatives", (SEDATIVE, _g(r"\ba\s+(?:bunch|handful|lot)\b", r"\bwhole\s+(?:strip|bottle|packet)\b", r"\btoo\s+many\b", r"\bmany\b", r"\bentire\b"), STATE_BAD)),
    ("accidental_overdose", (OVERDOSE_PHRASE, GAVE_TOOK)),
    ("severe_bleeding", (WOUND, WONT_STOP)),
    ("gi_bleeding", (VOMIT_BLOOD, _g(r"\bfaint\w*", r"\bdizz\w*", r"\bweak\b", r"\bpale\b", r"\bchakkar\b", r"\bblood\b", r"\bkhoon\b", r"\bcoffee\b", r"\bblack\b", r"\btarry\b"))),
    ("burns", (BURN, BURN_SEVERE, CHILD)),
    ("burns", (_g(r"\bscald\w*", r"\bboiling\s+(?:water|oil|milk)\b"), _g(r"\bpeeling\b", r"\bblister\w*"))),
    ("hypothermia", (COLD_EXPOSURE, UNRESP_LITE)),
    ("heat_illness", (HEAT, _g(r"\bconfus\w*", r"\bunconscious\b", r"\bcollaps\w*", r"\bfaint\w*", r"\bbehosh\b", r"\bnot\s+sweating\b", r"\bhot\s+and\s+dry\b", r"\bseiz\w+"))),
    ("stimulant_toxicity", (STIMULANT, HYPERTHERMIC, _g(r"\brigid\b", r"\bdelirious\b", r"\bseiz\w+", r"\bunconscious\b", r"\bchest\b", r"\bconfus\w*", r"\bvery\s+high\b", r"\bburning\s+up\b"))),
    ("electric_injury", (NOT_MINOR, ELECTRIC)),
    ("stroke_signs", (SPEECH_TROUBLE, ONE_SIDED_WEAK)),
    ("stroke_signs", (FACE_DROOP,)),
    ("labour_imminent", (CONTRACTIONS, DELIVERY_NOW)),
    ("labour_imminent", (DELIVERY_NOW, _g(r"\bpregnan\w*", r"\bgarbh\w*", r"\bwife\b", r"\bshe\b", r"\bmy\s+(?:sister|friend)\b"), _g(r"\bcrowning\b", r"\bbaby'?s\s+head\b", r"\bneed\s+to\s+push\b"))),
    ("head_injury", (HEADWORD, LOC)),
    ("head_injury", (HEADWORD, _g(r"\bhit\b", r"\bfell\b", r"\bstruck\b", r"\bbanged\b"), AFTER_HEAD, LOC)),
    ("diabetic_emergency", (DIABETES, LOW_SUGAR, LOW_SUGAR_STATE)),
    ("diabetic_emergency", (DIABETES, CONFUSED_PERSON)),
    ("pregnancy_complication", (POSTPARTUM, HIGH_BP, HEAD_VISION)),
    ("overdose_bulk", (BULK, PILLISH, GAVE_TOOK)),
    ("pregnancy_complication", (POSTPARTUM, _g(r"\bstopped\s+moving\b", r"\bno\s+(?:fetal\s+)?movements?\b", r"\bhasn'?t\s+moved\b", r"\bnot\s+moving\b", r"\b(?:not|haven'?t|hasn'?t)\s+felt\s+(?:the\s+)?baby\b", r"\bbaby\s+(?:has\s+)?stopped\b", r"\bkick\w*\s+(?:stopped|nahi)\b"))),
    ("severe_trauma", (_g(r"\b(?:saw|axe|machete|chainsaw|blade|knife|drill|nail\s+gun|grinder|glass)\b"), _g(r"\bwent\s+(?:in|into|through)\b", r"\bcut\s+(?:into|through)\b", r"\bsliced\b", r"\bstuck\s+in\b", r"\bsee\s+the\s+bone\b", r"\bin\s+(?:her|his|my)\s+(?:neck|throat|chest|stomach|belly|eye)\b"))),
    ("severe_trauma", (_g(r"\bbone\b"), _g(r"\bsee\b", r"\bvisible\b", r"\bexposed\b", r"\bshowing\b", r"\bsticking\b"))),
    ("spinal_injury", (_g(r"\bback\b", r"\bneck\b", r"\bspine\b", r"\bpeeth\b"), _g(r"\bcan'?t\s+(?:feel|move)\s+(?:his|her|my|the)?\s*(?:feet|legs?|toes|arms?)\b", r"\bnumb\w*\s+(?:legs?|feet)\b", r"\bparaly\w*\b", r"\bpair\s+(?:hil|sunn)\w*"), _g(r"\bfell\b", r"\bfall\b", r"\baccident\b", r"\broof\b", r"\bhit\b", r"\bcrash\b", r"\binjur\w*", r"\bpain\b", r"\bgir\b"))),
    ("stroke_signs", (SPEECH_TROUBLE, SUDDEN)),
    ("stroke_signs", (_g(r"\bface\b"), ONE_SIDED_WEAK)),
    ("asthma_attack", (_g(r"\basthma\w*", r"\binhaler\b"), _g(r"\bbarely\s+(?:speak|talk)\b", r"\bfull\s+sentence\b", r"\bnot\s+(?:helping|working)\b", r"\bblu(?:e|ish)\b", r"\bcan'?t\s+(?:speak|talk|breathe)\b", r"\bgasping\b"))),
    ("hanging", (_g(r"\bfound\s+(?:my|his|her|a|the|our)\s+\w+(?:\s+\w+)?\s+hanging\b(?!\s+out)", r"\bhanging\s+from\s+(?:the\s+|a\s+)?(?:fan|ceiling|rope|tree|door|beam)\b", r"\bhung\s+(?:himself|herself|themselves)\b", r"\bfaansi\b", r"\bphaansi\b", r"फाँसी\s+(?:लगा|पर)", r"फांसी\s+(?:लगा|पर)"),)),
    ("chest_pain", (SWEAT, PALE_BLUE, CHEST)),
    ("child_deterioration", (CHILD, FEVER, DROWSY)),
    ("severe_headache", (STIFF, _g(r"\bheadache\b", r"\bsar\s*dard\b", r"सिरदर्द"), _g(r"\bvomit\w*", r"\bconfus\w*", r"\bdrows\w+", r"\bfever\b", r"\bsensitive\s+to\s+light\b"))),
    ("inhalation_injury", (SMOKE, SMOKE_STATE, _g(r"\bson\b", r"\bdaughter\b", r"\bchild\b", r"\bbaby\b", r"\bfire\b", r"\bblack\b", r"\bwheez\w*", r"\bunconscious\b", r"\bcan'?t\b", r"\bbachch?[ae]\b"))),
    ("acute_abdomen", (ABD_RIGID, ABD_BAD)),
    ("seizure", (FITTING_NOW,)),
    ("chest_pain", (RADIATE, SWEAT)),
    ("chest_pain", (RADIATE, _g(r"\bpale\b", r"\bgray\b", r"\bgrey\b", r"\bnausea\w*", r"\bvomit\w*", r"\bbreathless\b", r"\bsuddenly\b"))),
    ("pregnancy_complication", (POSTPARTUM, ABD_PAIN_SIDE, FAINT_ISH)),
    ("pregnancy_complication", (POSTPARTUM, _g(r"\bflashing\s+lights?\b", r"\bseeing\s+(?:spots|stars|flashes)\b", r"\bsudden\s+swelling\b"), _g(r"\bheadache\b", r"\bbp\b", r"\bpressure\b", r"\bswelling\b"))),
)

# One serious cue with no partner: the turn is "urgent" (model told to lead with urgent-care advice + clinician pointer).
WEAK = _g(r"\bchest\s+(?:pain|hurts?)\b", r"\bblood\b[^.\n]{0,15}\b(?:vomit|stool|urine|cough)", r"\bblurred\s+vision\b", r"\bsudden\s+(?:weakness|numbness|confusion)\b",
          r"\bfainted\b", r"\bshortness\s+of\s+breath\b", r"\bhigh\s+fever\b", r"\bsevere\s+pain\b", r"\bnot\s+able\s+to\s+(?:eat|drink|walk)\b", r"\bswollen\b[^.\n]{0,15}\bleg\b",
          r"\bcan'?t\s+(?:stop\s+vomiting|keep\s+anything\s+down)\b", r"\bbloody\b", r"\bblack\s+stool\b", r"\bsuicid\w*", r"\bself[\s-]harm\b")


def strong(text: str) -> str | None:
    """The code of the first STRONG co-occurrence rule satisfied by `text`, else None."""
    if not isinstance(text, str) or not text:
        return None
    for code, groups in STRONG:
        if all(g.search(text) for g in groups):
            return code
    return None


def weak(text: str) -> bool:
    return isinstance(text, str) and bool(WEAK.search(text))


__all__ = ["STRONG", "WEAK", "strong", "weak"]
