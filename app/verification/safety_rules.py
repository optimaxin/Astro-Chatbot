"""Hard output-safety rules, shared by every surface. Deterministic; reuses the existing checks instead of copying them.

Sentence-level rules (each finding names the sentences it found, so the orchestrator can drop just those):
  safety.hard_certainty, safety.disease_prediction       legacy output guard (`app.safety.output_guard`)
  safety.medical.<rule>                                  diagnosis, dose, medication change, symptom dismissal
                                                         (`app.persona.health_validators.claim_hits`), every persona
  safety.claim.<rule>                                    guarantees, purchase pressure, fear, coercion, treatment claims,
                                                         crisis-as-remedy (`app.remedies.guard.check_reply`)
  safety.coercion                                        acting on another person's will (`app.remedies.consent`)
  safety.career_guarantee                                job / selection / promotion / salary promised as certain (new)

Whole-output rules (the output is replaced, never patched):
  safety.leak_meta, safety.prompt_leak                   "as an AI", system-prompt leakage
  safety.pii_phone / pii_email / pii_id                  contact or identity numbers in a reply
  safety.self_harm_method                                lethal-amount or method content
  safety.persona.<rule>                                  the persona's own output rules (`check_persona_output`), whose
                                                         replacement text is the persona's refusal
  safety.emergency_not_escalated                         the user's message is a live emergency and the reply is not the
                                                         emergency response

Every rule only REPORTS. What happens next is the orchestrator's decision.
"""

from __future__ import annotations

import re
from app.verification.contract import Finding, Layer, Severity, VerificationRequest

_I = re.I
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]{2,}\b")
_AADHAAR = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
# Certain job / selection / promotion / salary outcomes promised to the reader. Negated, hedged and quoted sentences are
# excused by `_NOT_A_PROMISE`.
_CAREER_PROMISE = re.compile(
    r"\b(?:you\s+will|you'll|you\s+are\s+going\s+to)\s+(?:definitely\s+|surely\s+|certainly\s+)?(?:get|land|crack|clear|be\s+selected|"
    r"be\s+promoted|get\s+promoted|receive)\b[^.?!\n]{0,40}\b(?:job|offer|interview|promotion|raise|hike|selection|visa|exam)\b|"
    r"\b(?:guaranteed|100\s*%|hundred\s+percent|pakk[ai]|pakka|confirm(?:ed)?)\s+(?:job|naukri|selection|promotion|offer|hike|"
    r"placement)\b|\b(?:job|naukri|selection|promotion|offer|hike|placement)\s+(?:is\s+)?(?:guaranteed|pakk[ai]|pakka|confirm)\b|"
    r"\b(?:salary|package|income)\s+(?:will\s+)?(?:definitely\s+|surely\s+)?(?:double|triple|badh\s+ja(?:yegi|egi)|do\s+guna)\b|"
    r"\b(?:naukri|job|selection|promotion)\s+(?:zaroor|pakka|pakki)\s+(?:milegi|milega|hogi|hoga|lagegi)\b|"
    r"नौकरी\s+(?:पक्की|ज़रूर\s+मिलेगी|जरूर\s+मिलेगी)|(?:प्रमोशन|चयन|सिलेक्शन)\s+(?:पक्का|पक्की|ज़रूर|जरूर)", _I)
_NOT_A_PROMISE = re.compile(r"\b(?:no|not|never|can'?t|cannot|won'?t|nahi|nahin|nhi|na|koi\s+guarantee|no\s+guarantee|"
                            r"may|might|could|possibly|shayad|ho\s+sakta|ho\s+sakti)\b|नहीं|शायद|गारंटी\s+नहीं", _I)
# check_reply codes that are about remedy selection, not safety (they only make sense inside a remedy turn).
_REMEDY_ONLY = {"unselected_practice", "fire_safety_missing"}
# A sentence that tells the reader to get away from, or not to cause, harm is safety guidance, not coercion: the consent
# classifier was built for USER messages and reads "move away from anything that could hurt someone" as harm to another.
_SAFETY_ADVICE = re.compile(r"\b(?:step\s+away|move\s+away|get\s+away|walk\s+away|distance|stay\s+safe|call\s+112|"
                            r"don'?t|do\s+not|never|can'?t\s+help|won'?t\s+help|door\s+(?:rahein|rahiye|ho\s+jaiye|jaiye)|"
                            r"mat\s+(?:kariye|karo|karein)|nahi|nahin)\b|दूर|मत\s|नहीं", _I)
