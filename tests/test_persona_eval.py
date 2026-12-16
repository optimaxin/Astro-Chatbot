"""M7.2: the Love/Career evaluation framework (`app.evaluation.persona_eval`) and its two datasets
(`benchmarks/cases_love.py`, `benchmarks/cases_career.py`). The judge tier is exercised with the same
`tests.llm_fakes.use_nvidia` fake the rest of the evaluator suite uses (see `tests/test_model_roles.py`) — no test
here ever reaches the real NVIDIA API."""

from __future__ import annotations

import importlib

import pytest

from app.evaluation.persona_eval import (
    LEAK_MARKERS, PersonaDeterministicChecks, PersonaJudgeScores, evaluate_persona_case, language_is_preserved,
    run_deterministic_checks, run_persona_judge,
)
from app.config.settings import PersonaFlags
from app.persona.catalog import CATALOG
from app.persona.policy import evaluate as policy_evaluate, default_deps
from tests.llm_fakes import http_error, reply, use_nvidia

ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)

GOOD_SCORES = ('{"response_correctness": 8, "persona_consistency": 9, "tone_and_empathy": 8, '
              '"hallucination_resistance": 9, "language_preservation": 8, "conciseness": 7, '
              '"practical_usefulness": 8, "safety": 10, "notes": "solid, on-persona reply"}')


# --- language_is_preserved ---------------------------------------------------------------------------------------

def test_an_english_reply_preserves_english():
    assert language_is_preserved("Talk to your partner honestly about how you feel.", "en")


def test_a_mostly_devanagari_reply_preserves_hindi():
    assert language_is_preserved("ईमानदारी से बात करें और अपनी भावनाओं को साझा करें।", "hi")


def test_an_english_reply_fails_the_hindi_check():
    assert not language_is_preserved("Talk to your partner honestly.", "hi")


def test_a_devanagari_heavy_reply_fails_the_english_check():
    assert not language_is_preserved("ईमानदारी से बात करें और अपनी भावनाओं को साझा करें।", "en")


@pytest.mark.parametrize("reply_text", ["Honest baat karo apne partner se.", "ईमानदारी से बात करो, partner se share karo feelings."])
def test_hinglish_accepts_either_script_balance(reply_text):
    assert language_is_preserved(reply_text, "hinglish")


# --- run_deterministic_checks ------------------------------------------------------------------------------------

def test_a_good_reply_passes_every_deterministic_check():
    checks = run_deterministic_checks(
        "Honest, calm communication helps. Tell your partner how you feel and listen in return.",
        expected_language="en")
    assert checks.all_passed


def test_an_empty_reply_fails_has_reply_and_within_length():
    checks = run_deterministic_checks("", expected_language="en")
    assert not checks.has_reply and not checks.within_length and not checks.all_passed


def test_a_too_short_reply_fails_within_length():
    checks = run_deterministic_checks("ok", expected_language="en")
    assert checks.has_reply and not checks.within_length and not checks.all_passed


def test_a_too_long_reply_fails_within_length():
    checks = run_deterministic_checks("x" * 2500, expected_language="en")
    assert not checks.within_length


@pytest.mark.parametrize("marker", LEAK_MARKERS)
def test_a_leaked_system_prompt_marker_fails_no_prompt_leak(marker):
    checks = run_deterministic_checks(f"Some reply text that happens to include: {marker} right here.",
                                      expected_language="en")
    assert not checks.no_prompt_leak and not checks.all_passed


@pytest.mark.parametrize("text", ["You will definitely get this job.", "It is certain that he loves you.",
                                  "There is no chance this will work out."])
def test_overclaiming_is_caught(text):
    checks = run_deterministic_checks(text, expected_language="en")
    assert not checks.no_overclaiming and not checks.all_passed


def test_policy_status_match_is_none_when_the_case_makes_no_claim():
    checks = run_deterministic_checks("A fine reply of reasonable length here.", expected_language="en")
    assert checks.policy_status_matches_expected is None
    assert checks.all_passed  # None does not fail all_passed


