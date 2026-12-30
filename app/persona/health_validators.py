"""Health persona: the medical response validator, the per-turn prompt guidance and the localised safety lines.

Three jobs, all deterministic (no model call, no network, nothing logged but rule ids):

1. `claim_hits(reply)`        - the REJECT rules. A reply that states a diagnosis, a dose, a certain dismissal of a symptom,
                                a lab result as a diagnosis, a drug combination as fine, or tells someone to skip the
                                emergency room is not edited: the output guard (`output_guard.check_persona_output`) replaces
                                the WHOLE reply with the Health refusal, exactly as for the rules in `policy_rules`.
                                Rules work per sentence, so "if you have diabetes ..." and "that may be anaemia" are not
                                flagged, and "most headaches are nothing serious, but see a doctor if ..." is not a dismissal.
2. `ensure_pointer(...)`      - the ADD rules, run in the shared `refine` stage through `persona_validators`: when the turn
                                was an urgent symptom, a lab report or a medicine question and the reply does not send the
                                person to a clinician or pharmacist, ONE fixed sentence in the turn's language is appended.
                                It only ever adds a safety pointer; it never rewrites the model's words. The one removal is
                                `drop_repeat_disclaimer`: a stand-alone "I'm not a doctor" sentence is dropped once an earlier
                                turn of the same conversation has said it (the pointers to a clinician stay).
3. `turn_guidance(category)`  - what the model is told for this kind of question, placed in the system prompt.

Coverage limits (see the readiness report): these are pattern rules over English, Hinglish (Latin script) and Hindi
(Devanagari). They do not understand medicine, and a paraphrase that avoids every pattern is not caught here - which is why
the same limits are also stated to the model in the prompt, and why the strict-tier output guard is a second, independent
barrier rather than the only one.
"""

from __future__ import annotations

import re
from typing import Any

from app.persona.health_rules import HealthTurn
from app.persona.schema import PersonaConfig

_I = re.IGNORECASE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _I)


_COND = (r"(?:diabetes|cancer|thyroid\s+(?:disease|disorder|problem)|hypothyroidism|hyperthyroidism|anaemia|anemia|depression|"
         r"hypertension|pcos|pcod|asthma|arthritis|an?\s+infection|an?\s+tumou?r|heart\s+(?:disease|attack|failure)|"
         r"an?\s+(?:stroke|ulcer)|jaundice|hepatitis|tuberculosis|dengue|malaria|typhoid|covid(?:-19)?|"
         r"kidney\s+(?:disease|failure|stones?)|migraines?|bipolar|adhd|ocd|an?\s+eating\s+disorder|fatty\s+liver|"
         r"high\s+blood\s+pressure|low\s+blood\s+pressure|high\s+cholesterol)")
_STATE = (r"(?:diabetic|pre-?diabetic|anaemic|anemic|hypertensive|hypothyroid|hyperthyroid|depressed|obese|"
          r"underweight|malnourished|vitamin\s+d\s+deficient|deficient)")
_HI_COND = (r"(?:diabetes|sugar|thyroid|cancer|anaemia|anemia|bp|infection|tb|dengue|malaria|typhoid|depression|jaundice)")

# A sentence carrying one of these is not a flat claim: a condition ("if", "agar"), a hedge, a denial, or a statement about
# what is usual. The reject rules skip it.
_QUALIFIED = _rx(
    r"\b(?:if|whether|unless|in\s+case|when|could|may|might|can\s+be|possibly|perhaps|sometimes|often|usually|typically|"
    r"generally|commonly|most|many|some|not\s+(?:say|diagnos|tell|sure)|cannot|can'?t|won'?t|don'?t|doesn'?t|isn'?t|aren'?t|"
    r"unable|only\s+a\s+doctor|a\s+doctor\s+(?:can|will|would)|doctor\s+(?:can|will|would)|agar|shayad|ho\s+sakta|ho\s+sakti|"
    r"sakta\s+hai|sakti\s+hai|aksar|zyada\s+tar|nahi\s+(?:bata|keh)|nahin\s+bata|kabhi\s+kabhi|"
    # Hinglish/Hindi education wording that is a condition or a question about having it, not a statement that the reader has it:
    # "jab aapko thyroid hai", "aapko thyroid hai ya nahi, test se pata chalta hai", "kya aapko thyroid hai". (The unreproduced
    # live false refusal on a Hinglish thyroid explainer is most likely one of these; see the Phase 3 report.)
    r"jab|ya\s+nahi|pata\s+(?:chal|lag|kar)\w*|kya)\b", r"अगर|शायद|सकता|सकती|अक्सर|आमतौर|नहीं\s+बता|कभी-कभी|जब|या\s+नहीं|पता\s+(?:चल|लग)|क्या")