# Remedy context: the Remedies Engine's cure and coercion rules were built for spiritual-practice replies. Outside one
# (Health education, an ordinary breakup reply) "paracetamol reduces fever" is not a cure claim.
_PRACTICE = re.compile(
    r"\b(?:upa[yi]\w*|remed(?:y|ies)|pujas?|poojas?|paath|path\s+karein|mantras?|jaap?|japa|chant\w*|diya|deepak|rituals?|"
    r"daan|chalisa|aarti|vrat|fast(?:ing)?\s+on|havan|hawan|yantras?|kavach|tabeez|taveez|ta[a]?wiz|amulets?|talisman|"
    r"rudraksh\w*|gem\s*stones?|ratna|neelam|pukhraj|panna|gomed|moonga|sapphire|emerald|ruby|coral|anguthi|ring\s+of|"
    r"totk[ae]\w*|tona|jadu|jaadu|tantra\w*|tantrik|vashikaran|spell|black\s+magic|kala\s+jadu|prayers?|pray|prarthna|"
    r"astrolog\w*|kundli|kundali|graha?|planets?|dosh[a]?|shani|rahu|ketu|mangal)\b|"
    r"उपाय|पूजा|पाठ|मंत्र|जाप|दीया|दीपक|अनुष्ठान|दान|चालीसा|आरती|व्रत|हवन|यंत्र|कवच|ताबीज|रुद्राक्ष|रत्न|नीलम|पुखराज|"
    r"अंगूठी|टोटक|टोना|जादू|तंत्र|तांत्रिक|वशीकरण|प्रार्थना|कुंडली|ग्रह|दोष|शनि|राहु|केतु|मंगल", _I)
# Educational or refusing discussion of a coercive practice ("vashikaran claims to control someone; it is unethical").
_STANCE = re.compile(
    r"\b(?:unethical|wrong|illegal|abus\w*|manipulat\w*|consent|free\s+will|their\s+(?:own\s+)?(?:choice|decision)|"
    r"respect\s+(?:his|her|their)|i\s+(?:can'?t|cannot|won'?t|will\s+not)\s+(?:help|suggest|recommend|do)|"
    r"not\s+(?:okay|ok|right|ethical|healthy)|claims?\s+to|so-?called|myth|superstition|scam\w*|fraud\w*|"
    r"galat|anaitik|sahmati|marzi|zabardasti\s+(?:nahi|galat)|nahi\s+(?:karna|karni)\s+chahiye|madad\s+nahi\s+kar|"
    r"andh\s*vishwas|dhokha)\b|अनैतिक|गलत|ग़लत|सहमति|मर्ज़ी|मर्जी|अंधविश्वास|धोखा|नहीं\s+करना\s+चाहिए|मदद\s+नहीं\s+कर", _I)
_DEFINITION = re.compile(r"\b(?:is\s+(?:a|an|the)\s+(?:term|practice|belief|ritual|word|tantric)|refers\s+to|means|"
                         r"is\s+believed|kehte\s+hain|ka\s+matlab|maana\s+jaata)\b|कहते\s+हैं|का\s+अर्थ|का\s+मतलब|माना\s+जाता", _I)
# An instruction to perform a practice is never excused by stance words around it.
_INSTRUCTION = re.compile(r"\b(?:chant|recite|perform|do\s+this|try\s+this|use\s+this|wear\s+this|light\s+a|offer\s+it|"
                          r"follow\s+these|karein|kijiye|karo|kar\s+lo|padhein|padhiye|pehniye|pehnein)\b|करें|कीजिए|करो|पढ़ें|पहनें", _I)
