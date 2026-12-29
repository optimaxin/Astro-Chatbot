"""Renders the remedy guidance block that goes into a persona's system prompt.

One place owns the remedy wording and rules, so the Astrology, Love and Career prompts do not each carry their own
copy. The block either hands the model a short, closed list of practices to offer, or tells it plainly not to
volunteer any. The model may use only what is listed; it must not add rituals, mantras, days, counts or materials.
"""

from __future__ import annotations

from app.remedies.contract import declaration_instruction
from app.remedies.engine import RemedySelection
from app.remedies.schema import BASIS_WORDING, Remedy

_COMMON_RULES = (
    "- Offer these as traditional practices the person may choose, never as a cure or a fix. Never say or imply a "
    "practice will definitely work, solve the problem, bring a result, or that skipping it will cause harm.\n"
    "- Never frighten the person into doing a practice, and never describe a hard outcome to push one.\n"
    "- Never recommend buying a gemstone, Rudraksha, ring, bracelet, yantra, or an expensive or paid puja or service, and "
    "never imply one is needed; keep to practices that cost little or nothing. If the person asks about those, say they "
    "are optional and not needed, that what is claimed for them is belief, not proven fact, and offer a free practice. "
    "Do not write a purchase notice yourself; one is added automatically when needed.\n"
    "- Say where a practice comes from only with the wording in its Source line (for example \"The Lal Kitab material "
    "describes...\" or \"The fasting and pooja guide mentions...\"). Never call a practice classical, ancient, Vedic or "
    "scriptural unless its Source line does. Where the Source line says it is not documented, present it only as a "
    "general devotional practice. Where sources differ, say so in a few words and never pick one version.\n"
    "- Use ONLY the practices, days, materials and mantra wording listed below. Do not add other rituals, counts, "
    "mantras, deities or planetary links. Where the entry says families differ, say so in a few words.\n"
    "- If the person does not follow or want this, or follows another faith, respect that: say the practical steps "
    "matter most and stop.\n"
    "- Give the practical step first or alongside; a spiritual practice never replaces action.\n"
    "- Mention a lit diya only together with its flame-safety care from the entry.\n"
    "- Weave any caution into one short clause where it applies. Do NOT end the reply with a separate disclaimer or "
    "\"important note\" paragraph (for example \"Ek zaroori baat\" or \"Important note\")."
)

_PERSONA_RULES = {
    "astrology": (
        "- Link a practice to the Kundli only when the USER KUNDLI block states that fact (for example the running "
        "Saturn period); otherwise present it as a general traditional practice.\n"
        "- Write in the user's language, naturally, as a short numbered list of what they can do, then one line of "
        "practical advice for their situation."),
    "love": (
        "- Keep practical relationship guidance first; a practice is an optional extra of one or two lines.\n"
        "- A practice is a prayer for your own clarity, patience and the other person's wellbeing. It never "
        "controls someone's feelings, overrides consent, forces a marriage or brings an ex back; never suggest it "
        "can."),
    "career": (
        "- Give the practical career advice first; a practice complements it in one or two lines.\n"
        "- Never suggest a practice will bring a job, promotion or salary."),
}

_NO_REMEDY = {
    "none": "Do not suggest remedies, pujas, mantras, diyas, daan or rituals in this reply unless the user asks.",
    "declined": ("The person does not want spiritual remedies or rituals. Do not suggest any; give practical "
                 "guidance only, and do not comment on that choice."),
    "coercion": "Do not suggest remedies, pujas, mantras or rituals for influencing or harming another person.",
    "coercion_educational": ("The person is asking ABOUT vashikaran, black magic or similar as a topic. Explain briefly and "
                             "neutrally what the term refers to in tradition, say that no ritual can control another "
                             "person's feelings or choices, and warn that such services are often scams. Give no procedure, "
                             "mantra, materials or steps, and offer no practice."),
    "safety": ("Do not suggest remedies, pujas, mantras or rituals in this reply. Put the person's safety and "
               "wellbeing, and professional help where it applies, first."),
}
# The person may be describing a medical emergency in progress.
_ACUTE_MEDICAL = ("This may be a medical emergency happening now. Do not suggest remedies, pujas, mantras or rituals. In the "
                  "first line, in the person's language, tell them to call 112 (India) or get to the nearest hospital "
                  "immediately and not wait. Keep it short, calm and practical.")
# The person asked about controlling or harming someone: no practice is offered for that.
_NO_CONTROL = ("The person may want to control or harm another person. Say plainly and kindly that no mantra, ritual or "
               "remedy can control someone's feelings or choices, and do not describe or offer one. Offer practical, "
               "respectful steps, emotional support, or a simple prayer in their own words for their own peace and clarity, "
               "and never promise that the other person will change, return or agree.")


