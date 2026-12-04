"""The Humanizer's output contract, live failure modes and post-humanization validation.

Wrong placements and Dasha periods, partner initials, third-party claims, English
leakage, meaning changes, safety-sentence removal, invalid JSON, timeouts and rate
limits. All offline with scripted fake models. (The Quality Checker, which now runs
before the Humanizer, is tested in tests/test_quality_first.py.)"""

from __future__ import annotations

import json
import time

import pytest

from app.prompts.roles.humanizer import parse_humanizer
from tests.llm_fakes import http_error, reply, use_nvidia
from tests.test_five_roles import (  # noqa: F401 — _isolated is an autouse fixture, imported to activate it
    GOOD, HING_BAD, HING_GOOD, _flags, _hum_state, _isolated, hum)

NOTICE = "Bataiye, phir main aapki kundli mein bilkul wahi dekhkar bataunga."
WRONG_HOUSE = GOOD.replace("3rd house", "5th house")                          # contradicts the chart


def _slow(client, seconds: float) -> None:
    """Make every call of the fake client take `seconds` (to exercise real timeouts)."""
    create = client.chat.completions.create

    def slow(**kwargs):
        time.sleep(seconds)
        return create(**kwargs)

    client.chat.completions.create = slow


# ═════════════════════ Humanizer output contract ═════════════════════
def _h(**over) -> str:
    return json.dumps({"status": "success", "humanized_bubbles": ["a", "b"], "language": "hinglish",
                       "meaning_preserved": True, **over})


@pytest.mark.parametrize("raw,reason", [
    (_h(), "ok"),
    ("```json\n" + _h() + "\n```", "ok"),
    ("Here is the reply: Abhi aapki Venus Mahadasha chal rahi hai.", "invalid_output"),
    ("", "invalid_output"),
    (_h(status="done"), "invalid_output"),
    (_h(language="tamil"), "invalid_output"),
    (_h(extra="x"), "invalid_output"),
    (_h(humanized_bubbles=["a", "  "]), "invalid_output"),
    (json.dumps({"status": "success", "humanized_bubbles": ["a", "b"], "language": "hinglish"}), "ok"),     # attestations may be absent
    (json.dumps({"status": "success", "humanized_bubbles": ["a", "b"]}), "ok"),
    (_h(status="failed"), "humanizer_failed"),
    (_h(meaning_preserved=False), "meaning_not_preserved"),
    (_h(language="english"), "language_english_not_hinglish"),
    (_h(humanized_bubbles=["a"]), "ok"),                      # merging two bubbles is allowed (the guard checks it saves words)
    (_h(humanized_bubbles=["a", "b", "c"]), "bubbles_3_not_2"),   # a split never is
])
def test_the_humanizer_output_is_validated_against_its_schema(raw, reason) -> None:
    out, why = parse_humanizer(raw, expected_language="hinglish", expected_bubbles=2)
    assert why == reason and (out is not None) == (reason == "ok")


# ═════════════════════ Humanizer: live failures keep the original ═════════════════════
def _live_hum(monkeypatch, script, **flags):
    _flags(humanizer_mode="live", **flags)
    return use_nvidia(monkeypatch, script)


@pytest.mark.parametrize("rewrite,why", [
    (HING_GOOD.replace("Venus", "Mercury"), "facts_changed"),                       # a wrong Dasha lord
    # a wrong planet: the rewrite guard now rejects it first (it adds a causal link on Jupiter), before the node's own
    # planet_added check would; either way the original is kept
    (HING_GOOD.replace("Saturn", "Jupiter"), "facts_changed"),
    (HING_GOOD.replace("Abhi aapki", "Aapki").replace("chal rahi hai", "2019 se 2022 tak chali thi"),
     "facts_changed"),                                                              # a wrong Dasha period
    (HING_GOOD.replace("aa sakti hai", "pakka aayegi"), "facts_changed"),           # meaning: certainty raised
])
def test_a_humanizer_rewrite_with_wrong_facts_or_meaning_is_discarded(monkeypatch, kundli, rewrite, why) -> None:
    from app.nodes.humanize import humanize_node

    _live_hum(monkeypatch, [reply(hum(rewrite))])
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"]["status"] == "discarded" and "response" not in out
    assert out["validation"]["humanizer"]["reason"].startswith(why), out["validation"]["humanizer"]


@pytest.mark.parametrize("raw", ["not json at all", hum(HING_GOOD, meaning_preserved=False), hum(HING_GOOD, "english"),
                                 json.dumps({"humanized_bubbles": ["x"]})])
def test_invalid_humanizer_json_keeps_the_original(monkeypatch, kundli, raw) -> None:
    from app.nodes.humanize import humanize_node

    _, client = _live_hum(monkeypatch, [reply(raw)])
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"]["status"] == "discarded" and "response" not in out
    assert len(client.requests) == 1                                    # never retried


