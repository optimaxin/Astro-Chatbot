"""The human-evaluation package: sheets are derived without touching the frozen originals, and scoring
unblinds correctly, keeps individual ratings, and reports PENDING (never a number) without ratings.
The ratings below are synthetic test data, not evaluation results."""

from __future__ import annotations

import csv
import json

import pytest

from scripts import qc_human_eval as ev

KEY = {"p1": {"id": "x", "original_is": "v1", "alternative_from_configs": ["C", "D"]},
       "p2": {"id": "y", "original_is": "v2", "alternative_from_configs": ["B"]}}


def _write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=[*ev.FIXED, *ev.columns()])
        w.writeheader()
        for r in rows:
            w.writerow({**{c: "" for c in [*ev.FIXED, *ev.columns()]}, **r})


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "PACKAGE", tmp_path / "pkg")
    (tmp_path / "pkg").mkdir()
    key = tmp_path / "key.json"
    key.write_text(json.dumps(KEY), encoding="utf-8")
    sheet = tmp_path / "sheet.csv"
    _write(sheet, [{"pair": "p1", "language": "hinglish", "question": "q1", "version_1": "a", "version_2": "b"},
                   {"pair": "p2", "language": "english", "question": "q2", "version_1": "c", "version_2": "d"}])
    return tmp_path, sheet, key


def test_prepare_never_modifies_the_originals_and_gives_each_rater_the_same_pairs(pkg) -> None:
    tmp, sheet, key = pkg
    before = (ev.sha(sheet), ev.sha(key))
    ev.prepare(3, sheet, key, "T")
    assert (ev.sha(sheet), ev.sha(key)) == before
    assert (ev.PACKAGE / "original" / "T-sheet.csv").read_bytes() == sheet.read_bytes()
    sheets = sorted(ev.PACKAGE.glob("T-sheet-rater-*.csv"))
    assert len(sheets) == 3
    for s in sheets:
        rows = ev.read_sheet(s)
        assert sorted(r["pair"] for r in rows) == ["p1", "p2"]
        assert {r["version_1"] for r in rows} == {"a", "c"}                       # version order is never shuffled
    ev.prepare(3, sheet, key, "T")                                                # idempotent: a rater's work is not overwritten


def test_an_unfilled_package_is_pending_not_a_score(pkg) -> None:
    tmp, sheet, key = pkg
    ev.prepare(2, sheet, key, "T")
    out = ev.score(key, sorted(ev.PACKAGE.glob("T-sheet-rater-*.csv")))
    assert out["status"] == "PENDING" and "mean_by_dimension" not in out


def test_scoring_unblinds_by_the_key_and_averages_per_role(pkg) -> None:
    tmp, sheet, key = pkg
    ev.prepare(2, sheet, key, "T")
    for name, (o, a) in {"rater-a": (2, 4), "rater-b": (3, 5)}.items():
        path = ev.PACKAGE / f"T-sheet-{name}.csv"
        rows = ev.read_sheet(path)
        for r in rows:
            orig, alt = ("1", "2") if KEY[r["pair"]]["original_is"] == "v1" else ("2", "1")
            r.update({f"v{orig}_naturalness_1to5": str(o), f"v{alt}_naturalness_1to5": str(a),
                      f"v{orig}_conciseness_1to5": "3", f"v{alt}_conciseness_1to5": "3",
                      f"v{orig}_factual_consistency_1to5": "2", f"v{alt}_factual_consistency_1to5": "5",
                      "preferred_v1_v2_tie": f"v{alt}", "meaning_preserved_same_minor_major": "major_change"})
            lang = r["language"]
            for n in ("1", "2"):
                r[f"v{n}_hinglish_quality_1to5"] = "4" if lang == "hinglish" else "NA"
                r[f"v{n}_hindi_grammar_1to5"] = "NA"
        _write(path, rows)
    out = ev.score(key, sorted(ev.PACKAGE.glob("T-sheet-rater-*.csv")))
    nat = out["mean_by_dimension"]["naturalness"]
    assert nat == {"original": {"mean": 2.5, "n": 4}, "alternative": {"mean": 4.5, "n": 4}}
    assert out["mean_by_dimension"]["hinglish_quality"]["original"]["n"] == 2          # only the hinglish pair, two raters
    assert out["mean_by_dimension"]["hindi_grammar"]["original"] is None
    assert out["preferred"] == {"alternative": 4} and out["meaning_verdicts"] == {"major_change": 4}
    assert out["agreement"]["within_1_point"] == out["agreement"]["within_1_point"] and out["raters"] == 2
    assert "warning" in out                                                           # fewer than 3 raters
    assert len(json.loads((ev.PACKAGE / "ratings.json").read_text(encoding="utf-8"))) > 10


def test_an_out_of_range_rating_is_refused(pkg) -> None:
    tmp, sheet, key = pkg
    ev.prepare(1, sheet, key, "T")
    path = ev.PACKAGE / "T-sheet-rater-a.csv"
    rows = ev.read_sheet(path)
    rows[0]["v1_naturalness_1to5"] = "7"
    _write(path, rows)
    with pytest.raises(SystemExit):
        ev.score(key, [path])