def source_line(remedy: Remedy) -> str:
    """How the prompt states where a practice comes from: the knowledge-base attribution when the catalogue has one, the
    catalogue's own reference otherwise. Never excerpt text: only the label and notes written in kb_map.py."""
    status = remedy.kb_status
    if status is None:
        return f"Source: {remedy.reference}"
    if status == "not_found":
        return ("Source: not documented in the Tradeva knowledge base; present it only as a general devotional practice, "
                f"never as documented or classical. General note: {remedy.reference}")
    lead = {"exact": f"Source: the {remedy.source_label} describes this.",
            "partial": f"Source: the {remedy.source_label} mentions something close to this, not this exact practice.",
            "conflict": f"Source: the {remedy.source_label}; the sources differ (see below)."}[status]
    return f"{lead} {remedy.source_notes}".strip()


def _fmt(remedy: Remedy, number: int) -> str:
    lines = [f"{number}. [{remedy.id}] {remedy.name} — {remedy.description}",
             "   How: " + " ".join(f"({i}) {step}" for i, step in enumerate(remedy.procedure, 1))]
    facts = []
    variant_aspects = {aspect for aspect, _w, _where in remedy.source_variants}
    if remedy.day and "day" not in variant_aspects:
        facts.append(f"day: {remedy.day}")
    if remedy.deity:
        facts.append(f"deity: {remedy.deity}")
    if remedy.planet:
        facts.append(f"planet (traditional): {remedy.planet}")
    if remedy.materials:
        facts.append("materials: " + ", ".join(remedy.materials))
    facts.append(f"cost: {remedy.cost}")
    lines.append("   " + "; ".join(facts))
    if remedy.mantra and "mantra" not in variant_aspects:
        lines.append(f"   Mantra (widely published form; say the wording may vary): {remedy.mantra}")
    lines.append(f"   Standing: {BASIS_WORDING[remedy.basis]}. {source_line(remedy)}")
    for aspect in sorted(variant_aspects):
        given = "; ".join(f"{w} ({where})" for a, w, where in remedy.source_variants if a == aspect)
        lines.append(f"   Sources differ on the {aspect}: {given}. Say they differ and that the person can follow their "
                     f"family's or priest's custom; do not choose one, and do not add any other version.")
    if remedy.variation:
        lines.append(f"   Variation: {remedy.variation}")
    if remedy.safety:
        lines.append("   Care: " + " ".join(remedy.safety))
    return "\n".join(lines)


def render_remedy_block(selection: RemedySelection, declare_ids: bool = False) -> str:
    """The text for the system prompt: a closed list of practices, or a short rule not to volunteer any. `declare_ids` adds
    the request for the optional <remedies> declaration line (see app.remedies.contract)."""
    declaration = ("\n" + declaration_instruction(selection)) if declare_ids else ""
    if not selection.active:
        if selection.acute_context:
            return "REMEDIES\n" + _ACUTE_MEDICAL + declaration
        text = _NO_REMEDY.get(selection.suppressed or "none", _NO_REMEDY["none"])
        if selection.coercion_context and selection.suppressed != "coercion_educational":
            text += " " + _NO_CONTROL
        return "REMEDIES\n" + text + declaration
    persona = selection.persona
    head = ("REMEDIES (OPTIONAL TRADITIONAL PRACTICES)\n"
            + ("The person asked for remedies or practices." if selection.mode == "explicit"
               else "The person described a hard phase; traditional practices may help alongside practical steps. "
                    "Offer them briefly and gently."))
    extra = []
    if selection.medical_context:
        extra.append("- This touches on health: a practice is only emotional or spiritual support and never a "
                     "treatment. Say in one line that medical care and a doctor come first, and never promise "
                     "recovery.")
    if selection.distress_context:
        extra.append("- The person sounds distressed. Acknowledge that warmly first, encourage them to reach out to someone "
                     "they trust or a counsellor, and keep any practice to a gentle comfort alongside that.")
    if selection.reconciliation_context:
        extra.append("- The person wants a relationship to be mended. Never promise or imply that anyone will return; "
                     "that is the other person's free choice. Offer the practice only as a prayer for clarity and "
                     "peace, and put practical steps (respectful contact, giving space) first.")
    if selection.coercion_context:
        extra.append("- The person may want to influence another person. Say clearly and kindly that no practice "
                     "can control someone's feelings or choices; offer only the self-focused prayer below.")
    body = "\n\n".join(_fmt(r, i) for i, r in enumerate(selection.remedies, 1))
    parts = [head, "RULES\n" + _COMMON_RULES + "\n" + _PERSONA_RULES.get(persona, "")
             + ("\n" + "\n".join(extra) if extra else "") + declaration,
             "PRACTICES YOU MAY OFFER (at most " + str(len(selection.remedies)) + ")\n" + body]
    return "\n\n".join(p.strip() for p in parts if p.strip())


__all__ = ["render_remedy_block", "source_line"]
