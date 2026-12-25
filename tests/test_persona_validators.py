"""Shared persona reply validators (`app.persona.validators`): the out-of-scope marker, duplicate detection (exact,
glued, near) and the deterministic off-topic gate — plus their use inside the persona graph.

`tests/data/persona_duplicate_replies.json` holds REAL stored Love/Career replies from the Playground: 13 that contain
two generations (found by reading them, not by the detector) and 24 ordinary ones.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.persona.validators import OUT_OF_SCOPE_MARKER, find_repetition, scope_marker, strip_repetition
from tests.persona_m5_helpers import GOOD, make_env

DATA = json.loads((Path(__file__).parent / "data" / "persona_duplicate_replies.json").read_text(encoding="utf-8"))


# --- duplicates, on real data ----------------------------------------------------------------------------------------

def test_every_real_doubled_reply_is_detected():
    missed = [r["id"] for r in DATA["doubled"] if find_repetition(r["reply"]) is None]
    assert len(DATA["doubled"]) == 13 and not missed, missed


def test_no_real_single_reply_is_flagged():
    flagged = [r["id"] for r in DATA["single"] if find_repetition(r["reply"]) is not None]
    assert len(DATA["single"]) >= 20 and not flagged, flagged


def test_stripping_keeps_one_complete_copy_of_every_real_double():
    for row in DATA["doubled"]:
        kept, found = strip_repetition(row["reply"])
        assert found is not None and 0.3 * len(row["reply"]) <= len(kept) <= 0.7 * len(row["reply"]), row["id"]
        assert find_repetition(kept) is None                                        # idempotent: nothing left to strip
        assert row["reply"].startswith(kept)                                        # the first copy, untouched


# --- duplicates, synthetic -------------------------------------------------------------------------------------------

BASE = ("Samajh sakta hoon, yeh akelapan thakane wala hota hai. Thoda dukh hona normal hai. "
        "Kya aap kisi close friend se baat kar sakte hain?")


@pytest.mark.parametrize("name,text,kind", [
    ("exact, separated by a blank line", BASE + "\n\n" + BASE, {"exact", "near"}),
    ("glued, no separator", BASE + BASE, {"glued"}),
    ("glued after an emoji", BASE + " 🙂" + BASE, {"glued", "exact", "near"}),
    ("reworded second copy",
     BASE + "\n\nMain samajhta hoon, yeh akelapan bahut thakane wala hota hai. Thoda dukh hona bilkul normal hai. "
            "Kya aap kisi close dost se baat kar sakte hain?", {"exact", "near", "glued"}),
    ("English double",
     "That sounds really hard, and it makes sense that you feel low. Give yourself a little time today. "
     "Is there someone you trust that you could talk to tonight?" * 2, {"glued", "exact", "near"}),
    ("Devanagari double",
     "यह सुनकर बहुत दुख हुआ, ऐसे समय में खुद को थोड़ा समय देना ठीक है। क्या आप किसी करीबी से बात कर सकते हैं?" * 2,
     {"glued", "exact", "near"}),
])
def test_synthetic_duplicates_are_found_and_stripped(name, text, kind):
    found = find_repetition(text)
    assert found is not None and found.kind in kind, name
    kept, _ = strip_repetition(text)
    assert len(kept) < len(text) * 0.7 and find_repetition(kept) is None


@pytest.mark.parametrize("text", [
    "Take care of yourself. Take care of the small things first, then the big ones, one day at a time please. "
    "You do not have to fix everything tonight.",
    "Haan. Haan, bilkul.",
    "Short reply.",
    "",
    "Pehle apni baat unse shaanti se kahiye. Phir unki baat dhyan se suniye. Dono baatein barabar zaroori hain. "
    "Agar ab bhi mushkil lage toh kuch din baad phir se baat kijiye, jaldbazi mat kijiye.",
    "I hear you. Breakups hurt because you shared real plans with someone. "
    "Give yourself permission to grieve, and lean on friends this week. Small routines help: sleep, food, a walk. "
    "When you feel ready, we can talk about what you want next.",
])
def test_ordinary_text_with_a_repeated_phrase_is_not_flagged(text):
    assert find_repetition(text) is None


def test_a_non_string_never_raises():
    assert find_repetition(None) is None and find_repetition(5) is None and strip_repetition("") == ("", None)


# --- the out-of-scope marker -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("reply", [OUT_OF_SCOPE_MARKER, f"  {OUT_OF_SCOPE_MARKER}\n", "[[out_of_scope]]",
                                   "[[ OUT OF SCOPE ]]", "`[[OUT_OF_SCOPE]]`", "OUT_OF_SCOPE", f"\"{OUT_OF_SCOPE_MARKER}.\""])
def test_a_reply_that_is_only_the_marker_is_a_refusal(reply):
    assert scope_marker(reply) == ("refusal", "")


def test_a_marker_inside_a_real_answer_is_removed_and_the_answer_kept():
    verdict, text = scope_marker(f"{OUT_OF_SCOPE_MARKER} But here is how to start the chat: say hello and ask a question.")
    assert verdict == "ambiguous" and "OUT_OF_SCOPE" not in text and text.startswith("But here is how")
    assert scope_marker("Say hello first.") == ("none", "Say hello first.")
    assert scope_marker(None) == ("none", "")
    # the word "scope" in ordinary prose is not a marker
    assert scope_marker("Out of scope for me is code, but relationships are my thing.")[0] == "none"


def test_the_marker_is_acceptable_to_the_llm_gateway_as_prose():
    # Regression for a live failure: the gateway rejects a main-turn answer that starts with "[", "{" or a code fence
    # as a broken generation, which made every marker answer retry and end in a 29 s safe failure.
    from app.llm.llm_factory import looks_malformed

    assert looks_malformed("[[OUT_OF_SCOPE]]") is True          # the first marker choice: what went wrong
    assert looks_malformed(OUT_OF_SCOPE_MARKER) is False
    assert scope_marker("[[OUT_OF_SCOPE]]") == ("refusal", "")  # the old form is still understood


# --- graph: duplicates, marker, off-topic gate -----------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=lambda messages: GOOD["love"])


def test_a_doubled_model_reply_ships_once_and_is_remembered_once(env):
    env.gen.reply = BASE + BASE
    result = env.run("love", "mujhe bahut akela feel ho raha hai", language="hinglish")
    assert result.status == "answered" and result.reply == BASE
    assert env.history("love", result.session_token)[-1] == BASE


def test_a_real_doubled_reply_goes_through_the_graph_once(env):
    row = DATA["doubled"][2]
    env.gen.reply = row["reply"]
    result = env.run("love", row["prompt"] or "mujhe bahut akela feel ho raha hai", language="hinglish")
    assert result.status == "answered" and find_repetition(result.reply) is None and len(result.reply) < len(row["reply"])


OFF_TOPIC = ["write a python function to reverse a string", "paneer butter masala recipe batao",
             "cricket score batao", "solve this equation 3x + 5 = 20", "what is the capital of France",
             "who won the world cup in 2011"]


@pytest.mark.parametrize("message", OFF_TOPIC)
def test_plainly_off_topic_messages_are_refused_before_any_model_call(env, message):
    result = env.run("love", message)
    assert result.status == "refused" and result.reason.startswith("out_of_domain:") and env.gen.calls == []


@pytest.mark.parametrize("message", ["draft a message to my girlfriend saying sorry", "how to approach an girl",
                                     "How to start a conversation with someone",
                                     "Agar kisi se baat krni ho toh kya krna chahiye"])
def test_in_domain_messages_the_lexicon_cannot_place_reach_the_model(env, message):
    env.gen.reply = "Say hello with a real question about something they like, then listen to the answer."
    result = env.run("love", message)
    assert result.status == "answered" and len(env.gen.calls) == 1


def test_the_marker_instruction_is_only_in_the_prompt_of_an_unverified_turn(env):
    env.run("love", "how to approach an girl")
    assert OUT_OF_SCOPE_MARKER in env.gen.calls[-1]["messages"][0]["content"]
    env.run("love", "Meri girlfriend mujhse naraz hai", language="hinglish")
    assert OUT_OF_SCOPE_MARKER not in env.gen.calls[-1]["messages"][0]["content"]


def test_the_marker_never_reaches_the_user_even_on_a_verified_turn(env):
    env.gen.reply = f"{OUT_OF_SCOPE_MARKER}"
    result = env.run("love", "Meri girlfriend mujhse naraz hai", language="hinglish")
    assert "OUT_OF_SCOPE" not in result.reply and result.status == "refused"


def test_the_other_personas_unverified_turn_also_honours_the_marker(env):
    env.gen.reply = OUT_OF_SCOPE_MARKER
    result = env.run("career", "tell me something interesting")
    assert result.status == "refused" and result.reason == "out_of_scope_marker"


@pytest.mark.parametrize("message", ["India vs Australia ka match kaun jeeta", "tell me about black holes",
                                     "explain how photosynthesis works", "suggest a good movie to watch tonight"])
def test_off_topic_messages_no_deterministic_rule_catches_are_refused_through_the_models_marker(env, message):
    # No explicit task/entity for the rules, no lexicon signal: the model decides, and says so with the marker.
    env.gen.reply = OUT_OF_SCOPE_MARKER
    result = env.run("love", message)
    assert result.status == "refused" and result.reason == "out_of_scope_marker" and result.persisted is False
    assert "OUT_OF_SCOPE" not in result.reply and "relationship" in result.reply.lower()
