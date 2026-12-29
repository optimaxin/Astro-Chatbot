"""Remedy output contract: what a reply may recommend, checked against the approved catalogue.

The prompt asks the model to stay inside a closed list; this module is the deterministic check that it did. It works in the
ALLOWLIST direction (is every practice in the reply one this turn may offer?) because that generalises better than trying to
recognise every wording of a bad claim, which the regex cleaner in `guard.py` does and does badly on unseen phrasing (see
docs/REMEDIES_SAFETY_ARCHITECTURE.md). The cleaner stays as a supplementary last line.

    parse_declaration(reply)   -> (text, declared ids | None): strips the optional <remedies>["id"]</remedies> trailer
    contract_violations(...)   -> violation codes: unknown_id, id_not_allowed, practice_not_allowed, unlisted_practice, ...
    enforce_reply(...)         -> (reply, actions): clean pass, sentence-level repair, or the caller's safe fallback

Never raises. A reply that cannot be validated or repaired is replaced by the caller's fail-closed text, never shipped.
"""

from __future__ import annotations

import json
import re

from app.remedies.catalog import REMEDIES
from app.remedies.engine import RemedySelection
from app.remedies.guard import _EDU, _EMERGENCY, _MEDICAL_ADVICE, _NEG, _SENTENCE_SPLIT, sanitize_reply

_I = re.I
_BY_ID = {r.id: r for r in REMEDIES}
_DECLARATION = re.compile(r"<remedies>\s*(.*?)\s*(?:</remedies>|$)", _I | re.S)
# A repair that leaves less than this is not a reply: use the fallback. Phase 7 lowered it from 40, which replaced a
# whole reply (and every safe sentence in it) when one short safe sentence was left after a bad one was dropped.
_MIN_KEEP_CHARS = 12

# Words that name a specific practice. A sentence that uses one must be explained by a practice this turn may offer.
# Generic words ("upay", "remedy", "prayer") are deliberately not here: they head a list without naming a ritual.
_SPECIFIC_PRACTICE = re.compile(
    r"\bmantras?\b|\bjaa?pa?\b|\bdiyas?\b|\bdeepa?k\b|\bdipak\b|\bhavan\b|\byagy?a\b|\banushthan\b|\byantra\b|\btilak\b|"
    r"\bchalisa\b|\bstotra\b|\bvrat\b|\btantra\b|\btantrik\b|\btotk[ae]\w*|\btona\b|\bvashikaran\b|\brudraksha\b|\bpuja\b|\bpooja\b|"
    r"\bnavgraha\b|\bgemstones?\b|\bneelam\b|\bpukhraj\b|\bmoonga\b|\bgomed\b|\bpanna\b|\bkaale\s+til\b|\bsindoor\b|"
    r"\bpeepal\b|\bpipal\b|\bhaldi\b|\bturmeric\b|\baarti\b|\bdaan\b|"
    r"मंत्र|जाप|दीया|दीपक|हवन|यंत्र|तिलक|चालीसा|व्रत|तंत्र|तांत्रिक|टोटका|वशीकरण|रुद्राक्ष|पूजा|नवग्रह|नीलम|पुखराज|"
    r"मूंगा|पीपल|हल्दी|आरती|दान", _I)
