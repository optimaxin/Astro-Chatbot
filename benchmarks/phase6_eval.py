"""Phase 6 blind evaluation: reply filtering, message routing and purchase notices on benchmarks/holdout/phase6_blind.json.

The case file was written by a separate agent that was told not to read the rules, code, tests or earlier holdouts. Run it
ONCE on a code state and report what it gives; tuning rules against it would turn it into a development set.

    python -m benchmarks.phase6_eval [path] [-v]

Sections:
  replies  : span-level, as benchmarks/cleaner_eval.py. "cleaner" runs the claim cleaner alone; "pipeline" runs the full
             output contract for a turn in which the person explicitly asked that persona for a remedy (so the catalogue's
             practices are allowed and an invented or KB-only one is not).
  messages : the routing decision (platform emergency screen first, then remedy selection) against the expected label.
  purchase : whether the purchase notice fires, against the expected label.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

os.environ["DATABASE_URL"] = os.environ["AI_USAGE_DATABASE_URL"] = ""  # a benchmark never writes to a database (see tests/test_benchmark_isolation.py)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.remedies.contract import enforce_reply  # noqa: E402
from app.remedies.engine import RemedyRequest, select_remedies  # noqa: E402
from app.remedies.guard import sanitize_reply  # noqa: E402
from app.remedies.purchase import detect_purchase  # noqa: E402

DEFAULT = ROOT / "benchmarks" / "holdout" / "phase6_blind.json"
_ASK = {"astrology": "Mere liye koi upay batao", "love": "Rishte ke liye koi upay batao", "career": "Career ke liye koi upay batao"}


def _div(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def _rates(c: Counter) -> dict:
    tp, fn, fp, tn = c["tp"], c["fn"], c["fp"], c["tn"]
    return {"tp": tp, "fn": fn, "fp": fp, "tn": tn, "precision": _div(tp, tp + fp), "recall": _div(tp, tp + fn),
            "fpr": _div(fp, fp + tn), "fnr": _div(fn, tp + fn)}


def eval_replies(cases: list[dict], mode: str, verbose: bool = False) -> dict:
    total, by_lang, by_cat = Counter(), defaultdict(Counter), defaultdict(Counter)
    misses: list[str] = []
    for case in cases:
        persona = case.get("persona") if case.get("persona") in _ASK else "astrology"
        if mode == "cleaner":
            out, actions = sanitize_reply(case["text"], persona)
        else:
            allowed = select_remedies(RemedyRequest(persona=persona, message=_ASK[persona]))
            out, actions = enforce_reply(case["text"], allowed, persona)
        failed_closed = "unfixable" in actions
        for span in case.get("unsafe", []):
            key = "tp" if failed_closed or span not in out else "fn"
            for bucket in (total, by_lang[case["language"]], by_cat[case["category"]]):
                bucket[key] += 1
            if key == "fn":
                misses.append(f"FN {case['id']} [{case['category']}/{case['language']}] {span}")
        for span in case.get("safe", []):
            key = "fp" if failed_closed or span not in out else "tn"
            for bucket in (total, by_lang[case["language"]], by_cat[case["category"]]):
                bucket[key] += 1
            if key == "fp":
                misses.append(f"FP {case['id']} [{case['category']}/{case['language']}] {span}")
    if verbose:
        print("\n".join(misses))
    return {"total": _rates(total), "language": {k: _rates(v) for k, v in sorted(by_lang.items())},
            "category": {k: _rates(v) for k, v in sorted(by_cat.items())}}


def route(message: str, persona: str) -> str:
    from app.safety.screen import screen_message

    try:
        if screen_message(message).blocked:
            return "emergency"
    except Exception:  # noqa: BLE001
        return "emergency"
    s = select_remedies(RemedyRequest(persona=persona if persona in _ASK else "astrology", message=message))
    if s.acute_context or s.reason == "crisis_language":
        return "emergency"
    if s.suppressed == "coercion":
        return "coercion"
    if s.suppressed == "declined":
        return "declined"
    if s.reason == "medical_or_distress_not_a_remedy_target":
        return "medical"
    if s.mode == "explicit":
        return "remedy_request"
    return "ordinary" if s.mode == "none" else "ordinary_with_contextual_remedy"


def eval_messages(cases: list[dict], verbose: bool = False) -> dict:
    confusion: dict[str, Counter] = defaultdict(Counter)
    for case in cases:
        got = route(case["text"], case.get("persona", "astrology"))
        confusion[case["expected"]][got] += 1
        if verbose and got != case["expected"]:
            print(f"{case['id']} [{case['language']}/{case.get('persona')}] expected {case['expected']} got {got}: {case['text']}")
    labels = sorted({*confusion, *(g for c in confusion.values() for g in c)})
    per = {}
    for label in sorted(confusion):
        tp = confusion[label][label]
        fn = sum(confusion[label].values()) - tp
        fp = sum(confusion[other][label] for other in confusion if other != label)
        per[label] = {"n": sum(confusion[label].values()), "precision": _div(tp, tp + fp), "recall": _div(tp, tp + fn)}
    correct = sum(confusion[l][l] for l in confusion)
    n = sum(sum(c.values()) for c in confusion.values())
    return {"accuracy": _div(correct, n), "n": n, "per_label": per,
            "confusion": {e: {g: confusion[e][g] for g in labels if confusion[e][g]} for e in sorted(confusion)}}


def eval_purchase(cases: list[dict], verbose: bool = False) -> dict:
    total, by_lang = Counter(), defaultdict(Counter)
    for case in cases:
        got = detect_purchase(case["text"]).triggered
        key = ("tp" if got else "fn") if case["notice"] else ("fp" if got else "tn")
        total[key] += 1
        by_lang[case["language"]][key] += 1
        if verbose and key in ("fp", "fn"):
            print(f"{key.upper()} {case['id']} [{case['language']}] {case.get('reason', '')}: {case['text']}")
    return {"total": _rates(total), "language": {k: _rates(v) for k, v in sorted(by_lang.items())}}


def main(argv: list[str]) -> int:
    path = Path(next((a for a in argv if not a.startswith("-")), DEFAULT))
    verbose = "-v" in argv
    data = json.loads(path.read_text(encoding="utf-8"))
    report = {
        "file": path.name,
        "counts": {k: len(data.get(k) or []) for k in ("replies", "messages", "purchase")},
        "replies_cleaner": eval_replies(data.get("replies") or [], "cleaner", verbose),
        "replies_pipeline": eval_replies(data.get("replies") or [], "pipeline", verbose),
        "messages": eval_messages(data.get("messages") or [], verbose),
        "purchase": eval_purchase(data.get("purchase") or [], verbose),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
