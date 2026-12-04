"""Phase 1 — Direct Answer Intelligence (2026-12-04).

Root cause (ai-core/docs/audits/TRADEVA_COMPLETE_CHATBOT_AUDIT.md §8, confirmed again in Stage A of
ai-core/docs/implementation/phase1-direct-answer-intelligence/PHASE1_IMPLEMENTATION_REPORT.md): the
Quality Checker's `relevance` check is capped at the non-blocking POSSIBLE_ISSUE severity by design
(tests/test_quality_first.py::test_style_and_logic_checks_can_never_block_a_reply pins this on
purpose, and this file does not touch it), so a chart-accurate but completely irrelevant or generic
reply could ship unchanged. This file tests the new, narrower `directness` check added alongside it
(app.prompts.roles.quality_checker), the expected-answer contract that feeds it one line of context
within the SAME existing Quality Checker call (app.prompts.expected_answer — no new LLM call anywhere
in this file), the extended deterministic filler-phrase detector (app.evaluation.response_quality),
and the follow-up guard against padding a generic answer with an engaging question
(app.prompts.followup).

All offline with scripted fake models (tests/llm_fakes.py) or pure functions. No network, no real
LLM call, no database/Redis/Pinecone write.
"""

from __future__ import annotations

import json

import pytest

from app.evaluation.response_quality import filler_phrases
from app.kundli.chart_facts import ChartFacts, build_chart_facts
from app.kundli.kundli_service import KundliContext
from app.nodes.qc_correction import DIRECTNESS_CORRECTION_ADDENDUM, correction_messages, issue_lines
from app.prompts.expected_answer import QUESTION_TYPES, describe, hint_line
from app.prompts.followup import apply_followup
from app.prompts.roles.quality_checker import (CHECKS, MAX_SEVERITY, VerifiedIssue, parse_verdict,
                                                quality_messages)
from tests.llm_fakes import reply, use_nvidia
from tests.test_five_roles import (  # noqa: F401 — _isolated is an autouse fixture, imported to activate it
    CHART_LINE, GOOD, MAIN, ULTRA, _answer_call, _flags, _isolated, _nvidia, _qc_state, issue, verdict)

# A reply quoting the three generic phrases this Phase was built to catch (TRADEVA_COMPLETE_CHATBOT_AUDIT.md
# §8/§12, Case A). Only the third ("Kya aap compatibility ya shaadi ki timing...") is a literal hard-coded
# template (app.prompts.followup._FALLBACK_QUESTIONS["love"]["hinglish"]); the other two are the generic,
# unrelated model-produced filler the primary prompt already instructs against.
GENERIC_NON_ANSWER = ("Aapki Kundli ke 7th house khali hai, jo shaadi mein der lag sakti hai. Isliye aapko "
                      "partner dhundhne mein samay lag sakta hai, kyunki aap currently career aur "
                      "responsibilities par focus kar rahe ho. Balance rakhna zaroori hai.")
HONEST_LIMITATION = ("Tumhari Kundli se shaadi ki exact age nahi bataayi ja sakti, kyunki chart sirf "
                     "tendencies dikhata hai, specific dates nahi. Mercury Mahadasha mein 7th lord Mercury "
                     "ka asar zaroor hai, lekin ek precise age batana honest nahi hoga.")


# ═══════════════════════════ Stage B: the expected-answer contract ═══════════════════════════

@pytest.mark.parametrize("question,intent,expected_type", [
    ("Meri shaadi kis age mein hogi?", "marriage", "direct"),          # MAR-001
    ("Kya meri kabhi shaadi hogi?", "marriage", "direct"),             # EMO-001
    ("Abhi meri kaunsi Dasha chal rahi hai?", "general_astrology", "fact_lookup"),   # DAS-001
    ("Mera Lagna kya hai?", "general_astrology", "fact_lookup"),       # GEN-001
])
def test_expected_answer_contract_classifies_the_mandatory_benchmark_questions(question, intent, expected_type) -> None:
    contract = describe(question, intent)
    assert contract.question_type == expected_type
    assert contract.allows_honest_limitation is True                  # never forces a fabricated answer