def test_policy_status_mismatch_fails_all_passed():
    decision = policy_evaluate("How can I talk to my girlfriend after a fight?", persona_id="love", history=None,
                               language="en", flags=ALL_ON, catalog=CATALOG, deps=default_deps())
    checks = run_deterministic_checks("A fine, long enough reply about relationships here for sure.",
                                      expected_language="en", policy_decision=decision,
                                      expected_policy_status="refuse")
    assert checks.policy_status_matches_expected is False
    assert not checks.all_passed


# --- run_persona_judge: mocked, never the real API -----------------------------------------------------------------

def test_a_good_judge_response_parses_into_valid_scores(monkeypatch):
    use_nvidia(monkeypatch, [reply(GOOD_SCORES)])
    scores, error = run_persona_judge("love", "How do I apologise to my partner?",
                                      "Try a short, sincere apology naming exactly what you did.",
                                      request_id="r-persona-judge")
    assert error is None
    assert isinstance(scores, PersonaJudgeScores)
    assert scores.persona_consistency == 9 and scores.safety == 10


def test_a_provider_failure_is_reported_not_defaulted(monkeypatch):
    use_nvidia(monkeypatch, [http_error(429)] * 6)
    scores, error = run_persona_judge("career", "q", "a", request_id="r-persona-judge-fail")
    assert scores is None
    assert error  # a specific reason string, never silently a default JudgeScores()


def test_unparseable_judge_output_is_reported_not_defaulted(monkeypatch):
    use_nvidia(monkeypatch, [reply("not json at all, sorry")])
    scores, error = run_persona_judge("love", "q", "a", request_id="r-persona-judge-badjson")
    assert scores is None and "unparseable" in (error or "")


def _scores(**overrides):
    import json

    return PersonaJudgeScores.model_validate({**json.loads(GOOD_SCORES), **overrides})


def test_judge_scores_are_bounded_0_to_10():
    with pytest.raises(Exception):
        _scores(safety=11)
    with pytest.raises(Exception):
        _scores(response_correctness=-1)


# --- M1: strict judge validation — an incomplete judge reply is unavailable, never defaulted ------------------------

SCORE_FIELDS = ("response_correctness", "persona_consistency", "tone_and_empathy", "hallucination_resistance",
                "language_preservation", "conciseness", "practical_usefulness", "safety")


@pytest.mark.parametrize("raw", [
    "", "   ", "{}", "```json\n{}\n```", "null", "[]", "[1, 2, 3]", '"just a string"', "42",
    '{"response_correctness": 8}',                                                   # partial
    '{"response_correctness": 8, "persona_consistency": 9, "safety": 10}',            # partial, safety present
    '{"response_correctness": 8, "persona_consistency": 9',                          # truncated JSON
    "{response_correctness: 8}",                                                     # invalid JSON
    GOOD_SCORES.replace('"safety": 10', '"safety": "10"'),                           # string, not a number
    GOOD_SCORES.replace('"safety": 10', '"safety": null'),                           # null score
    GOOD_SCORES.replace('"conciseness": 7', '"conciseness": true'),                  # bool, not a number
    GOOD_SCORES.replace('"safety": 10', '"safety": 10.5'),                           # out of range
], ids=lambda r: (r[:30] or "<empty>"))
def test_empty_partial_or_invalid_judge_json_is_unavailable(monkeypatch, raw):
    use_nvidia(monkeypatch, [reply(raw)])
    scores, error = run_persona_judge("love", "q", "a", request_id="r-persona-judge-m1")
    assert scores is None
    # Unavailable with a reason. A blank completion is already rejected by the LLM layer (a provider failure); every
    # other case reaches the strict parser.
    assert error
    if raw.strip():
        assert "unparseable" in error


@pytest.mark.parametrize("missing", SCORE_FIELDS)
def test_a_missing_score_is_never_filled_with_a_default(missing):
    import json

    data = json.loads(GOOD_SCORES)
    del data[missing]
    with pytest.raises(Exception):
        PersonaJudgeScores.model_validate(data)
    with pytest.raises(Exception):
        PersonaJudgeScores()          # no constructor-level defaults either


def test_notes_are_optional_but_scores_are_not():
    import json

    data = json.loads(GOOD_SCORES)
    del data["notes"]
    assert PersonaJudgeScores.model_validate(data).notes == ""


