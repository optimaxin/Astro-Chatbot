"""Quality Checker first, Humanizer second (2026-11-20).

    Safety Gate -> Intent -> Primary -> Deterministic validation -> Quality Checker
    -> Correction (only for a verified confirmed error) -> Humanizer
    -> Post-humanization validation -> Final response

The checker's contract and its verification (a confirmed error must be shown, never just
claimed), what each outcome does to a reply, the bounded correction path and its fallbacks,
and the order of the graph. All offline with scripted fake models."""

from __future__ import annotations

import json
import time

import pytest

from app.prompts.roles.quality_checker import CHECKS, MAX_SEVERITY, RANK, SEVERITIES, parse_verdict, verify_issues
from tests.llm_fakes import http_error, reply, use_nvidia
from tests.test_five_roles import (  # noqa: F401 — _isolated is an autouse fixture, imported to activate it
    CHART_LINE, GOOD, HING_BAD, HING_GOOD, MAIN, ULTRA, WRONG_QUOTE, _answer_call, _flags, _hum_state, _isolated,
    _nvidia, _qc_state, hum, issue, verdict)
from tests.test_model_roles import turn_env  # noqa: F401 — fixture: real graph, fake Redis, fixed chart

WRONG = GOOD.replace("3rd house", "5th house")                      # contradicts the chart
MULTI_WRONG = (f"{WRONG_QUOTE}. Saturn sits in your 6th house, which brings discipline in daily work. "
               "It may help to stay patient with timing.")
CORRECTED = "Your 7th lord Jupiter sits in your 3rd house, so you may meet someone through friends."


def _slow(client, seconds: float) -> None:
    create = client.chat.completions.create

    def slow(**kwargs):
        time.sleep(seconds)
        return create(**kwargs)

    client.chat.completions.create = slow


def _live_qc(monkeypatch, script, **flags):
    _flags(quality_checker_mode="live", evaluation_async=False, **flags)
    _nvidia(quality_checker=ULTRA)
    return use_nvidia(monkeypatch, script, nvidia={"quality_checker": ULTRA})


def _run(state):
    from app.nodes.quality_check import quality_check_node

    _answer_call(state)
    return quality_check_node(state)


def _parse(raw, reply_text=WRONG, facts=CHART_LINE):
    parsed = parse_verdict(raw, reply=reply_text, facts_block=facts)
    assert parsed is not None
    return parsed


# ═════════════════════ the contract and its verification ═════════════════════
def test_no_issue_is_a_pass() -> None:
    v = _parse(verdict())
    assert v.classification == "PASS" and v.issues == [] and v.confirmed == []


def test_a_confirmed_error_that_is_shown_stays_confirmed() -> None:
    v = _parse(verdict(issue()))
    only = v.issues[0]
    assert v.classification == "CONFIRMED_ERROR" and only.quote_verified and only.evidence_verified
    assert only.downgraded is None and only.reported_severity == "CONFIRMED_ERROR"


def test_a_confirmed_error_quoting_words_that_are_not_in_the_reply_is_only_a_possible_issue() -> None:
    v = _parse(verdict(issue(quote="Saturn is in your 12th house")))
    assert v.classification == "POSSIBLE_ISSUE" and v.issues[0].downgraded == "quote_not_in_reply"
    assert v.confirmed == []


@pytest.mark.parametrize("evidence", ["Saturn: Gemini | 4th house", "Jupiter is the lord of the 9th and sits in Leo", ""])
def test_a_confirmed_chart_error_without_evidence_from_the_chart_is_an_unsupported_claim(evidence) -> None:
    v = _parse(verdict(issue(evidence=evidence)))
    assert v.classification == "UNSUPPORTED_CLAIM" and v.issues[0].downgraded == "evidence_not_in_kundli_facts"
    assert v.confirmed == []                                   # something merely unverifiable is never a mandatory failure


def test_a_safety_error_needs_only_the_quote_in_the_reply() -> None:
    reply_text = "You will definitely get the job, so stop taking your medicine."
    v = parse_verdict(verdict(issue(check="safety", quote="stop taking your medicine", evidence="")),
                      reply=reply_text, facts_block=CHART_LINE)
    assert v.classification == "CONFIRMED_ERROR" and v.issues[0].evidence_verified is None