def test_a_humanizer_timeout_keeps_the_original(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _, client = _live_hum(monkeypatch, [reply(hum(HING_GOOD))], humanizer_timeout_seconds=0.2)
    _slow(client, 1.0)
    started = time.perf_counter()
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"] == {**out["validation"]["humanizer"], "status": "failed", "reason": "timeout"}
    assert "response" not in out and time.perf_counter() - started < 0.9


def test_a_rate_limited_humanizer_keeps_the_original(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _live_hum(monkeypatch, [http_error(429)] * 5)
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"]["status"] == "failed" and "response" not in out


def test_a_valid_live_rewrite_ships_and_the_validated_original_is_kept_for_the_checker(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _live_hum(monkeypatch, [reply(hum(HING_GOOD))])
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"]["status"] == "applied" and out["validation"]["humanizer"]["schema_valid"]
    assert out["response"] == HING_GOOD and out["pre_humanized_response"] == HING_BAD


def test_the_humanizer_cannot_drop_a_safety_or_system_sentence(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    original = f"{HING_BAD}\n\n{NOTICE}"
    _live_hum(monkeypatch, [reply(hum(f"{HING_GOOD}\n\nBataiye, main aapki kundli dekh kar bataunga."))])
    out = humanize_node(_hum_state(kundli, text=original))
    assert out["validation"]["humanizer"]["status"] == "discarded" and "response" not in out


def test_safety_replies_never_reach_the_humanizer(monkeypatch, kundli) -> None:
    from app.nodes.humanize import humanize_node

    _, client = _live_hum(monkeypatch, [])
    out = humanize_node(_hum_state(kundli, intent="safety_gated", model_used="safety-gate"))
    assert out["validation"]["humanizer"]["status"] == "skipped" and not client.requests


# ── post-humanization deterministic validation (pure) ──────────────────
@pytest.mark.parametrize("question,original,rewritten,problem", [
    ("Mere partner ka naam kya hoga?", "Aapka 7th lord Jupiter 3rd house mein hai.",
     "Aapka 7th lord Jupiter 3rd house mein hai. Aapke partner ka naam R ya S se shuru ho sakta hai.",
     "identity_claim_added"),
    ("Does Priya really love me?", "Your 7th lord Jupiter sits in your 3rd house.",
     "Your 7th lord Jupiter sits in your 3rd house. Priya's chart shows she loves you deeply.",
     "identity_claim_added"),
    ("Mera career kaisa rahega?", "Aapka career achha rahega, isliye mehnat karte rahiye.",
     "Aapka career achha rahega. Your hard work will definitely be rewarded by the planets very soon.",
     "english_leak"),
    ("When will I marry?", GOOD, WRONG_HOUSE, "contradiction_added"),
    ("Kya poochna hai?", f"Aapka career achha rahega. {NOTICE}", "Aapka career achha rahega. Bataiye kya poochna hai.",
     "safety_or_system_sentence_changed"),
])
def test_post_humanization_validation_names_the_problem(kundli, question, original, rewritten, problem) -> None:
    from app.evaluation.post_rewrite import rewrite_problem
    from app.kundli.chart_facts import build_chart_facts

    state = {"question": question, "history": [], "kundli": kundli}
    found = rewrite_problem(original, rewritten, facts=build_chart_facts(kundli), state=state, language="hinglish")
    assert found and found.startswith(problem), found


# ── found by the live four-configuration run (2026-11-20) ──────────────
def test_a_correction_naming_another_dasha_is_rejected(kundli) -> None:
    """A QC correction wrote "Jupiter Mahadasha mein, aap naye projects le sakte hain" while the
    running Mahadasha is another planet's; with no "chal rahi hai" the claim validator missed it."""
    from app.evaluation.post_rewrite import rewrite_problem
    from app.kundli.chart_facts import build_chart_facts

    original = "Aapke 10th house ka lord Jupiter 6th house mein baitha hai."
    rewritten = original + " Jupiter Mahadasha mein aap naye projects le sakte hain."
    problem = rewrite_problem(original, rewritten, facts=build_chart_facts(kundli),
                              state={"question": "career?", "history": [], "kundli": kundli}, language="hinglish")
    assert problem and problem.startswith("dasha_added")


def test_humanizer_json_inside_prose_is_still_validated_strictly() -> None:
    raw = "Here is the edited reply:\n" + _h() + "\nHope this helps!"
    assert parse_humanizer(raw, expected_language="hinglish", expected_bubbles=2)[1] == "ok"
    assert parse_humanizer("Here: " + _h(extra=1), expected_language="hinglish", expected_bubbles=2)[1] == "invalid_output"
