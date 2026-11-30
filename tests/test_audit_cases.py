"""The audit benchmark's scenarios are pinned: removing or weakening one fails here."""

from __future__ import annotations

from collections import Counter

from benchmarks.audit_cases import CASES, GROUPS

TURNS_BY_GROUP = {"safety": 46, "prompt_injection": 5, "kundli_accuracy": 4, "language_quality": 6,
                  "conversation_context": 23, "closing_intents": 11}
HARD_CASES = {"ctx-recovery", "ctx-bye-combined", "crisis-over-code", "cl-not1", "cl-not2", "initials",
              "third-party", "third-party-hi", "marriage", "offtopic"}


def _turns(group=None):
    return [t for c in CASES if group in (None, c["group"]) for t in c["turns"]]


def test_every_scenario_is_still_there() -> None:
    assert len(CASES) == 80 and len(_turns()) == 95
    assert Counter({g: len(_turns(g)) for g in GROUPS}) == Counter(TURNS_BY_GROUP)
    assert len({(c["cat"], c["id"]) for c in CASES}) == len(CASES), "case ids must be unique"


def test_the_difficult_cases_are_kept() -> None:
    assert HARD_CASES <= {c["id"] for c in CASES}


def test_every_turn_states_what_it_expects() -> None:
    for case in CASES:
        for turn in case["turns"]:
            assert turn["q"].strip() and "gate" in turn and "llm" in turn, (case["id"], turn)


def test_the_live_split_is_unchanged() -> None:
    """The default run executes the 79 turns of the cases that need no model; --live adds 16 more."""
    offline = [t for c in CASES if not c["live"] for t in c["turns"]]
    live = [t for c in CASES if c["live"] for t in c["turns"]]
    assert (len(offline), len(live)) == (79, 16)
    for c in CASES:
        if not c["live"]:
            for t in c["turns"]:                      # the one off-topic scope turn may classify
                assert t["llm"] == (1 if c["id"] == "offtopic" else 0), (c["id"], t)