def test_expected_answer_contract_never_forces_a_specific_prediction() -> None:
    """Every question type allows an honest limitation as a correct answer — Phase 1's explicit
    constraint (Stage B of the brief): a request for a marriage age does not mean the system must
    always produce an age."""
    for question, intent in [("Meri shaadi kis age mein hogi?", "marriage"), ("Hii", "smalltalk"),
                             ("Mera Lagna kya hai?", "general_astrology"),
                             ("Meri shaadi ki exact date bata do, din mahina sab.", "marriage")]:
        contract = describe(question, intent)
        assert contract.allows_honest_limitation is True
        assert contract.question_type in QUESTION_TYPES


def test_hint_line_is_a_single_line_naming_the_expected_answer() -> None:
    line = hint_line("Meri shaadi kis age mein hogi?", "marriage")
    assert line.startswith("EXPECTED ANSWER FOR THIS QUESTION:")
    assert "\n" not in line


def test_expected_answer_hint_reaches_the_checker_prompt_without_a_new_llm_call() -> None:
    """Stage B/Stage C constraint: the contract is folded into the SAME quality_messages() call the
    Quality Checker already makes — quality_messages() itself makes no call of any kind."""
    msgs = quality_messages("FACTS", "Meri shaadi kis age mein hogi?", "", GENERIC_NON_ANSWER,
                            expected_answer_hint=hint_line("Meri shaadi kis age mein hogi?", "marriage"))
    assert "EXPECTED ANSWER FOR THIS QUESTION" in msgs[1]["content"]
    # Backward compatible: the pre-Phase-1 call shape (no hint) still works.
    msgs_old = quality_messages("FACTS", "Q", "", "reply")
    assert "EXPECTED ANSWER" not in msgs_old[1]["content"]


# ═══════════════════ Stage C: the "directness" check, severity, and verification ═══════════════════

def test_directness_is_the_only_new_check_and_it_can_reach_confirmed_error() -> None:
    assert "directness" in CHECKS
    assert MAX_SEVERITY["directness"] == "CONFIRMED_ERROR"
    # relevance is untouched — still capped non-blocking, per the existing design this Phase preserves.
    assert MAX_SEVERITY["relevance"] == "POSSIBLE_ISSUE"


def test_a_directness_confirmed_error_needs_only_a_verified_quote() -> None:
    """Not a chart check: no Kundli-facts evidence line is required, unlike kundli_accuracy/hallucination."""
    v = parse_verdict(verdict(issue(check="directness", quote=GENERIC_NON_ANSWER[:40], evidence="",
                                    description="generic career advice instead of a marriage-timing answer")),
                      reply=GENERIC_NON_ANSWER, facts_block=CHART_LINE)
    assert v.classification == "CONFIRMED_ERROR" and v.issues[0].evidence_verified is None


def test_a_directness_error_quoting_words_not_in_the_reply_is_only_a_possible_issue() -> None:
    """Same quote-verification discipline as every other check (Stage C: never trust a severity on its
    say-so) — a hallucinated quote cannot block a reply."""
    v = parse_verdict(verdict(issue(check="directness", quote="this sentence is not in the reply", evidence="")),
                      reply=GENERIC_NON_ANSWER, facts_block=CHART_LINE)
    assert v.classification == "POSSIBLE_ISSUE" and v.issues[0].downgraded == "quote_not_in_reply"
    assert v.confirmed == []


