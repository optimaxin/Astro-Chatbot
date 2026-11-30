"""One chart-derived stance per decision question, the same in every language.

Found 2026-11-29 in a manual review of 24 live replies: "Should I switch jobs?" was answered "stay" in English and
Hindi but "lean towards a change" in Hinglish, for the same chart. The model re-derived the verdict from the placements
on each call. Here the verdict is derived ONCE, deterministically, from the immutable chart facts
(`app.kundli.chart_rules.decision_stance`), and handed to the model as a fixed input on the current question, in
English, whatever language the user writes in. The model words it; it does not re-decide it.

The stance rules are project policy (see chart_rules): conventional readings that need an astrologer's sign-off, not
claims that astrology predicts anything. A question that matches no topic gets no note.
"""

from __future__ import annotations

import re
from typing import Any

from app.kundli.chart_facts import build_chart_facts
from app.kundli.chart_rules import Stance, decision_stance

_JOB_CHANGE = re.compile(
    r"\b(?:switch|switching|change|changing|leave|leaving|quit|quitting)\b[^.?!]{0,25}\b(?:jobs?|company|employer)\b|"
    r"\bjob\s+(?:change|switch|badal\w*|chhod\w*)|\bnaukri\s+(?:badal\w*|change|chhod\w*)|"
    r"(?:नौकरी|जॉब)\s+(?:बदल|छोड़|चेंज)|(?:नौकरी|जॉब)\s+बदलनी", re.I)
_OWN_BUSINESS = re.compile(
    r"\b(?:own|start(?:ing)?)\b[^.?!]{0,20}\bbusiness\b|\bapna\s+(?:business|vyapar|vyavsay)\b|\bbusiness\s+(?:chalega|karna|shuru)|"
    r"अपना\s+(?:व्यवसाय|बिज़नेस|बिजनेस|व्यापार)|(?:व्यवसाय|बिजनेस|बिज़नेस)\s+चलेगा", re.I)
_FOREIGN = re.compile(r"\b(?:abroad|overseas|videsh|vidhesh|pardes)\b|विदेश|परदेस", re.I)


def topic_of(question: str | None) -> str | None:
    q = question or ""
    if _JOB_CHANGE.search(q):
        return "job_change"
    if _OWN_BUSINESS.search(q):
        return "own_business"
    if _FOREIGN.search(q):
        return "foreign"
    return None


def render(stance: Stance) -> str:
    return (f"[Chart stance for this question (the same in every language): {stance.lean.replace('_', ' ')}. "
            f"Chart basis: {stance.basis}. {stance.advice} Name the chart factor as your reason, in your own words; "
            "do not contradict this stance and do not add a different verdict.]")


def stance_note(question: str | None, kundli: Any) -> str:
    topic = topic_of(question)
    if topic is None or kundli is None or not getattr(kundli, "available", False):
        return ""
    stance = decision_stance(topic, build_chart_facts(kundli))
    return render(stance) if stance else ""


__all__ = ["topic_of", "stance_note", "render"]