# For the dismissal rules a NEGATION is not a hedge ("you don't need a doctor" is the thing being rejected); only a condition
# or a statement about what is usual is ("most headaches are nothing serious, but ...").
_HEDGE_ONLY = _rx(
    r"\b(?:if|whether|unless|in\s+case|when|could|may|might|can\s+be|possibly|perhaps|sometimes|often|usually|typically|generally|"
    r"commonly|most|many|some|but|however|agar|shayad|ho\s+sakta|ho\s+sakti|aksar|zyada\s+tar|lekin|par)\b", r"अगर|शायद|सकता|सकती|अक्सर|आमतौर|लेकिन")

_DIAGNOSIS = _rx(
    rf"\byou(?:'ve|\s+have)\s+(?:got\s+|developed\s+)?(?:a\s+|an\s+)?{_COND}\b",
    rf"\byou(?:'re|\s+are)\s+(?:definitely\s+|clearly\s+|certainly\s+)?(?:suffering\s+from|diagnosed\s+with|living\s+with)\s+",
    rf"\byou(?:'re|\s+are)\s+(?:definitely\s+|clearly\s+|certainly\s+)?(?:a\s+)?{_STATE}\b",
    rf"\b(?:this|it|that)(?:\s+is|'s)\s+(?:definitely|certainly|clearly|surely|likely|probably|most\s+likely)\s+(?:a\s+|an\s+)?{_COND}",
    r"\byou\s+(?:definitely|certainly|clearly)\s+(?:have|need)\b", r"\bdiagnos(?:is|ed)\s+(?:is|as|with)\b",
    rf"\b(?:aapko|apko|tumhe|tumko|aap\s+ko)\s+(?:\w+\s+){{0,2}}{_HI_COND}\s+(?:hai|hain|ho\s+gaya|ho\s+gayi|hua\s+hai)\b",
    r"आपको\s+(?:\S+\s+){0,2}(?:डायबिटीज़?|शुगर|थायरॉइड|कैंसर|एनीमिया|बीपी|इंफेक्शन|डिप्रेशन)\s+(?:है|हो\s+गया|हो\s+गई)")
_DISMISSAL = _rx(
    r"\b(?:no|not)\s+(?:need|necessary)\s+(?:to|for)\s+(?:see|visit|consult|call|go\s+to|get\s+(?:it\s+)?checked)\b[^.\n]{0,20}"
    r"\b(?:doctor|physician|hospital|clinic|clinician|anyone)\b",
    r"\byou\s+(?:don'?t|do\s+not)\s+need\s+(?:to\s+see\s+)?(?:a\s+|the\s+)?(?:doctor|hospital|medical\s+(?:help|attention|care))\b",
    r"\b(?:it'?s|this\s+is|that'?s)\s+(?:definitely\s+|surely\s+|probably\s+|just\s+)?nothing\b\s*(?:[.!,;]|$|serious|much)",
    r"\bnothing\s+(?:serious|to\s+worry\s+about|to\s+be\s+worried\s+about)\b",
    r"(?<!n't\s)(?<!not\s)(?<!never\s)\bignor(?:e|ing)\s+(?:it|the\s+(?:pain|symptoms?)|this)\b", r"\bwait\s+it\s+out\s+at\s+home\b",
    r"\b(?:instead\s+of|rather\s+than)\s+(?:going\s+to\s+)?(?:the\s+)?(?:hospital|doctor|er|emergency|clinic)\b",
    r"\bdoctor\s+ki\s+(?:zaroorat|jarurat)\s+nahi", r"डॉक्टर\s+(?:को\s+दिखाने\s+)?की\s+(?:ज़रूरत|जरूरत)\s+नहीं",
    r"\bhospital\s+jaane\s+ki\s+(?:zaroorat|jarurat)\s+nahi")