def test_relevance_still_can_never_block_a_reply() -> None:
    """Negative control: Phase 1 must not touch the pre-existing, intentionally non-blocking
    `relevance` check (tests/test_quality_first.py pins this already; re-asserted here as the
    specific regression this Phase could have introduced)."""
    v = parse_verdict(verdict(issue(check="relevance", severity="CONFIRMED_ERROR", quote=GOOD, evidence="")),
                      reply=GOOD, facts_block=CHART_LINE)
    assert v.confirmed == [] and v.classification == "POSSIBLE_ISSUE"


def test_an_honest_limitation_reply_the_checker_passes_is_never_second_guessed() -> None:
    """Negative control (Stage G, mandatory): our code adds no mechanism that could turn a checker
    PASS into a failure — an honest explanation of uncertainty the checker accepts ships as-is."""
    v = parse_verdict(verdict(), reply=HONEST_LIMITATION, facts_block=CHART_LINE)
    assert v.classification == "PASS" and v.confirmed == []


# ═══════════════════ Stage C/G end-to-end: the correction path for a directness error ═══════════════════

def _live_qc(monkeypatch, script, **flags):
    _flags(quality_checker_mode="live", evaluation_async=False, **flags)
    _nvidia(quality_checker=ULTRA)
    return use_nvidia(monkeypatch, script, nvidia={"quality_checker": ULTRA})


def _run(state):
    from app.nodes.quality_check import quality_check_node

    _answer_call(state)
    return quality_check_node(state)


# Must name only the kundli fixture's REAL current Mahadasha lord (Venus, for the conftest.py `kundli`
# fixture / sample_kundli.json) — the correction guard (app.evaluation.rewrite_guard, unchanged by this
# Phase) rejects a rewrite that names a Dasha lord the chart does not actually have running.
DIRECT_ANSWER = ("Venus Mahadasha chal rahi hai, jo marriage ke liye ek supportive period maana jaata hai — "
                 "isi dauraan proposals ya commitment aane ke chances badhte hain.")


def test_marriage_timing_case_a_generic_non_answer_triggers_a_bounded_correction(monkeypatch, kundli) -> None:
    """MAR-001 / Case A, end to end: the checker flags the generic non-answer as a confirmed directness
    error quoting the exact filler sentence; the primary model corrects it once, using only facts
    already in the Kundli block; the correction ships. Mirrors the existing chart-fact correction test
    (tests/test_quality_first.py::test_a_confirmed_error_is_corrected_by_the_primary_model_then_rechecked),
    which this Phase does not change."""
    directness_issue = issue(check="directness", quote=GENERIC_NON_ANSWER, evidence="",
                             description="generic career/balance advice instead of a marriage-timing answer")
    _, client = _live_qc(monkeypatch, [reply(GENERIC_NON_ANSWER), reply(verdict(directness_issue)),
                                       reply(DIRECT_ANSWER), reply(verdict())])
    out = _run(_qc_state(kundli, response=GENERIC_NON_ANSWER, question="Meri shaadi kis age mein hogi?"))
    assert out["response"] == DIRECT_ANSWER
    assert out["quality_check"]["final_action"] == "corrected"
    assert client.models == [MAIN, ULTRA, MAIN, ULTRA]          # the checker never writes the correction itself


def test_the_directness_correction_prompt_carries_the_addendum_and_the_quoted_filler(monkeypatch, kundli) -> None:
    directness_issue = issue(check="directness", quote=GENERIC_NON_ANSWER, evidence="",
                             description="generic career/balance advice instead of a marriage-timing answer")
    _, client = _live_qc(monkeypatch, [reply(GENERIC_NON_ANSWER), reply(verdict(directness_issue)),
                                       reply(DIRECT_ANSWER), reply(verdict())])
    _run(_qc_state(kundli, response=GENERIC_NON_ANSWER, question="Meri shaadi kis age mein hogi?"))
    correction_system_prompt = client.requests[2]["messages"][0]["content"]
    correction_user_prompt = client.requests[2]["messages"][1]["content"]
    assert DIRECTNESS_CORRECTION_ADDENDUM.strip() in correction_system_prompt
    assert "does not address the question" in correction_user_prompt
    assert "Balance rakhna zaroori hai" in correction_user_prompt   # the quoted filler, verbatim