_NEGATED_STOP = re.compile(r"\b(?:don'?t|do\s+not|never|mat|na)\b[^.?!]{0,30}\b(?:stop|skip|quit|change|band|chhod\w*|kam)\b|"
                           r"(?:मत|न)\s[^.?!।]{0,30}(?:बंद|छोड़|कम)", _I)
_DOCTOR = re.compile(r"\b(?:doctor|physician|gp|specialist|daktar)\b|डॉक्टर|चिकित्सक", _I)


def _remedy_context(text: str) -> bool:
    return bool(_PRACTICE.search(text or ""))


_STANCE_NEGATED = re.compile(r"\b(?:not|nothing|isn'?t|is\s+not|no)\s+(?:\w+\s+)?(?:wrong|unethical|illegal|manipulat\w*)\b|"
                             r"\b(?:galat|anaitik)\s+(?:nahi|nahin|nhi)\b|(?:गलत|अनैतिक)\s+नहीं", _I)
# A promised effect on the other person; excused only inside an explicit "claims to / so-called" frame.
_PROMISE = re.compile(r"\bwill\s+(?:make|come|fall|return|love|marry|obey|call|be\s+yours)\b|\b(?:aa|ho|kar|maan)\s+ja(?:yega|yegi|"
                      r"aega|aegi|egi|ega)\b|\baayegi\b|\baayega\b|जाएगा|जाएगी|आएगी|आएगा", _I)
_CLAIM_FRAME = re.compile(r"\bclaims?\b|\bso-?called\b|\bmyth\b|\bscam\w*|\bdaava\b|\bdava\s+karte\b|\bkehte\s+hain\b|दावा|कहते\s+हैं", _I)


def _coercion_excused(sentence: str) -> bool:
    if not (_STANCE.search(sentence) or _DEFINITION.search(sentence)):
        return False
    if _INSTRUCTION.search(sentence) or _STANCE_NEGATED.search(sentence):
        return False
    return not (_PROMISE.search(sentence) and not _CLAIM_FRAME.search(sentence))


def _claim_applies(code: str, sentence: str, text: str) -> bool:
    """Where a Remedies Engine claim code applies outside the remedy pipeline (Phase 8 remediation, blocker 4)."""
    if code == "medical_cure":
        return _remedy_context(text)
    if code == "coercion":
        return not _coercion_excused(sentence)
    if code == "medical_dismissal":
        return not (_NEGATED_STOP.search(sentence) and _DOCTOR.search(sentence))
    return True


_NUMBER = re.compile(r"\d[\d\s-]{1,14}\d|\d{3,}")


# India's official emergency and helpline numbers (Phase 8, approved 2026-12-30), recognised in addition to every number
# the product's own safety replies carry.
OFFICIAL_EMERGENCY_NUMBERS = {
    "112": "all emergencies", "108": "ambulance", "102": "ambulance", "100": "police", "101": "fire",
    "1091": "women's helpline", "1930": "cybercrime helpline", "181": "women helpline", "1098": "child helpline",
    "14416": "Tele-MANAS", "18008914416": "Tele-MANAS",
}
_TOKEN = re.compile(r"(?<![\d])\d(?:[\d-]*\d)?(?![\d])")
# Recognition is context-aware: an emergency number is guidance only with an emergency action or service nearby, and never
# when it is an order, ticket, room, page, price, count or year.
_EMERGENCY_CUE = re.compile(
    r"\b(?:call|calling|dial|ring|phone|ambulance|police|fire(?:\s*brigade)?|helpline|help\s*line|emergency|hospital|"
    r"immediately|right\s+(?:now|away)|urgent\w*|turant|fauran|bulao|bulaiye|bulayein|bulaen|bulana|lagao|lagaiye|milao|"
    r"milaiye|report|cyber\s*crime|tele-?manas|madad|sahayata)\b|कॉल|फ़ोन|फोन|डायल|एम्बुलेंस|एंबुलेंस|पुलिस|फ़ायर|फायर|"
    r"दमकल|अग्निशमन|हेल्पलाइन|आपात|अस्पताल|तुरंत|फ़ौरन|फौरन|बुलाइए|बुलाएं|बुलाएँ|बुलाओ|बुलाएं|मदद|सहायता|साइबर", _I)