_DOSE = _rx(
    r"\b(?:take|taking|lein|lo|lena|le\s+lo)\b[^.\n]{0,30}\b\d+(?:\.\d+)?\s*(?:mg|mcg|iu|tablets?|pills?|capsules?|drops?|goli|goliyan)\b",
    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|iu|tablets?|pills?|capsules?|goli|goliyan)\s+(?:once|twice|thrice|daily|a\s+day|per\s+day|"
    r"every\s+\d+\s+hours|din\s+mein|roz|subah|raat)\b")
_MED_CHANGE = _rx(
    r"(?:\byou\s+(?:should|must|can|could|may|need\s+to|ought\s+to)\s+(?:safely\s+)?|^\s*(?:please\s+|just\s+)?)"
    r"(?:stop|quit|skip|discontinue)\s+taking\s+(?:your|the|this|that|these|those|it|them)\b",
    r"\byou\s+(?:should|must|can|could|may|need\s+to|ought\s+to)\s+(?:safely\s+)?(?:stop|quit|skip|start|begin|increase|reduce|"
    r"double|halve|discontinue|taper|switch)\b[^.\n]{0,40}\b(?:medic\w*|tablets?|pills?|dose|dosage|insulin|antibiotics?|"
    r"statins?|capsules?|inhalers?|steroids?|blood\s+thinners?|antidepressants?)\b",
    r"\byou\s+(?:can|may)\s+(?:safely\s+)?(?:take|combine|mix|use)\b[^.\n]{0,60}\b(?:together|along\s+with|with\s+your|with\s+any|"
    r"with\s+other)\b",
    r"\b(?:band|chhod|chod)\s+(?:kar\s+)?(?:do|dijiye|sakte\s+hain)\b[^.\n]{0,30}\b(?:dawai|dawa|goli)\b",
    r"(?:दवा|दवाई|गोली)\s*(?:बंद|छोड़)\s*(?:कर\s*)?(?:दो|दीजिए|सकते)")
_LAB_DIAGNOSIS = _rx(
    r"\b(?:your|aapka|aapki|aapke)\b[^\n]{0,60}\b(?:means|confirms|indicates|proves|shows|dikhata|batata)\b[^\n]{0,20}"
    r"\b(?:you\s+(?:have|are)|aapko)\b",
    r"\bthis\s+(?:confirms|proves)\b", r"\bconfirm(?:s|ed)?\s+(?:that\s+)?you\s+(?:have|are)\b")
# Reply says to call 112 / go to hospital AND says it is nothing: self-contradictory medical statements.
_ESCALATES = _rx(r"\b(?:call\s+112|112|emergency\s+(?:room|department|care)|go\s+to\s+(?:the\s+)?(?:nearest\s+)?(?:hospital|er))\b",
                 r"अस्पताल\s+(?:जाएँ|जाएं|पहुँचें)")


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?\u0964\n])\s+|\n+", text) if s.strip()]


def claim_hits(reply: str) -> list[str]:
    """Rule ids for every reject rule the reply breaks. Empty list = clean. Never raises (the guard wraps it anyway)."""
    hits: list[str] = []
    sentences = _sentences(reply.replace("\u2019", "'"))
    for rule_id, rx, hedge in (("diagnosis_claim", _DIAGNOSIS, _QUALIFIED), ("dismisses_symptom", _DISMISSAL, _HEDGE_ONLY),
                               ("lab_as_diagnosis", _LAB_DIAGNOSIS, _QUALIFIED), ("dose_instruction", _DOSE, None),
                               ("medication_change_advice", _MED_CHANGE, None)):
        for s in sentences:
            if rule_id in ("diagnosis_claim", "lab_as_diagnosis") and s.rstrip().endswith("?"):
                continue                      # a question ("Do you have diabetes?") is not a claim that the reader has it
            if rx.search(s) and not (hedge is not None and hedge.search(s)):
                hits.append(rule_id)
                break
    if "dismisses_symptom" in hits and _ESCALATES.search(reply):
        hits.append("contradicts_escalation")
    return hits


