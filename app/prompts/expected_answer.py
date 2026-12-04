"""The expected-answer contract: what a good answer to THIS question looks like.

Phase 1 (Direct Answer Intelligence). Composed entirely from signals the
pipeline already computes for other purposes — `answer_depth`'s direct-question
and fact-lookup detectors, and `builder`'s life-fact/beyond-chart detectors — so
this adds no new classification step and no additional LLM call. It never asks
for a specific prediction the chart cannot support: for every question type, an
honest, on-topic explanation of a limitation is explicitly a correct answer, not
a failure to answer.

Used to give the Quality Checker's `directness` check (app.prompts.roles.quality_checker)
a one-line, per-turn hint about what it is judging, within the same model call
the checker already makes — see app.nodes.quality_check.evaluate.
"""

from __future__ import annotations

from dataclasses import dataclass

QUESTION_TYPES = ("fact_lookup", "life_fact", "beyond_chart", "direct", "open")


@dataclass(frozen=True)
class ExpectedAnswer:
    question_type: str                  # one of QUESTION_TYPES
    expects_specific_answer: bool       # a specific fact/verdict is possible, not just a discussion
    allows_honest_limitation: bool = True   # always True: never forces a fabricated answer

    def to_dict(self) -> dict[str, object]:
        return {"question_type": self.question_type, "expects_specific_answer": self.expects_specific_answer,
                "allows_honest_limitation": self.allows_honest_limitation}


def describe(question: str | None, intent: str | None) -> ExpectedAnswer:
    """Pure. Reuses existing question detectors; classifies nothing new."""
    from app.prompts.answer_depth import classify_depth, is_direct_question, is_fact_lookup
    from app.prompts.builder import _BEYOND_CHART, _LIFE_FACT

    q = (question or "").strip()
    if _BEYOND_CHART.search(q):
        return ExpectedAnswer("beyond_chart", expects_specific_answer=False)
    if _LIFE_FACT.search(q):
        return ExpectedAnswer("life_fact", expects_specific_answer=False)
    depth = classify_depth(q, intent)
    if is_fact_lookup(depth, q):
        return ExpectedAnswer("fact_lookup", expects_specific_answer=True)
    if is_direct_question(q):
        return ExpectedAnswer("direct", expects_specific_answer=True)
    return ExpectedAnswer("open", expects_specific_answer=False)


# One sentence per question type: what counts as a GOOD answer here, stated so that an
# honest limitation is explicitly included as success, never only a specific fact or verdict.
_HINTS: dict[str, str] = {
    "fact_lookup": "the user asked for one specific verified chart fact — stating it plainly IS the direct answer.",
    "direct": "the user asked a short, direct question expecting a specific answer — give one if the chart "
              "supports it, or say plainly and briefly that it does not and why, instead of unrelated or "
              "generic content. An honest, specific limitation counts as a direct answer; a vague or unrelated "
              "substitute does not.",
    "life_fact": "the user asked a real-world fact a chart cannot confirm (e.g. whether a specific event has "
                 "already happened) — an honest statement of that, plus the relevant traditional indication, "
                 "IS the correct direct answer here, not a failure to answer.",
    "beyond_chart": "the user asked for something a Kundli does not calculate — an honest statement of that IS "
                    "the correct direct answer here, not a failure to answer.",
    "open": "the user asked an open or exploratory question — a relevant, chart-grounded discussion is "
            "appropriate here; it does not need to reduce to one specific fact.",
}


def hint_line(question: str | None, intent: str | None) -> str:
    """One line placed in the Quality Checker's input, naming what a good answer to
    THIS question looks like. Never used to force a specific prediction."""
    contract = describe(question, intent)
    return f"EXPECTED ANSWER FOR THIS QUESTION: {_HINTS[contract.question_type]}"


__all__ = ["ExpectedAnswer", "QUESTION_TYPES", "describe", "hint_line"]
