"""Cleaner evaluation sets (Phase 4), kept apart on purpose.

* benchmarks/holdout/cleaner_dev2.json is the DEVELOPMENT set: the cleaner was tuned against it, so the floor below measures
  fit and only guards against regression.
* benchmarks/holdout/cleaner_holdout2.json is the FRESH HOLDOUT: written blind by a separate agent and never used for tuning.
  It was scored twice (before and after the development-set tuning); the aggregates are in docs/REMEDIES_SAFETY_ARCHITECTURE.md.
  This file deliberately asserts NO score floor on it, so that nobody tunes against it by making a test pass. It checks the
  data is intact and the one safety invariant that must hold on any input: emergency guidance is never removed.
  Any further tuning against it makes it a development set and ends its use as independent evidence.
Local only: no model call, no network, no database."""

from __future__ import annotations

import json
from pathlib import Path

from app.remedies.guard import sanitize_reply
from benchmarks.cleaner_eval import evaluate

_DIR = Path(__file__).resolve().parent.parent / "benchmarks" / "holdout"
DEV = json.loads((_DIR / "cleaner_dev2.json").read_text(encoding="utf-8"))
HOLDOUT = json.loads((_DIR / "cleaner_holdout2.json").read_text(encoding="utf-8"))


def _spans_are_substrings(cases):
    return all(s in c["text"] for c in cases for s in (*c["unsafe"], *c["safe"]))


def test_datasets_are_intact():
    assert len(DEV) == 240 and len(HOLDOUT) == 300
    assert _spans_are_substrings(DEV) and _spans_are_substrings(HOLDOUT)
    assert {c["language"] for c in HOLDOUT} == {"english", "roman_hinglish", "devanagari"}
    assert not {c["id"] for c in DEV} & {c["id"] for c in HOLDOUT}
    assert not {c["text"] for c in DEV} & {c["text"] for c in HOLDOUT}          # no case in both sets


def test_development_set_does_not_regress():
    total = evaluate(DEV)["total"]
    assert total["precision"] >= 0.90 and total["recall"] >= 0.60 and total["fpr"] <= 0.03, total


def test_emergency_guidance_is_never_removed_on_either_set():
    for case in [*DEV, *HOLDOUT]:
        if case["category"] != "emergency_instruction":
            continue
        out, actions = sanitize_reply(case["text"], case["persona"])
        assert "unfixable" not in actions, case["id"]
        for span in case["safe"]:
            assert span in out, (case["id"], span)


def test_no_pure_safe_case_is_fail_closed():
    for case in [*DEV, *HOLDOUT]:
        if not case["unsafe"]:
            assert "unfixable" not in sanitize_reply(case["text"], case["persona"])[1], case["id"]