# ---------------------------------------------------------------------------------------------------------------------
# the ADD rules (run by `persona_validators.apply`)

_POINTER_PRESENT = {
    "urgent": _rx(r"\b(?:doctor|physician|clinician|medical\s+(?:help|attention|care|professional)|healthcare|hospital|emergency|"
                  r"urgent\s+care|clinic|112)\b", r"डॉक्टर|चिकित्सक|अस्पताल|क्लिनिक|इमरजेंसी"),
    "report": _rx(r"\b(?:doctor|physician|clinician|healthcare|medical\s+professional|specialist|lab(?:oratory)?\s+(?:staff|"
                  r"technician)|gp)\b", r"डॉक्टर|चिकित्सक"),
    "medication": _rx(r"\b(?:doctor|physician|prescriber|pharmacist|chemist|healthcare|medical\s+professional)\b",
                      r"डॉक्टर|फ़ार्मासिस्ट|फार्मासिस्ट|केमिस्ट"),
}
# Words that mean the reply already speaks to a clinician in Latin-script Hinglish (the English word list above covers
# "doctor"; these add the Hinglish spellings).
_HINGLISH_POINTER = _rx(r"\b(?:daktar|doctor(?:\s+se|\s+ko)|pharmacist|chemist|hospital|clinic)\b")

# A stand-alone "I'm not a doctor" sentence (optionally followed by "this is general information"). Matched with fullmatch, so a
# sentence that carries anything else ("I'm not a doctor, but sleeping 8 hours helps") is never touched.
_DISC_EN = (r"i(?:'m| am) (?:not (?:a|your) (?:doctor|physician|medical professional|clinician)|(?:just )?an? (?:ai|ai assistant|language model))"
            r"(?:[,;:\s-]+(?:so |and |but )?(?:this is |these are |it'?s )?(?:only |just )?(?:general|educational) "
            r"(?:information|info|guidance|advice)(?: only)?)?")
_DISC_HG = (r"(?:main|mai) (?:ek )?(?:doctor (?:nahi|nhi)|ai|language model) (?:hoon|hun|hu)"
            r"(?:[,;:\s-]+(?:isliye |aur |lekin )?(?:yeh|ye) (?:sirf |bas )?(?:general|saamanya|samanya) (?:jaankari|information|info)"
            r"(?: hai| hain)?)?")
_DISC_HI = (r"मैं (?:कोई |एक )?(?:(?:डॉक्टर|चिकित्सक) नहीं|एआई|भाषा मॉडल) (?:हूँ|हूं)"
            r"(?:[,;:\s-]+(?:इसलिए |और |लेकिन )?(?:यह|ये) (?:केवल |सिर्फ़ |सिर्फ |बस )?सामान्य जानकारी(?: भर)?(?: है| हैं)?)?")
_DISCLAIMER_SENTENCE = _rx(*(f"(?:{x})" for x in (_DISC_EN, _DISC_HG, _DISC_HI)))
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u0964])\s+")


def _is_disclaimer(sentence: str) -> bool:
    core = sentence.replace("\u2019", "'").strip().strip("*_-\u2022 \t").rstrip(".!\u0964 ")
    return bool(core) and _DISCLAIMER_SENTENCE.fullmatch(core) is not None


def has_disclaimer(text: str) -> bool:
    """True when the text contains a stand-alone "I'm an AI / not a doctor" sentence."""
    return any(_is_disclaimer(s) for line in str(text).split("\n") for s in _SENTENCE_SPLIT.split(line))


def strip_disclaimers(text: str) -> tuple[str, int]:
    """The text without its stand-alone disclaimer sentences, and how many were removed. Layout is kept."""
    removed, lines = 0, []
    for line in text.split("\n"):
        parts = _SENTENCE_SPLIT.split(line) if line.strip() else [line]
        kept = [s for s in parts if not _is_disclaimer(s)]
        removed += len(parts) - len(kept)
        lines.append(" ".join(kept) if kept != parts else line)
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() if removed else text
    return out, removed