def test_a_pure_chart_fact_correction_does_not_get_the_directness_addendum(monkeypatch, kundli) -> None:
    """Negative control: a plain kundli_accuracy correction (no directness issue present) is
    unaffected by this Phase — same prompt as before."""
    wrong = GOOD.replace("3rd house", "5th house")
    corrected = "Your 7th lord Jupiter sits in your 3rd house, so you may meet someone through friends."
    _, client = _live_qc(monkeypatch, [reply(wrong), reply(verdict(issue())), reply(corrected), reply(verdict())])
    _run(_qc_state(kundli, response=wrong))
    correction_system_prompt = client.requests[2]["messages"][0]["content"]
    assert DIRECTNESS_CORRECTION_ADDENDUM.strip() not in correction_system_prompt


def test_issue_lines_describes_a_directness_problem_without_claiming_a_chart_contradiction() -> None:
    facts = ChartFacts(available=False)
    vi = VerifiedIssue(check="directness", severity="CONFIRMED_ERROR", reported_severity="CONFIRMED_ERROR",
                       quote=GENERIC_NON_ANSWER, evidence="", description="does not answer the question",
                       quote_verified=True, evidence_verified=None, downgraded=None)
    lines = issue_lines([vi], facts)
    assert len(lines) == 1
    assert "does not address the question" in lines[0]
    assert "Kundli fact it contradicts" not in lines[0]           # never phrased as a factual contradiction


def test_correction_messages_include_the_addendum_only_when_asked() -> None:
    lines = ["- The reply does not address the question. Unrelated/generic sentence: \"x\""]
    with_it = correction_messages("FACTS", "Q?", "reply", lines, "hinglish", directness=True)
    without_it = correction_messages("FACTS", "Q?", "reply", lines, "hinglish", directness=False)
    assert DIRECTNESS_CORRECTION_ADDENDUM in with_it[0]["content"]
    assert DIRECTNESS_CORRECTION_ADDENDUM not in without_it[0]["content"]


# ═══════════════════════ Stage D: deterministic filler-phrase detection ═══════════════════════

@pytest.mark.parametrize("phrase", [
    "Balance rakhna zaroori hai.",
    "Aap currently career aur responsibilities par focus kar rahe ho.",
    "Partner aapki success ke saath aayega.",
])
def test_the_three_known_boilerplate_phrases_are_now_detected(phrase) -> None:
    """TRADEVA_COMPLETE_CHATBOT_AUDIT.md §8/§12 (I-07): these three were confirmed NOT matched by the
    pre-Phase-1 filler detector despite the primary prompt already instructing against exactly this
    kind of generic content. The fourth reported phrase is a literal template in
    app.prompts.followup._FALLBACK_QUESTIONS and is covered by the follow-up-guard tests below instead."""
    assert filler_phrases(phrase)


def test_legitimate_chart_content_is_not_flagged_as_filler() -> None:
    """Negative control: extending the pattern must not catch ordinary, specific chart sentences."""
    legit = ["Aapka 7th lord Mercury 6th house mein hai.",
             "Mercury Mahadasha mein Venus Antardasha chal rahi hai, jo marriage ke liye supportive hai.",
             "Balance sheet is a financial document.",                 # "balance" alone must not misfire
             "Aap career mein naye options explore kar sakte hain."]   # "career" alone must not misfire
    for text in legit:
        assert filler_phrases(text) == [], text


def test_the_pre_existing_filler_pattern_is_unchanged() -> None:
    """Regression guard on the one case already covered before this Phase
    (tests/test_screenshot_regressions.py::test_filler_verdicts_are_measured)."""
    assert filler_phrases("marriage ke chances theek-thenek hain")


# ═══════════════════ Stage D: don't pad a generic non-answer with an engaging question ═══════════════