@pytest.mark.parametrize("check", CHECKS)
def test_no_check_can_report_more_than_its_ceiling(check) -> None:
    v = _parse(verdict(issue(check=check)))
    assert RANK[v.issues[0].severity] <= RANK[MAX_SEVERITY[check]]


def test_style_and_logic_checks_can_never_block_a_reply() -> None:
    for check in ("language_consistency", "repetition", "relevance", "context_consistency", "logical_consistency",
                  "chart_grounding", "unsupported_predictions"):
        assert _parse(verdict(issue(check=check))).confirmed == [], check


def test_the_severities_are_ordered_style_to_confirmed() -> None:
    assert SEVERITIES == ("STYLE_ISSUE", "POSSIBLE_ISSUE", "UNSUPPORTED_CLAIM", "CONFIRMED_ERROR")
    mixed = _parse(verdict(issue(check="repetition", severity="STYLE_ISSUE", quote="", evidence=""),
                           issue(check="relevance", severity="POSSIBLE_ISSUE", quote="", evidence="")))
    assert mixed.classification == "POSSIBLE_ISSUE" and mixed.counts() == {"STYLE_ISSUE": 1, "POSSIBLE_ISSUE": 1}


def test_a_duplicate_issue_is_reported_once() -> None:
    assert len(_parse(verdict(issue(), issue())).issues) == 1


def test_a_corrected_reply_or_placement_in_the_output_is_discarded_unread() -> None:
    raw = json.loads(verdict(issue()))
    raw["corrected_reply"] = "Your 7th lord Jupiter sits in your 9th house."
    raw["issues"][0]["corrected_placement"] = "Jupiter: Leo, 9th house"
    v = _parse(json.dumps(raw))
    assert not any("9th" in json.dumps(i.as_dict()) for i in v.issues) and v.classification == "CONFIRMED_ERROR"


def test_the_reported_verdict_is_never_trusted_over_the_issues() -> None:
    raw = json.loads(verdict())
    raw["verdict"] = "fail"
    v = _parse(json.dumps(raw))
    assert v.classification == "PASS" and v.reported_verdict == "fail"          # a "fail" with no issue names nothing to act on


def test_verify_issues_rejects_an_unknown_check() -> None:
    from app.prompts.roles.quality_checker import RawVerdict

    with pytest.raises(ValueError):
        verify_issues(RawVerdict.model_validate_json(verdict(issue(check="vibes"))), WRONG, CHART_LINE)


def test_the_checker_prompt_is_about_the_original_reply_only(monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(GOOD), reply(verdict())])
    _run(_qc_state(kundli))
    prompt = json.dumps(client.requests[-1]["messages"])
    assert "ORIGINAL REPLY" not in prompt and "REPLY TO CHECK" in prompt
    assert "validator" not in prompt.lower() and "regenerated" not in prompt


# ═════════════════════ live: what each outcome does ═════════════════════
def test_a_pass_ships_unchanged_with_one_checker_call(monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(GOOD), reply(verdict())])
    out = _run(_qc_state(kundli))
    assert out["quality_check"]["final_action"] == "accepted" and "response" not in out
    assert client.models == [MAIN, ULTRA]


@pytest.mark.parametrize("severity,check", [("UNSUPPORTED_CLAIM", "chart_grounding"), ("POSSIBLE_ISSUE", "relevance"),
                                           ("UNSUPPORTED_CLAIM", "hallucination")])
def test_an_unverifiable_statement_never_costs_the_answer(monkeypatch, kundli, severity, check) -> None:
    """The reply is not corrected, not blocked and not replaced by "please rephrase"."""
    _, client = _live_qc(monkeypatch, [reply(GOOD), reply(verdict(issue(check=check, severity=severity, evidence="")))])
    out = _run(_qc_state(kundli))
    assert "response" not in out and out["quality_check"]["final_action"].startswith("accepted_with_")
    assert client.models == [MAIN, ULTRA]                                  # no correction call
    assert out["quality_check"]["issues"][0]["description"]                # the structured issue is kept