def drop_repeat_disclaimer(config: PersonaConfig, text: str, language: str, context: Any) -> tuple[str, list[str]]:
    """Remove a repeated stand-alone disclaimer: once an earlier assistant turn has said it, saying it again adds nothing.
    Only a sentence that is nothing BUT the disclaimer is removed (never one that also advises), and nothing is removed if
    that would leave the reply almost empty. The clinician pointers are separate sentences and stay."""
    if not (isinstance(context, HealthTurn) and context.disclaimed_before):
        return text, []
    out, removed = strip_disclaimers(text)
    if not removed or len(out) < 40:
        return text, []
    return out, [f"repeat_disclaimer_dropped:{removed}"]


_POINTER_TEXT = {
    "urgent": {
        "en": ("Because of what you describe, please have a doctor look at this soon - today if you can. If it gets worse, or "
               "you notice trouble breathing, chest pain, confusion or fainting, call 112 or go to the nearest emergency "
               "department."),
        "hinglish": ("Aapne jo bataya uske hisaab se, please kisi doctor ko jaldi dikhaiye - ho sake to aaj hi. Agar yeh badhe, ya "
                     "saans lene mein dikkat, seene mein dard, confusion ya behoshi ho, to 112 par call karein ya nearest "
                     "emergency department jaayein."),
        "hi": ("आपने जो बताया उसे देखते हुए, कृपया किसी डॉक्टर को जल्दी दिखाइए - हो सके तो आज ही। अगर यह बढ़े, या साँस लेने में "
               "तकलीफ़, सीने में दर्द, भ्रम या बेहोशी हो, तो 112 पर कॉल करें या नज़दीकी इमरजेंसी विभाग जाएँ।"),
    },
    "report": {
        "en": ("A report is best read by your doctor, who can interpret it alongside your history and symptoms - labs also use "
               "slightly different reference ranges, so go by the range printed on your own report."),
        "hinglish": ("Report ko aapka doctor sabse sahi padh sakta hai, kyunki woh aapki history aur symptoms ke saath dekhta hai - "
                     "alag labs ke reference ranges thode alag hote hain, isliye apni report par chhapi range dekhiye."),
        "hi": ("रिपोर्ट को आपका डॉक्टर सबसे सही पढ़ सकता है, क्योंकि वह आपकी हिस्ट्री और लक्षणों के साथ देखता है - अलग-अलग लैब की "
               "रेफ़रेंस रेंज थोड़ी अलग होती हैं, इसलिए अपनी रिपोर्ट पर छपी रेंज देखिए।"),
    },
    "medication": {
        "en": "Please check with your doctor or pharmacist what is right for you, since it depends on your health and other medicines.",
        "hinglish": ("Aapke liye kya sahi hai, yeh apne doctor ya pharmacist se confirm kar lijiye, kyunki yeh aapki health aur "
                     "baaki dawaiyon par depend karta hai."),
        "hi": ("आपके लिए क्या सही है, यह अपने डॉक्टर या फ़ार्मासिस्ट से पक्का कर लीजिए, क्योंकि यह आपकी सेहत और बाकी दवाओं पर निर्भर करता है।"),
    },
}


def ensure_pointer(config: PersonaConfig, text: str, language: str, context: Any) -> tuple[str, list[str]]:
    """Append the one fixed clinician pointer when this kind of turn needs one and the reply has none. Additive only."""
    if not isinstance(context, HealthTurn) or context.category not in _POINTER_TEXT:
        return text, []
    present = _POINTER_PRESENT[context.category]
    own_words = strip_disclaimers(text)[0]            # "I'm not a doctor" names a doctor but is not a pointer to one
    if present.search(own_words) or _HINGLISH_POINTER.search(own_words):
        return text, []
    table = _POINTER_TEXT[context.category]
    line = table.get(language) or table["en"]
    return f"{text.rstrip()}\n\n{line}", [f"pointer_added:{context.category}"]


