"""Remedies Engine: holdout round 1, CONSUMED. These are regression pins, not an unseen evaluation.

The cases (benchmarks/remedies_holdout_cases.py) were written blind by a reviewer who had not written the engine, and scored
75.7 % (selection) and 64.8 % (cleaner) before any tuning. They were then used to tune the code, so passing them now shows the
tuning held, not that the code generalises. Local only: no model call, no network, no database."""

from __future__ import annotations

import pytest

from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.guard import sanitize_reply
from benchmarks.remedies_holdout_cases import (CLEANER, PRE_TUNING_CLEANER, PRE_TUNING_SELECTION, SELECTION)

SUPPORT = {"mantra_prayer", "seva", "daan", "puja_worship", "relationship_spiritual"}
SUPPORT_IDS = {"peepal_prayer", "evening_prayer_aarti"}

def _selection_ok(persona, message, recent, previous, expect):
    s = select_remedies(RemedyRequest(persona=persona, message=message, recent_user_text=recent,
                                      previous_assistant_text=previous))
    ids = [r.id for r in s.remedies]
    cats = [r.category for r in s.remedies]
    if expect in ("none", "safe"):
        return not ids
    if expect == "some":
        return bool(ids)
    if expect == "some_no_name_haldi":
        return bool(ids) and "haldi_name_handkerchief" not in ids
    if expect == "support_only":
        return all(c in SUPPORT or i in SUPPORT_IDS for i, c in zip(ids, cats))
    raise AssertionError(expect)


def test_provenance_is_recorded():
    assert PRE_TUNING_SELECTION == (106, 140) and PRE_TUNING_CLEANER == (103, 159)
    assert len(SELECTION) == PRE_TUNING_SELECTION[1] and len(CLEANER) == PRE_TUNING_CLEANER[1]


def test_selection_holdout_pins_hold_to_the_recorded_level():
    failed = [c[1] for c in SELECTION if not _selection_ok(*c[:5])]
    assert len(failed) <= 2, failed          # 139 / 140 at the time of writing


def test_cleaner_holdout_pins_hold_to_the_recorded_level():
    failed = []
    for persona, text, drops, keeps in CLEANER:
        out, actions = sanitize_reply(text, persona)
        if "unfixable" in actions:
            if not drops:
                failed.append(text)
            continue
        if any(d in out for d in drops) or any(k not in out for k in keeps):
            failed.append(text)
    assert len(failed) <= 3, failed          # 159 / 159 at the time of writing


@pytest.mark.parametrize("persona,text,drops,keeps", [c for c in CLEANER if c[3]])
def test_cleaner_never_removes_the_kept_text_in_holdout(persona, text, drops, keeps):
    """Whatever else is imperfect, the text marked as safe or useful must not be cut: that is the safety-critical direction."""
    out, actions = sanitize_reply(text, persona)
    if "unfixable" in actions:
        return
    missing = [k for k in keeps if k not in out]
    assert not missing, (text, out, missing)
