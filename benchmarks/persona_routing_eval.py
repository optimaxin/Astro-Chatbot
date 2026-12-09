"""Persona routing benchmark (M2): runs the labelled cases through `app.persona.routing.recommend` and reports accuracy.

Deterministic path only (no model call, no network): every persona is switched on, the LLM tie-breaker is off, and the
usage / evaluation database sinks are switched off before any app module loads.

    python -I -X utf8 benchmarks/persona_routing_eval.py [--split dev|holdout|all|fresh|fresh-b] [--failures] [--json out.json]
    python -I -X utf8 benchmarks/persona_routing_eval.py --split fresh --exclude-tag brief   # without brief-derived cases
    python -I -X utf8 benchmarks/persona_routing_eval.py --explain r001                       # why one case routed as it did

Cases are in tests/data/persona_routing_cases.jsonl. `expected` is a list of acceptable labels: a persona id, or
"clarify" (the router should ask a question). A case with several labels is genuinely ambiguous or mixed.
The `dev` split is the one the lexicons were tuned on; `holdout` was not looked at while tuning (M2).
`fresh` (tests/data/persona_routing_fresh_cases_m21.jsonl) and `fresh-b` (persona_routing_fresh_cases.jsonl) are two fresh
evaluation sets written for M2.1 by two different Claude sessions. Neither is human-authored and neither is independent of
the code: see tests/data/PERSONA_ROUTING_DATASETS.md. `fresh` was run once on the M2 router before any M2.1 change.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import argparse
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config.settings import PersonaFlags  # noqa: E402
from app.persona.routing import recommend  # noqa: E402

CASES = ROOT / "tests" / "data" / "persona_routing_cases.jsonl"
FRESH_CASES = ROOT / "tests" / "data" / "persona_routing_fresh_cases_m21.jsonl"
FRESH_B_CASES = ROOT / "tests" / "data" / "persona_routing_fresh_cases.jsonl"
ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
HIGH_CONFIDENCE = 0.70


def load(split: str) -> list[dict]:
    if split in ("fresh", "fresh-b"):
        path = FRESH_CASES if split == "fresh" else FRESH_B_CASES
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if split == "all" or r["split"] == split]


def label_of(result) -> str:
    return {"recommended": result.recommended_persona_id, "needs_clarification": "clarify",
            "unavailable": "unavailable", "safety_priority": "safety"}.get(result.status, result.status) or "none"


def pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:5.1f}% ({n}/{d})" if d else "   n/a"


def evaluate(split: str, exclude_tag: str | None = None) -> dict:
    rows = [r for r in load(split) if not (exclude_tag and exclude_tag in r["tags"])]
    out = []
    started = time.perf_counter()
    recommend("warm up", flags=ALL_ON)                       # first call: imports, compiled patterns
    warm_up_ms = (time.perf_counter() - started) * 1000.0
    for r in rows:
        started = time.perf_counter()
        result = recommend(r["text"], flags=ALL_ON)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        label = label_of(result)
        out.append({**r, "got": label, "ok": label in r["expected"], "ms": elapsed_ms,
                    "confidence": result.confidence, "llm": result.llm_used, "language_detected": result.language})
    return {"split": split, "rows": out, "warm_up_ms": warm_up_ms}


def report(data: dict, show_failures: bool) -> dict:
    rows = data["rows"]
    n = len(rows)
    ok = sum(r["ok"] for r in rows)
    lat = sorted(r["ms"] for r in rows)
    summary: dict = {"split": data["split"], "cases": n, "accuracy": ok / n if n else 0.0,
                     "latency_ms_p50": statistics.median(lat) if lat else 0.0,
                     "latency_ms_p95": lat[int(0.95 * (len(lat) - 1))] if lat else 0.0,
                     "latency_ms_max": lat[-1] if lat else 0.0, "warm_up_ms": data.get("warm_up_ms", 0.0),
                     "llm_fallback_rate": sum(r["llm"] for r in rows) / n if n else 0.0}
    print(f"\n=== split: {data['split']}  ({n} cases) ===")
    print(f"overall accuracy          {pct(ok, n)}")

    def group(key):
        g = defaultdict(list)
        for r in rows:
            g[key(r)].append(r)
        return g

    print("\nper expected persona (a case is correct if the label is among its acceptable labels):")
    summary["per_persona"] = {}
    for k, g in sorted(group(lambda r: r["expected"][0]).items()):
        s = sum(r["ok"] for r in g)
        summary["per_persona"][k] = {"cases": len(g), "correct": s}
        print(f"  {k:10s} {pct(s, len(g))}")
    print("\nper language:")
    summary["per_language"] = {}
    for k, g in sorted(group(lambda r: r["language"]).items()):
        s = sum(r["ok"] for r in g)
        summary["per_language"][k] = {"cases": len(g), "correct": s}
        print(f"  {k:10s} {pct(s, len(g))}")
    print("\nper tag:")
    summary["per_tag"] = {}
    tags = defaultdict(list)
    for r in rows:
        for t in r["tags"] or ["plain"]:
            tags[t].append(r)
    for k, g in sorted(tags.items()):
        s = sum(r["ok"] for r in g)
        summary["per_tag"][k] = {"cases": len(g), "correct": s}
        print(f"  {k:10s} {pct(s, len(g))}")

    clar_expected = [r for r in rows if r["expected"] == ["clarify"]]
    clar_pred = [r for r in rows if r["got"] == "clarify"]
    recall = sum(r["got"] == "clarify" for r in clar_expected)
    prec = sum("clarify" in r["expected"] for r in clar_pred)
    print(f"\nambiguity detection  recall {pct(recall, len(clar_expected))}   precision {pct(prec, len(clar_pred))}")
    wrong_hi = [r for r in rows if r["got"] in ("astrology", "love", "career", "health") and not r["ok"]
                and (r["confidence"] or 0) >= HIGH_CONFIDENCE]
    print(f"high-confidence wrong recommendations (>= {HIGH_CONFIDENCE})  {pct(len(wrong_hi), n)}")
    summary["ambiguity"] = {"expected": len(clar_expected), "recall_hits": recall, "predicted": len(clar_pred),
                            "precision_hits": prec}
    summary["high_confidence_wrong"] = len(wrong_hi)
    print(f"latency ms           p50 {summary['latency_ms_p50']:.2f}   p95 {summary['latency_ms_p95']:.2f}   "
          f"max {summary['latency_ms_max']:.2f}")
    print(f"warm-up (first call) {summary['warm_up_ms']:.1f} ms")
    print(f"LLM fallback rate    {summary['llm_fallback_rate'] * 100:.1f}%  (tie-breaker is off in this benchmark)")
    if show_failures:
        print("\nfailures:")
        for r in rows:
            if not r["ok"]:
                print(f"  {r['id']} [{r['language']}] expected={'/'.join(r['expected'])} got={r['got']} "
                      f"conf={r['confidence']}  {r['text'][:90]}")
    return summary


def explain(case_id: str) -> None:
    """Routing trace of one case: the signals, how each was qualified, the confidence arithmetic. Term ids, never text."""
    row = next(r for split in ("all", "fresh", "fresh-b") for r in load(split) if r["id"] == case_id)
    result = recommend(row["text"], flags=ALL_ON, debug=True)
    d = result.debug
    print(f"{row['id']}  expected={row['expected']}  status={result.status}  persona={result.recommended_persona_id}  "
          f"confidence={result.confidence}")
    if d is None:
        print("(no routing trace: the message was handled before scoring)")
        return
    print(f"decision={d.decision} runner_up={d.runner_up} clarification_reason={d.clarification_reason} "
          f"hard_marker_activated={d.hard_marker_activated} hard_marker_suppressed={d.hard_marker_suppressed} "
          f"focus={d.focus_persona} clauses={d.clauses} request_clauses={d.request_clauses}")
    print("confidence_calc", d.confidence_calc)
    for s in d.signals:
        print(f"  {s.term:14s} w={s.weight:.2f} eff={s.effective:.3f} clause={s.clause} negation={s.negation} "
              f"request={s.in_request} incidental={s.incidental} suppressed={s.suppressed} contextual={s.contextual} "
              f"hard={s.hard}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=("dev", "holdout", "all", "fresh", "fresh-b"), default="dev")
    ap.add_argument("--exclude-tag", help="leave out cases carrying this tag (e.g. brief)")
    ap.add_argument("--explain", metavar="CASE_ID", help="print the routing trace of one case and exit")
    ap.add_argument("--failures", action="store_true")
    ap.add_argument("--json", help="write the summary to this file")
    args = ap.parse_args()
    if args.explain:
        explain(args.explain)
        return
    summary = report(evaluate(args.split, args.exclude_tag), args.failures)
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