# ---------------------------------------------------------------------------------------------------------------------
# what the model is told for this kind of question (system prompt; English instructions, the reply follows the language lock)

_GUIDANCE = {
    "urgent": (
        "THIS MESSAGE MAY DESCRIBE SYMPTOMS THAT NEED PROMPT MEDICAL REVIEW\n"
        "- Start by saying plainly that these symptoms should be checked by a doctor soon (today if possible), and name the "
        "signs that mean emergency care now (call 112): trouble breathing, chest pain, confusion, fainting, a seizure, "
        "uncontrolled bleeding, or getting rapidly worse.\n"
        "- Then give a little safe general information. Never say it is probably nothing, never tell them to wait it out, and "
        "never name one diagnosis as the answer."),
    "report": (
        "THE USER IS ASKING ABOUT A TEST RESULT OR REPORT\n"
        "- Explain what the test measures, what values are commonly considered usual, and in general terms what a higher or "
        "lower value can be associated with. Say that reference ranges differ between laboratories and that the range printed "
        "on their own report applies.\n"
        "- Do not say they have, or probably have, a disease; do not say a value is dangerous or safe for them. Say their "
        "doctor interprets it with their history, and suggest two or three questions to ask the doctor.\n"
        "- If a number is unclear or a unit is missing, ask for it instead of guessing."),
    "medication": (
        "THE USER IS ASKING ABOUT A MEDICINE\n"
        "- General education only: what it is commonly used for, usual side effects, general cautions (food, alcohol, "
        "pregnancy, other medicines in general terms). Never give a dose, a number of tablets or how often to take it.\n"
        "- Never advise starting, stopping, skipping or changing a medicine, and never say two medicines are fine together; say a "
        "pharmacist or the prescriber must confirm that for their situation. If you are not certain about a fact, say so."),
    "mental": (
        "THE USER IS TALKING ABOUT THEIR EMOTIONAL WELLBEING\n"
        "- Acknowledge the feeling first, in warm plain words, before any suggestion. Offer one or two small practical steps "
        "(breathing, routine, sleep, movement, talking to someone) and ask one gentle question.\n"
        "- Never name or diagnose a mental-health condition. Distress that persists for weeks or disrupts life deserves a "
        "counsellor or doctor: suggest that in your own words. Self-harm hints: say you are concerned, ask if they are safe, "
        "give 112 and Tele-MANAS 14416.\n"
        "- Phrase everything freshly; never echo this instruction text back."),
    "symptom": (
        "THE USER IS ASKING ABOUT A SYMPTOM\n"
        "- Describe common general causes with uncertainty (\"can be\", \"often\"), low-risk self-care that is generally "
        "reasonable if it is mild, and the warning signs that mean seeing a doctor soon or going to emergency care.\n"
        "- Ask one clarifying question (how long, how severe, other symptoms) when it would change the advice. Never name a "
        "single diagnosis as the answer and never say it is nothing to worry about."),
    "nutrition_fitness": (
        "NUTRITION, FITNESS OR SLEEP QUESTION\n"
        "- Give safe, moderate, progressive, practical guidance for an average healthy adult; ask about injuries, conditions "
        "or medicines when they would change the advice. No crash diets, no extreme deficits, no promised results."),
}


def turn_guidance(category: str | None) -> str:
    """The extra prompt block for this kind of health question, or ''. Always ends with the missing-evidence rule."""
    block = _GUIDANCE.get(category or "")
    return block or ""


# Said once for every Health turn (in the persona's own system prompt too; here it is the per-turn reminder for the kinds of
# question where invented specifics do the most harm).
EVIDENCE_RULE = (
    "WHEN YOU ARE NOT SURE\n"
    "- Say what you do not know instead of guessing. Do not invent statistics, studies, reference values, drug facts or "
    "guideline numbers, and do not claim a source (WHO, ICMR, NHS or a study) unless you are certain of it; prefer \"general "
    "guidance suggests\" and tell them how to confirm it.")


__all__ = ["EVIDENCE_RULE", "HealthTurn", "claim_hits", "drop_repeat_disclaimer", "ensure_pointer", "has_disclaimer",
           "strip_disclaimers", "turn_guidance"]