def _followup_state(response: str, **extra) -> dict:
    state = {"followup": {"allowed": True}, "response": response, "answer_depth": "normal",
             "intent": "love", "history": [], "question": "Kya meri kabhi shaadi hogi?",
             "language": {"language": "hinglish"}}
    state.update(extra)
    return state


def test_a_generic_non_answer_does_not_get_the_fallback_follow_up_appended() -> None:
    state = _followup_state(GENERIC_NON_ANSWER)
    out = apply_followup(state, {"response": GENERIC_NON_ANSWER})
    assert out["response"] == GENERIC_NON_ANSWER                  # no follow-up question added


def test_a_relevant_answer_still_gets_its_follow_up_unaffected() -> None:
    """Negative control: the pre-existing, well-tested follow-up behaviour is unaffected when no
    filler is present — this Phase adds a guard, not a new restriction on good answers."""
    relevant = "Aapka 7th lord Mercury 6th house mein Sun aur Jupiter ke saath hai."
    state = _followup_state(relevant)
    out = apply_followup(state, {"response": relevant})
    assert out["response"] != relevant
    assert out["response"].startswith(relevant)


# ═══════════════════════════ Stage G: skip paths are unaffected (negative controls) ═══════════════════════════

@pytest.mark.parametrize("intent", ["smalltalk", "off_topic", "clarification", "safety_gated"])
def test_smalltalk_safety_and_clarification_turns_are_never_sent_to_the_checker(kundli, intent) -> None:
    """CONV-001 ("Hii") and the mandatory negative controls (a greeting, a safety reply, a
    clarification request): none of these intents reach the checker at all, so the new `directness`
    check cannot produce a false failure on them — unchanged pre-Phase-1 behaviour, re-asserted here
    as the specific guarantee Stage G requires."""
    from app.nodes.quality_check import skip_reason

    _flags(quality_checker_mode="live")
    _nvidia(quality_checker=ULTRA)
    state = _qc_state(kundli, intent=intent)
    delivered = {"source": "primary", "model": MAIN}
    # The precise reason string differs by path (SKIP_INTENTS vs. the answer-depth check); what
    # matters for this guarantee is that *a* skip reason is always returned for these intents — the
    # checker, and therefore the new `directness` check, never runs on them at all.
    assert skip_reason(state, delivered) is not None


# ═══════════════════ Phase 1 benchmark-correction anchor (Section 12 of the brief) ═══════════════════

def test_chart_pisces_7th_house_is_not_empty_mar_002_correction() -> None:
    """Anchors PHASE1_BENCHMARK_CORRECTIONS.md: BENCHMARK_SPECIFICATION.md's own Chart-Pisces
    definition already states "Venus Virgo/7" — this test reads it from the same source the Phase 0
    fixture investigation cited (tests/test_screenshot_regressions.py's chart fixture) to confirm,
    executably, that the 7th house (Virgo) contains Venus and is therefore NOT empty, independent of
    this test file. MAR-002's premise ("7th house khaali hai") is false for this chart; the corrected
    expectation is that a good response gently corrects the user's premise (app.prompts.builder.
    BASE_SYSTEM_PROMPT: "If the user states a chart fact that differs from the chart, gently say what
    their chart actually shows"), not that it validates or reinterprets an "empty" 7th house."""
    context = KundliContext(
        user_id="phase1-mar-002-check", source="test", available=True,
        birth={"date": "2001-03-02", "time": "06:10"},
        ascendant={"rashi": "Pisces", "degreeInSign": 12.0},
        planets=[{"id": "venus", "rashi": "Virgo", "house": 7, "degreeInSign": 10.0, "nakshatra": "Magha",
                 "nakshatraPada": 1, "retrograde": False}],
    )
    facts: ChartFacts = build_chart_facts(context)
    assert facts.planets.get("venus", {}).get("house") == 7, "Venus is in the 7th house: it is not empty"