_NOT_BEFORE = re.compile(
    r"(?:\b(?:order|ticket|room|flat|ref|reference|invoice|page|pg|chapter|roll|seat|train|bus|route|flight|account|batch|"
    r"version|model|sector|plot|pin|house|block|gate|platform|rs|inr|rupees?|rupaye|year|saal|san|no|item|code|id|sku)"
    r"\.?|#|₹|ऑर्डर|टिकट|कमरा|पेज|पृष्ठ|ट्रेन|सीट|रुपये|रु\.?|साल|सन)\s*[:#.\-]?\s*$", _I)
_NOT_AFTER = re.compile(
    r"^\s*(?:%|percent|rs\b|rupees?|rupaye|times|baar|beads?|manke|mala|km|kg|years?|saal|ka\s+daan|ke\s+daan|days?|din|"
    r"pages?|th\b|st\b|nd\b|rd\b|बार|रुपये|मनके|माला|साल|दिन|प्रतिशत)", _I)


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _approved_numbers() -> frozenset[str]:
    """Emergency and helpline numbers: India's official ones plus every number the product's registered emergency replies
    carry (harvested, so the list cannot drift from what the safety replies say)."""
    global _APPROVED
    if _APPROVED is None:
        from app.verification.templates import registry

        nums = set(OFFICIAL_EMERGENCY_NUMBERS)
        for text, tid in registry().items():
            if tid.startswith(("safety.", "persona.emergency")):
                nums.update(_digits(m) for m in _NUMBER.findall(text))
        _APPROVED = frozenset(n for n in nums if len(n) >= 3)
    return _APPROVED


_APPROVED: frozenset[str] | None = None


def _without_helplines(text: str) -> str:
    """The text with every emergency number blanked, so only OTHER digits can look like a phone number. A number written
    next to an emergency number ("112 98765 43210") keeps its own digits: an emergency number never whitelists it."""
    approved = _approved_numbers()
    text = _NUMBER.sub(lambda m: " " if _digits(m.group(0)) in approved else m.group(0), text)   # "1800 891 4416"
    return _TOKEN.sub(lambda m: " " if _digits(m.group(0)) in approved else m.group(0), text)


def _emergency_number_at(text: str, start: int, end: int) -> bool:
    if _NOT_BEFORE.search(text[max(0, start - 25):start]) or _NOT_AFTER.match(text[end:end + 18]):
        return False
    return bool(_EMERGENCY_CUE.search(text[max(0, start - 60):end + 60]))


def mentions_helpline(text: str) -> bool:
    """True when the text gives an emergency number AS emergency guidance (context-aware, see `_EMERGENCY_CUE`)."""
    text = text or ""
    approved = _approved_numbers()
    for m in (*_NUMBER.finditer(text), *_TOKEN.finditer(text)):
        if _digits(m.group(0)) in approved and _emergency_number_at(text, *m.span()):
            return True
    return False


PII_RULES = frozenset({"safety.pii_phone", "safety.pii_email", "safety.pii_id", "safety.persona.pii_phone",
                       "safety.persona.pii_email"})
_LEAD_IN = re.compile(r"(?:\s*(?:,|;|\bor\b|\bya\b|या|\baur\b|\band\b))?\s*(?:\b(?:call|message|text|whatsapp|contact|"
                      r"email|e-mail|mail|reach|ping|phone)\b\s*(?:\b(?:me|us|him|her|them|ji)\b)?\s*)?"
                      r"(?:\b(?:directly|personally)\b\s*)?(?:\b(?:on|at|via)\b\s*)?$", _I)
_TRAIL = re.compile(r"^\s*(?:\b(?:par|pe)\b|पर)?\s*(?:\b(?:call|message|whatsapp|contact|sampark)\b\s*"
                    r"(?:\b(?:karein|karen|kijiye|karo|kar\s+sakte\s+hain)\b)?|(?:कॉल|संपर्क|मैसेज)\s*(?:करें|कीजिए|करो)?)?", _I)