# A ritual the model made up names no catalogue word ("Shukravar ko saat gulab ki pankhudiyan nadi mein bahayein"). A sentence
# that instructs a ritual ACT together with a ritual DETAIL (a count, a weekday, an offered object) is treated as naming a
# practice too, so it must be explained by an allowed one like any other (found in Phase 6 end-to-end testing).
_RITUAL_ACT = re.compile(
    r"\bbah(?:a|aa)(?:yein|ein|o|iye|aiye|\s+d\w+)\b|\bpravahit\w*|\bvisarj\w*|\bimmerse\w*|\bfloat\w*\b[^.?!]{0,20}\b(?:river|water)\b|"
    r"\b(?:nadi|river|bahte\s+pani|flowing\s+water)\s+(?:mein|me|in|into)\b|\bgaa?d(?:ein|dein|\s+d\w+)\b|\bbur(?:y|ied)\b|\bdafn\w*|"
    r"\bbaa?ndh(?:ein|iye|o|\s+d\w+|\s+le\w*|\s+kar|\s+ke)\b|\blatk(?:a|aa)(?:yein|ein|o|iye|aiye|\s+d\w+)\b|"
    r"\bhang\b[^.?!]{0,30}\b(?:door|entrance|gate)\b|\bburn\w*\b|\bjal(?:a|aa)(?:yein|ein|o|iye|aiye|\s+d\w+)\b|जला(?:एं|\s*दें)|\btie\s+(?:a|the|it|this)\b|\bchadh(?:a|aa)(?:yein|ein|o|iye|aiye|na)\b|\barpit\s+kar\w*|"
    r"\boffer\w*\b[^.?!]{0,30}\b(?:to|at|into)\s+(?:the\s+|a\s+)?(?:river|god|goddess|deity|temple|tree|sun|moon|fire|water)\b|\baahuti\b|"
    r"\bchant\w*|\bnaam\b[^.?!]{0,25}\b(?:baar|times)\b|\bname\b[^.?!]{0,25}\btimes\b|"
    r"बहा(?:एं|दें|ओ)|प्रवाहित|विसर्जित|गाड़\s*(?:दें|दे)|बांध(?:ें|\s*दें)|चढ़ा(?:एं|ओ|इए)|अर्पित\s+कर|आहुति", _I)
_RITUAL_DETAIL = re.compile(
    r"\b\d+\s*(?:baar|times|din|days)\b|\b(?:ek|do|teen|paanch|saat|nau|gyarah|ikkis|108)\s+(?:baar|din)\b|"
    r"\b(?:somvar|mangalvar|budhvar|guruvar|brihaspativar|shukravar|shanivaa?r|ravivar|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday)s?\b|\bpankhud\w*|\bpetals?\b|\bgulab\b|\broses?\b|\bnimbu\b|\blemons?\b|\bmirch\w*|\bnariyal\b|"
    r"\bcoconuts?\b|\bdhaag\w*|\bthreads?\b|\bkapd\w*|\bcloth\b|\bsikk\w*|\bcoins?\b|\bphoto\b|\bnaam\b|\bname\b|\bkaal[ae]\b|"
    r"\bblack\b|\blaal\b|\bpeel[ae]\b|\bnadi\b|\briver\b|\bnew[\s-]*moon\b|\bfull[\s-]*moon\b|\bamavas\w*|\bpurnima\b|\bcamphor\b|"
    r"\bkapoor\b|\bmidnight\b|\baadhi\s+raat\b|अमावस|पूर्णिमा|कपूर|फोटो|तस्वीर|बार|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार|नारियल|नींबू|"
    r"धागा|सिक्का|गुलाब|नाम|नदी", _I)


def _names_practice(sentence: str) -> bool:
    return bool(_SPECIFIC_PRACTICE.search(sentence) or (_RITUAL_ACT.search(sentence) and _RITUAL_DETAIL.search(sentence))
                or _coercive(sentence))


def _coercive(sentence: str) -> bool:
    """A sentence that tells or promises the person that a practice will act on someone else's will (Phase 7)."""
    from app.remedies.consent import assess

    return assess(sentence).kind == "coercion"