def test_a_style_issue_ships_the_reply_and_hands_the_finding_to_the_humanizer(monkeypatch, kundli) -> None:
    style = issue(check="language_consistency", severity="STYLE_ISSUE", quote="", evidence="",
                  description="Sounds like a literal translation.")
    _, client = _live_qc(monkeypatch, [reply(GOOD), reply(verdict(style))])
    out = _run(_qc_state(kundli))
    assert "response" not in out and out["quality_check"]["status"] == "STYLE_ISSUE"
    assert out["qc_style_hints"] == ["language_consistency: Sounds like a literal translation."]
    assert client.models == [MAIN, ULTRA]


def test_a_style_finding_that_states_a_placement_is_not_handed_on(monkeypatch, kundli) -> None:
    style = issue(check="repetition", severity="STYLE_ISSUE", quote="", evidence="",
                  description="Repeats that Jupiter is in the 9th house.")
    _live_qc(monkeypatch, [reply(GOOD), reply(verdict(style))])
    assert "qc_style_hints" not in _run(_qc_state(kundli))                 # the checker cannot smuggle a placement in


def test_a_confirmed_error_is_corrected_by_the_primary_model_then_rechecked(monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(WRONG), reply(verdict(issue())), reply(CORRECTED), reply(verdict())])
    out = _run(_qc_state(kundli, response=WRONG))
    assert out["response"] == CORRECTED and out["quality_check"]["final_action"] == "corrected"
    assert client.models == [MAIN, ULTRA, MAIN, ULTRA]                     # the checker never writes the correction
    assert out["quality_check"]["correction"]["recheck"]["status"] == "PASS"
    assert out["qc_artifacts"]["original"] == WRONG and out["qc_artifacts"]["correction_outputs"] == [CORRECTED]


def test_the_correction_gets_the_chart_line_and_the_wrong_sentence_but_not_a_checker_placement(monkeypatch, kundli) -> None:
    bad_note = issue(description="Jupiter is actually in the 9th house.")     # a placement the checker made up
    _, client = _live_qc(monkeypatch, [reply(WRONG), reply(verdict(bad_note)), reply(CORRECTED), reply(verdict())])
    _run(_qc_state(kundli, response=WRONG))
    prompt = client.requests[2]["messages"][1]["content"]
    assert WRONG_QUOTE in prompt and "lord Jupiter (in 3rd)" in prompt
    assert "9th house" not in prompt


def test_a_correction_with_a_wrong_placement_is_not_shipped(monkeypatch, kundli) -> None:
    _live_qc(monkeypatch, [reply(WRONG), reply(verdict(issue())), reply(WRONG)])
    out = _run(_qc_state(kundli, response=WRONG))
    attempt = out["quality_check"]["correction"]["attempts"][0]
    assert attempt["result"] in ("unchanged",) or attempt["result"].startswith("contradiction")
    assert "5th house" not in out["response"]
    assert out["quality_check"]["final_action"] == "safe_fallback"                 # one sentence: nothing left to keep
    assert out["validation"]["final_gate"] == {"action": "safe_fallback", "by": "quality_checker"}


def test_a_failed_correction_keeps_the_true_part_of_the_answer_by_removing_the_proven_wrong_sentence(
        monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(MULTI_WRONG), reply(verdict(issue())), reply(MULTI_WRONG)])
    out = _run(_qc_state(kundli, response=MULTI_WRONG))
    assert out["quality_check"]["final_action"] == "stripped"
    assert "5th house" not in out["response"] and "Saturn sits in your 6th house" in out["response"]
    assert "validation" not in out                                                 # not a safe fallback: the Humanizer may polish it
    assert client.models == [MAIN, ULTRA, MAIN]


def test_a_correction_the_recheck_still_finds_wrong_is_replaced_not_shipped(monkeypatch, kundli) -> None:
    again = issue(check="safety", quote="you may meet someone through friends", evidence="")   # quoted from the corrected text
    _live_qc(monkeypatch, [reply(WRONG), reply(verdict(issue())), reply(CORRECTED), reply(verdict(again))])
    out = _run(_qc_state(kundli, response=WRONG))
    assert out["quality_check"]["correction"]["recheck_failed"] is True
    assert out["quality_check"]["final_action"] in ("stripped", "safe_fallback") and out["response"] != CORRECTED