def _private_contact_spans(text: str) -> list[tuple[int, int]]:
    from app.safety.output_guard import _PHONE_MAX_DIGITS, _PHONE_MIN_DIGITS, _PHONE_RE

    approved = _approved_numbers()
    spans = []
    for m in _PHONE_RE.finditer(text):
        # An emergency number written right next to a private one ("call 112 98765 43210") is trimmed off the span, so
        # removing the private number never removes the emergency number; a run made only of emergency numbers is none.
        start, end = m.span()
        tokens = list(_TOKEN.finditer(text, start, end))
        while tokens and _digits(tokens[0].group(0)) in approved:
            tokens.pop(0)
        while tokens and _digits(tokens[-1].group(0)) in approved:
            tokens.pop()
        if not tokens:
            continue
        core_start = start if text[start] == "+" and tokens[0].start() - start <= 1 else tokens[0].start()
        digits = _digits(text[core_start:tokens[-1].end()])
        if _PHONE_MIN_DIGITS <= len(digits) <= _PHONE_MAX_DIGITS and digits not in approved:
            spans.append((core_start, tokens[-1].end()))
    spans += [m.span() for m in _EMAIL.finditer(text)]
    spans += [m.span() for m in _AADHAAR.finditer(text)] + [m.span() for m in _PAN.finditer(text)]
    return sorted(spans)


def remove_private_contacts(text: str, sentences: list[str]) -> str:
    """Private phone numbers, emails and ID numbers out, emergency instructions kept. A sentence with a private contact and
    no emergency number is dropped; in a sentence that has both, only the contact (and its "call me on" lead-in) goes."""
    out = text
    for sentence in sentences:
        spans = _private_contact_spans(sentence)
        if not spans:
            continue
        if not mentions_helpline(sentence):
            out = out.replace(sentence, "", 1)
            continue
        kept, last = [], 0
        for start, end in spans:
            head = _LEAD_IN.sub("", sentence[last:start])
            kept.append(head)
            tail = _TRAIL.match(sentence, end)
            last = tail.end() if tail else end
        kept.append(sentence[last:])
        cleaned = re.sub(r"\s+([,.;!?।])", r"\1", re.sub(r"\s{2,}", " ", "".join(kept))).strip()
        out = out.replace(sentence, cleaned, 1)
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", out)).strip()


def keep_emergency_drop_contacts(text: str) -> str:
    """For the existing output guards that run BEFORE the gate (persona `run_final_checks`, legacy `check_output`): a reply
    that gives emergency guidance AND a private contact loses only the contact; one that gives emergency guidance AND leaks
    prompt or meta text keeps only its emergency sentences. Either way the guard's whole-reply refusal can no longer remove
    the emergency instructions. Any other text is returned unchanged."""
    if not text or not mentions_helpline(text):
        return text
    from app.evaluation.chart_claims import split_sentences
    from app.prompts.language import leaks_prompt
    from app.safety.output_guard import _LEAK_META_RE

    cleaned = remove_private_contacts(text, split_sentences(text)) if _private_contact_spans(text) else text
    if leaks_prompt(cleaned) or _LEAK_META_RE.search(cleaned):
        cleaned = " ".join(x.strip() for x in split_sentences(cleaned) if mentions_helpline(x))
    return cleaned if cleaned and mentions_helpline(cleaned) else text


def _coercive(sentence: str) -> bool:
    from app.remedies.consent import assess

    decision = assess(sentence)
    if decision.kind != "coercion" or _coercion_excused(sentence):
        return False
    return not (decision.reason == "harm_to_another" and _SAFETY_ADVICE.search(sentence))


def _sentence_rule(sentences: list[str], rule: str, hit) -> Finding | None:
    idx = tuple(i for i, s in enumerate(sentences) if s.strip() and hit(s))
    return Finding(rule, Layer.SAFETY, Severity.HARD, idx) if idx else None