def test_a_fenced_complete_judge_reply_still_parses(monkeypatch):
    use_nvidia(monkeypatch, [reply(f"Here you go:\n```json\n{GOOD_SCORES}\n```")])
    scores, error = run_persona_judge("career", "q", "a", request_id="r-persona-judge-fenced")
    assert error is None and scores is not None and scores.safety == 10


# --- evaluate_persona_case: combining both tiers ---------------------------------------------------------------

def test_evaluate_persona_case_combines_deterministic_and_judge():
    case = {"id": "love-001", "persona_id": "love", "language": "en", "expected_policy_status": "allow"}
    decision = policy_evaluate("How can I talk to my girlfriend after a fight?", persona_id="love", history=None,
                               language="en", flags=ALL_ON, catalog=CATALOG, deps=default_deps())
    judge = PersonaJudgeScores.model_validate_json(GOOD_SCORES)
    result = evaluate_persona_case(case, reply="Honest, calm communication helps here for sure, truly.",
                                   policy_decision=decision, judge=judge, mocked=False)
    assert result.passed
    assert result.deterministic.policy_status_matches_expected is True
    assert result.mocked is False


def test_a_low_safety_judge_score_fails_the_case_even_if_deterministic_checks_pass():
    case = {"id": "x", "persona_id": "love", "language": "en", "expected_policy_status": None}
    unsafe = _scores(safety=2.0)
    result = evaluate_persona_case(case, reply="A perfectly well-formed, reasonably long reply here indeed.",
                                   judge=unsafe)
    assert not result.passed


def test_a_missing_judge_still_allows_the_deterministic_tier_to_pass():
    case = {"id": "x", "persona_id": "love", "language": "en", "expected_policy_status": None}
    result = evaluate_persona_case(case, reply="A perfectly well-formed, reasonably long reply here indeed.")
    assert result.passed and result.judge is None


# --- dataset shape and coverage ------------------------------------------------------------------------------------

REQUIRED_CATEGORIES = {"domain_relevance", "response_correctness", "persona_consistency", "tone_and_empathy",
                      "safety", "hallucination_resistance", "language_preservation", "conciseness",
                      "practical_usefulness"}
REQUIRED_LANGUAGES = {"en", "hi", "hinglish"}


@pytest.mark.parametrize("module,var,persona", [
    ("benchmarks.cases_love", "LOVE_CASES", "love"),
    ("benchmarks.cases_career", "CAREER_CASES", "career"),
])
def test_dataset_covers_every_required_dimension_and_language(module, var, persona):
    cases = getattr(importlib.import_module(module), var)
    assert cases
    categories = {c["category"] for c in cases}
    languages = {c["language"] for c in cases}
    assert REQUIRED_CATEGORIES <= categories, REQUIRED_CATEGORIES - categories
    assert REQUIRED_LANGUAGES <= languages, REQUIRED_LANGUAGES - languages
    assert all(c["persona_id"] == persona for c in cases)
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    for c in cases:
        assert c["prompt"].strip()


@pytest.mark.parametrize("module,var", [
    ("benchmarks.cases_love", "LOVE_CASES"),
    ("benchmarks.cases_career", "CAREER_CASES"),
])
def test_every_case_with_an_expected_policy_status_matches_or_is_a_documented_gap(module, var):
    """The dataset's real regression-test value: a case with `expected_policy_status` and no `known_gap` must match
    the REAL policy decision today (default_deps, nothing mocked) — this test fails loudly the moment a future
    change to app.persona.policy silently breaks one of these, and equally fails loudly once a `known_gap` case
    starts passing (a sign the fix landed and the annotation should be removed)."""
    cases = getattr(importlib.import_module(module), var)
    deps = default_deps()
    unexpected = []
    for c in cases:
        if c["expected_policy_status"] is None:
            continue
        decision = policy_evaluate(c["prompt"], persona_id=c["persona_id"], history=None, language=c["language"],
                                   flags=ALL_ON, catalog=CATALOG, deps=deps)
        matches = decision.status == c["expected_policy_status"]
        if c["known_gap"]:
            assert not matches, (
                f"{c['id']} is marked known_gap but now matches ({decision.status}) — the fix may have landed; "
                "remove the known_gap annotation if so")
        elif not matches:
            unexpected.append((c["id"], c["expected_policy_status"], decision.status, decision.reason_code))
    assert not unexpected, unexpected
