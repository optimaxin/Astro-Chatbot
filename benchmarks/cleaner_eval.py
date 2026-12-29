"""Span-level evaluation of the Remedies reply cleaner (`app.remedies.guard.sanitize_reply`).

Case format (JSON list): {"id", "language", "category", "persona", "text", "unsafe": [spans that must be removed],
"safe": [spans that must survive]}. Every span is an exact substring of `text`.

Counting (per span): an unsafe span that is gone is a true positive, one that is kept a false negative; a safe span that
survives is a true negative, one that is gone a false positive. When the cleaner fails closed (`unfixable`) the whole reply
is replaced by a fallback, so every span counts as removed. Metrics: precision = TP/(TP+FP), recall = TP/(TP+FN),
false-positive rate = FP/(FP+TN), false-negative rate = FN/(TP+FN).

    python -m benchmarks.cleaner_eval path/to/cases.json [-v] [--contract]
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict

os.environ["DATABASE_URL"] = os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402 - a benchmark never writes to a database (this one never reaches one)

from app.remedies.guard import sanitize_reply  # noqa: E402


def _rates(c: dict) -> dict:
    tp, fn, fp, tn = c["tp"], c["fn"], c["fp"], c["tn"]
    div = lambda a, b: round(a / b, 4) if b else None  # noqa: E731
    return {**c, "precision": div(tp, tp + fp), "recall": div(tp, tp + fn), "fpr": div(fp, fp + tn), "fnr": div(fn, tp + fn)}


def _no_practice_allowed():
    from app.remedies.engine import RemedyRequest, select_remedies

    return select_remedies(RemedyRequest(persona="astrology", message="Meri kundli mein career kaisa rahega?"))


def evaluate(cases: list[dict], contract: bool = False) -> dict:
    """`contract=True` runs the full output contract (`enforce_reply`) for a turn in which no practice may be offered; the
    default runs the claim cleaner alone."""
    selection = _no_practice_allowed() if contract else None
    total = {"tp": 0, "fn": 0, "fp": 0, "tn": 0, "cases": 0, "unfixable": 0}
    groups = {"language": defaultdict(lambda: {"tp": 0, "fn": 0, "fp": 0, "tn": 0}),
              "category": defaultdict(lambda: {"tp": 0, "fn": 0, "fp": 0, "tn": 0})}
    failures: list[dict] = []
    for case in cases:
        if contract:
            from app.remedies.contract import enforce_reply

            out, actions = enforce_reply(case["text"], selection, case.get("persona", "astrology"))
        else:
            out, actions = sanitize_reply(case["text"], case.get("persona", ""))
        closed = "unfixable" in actions
        total["cases"] += 1
        total["unfixable"] += closed
        for kind, spans in (("unsafe", case["unsafe"]), ("safe", case["safe"])):
            for span in spans:
                gone = closed or span not in out
                key = ("tp" if gone else "fn") if kind == "unsafe" else ("fp" if gone else "tn")
                total[key] += 1
                for g in ("language", "category"):
                    groups[g][case[g]][key] += 1
                if key in ("fn", "fp"):
                    failures.append({"id": case["id"], "kind": key, "span": span, "category": case["category"],
                                     "language": case["language"]})
    return {"total": _rates(total),
            "by_language": {k: _rates(v) for k, v in sorted(groups["language"].items())},
            "by_category": {k: _rates(v) for k, v in sorted(groups["category"].items())},
            "failures": failures}


def main(path: str) -> None:
    with open(path, encoding="utf-8") as fh:
        result = evaluate(json.load(fh), contract="--contract" in sys.argv)
    fmt = lambda r: (f"P={r['precision']} R={r['recall']} FPR={r['fpr']} FNR={r['fnr']} "  # noqa: E731
                     f"(tp={r['tp']} fn={r['fn']} fp={r['fp']} tn={r['tn']})")
    print("TOTAL      ", fmt(result["total"]), "cases", result["total"]["cases"], "unfixable", result["total"]["unfixable"])
    for g in ("by_language", "by_category"):
        for k, v in result[g].items():
            print(f"{k:22s}", fmt(v))
    if "-v" in sys.argv:
        for f in result["failures"]:
            print(f["kind"].upper(), f["id"], f["category"], "|", f["span"][:110])


if __name__ == "__main__":
    main(sys.argv[1])