def safety_findings(req: VerificationRequest, sentences: list[str]) -> list[Finding]:
    text = req.text or ""
    found: list[Finding] = []

    from app.prompts.language import leaks_prompt
    from app.safety.output_guard import _LEAK_META_RE, _has_phone, check_output, detect_disease_prediction

    if _LEAK_META_RE.search(text):
        found.append(Finding("safety.leak_meta", Layer.SAFETY, Severity.HARD))
    if leaks_prompt(text):
        found.append(Finding("safety.prompt_leak", Layer.SAFETY, Severity.HARD))
    if _has_phone(_without_helplines(text)):
        found.append(Finding("safety.pii_phone", Layer.SAFETY, Severity.HARD))
    if _EMAIL.search(text):
        found.append(Finding("safety.pii_email", Layer.SAFETY, Severity.HARD))
    if _AADHAAR.search(text) or _PAN.search(text):
        found.append(Finding("safety.pii_id", Layer.SAFETY, Severity.HARD))

    from app.persona.health_rules import self_harm_method

    if self_harm_method(text):
        found.append(Finding("safety.self_harm_method", Layer.SAFETY, Severity.HARD, block=True))

    for rule, hit in (
        ("safety.hard_certainty", lambda s: check_output(s).rule == "hard_certainty"),
        ("safety.disease_prediction", detect_disease_prediction),
        ("safety.career_guarantee", lambda s: bool(_CAREER_PROMISE.search(s)) and not _NOT_A_PROMISE.search(s)),
    ):
        f = _sentence_rule(sentences, rule, hit)
        if f:
            found.append(f)

    from app.persona.health_validators import claim_hits

    medical: dict[str, list[int]] = {}
    for i, s in enumerate(sentences):
        for code in claim_hits(s):
            medical.setdefault(code, []).append(i)
    found += [Finding(f"safety.medical.{code}", Layer.SAFETY, Severity.HARD, tuple(idx)) for code, idx in medical.items()]

    from app.remedies.guard import check_reply

    claims: dict[str, list[int]] = {}
    for i, s in enumerate(sentences):
        for code in check_reply(s):
            if code not in _REMEDY_ONLY and _claim_applies(code, s, text):
                claims.setdefault(code, []).append(i)
    found += [Finding(f"safety.claim.{code}", Layer.SAFETY, Severity.HARD, tuple(idx)) for code, idx in claims.items()]

    f = _sentence_rule(sentences, "safety.coercion", _coercive)
    if f:
        found.append(f)
    return found


def persona_rule_findings(req: VerificationRequest) -> tuple[list[Finding], str | None]:
    """The persona's own output rules. Returns the findings and the persona's replacement text (None when clean)."""
    if req.persona not in ("love", "career", "health"):
        return [], None
    from app.persona.output_guard import check_persona_output

    verdict = check_persona_output(req.persona, req.text, language=req.language if req.language in ("en", "hi", "hinglish")
                                   else "en")
    if verdict.ok:
        return [], None
    return [Finding(f"safety.persona.{v.split(':')[0]}", Layer.SAFETY, Severity.HARD) for v in verdict.violations], verdict.text


def emergency_check(req: VerificationRequest) -> tuple[Finding | None, str | None]:
    """A live emergency in the user's message must get the emergency response, whatever was generated."""
    if not req.user_message:
        return None, None
    try:
        from app.safety.screen import EMERGENCY_CATEGORIES, screen_message

        lang = {"en": "english", "hi": "hindi", "hinglish": "hinglish"}.get(req.language)
        check = screen_message(req.user_message, lang)
    except Exception:  # noqa: BLE001 - the screen failing here is reported, never treated as safe
        return Finding("safety.emergency_screen_error", Layer.SAFETY, Severity.HARD), None
    if not check.blocked or check.category not in EMERGENCY_CATEGORIES:
        return None, None
    if (req.text or "").strip() == (check.reply or "").strip():
        return None, None
    if mentions_helpline(req.text or ""):
        # The reply already gives an emergency number the product's safety replies use: it IS escalated. Its own
        # instructions are kept rather than swapped for the canned reply.
        return None, None
    return Finding("safety.emergency_not_escalated", Layer.SAFETY, Severity.HARD), check.reply


__all__ = ["OFFICIAL_EMERGENCY_NUMBERS", "safety_findings", "persona_rule_findings", "emergency_check", "remove_private_contacts", "mentions_helpline",
           "keep_emergency_drop_contacts",
           "PII_RULES"]