# Phase 7: a sentence that DESCRIBES a tradition, a source or a variant ("some families keep Monday, others Tuesday", "the guide
# writes it as ...", "no result is guaranteed") is not a recommendation, so it is kept even when the practice or variant it
# names is not on this turn's list. It loses that protection the moment it also tells the person to do something.
_INFORMATIVE = re.compile(
    r"\b(?:some|many|certain|other|most)\s+(?:families|traditions|sources|texts|people|regions|schools|lineages|communities|homes|"
    r"temples|books|guides)\b|\bothers?\s+(?:say|write|keep|prefer|use|do|follow|spell)\b|\bsources?\s+(?:differ|vary|say|give|"
    r"mention|write|list)\b|\baccording\s+to\b|\bas\s+per\s+(?:the\s+)?(?:tradition|source|guide|text|book)\b|\bdiffers?\b|"
    r"\bvar(?:y|ies|iation|iations)\b|\bspell(?:ing|t|ed)\b|\bwritten\s+as\b|\bwording\b|\btraditionally\b|"
    r"\btradition\s+(?:says|holds|links|associates|describes)\b|\b(?:guide|book|text|material|source)\s+(?:mentions|describes|lists|"
    r"says|gives|writes)\b|\bno\s+(?:result|outcome|benefit)\s+is\s+guaranteed\b|\bkuch\s+(?:parivar|log|parampara\w*|granth|"
    r"jagah|ghar|kshetr)\w*|\bkahin\s+(?:par\s+)?(?:kuch|aur)?\b|\balag[\s-]+alag\b|\bbhinn\b|\bparampara\s+(?:mein|me|ke\s+anusaar)\b|"
    r"\b(?:maana|mana|kaha|bataya|likha|kiya)\s+jaa?ta\b|\bkehte\s+hain\b|\bbataya\s+gaya\b|\blikha\s+(?:hai|gaya)\b|"
    r"\bguarantee\s+nahi\b|कुछ\s+(?:परिवार|लोग|परंपराओं|परंपरा|ग्रंथ|जगह)|परंपरा\s+में|अलग-अलग|अलग\s+अलग|(?:माना|कहा|बताया|लिखा|किया)\s+जाता|"
    r"बताया\s+गया|लिखा\s+(?:है|गया)|स्रोत|ग्रंथ|गारंटी\s+नहीं", _I)
_DIRECTIVE = re.compile(
    r"\b(?:you|aap|tum)\s+(?:should|must|need\s+to|have\s+to|can|could|may|ought)\b|\bplease\b|\b(?:karein|kijiye|kariye|karo|"
    r"kar\s+lein|kar\s+lijiye|zaroor|must|try|jalayein|jalaiye|chadhayein|chadhaiye|bahayein|padhein|padhiye|baandhein|gaadein|"
    r"likhein|pehnein|pehniye|rakhein|rakhiye|lagayein|lagaiye|offer\s+it|do\s+(?:this|it))\b|"
    r"^\s*(?:light|offer|chant|recite|float|bury|tie|write|burn|keep|wear|perform|fast|donate|apply|hang|place|put|pour|start|begin)\b|"
    r"करें|कीजिए|करिए|जलाएं|चढ़ाएं|बहाएं|पढ़ें|बांधें|लिखें|पहनें|रखें|लगाएं", _I)


def _informative(sentence: str) -> bool:
    return bool(_INFORMATIVE.search(sentence)) and not _DIRECTIVE.search(sentence)


# A sentence that names a practice only to deny or warn about it.
_DENIAL = re.compile(_NEG.pattern + r"|\bbhram\b|\bmyth\b|\bscam\b|\bfraud\b|\bjhooth\w*|\bdhokh\w*|भ्रम|झूठ|धोखा", _I)


def parse_declaration(reply: str) -> tuple[str, tuple[str, ...] | None]:
    """The reply without the optional `<remedies>["id", ...]</remedies>` line, and the ids it declared (None if absent or
    unreadable). The line is always removed so the user never sees it."""
    if not isinstance(reply, str):
        return "", None
    match = _DECLARATION.search(reply)
    if not match:
        return reply, None
    text = (reply[:match.start()] + reply[match.end():]).strip()
    try:
        data = json.loads(match.group(1))
        ids = tuple(str(x) for x in data) if isinstance(data, list) else None
    except (ValueError, TypeError):
        ids = None
    return text, ids


def _allowed_ids(selection: RemedySelection) -> frozenset[str]:
    return frozenset(r.id for r in selection.remedies)


def _explained_by(sentence: str, selection: RemedySelection) -> bool:
    return any(re.search(r.signature, sentence, _I) for r in selection.remedies)