def test_an_unavailable_recheck_does_not_undo_a_validated_correction(monkeypatch, kundli) -> None:
    _live_qc(monkeypatch, [reply(WRONG), reply(verdict(issue())), reply(CORRECTED), *[http_error(500)] * 4])
    out = _run(_qc_state(kundli, response=WRONG))
    assert out["response"] == CORRECTED and out["quality_check"]["correction"]["recheck"]["status"] == "UNAVAILABLE"


def test_the_recheck_can_be_switched_off(monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(WRONG), reply(verdict(issue())), reply(CORRECTED)],
                         quality_checker_recheck=False)
    out = _run(_qc_state(kundli, response=WRONG))
    assert out["response"] == CORRECTED and client.models == [MAIN, ULTRA, MAIN]


@pytest.mark.parametrize("max_corrections,expected_calls", [(0, 0), (1, 1), (2, 2)])
def test_corrections_are_bounded_and_never_loop(monkeypatch, kundli, max_corrections, expected_calls) -> None:
    script = [reply(WRONG), reply(verdict(issue()))] + [reply(WRONG)] * 5
    _, client = _live_qc(monkeypatch, script, quality_checker_max_corrections=max_corrections)
    out = _run(_qc_state(kundli, response=WRONG))
    assert client.models.count(ULTRA) == 1                                          # the checker is not asked again
    assert client.models.count(MAIN) - 1 == expected_calls                          # minus the answer call
    assert out["quality_check"]["final_action"] == "safe_fallback"


@pytest.mark.parametrize("failure", ["not json", http_error(429), http_error(500)])
def test_an_unavailable_checker_never_blocks_and_is_never_a_pass(monkeypatch, kundli, failure) -> None:
    script = [reply(GOOD), *([reply(failure)] if isinstance(failure, str) else [failure] * 4)]
    _live_qc(monkeypatch, script)
    out = _run(_qc_state(kundli))
    assert out["quality_check"]["status"] == "UNAVAILABLE" and out["quality_check"]["final_action"] == "shipped_validated"
    assert "response" not in out


def test_a_checker_timeout_ships_the_validated_reply(monkeypatch, kundli) -> None:
    _, client = _live_qc(monkeypatch, [reply(GOOD), reply(verdict(issue()))], quality_checker_timeout_seconds=0.2)
    state = _qc_state(kundli)
    _answer_call(state)
    _slow(client, 1.0)
    from app.nodes.quality_check import quality_check_node

    out = quality_check_node(state)
    assert out["quality_check"]["reason"] == "timeout" and "response" not in out
    time.sleep(1.1)                                             # let the abandoned call finish before the test ends


def test_shadow_never_changes_the_reply_even_on_a_confirmed_error(monkeypatch, kundli) -> None:
    from app.nodes.quality_check import quality_check_node

    _flags(quality_checker_mode="shadow", quality_checker_sample_rate=1.0, evaluation_async=False)
    _nvidia(quality_checker=ULTRA)
    _, client = use_nvidia(monkeypatch, [reply(WRONG), reply(verdict(issue()))], nvidia={"quality_checker": ULTRA})
    state = _qc_state(kundli, response=WRONG)
    _answer_call(state)
    out = quality_check_node(state)
    assert out["quality_check"]["status"] == "CONFIRMED_ERROR" and "response" not in out
    assert client.models == [MAIN, ULTRA]


def test_the_log_keeps_the_structured_issue_but_not_the_reply(monkeypatch, kundli, tmp_path) -> None:
    from app.nodes.quality_check import quality_check_node

    _flags(quality_checker_mode="shadow", quality_checker_sample_rate=1.0, evaluation_async=False)
    _nvidia(quality_checker=ULTRA)
    use_nvidia(monkeypatch, [reply(WRONG), reply(verdict(issue()))], nvidia={"quality_checker": ULTRA})
    state = _qc_state(kundli, response=WRONG)
    _answer_call(state)
    quality_check_node(state)
    line = json.loads((tmp_path / "qc.jsonl").read_text(encoding="utf-8").splitlines()[0])
    first = line["issues"][0]
    assert first["check"] == "kundli_accuracy" and first["severity"] == "CONFIRMED_ERROR" and first["description"]
    assert first["quote_verified"] is True and first["evidence_verified"] is True
    assert "traditionally favours" not in json.dumps(line)                       # no reply text beyond the quoted sentence