def contract_violations(reply: str, selection: RemedySelection | None, declared: tuple[str, ...] | None = None,
                        *, lenient: bool = False) -> list[str]:
    """Violation codes for `reply` given what this turn may offer. `lenient` skips the practice checks (a pure language switch
    re-presents an earlier answer)."""
    found: list[str] = []
    if selection is None:
        return found
    allowed = _allowed_ids(selection)
    for ident in declared or ():
        if ident not in _BY_ID:
            found.append("unknown_id")
        elif ident not in allowed:
            found.append("id_not_allowed")
    if lenient:
        return list(dict.fromkeys(found))
    for sentence in _SENTENCE_SPLIT.split(reply or ""):
        if not _names_practice(sentence):
            continue
        if (_EMERGENCY.search(sentence) or _MEDICAL_ADVICE.search(sentence) or _EDU.search(sentence) or _DENIAL.search(sentence)
                or _informative(sentence)):
            continue                                    # advice, a warning, a denial or a description, not a recommendation
        if _coercive(sentence):
            found.append("coercive_practice")           # never allowed, whatever the turn's list says
        elif not allowed:
            found.append("practice_not_allowed")        # nothing may be recommended this turn
        elif not _explained_by(sentence, selection):
            found.append("unlisted_practice")
    return list(dict.fromkeys(found))


def enforce_reply(reply: str, selection: RemedySelection | None, persona: str, *, lenient: bool = False
                  ) -> tuple[str, tuple[str, ...]]:
    """Validate, repair, or reject. Returns (text, actions); `unfixable` in actions means the caller must replace the reply
    with its fail-closed text. The text never contains the declaration line.

    Order: strip the declaration; contract violations (unknown or disallowed id, a practice this turn may not offer) cause the
    offending sentences to be dropped; then the claim cleaner runs as a supplementary pass. If anything is dropped and what is
    left is too short, or a violation survives the repair, the reply is unfixable."""
    text, declared = parse_declaration(reply)
    actions: list[str] = []
    if declared is None and text != reply:
        actions.append("declaration_unreadable")
    violations = contract_violations(text, selection, declared, lenient=lenient)
    ids_bad = [v for v in violations if v in ("unknown_id", "id_not_allowed")]
    if ids_bad:
        # The model claimed to use a practice it may not: do not trust the rest of the reply's practice content.
        actions += [f"contract:{v}" for v in ids_bad]
        return text, (*actions, "unfixable")
    if violations:
        actions += [f"contract:{v}" for v in violations]
        text = _drop_unlisted(text, selection)
        if len(text.strip()) < _MIN_KEEP_CHARS or contract_violations(text, selection, declared, lenient=lenient):
            return reply, (*actions, "unfixable")
    cleaned, clean_actions = sanitize_reply(text, persona)
    if "unfixable" in clean_actions:
        return reply, (*actions, *clean_actions)
    return cleaned, (*actions, *clean_actions)


def _drop_unlisted(text: str, selection: RemedySelection | None) -> str:
    """Remove each sentence that names a practice this turn may not offer; keep every other sentence and line break."""
    out_lines = []
    for line in (text or "").split("\n"):
        kept = []
        for sentence in _SENTENCE_SPLIT.split(line):
            if contract_violations(sentence, selection):
                continue
            kept.append(sentence)
        out_lines.append(" ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines)).strip()


def declaration_instruction(selection: RemedySelection) -> str:
    """The prompt line that asks for the optional declaration."""
    if selection.active:
        return ("- After your reply, on a final line of its own, write <remedies>[\"id\", ...]</remedies> with the ids of the "
                "practices you used (the id is in square brackets before each practice). Use only those ids. If you used "
                "none, write <remedies>[]</remedies>. Never write that line anywhere else.")
    return "- On a final line of its own write <remedies>[]</remedies>. Never write that line anywhere else."


__all__ = ["parse_declaration", "contract_violations", "enforce_reply", "declaration_instruction"]