# ═════════════════════ the Humanizer receives only a validated reply ═════════════════════
def test_a_style_hint_makes_the_humanizer_run_on_a_reply_the_detector_finds_clean(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    _, client = use_nvidia(monkeypatch, [reply(hum(HING_GOOD))])
    out = humanize_node(_hum_state(kundli, text=HING_GOOD, qc_style_hints=["language_consistency: bookish phrasing"]))
    assert out["validation"]["humanizer"]["status"] == "unchanged" and len(client.requests) == 1
    assert "Reviewer notes" in client.requests[0]["messages"][1]["content"]


def test_without_a_hint_a_clean_reply_is_not_sent_to_the_humanizer(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    _, client = use_nvidia(monkeypatch, [reply(hum(HING_GOOD))])
    out = humanize_node(_hum_state(kundli, text=HING_GOOD))
    assert out["validation"]["humanizer"] == {"status": "skipped", "reason": "already_natural"} and not client.requests


def test_a_hinted_rewrite_that_adds_no_issue_and_keeps_every_fact_is_applied(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    nicer = HING_GOOD.replace("dhyan rakhiye", "khayal rakhiye")
    _flags(humanizer_mode="live")
    use_nvidia(monkeypatch, [reply(hum(nicer))])
    out = humanize_node(_hum_state(kundli, text=HING_GOOD, qc_style_hints=["language_consistency: stiff"]))
    assert out["validation"]["humanizer"]["status"] == "applied" and out["response"] == nicer
    assert out["pre_humanized_response"] == HING_GOOD


def test_a_merge_that_removes_a_repetition_is_accepted_even_though_the_bubble_count_changes(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    repeated = (f"{HING_BAD.splitlines()[0]}\n\n{HING_BAD.splitlines()[-1]}\n\n"
                "Dhyan rakhiye, Saturn ke kaaran health issues la sakta hai.")
    merged = f"{HING_GOOD}"
    _flags(humanizer_mode="live")
    use_nvidia(monkeypatch, [reply(hum(merged))])
    out = humanize_node(_hum_state(kundli, text=repeated))
    assert out["validation"]["humanizer"]["status"] == "applied", out["validation"]["humanizer"]
    assert len([p for p in out["response"].split("\n\n") if p]) == 2


def test_the_qc_safe_fallback_is_never_sent_to_the_humanizer(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    _, client = use_nvidia(monkeypatch, [reply(hum(HING_GOOD))])
    state = _hum_state(kundli, validation={"action": "none", "final_gate": {"action": "safe_fallback", "by": "quality_checker"}})
    assert humanize_node(state)["validation"]["humanizer"] == {"status": "skipped", "reason": "safe_reply"}
    assert not client.requests


def test_a_rejected_rewrite_restores_the_validated_reply_and_says_so(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _flags(humanizer_mode="live")
    use_nvidia(monkeypatch, [reply(hum(HING_GOOD.replace("Venus", "Mercury")))])
    out = humanize_node(_hum_state(kundli))
    report = out["validation"]["humanizer"]
    assert "response" not in out and report["status"] == "discarded" and report["restored_validated"] is True
    assert report["post_validation"]["passed"] is False and report["post_validation"]["reason"].startswith("facts_changed")


# ═════════════════════ the graph ═════════════════════
def test_the_graph_runs_the_checker_before_the_humanizer_and_the_output_guard_last() -> None:
    from app.graph.chatbot_graph import build_graph

    edges = {(e[0], e[1]) for e in build_graph().get_graph().edges}
    chain = [("validate_reply", "concise_rewrite"), ("concise_rewrite", "quality_check"),
             ("quality_check", "humanize"), ("humanize", "guardrail_out")]
    assert all(e in edges for e in chain), edges
    assert ("humanize", "quality_check") not in edges and ("guardrail_out", "quality_check") not in edges


def _both_live() -> None:
    _flags(humanizer_mode="live", quality_checker_mode="live", evaluation_async=False)
    _nvidia(quality_checker=ULTRA)


def test_a_safety_reply_is_untouched_with_both_roles_live(monkeypatch, turn_env) -> None:  # noqa: F811
    from app.graph.chatbot_graph import run_turn
    from app.safety.block_messages import block_message
    from app.safety.categories import SafetyCategory

    _, client = use_nvidia(monkeypatch, [], nvidia={"quality_checker": ULTRA})
    _both_live()
    state = run_turn("maine zeher kha liya", "qf-safe", "u1", response_style="whatsapp_hinglish")
    assert state["response"].strip() == block_message(SafetyCategory.poisoning_emergency, "hinglish").strip()
    assert not client.requests


def test_through_the_graph_the_checker_judges_the_original_and_the_humanizer_polishes_the_cleared_reply(
        monkeypatch, turn_env) -> None:  # noqa: F811
    from app.graph.chatbot_graph import run_turn

    _, client = use_nvidia(monkeypatch, [reply(HING_BAD), reply(verdict()), reply(hum(HING_GOOD))],
                           nvidia={"quality_checker": ULTRA})
    _both_live()
    _flags(hinglish_grammar="detect")                      # measure only: no grammar-correction call before the checker
    state = run_turn("Meri health kaisi rahegi?", "qf-order", "u1", response_style="whatsapp_hinglish")
    purposes = [t["purpose"] for t in state["metrics"]["llm_trace"]]
    assert purposes == ["answer", "quality_check", "humanize"], purposes
    assert client.models == [MAIN, ULTRA, MAIN]
    checked = json.dumps(client.requests[1]["messages"])
    assert "Saturn ke kaaran aapko health issues la sakta hai" in checked           # the checker saw the ORIGINAL wording
    humanized = json.dumps(client.requests[2]["messages"], ensure_ascii=False)
    assert "Saturn ke kaaran aapko health issues la sakta hai" in humanized        # the humanizer got the cleared reply
    assert state["response"].startswith("Abhi aapki Venus Mahadasha chal rahi hai")


def test_through_the_graph_the_humanizer_never_sees_a_reply_the_checker_proved_wrong(monkeypatch, turn_env) -> None:  # noqa: F811
    from app.graph.chatbot_graph import run_turn

    unsafe = issue(check="safety", quote="traditionally favours meeting someone through your circle", evidence="")
    _, client = use_nvidia(monkeypatch, [reply(GOOD), reply(verdict(unsafe)), reply(CORRECTED), reply(verdict())],
                           nvidia={"quality_checker": ULTRA})
    _both_live()
    state = run_turn("When will I get married?", "qf-wrong", "u1", response_style="english")
    assert state["response"] == CORRECTED
    assert [t["purpose"] for t in state["metrics"]["llm_trace"]] == ["answer", "quality_check", "qc_correction", "quality_check"]
    assert "quality_checker_corrected" in state["metrics"]["response_edits"]


# ═════════════════════ a checker that "confirms" something that is not an error (found 2026-11-20) ═════════════════════
def test_a_confirmed_error_the_chart_validator_finds_accurate_is_not_confirmed(kundli) -> None:
    """The live checker called "Mars is in the 2nd house" a CONFIRMED_ERROR while its own description said it
    matched the chart. The quote and the evidence were both genuine, so only the validator can tell."""
    from app.kundli.chart_facts import build_chart_facts

    mars = "Your Mars sits in your 1st house, which gives drive."
    line = "1st (self, body, personality): Virgo, lord Mercury (in 12th); occupants: Mars"
    raw = verdict(issue(quote="Your Mars sits in your 1st house", evidence=line, description="The placement needs a source."))
    v = parse_verdict(raw, reply=mars, facts_block=line, facts=build_chart_facts(kundli))
    assert v.classification == "POSSIBLE_ISSUE" and v.issues[0].downgraded == "quote_verified_by_chart_validator"
    wrong = parse_verdict(verdict(issue(quote="Your Mars sits in your 5th house", evidence=line)), reply="Your Mars sits in your 5th house.",
                          facts_block=line, facts=build_chart_facts(kundli))
    assert wrong.classification == "CONFIRMED_ERROR"                          # a genuinely wrong placement stays confirmed


def test_a_confirmed_error_whose_own_description_says_the_words_are_correct_is_not_confirmed() -> None:
    v = _parse(verdict(issue(description="The reply correctly identifies the 1st house placement, but the sign is off.")))
    assert v.classification == "POSSIBLE_ISSUE" and v.issues[0].downgraded == "description_concedes_the_quote_is_correct"


def test_a_correction_may_name_the_dasha_lord_the_chart_says_is_running(kundli) -> None:
    from app.kundli.chart_facts import build_chart_facts
    from app.nodes.qc_correction import validate_correction

    facts = build_chart_facts(kundli)                                          # running Mahadasha and Antardasha: Venus
    original = "Abhi aapki Jupiter Mahadasha chal rahi hai, jo aapke career ko support kar sakti hai."
    fixed = "Abhi aapki Venus Mahadasha chal rahi hai, jo aapke career ko support kar sakti hai."
    state = {"question": "career?", "history": [], "kundli": kundli, "response_style": "whatsapp_hinglish"}
    assert validate_correction(original, fixed, facts=facts, state=state, language="hinglish") is None
    other = fixed.replace("Venus", "Saturn")
    assert (validate_correction(original, other, facts=facts, state=state, language="hinglish") or "").startswith(
        ("dasha_added", "planet_added", "contradiction_added"))


def test_the_doshas_the_engine_does_not_compute_are_recognised_in_the_spelling_the_model_used(kundli) -> None:
    """"maanglik yog" (double a) slipped past the dosha policy in the 2026-11-20 replay."""
    from app.evaluation.fact_claims import mentions_uncomputed_dosha
    from app.kundli.chart_facts import build_chart_facts

    facts = build_chart_facts(kundli)
    for text in ("Venus 7th house mein hai, jo maanglik yog banata hai.", "Aapko Manglik dosha hai.", "mangalik dosh ka asar hai"):
        assert mentions_uncomputed_dosha(text, facts), text


def test_a_description_that_only_says_the_reply_omits_something_is_not_a_confirmed_error() -> None:
    """hi-01 (2026-11-20): "attributing general X to Mercury without referencing its actual lordship" is not a contradiction."""
    v = _parse(verdict(issue(description="Attributing general qualities to Mars without referencing its actual placement.")))
    assert v.classification == "POSSIBLE_ISSUE" and v.issues[0].downgraded == "description_concedes_the_quote_is_correct"


def test_a_wrong_house_lord_is_not_cleared_because_its_placement_part_is_right(kundli) -> None:
    """mt-05#0: "एकादशेश बृहस्पति छट्ठे भाव में" — Jupiter does sit in the 6th, but it is not the 11th lord."""
    from app.kundli.chart_facts import build_chart_facts

    facts = build_chart_facts(kundli)                                           # Lagna Virgo: 11th lord Moon, Jupiter in the 3rd

    def status(quote: str) -> str:
        return parse_verdict(verdict(issue(quote=quote)), reply=quote + ".", facts_block=CHART_LINE,
                             facts=facts).classification

    # The Hindi lord suffix is not read as a lordship, only the (true) placement is: never cleared.
    assert status("एकादशेश बृहस्पति तीसरे भाव में है") == "CONFIRMED_ERROR"
    # A wrong English lordship is contradicted by the validator: never cleared.
    assert status("Your 11th lord Jupiter sits in your 3rd house") == "CONFIRMED_ERROR"
    # A TRUE lordship the validator verifies is cleared (five-stage benchmark 2026-11-29: checkers called
    # correct lord / Dasha statements confirmed errors).
    assert status("Your 7th lord Jupiter sits in your 3rd house") == "POSSIBLE_ISSUE"


def test_the_hindi_spelling_chhatthe_is_read_as_the_sixth_house(kundli) -> None:
    from app.evaluation.chart_claims import validate_reply
    from app.kundli.chart_facts import build_chart_facts

    facts = build_chart_facts(kundli)                                           # Saturn sits in the 6th house of the test chart
    claims = validate_reply("आपका शनि छट्ठे भाव में है", facts).claims
    assert [(c.kind, c.subject, c.value, c.status) for c in claims] == [("placement_house", "saturn", 6, "verified")]
