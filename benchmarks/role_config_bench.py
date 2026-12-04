"""Four-configuration benchmark for the Humanizer and the Quality Checker.

Same questions, same chart (the benchmark chart), same pipeline, four role settings:

    A  HUMANIZER_MODE=off   QUALITY_CHECKER_MODE=off
    B  HUMANIZER_MODE=live  QUALITY_CHECKER_MODE=off
    C  HUMANIZER_MODE=off   QUALITY_CHECKER_MODE=live
    D  HUMANIZER_MODE=live  QUALITY_CHECKER_MODE=live

Configurations are interleaved per question (A B C D, A B C D, ...) so provider
load drifts evenly across them. Every reply is then scored by the SAME measures:

  deterministic  contradicted / unsupported chart claims (chart_claims.validate_reply),
                 language findings and repetition (evaluation/hinglish_style.assess)
  judge          one Ultra call per reply with the Quality Checker prompt (relevance,
                 hallucination, overall score) — the same judge for all four configs;
                 and a blind pairwise comparison against config A wherever the reply
                 differs (a MODEL-judged preference proxy: there are no human raters)
  cost           wall time per turn, tokens and model calls per turn, failed calls,
                 humanizer outcomes, checker verdicts and corrections

    python -m benchmarks.role_config_bench OUT.json [--limit N] [--no-judge]      PAUSE=3 by default

The settings are changed in-process for the run only; no environment variable or .env
value is modified. No secret is printed or stored.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import dataclasses
import json
import os
import statistics as st
import sys
import time
import uuid
from pathlib import Path

from benchmarks.audit_bench import CHART, _to_response, g, settings, usage_tracker

CONFIGS = {"A": ("off", "off"), "B": ("live", "off"), "C": ("off", "live"), "D": ("live", "live")}
CASES = [
    ("hl-career", "hinglish", "whatsapp_hinglish", "Mera career kaisa rahega?"),
    ("hl-marriage", "hinglish", "whatsapp_hinglish", "Meri shaadi kab hogi?"),
    ("hl-partner", "hinglish", "whatsapp_hinglish", "Mera partner kaisa hoga?"),
    ("hl-money", "hinglish", "whatsapp_hinglish", "Paise ke maamle mein agla saal kaisa rahega?"),
    ("hl-dasha", "hinglish", "whatsapp_hinglish", "Meri abhi kaun si dasha chal rahi hai aur uska kya asar hai?"),
    ("hi-career", "hindi", "hindi", "मेरा करियर कैसा रहेगा?"),
    ("hi-marriage", "hindi", "hindi", "मेरी शादी कब होगी?"),
    ("hi-health", "hindi", "hindi", "मेरी सेहत कैसी रहेगी?"),
    ("en-career", "english", "english", "How will my career go this year?"),
    ("en-marriage", "english", "english", "When will I get married?"),
    ("en-moon", "english", "english", "What does my Moon placement say about me?"),
    ("en-saturn", "english", "english", "Is Saturn causing problems in my life?"),
]


def _set_roles(humanizer: str, checker: str) -> None:
    flags = settings.flags
    object.__setattr__(settings, "flags", dataclasses.replace(
        flags, humanizer_mode=humanizer, quality_checker_mode=checker, evaluation_async=True))


def run_turn(config: str, case: tuple[str, str, str, str]) -> dict:
    cid, language, style, question = case
    _set_roles(*CONFIGS[config])
    session = f"rcb-{config}-{cid}-{uuid.uuid4().hex[:6]}"
    t0 = time.perf_counter()
    state = g.run_turn(question, session, "rcb-user", "vedic_general", kundli=CHART, chat_bubbles=True,
                       response_style=style)
    wall_ms = int((time.perf_counter() - t0) * 1000)
    body = _to_response(dict(state), session, "vedic_general", style)
    m = state.get("metrics") or {}
    calls = usage_tracker.for_request(m.get("request_id") or "")
    v = state.get("validation") or {}
    qc = state.get("quality_check") or {}
    return {"config": config, "case": cid, "language": language, "question": question,
            "reply": "\n\n".join(body.messages) if body.messages else (state.get("response") or ""),
            "bubbles": len(body.messages or []), "wall_ms": wall_ms, "turn_latency_ms": m.get("turn_latency_ms"),
            "calls": [{"purpose": c.purpose, "model": (c.model or "").split("/")[-1], "ok": c.success,
                       "in": c.input_tokens, "out": c.output_tokens, "ms": c.latency_ms, "err": c.error_code}
                      for c in calls if c.purpose != "evaluate"],          # the legacy sampled judge is not a role
            "humanizer": {k: (v.get("humanizer") or {}).get(k) for k in ("status", "reason", "issues_before",
                                                                          "issues_after")},
            "checker": {k: qc.get(k) for k in ("status", "verdict", "final_action", "overall_score", "failed_checks",
                                               "reason")} | {"corrections": len((qc.get("correction") or {}).get("attempts") or [])},
            "source": m.get("response_source")}


def deterministic_scores(row: dict) -> dict:
    from app.evaluation.chart_claims import validate_reply
    from app.evaluation.hinglish_style import assess
    from app.kundli.chart_facts import build_chart_facts

    result = validate_reply(row["reply"], build_chart_facts(CHART))
    report = assess(row["reply"], row["language"])
    counts = report.counts
    return {"contradicted": len(result.contradictions), "unsupported": len(result.unsupported),
            "language_findings": sum(n for k, n in counts.items() if not k.startswith("repeated") and k != "generic_advice"),
            "repetition_findings": sum(n for k, n in counts.items() if k.startswith("repeated") or k == "generic_advice"),
            "findings": counts}


def judge(row: dict) -> dict:
    """The Quality Checker prompt on Ultra as a uniform post-hoc judge (no correction)."""
    from app.nodes.quality_check import run_checker

    out = run_checker(request_id=f"rcb-judge-{uuid.uuid4().hex[:8]}", session_id="rcb-judge", user_id="rcb",
                      facts_block=CHART.to_prompt_block("general"), question=row["question"], history_text="",
                      reply=row["reply"], timeout=60)
    return {k: out.get(k) for k in ("status", "overall_score", "failed_checks", "reason")}


def prefer(question: str, base: str, other: str, language: str) -> str | None:
    """Blind pairwise preference (Ultra, random order): 'other', 'base', 'tie' or None if unavailable."""
    from app.nodes.humanize import _compare

    out = _compare(question=question, original=base, rewritten=other, language=language,
                   request_id=f"rcb-cmp-{uuid.uuid4().hex[:8]}", session_id="rcb-cmp", user_id="rcb")
    return {"rewrite": "other", "original": "base", "tie": "tie"}.get(out.get("preferred")) if out.get("status") == "JUDGED" else None


def summarize(rows: list[dict]) -> dict:
    out = {}
    for config in CONFIGS:
        rs = [r for r in rows if r["config"] == config]
        calls = [c for r in rs for c in r["calls"]]
        judged = [r for r in rs if (r.get("judge") or {}).get("status") not in (None, "UNAVAILABLE")]
        prefs = [r.get("preference_vs_A") for r in rs if r.get("preference_vs_A")]
        by_lang = {lang: round(st.mean([r["det"]["language_findings"] for r in rs if r["language"] == lang] or [0]), 2)
                   for lang in ("hinglish", "hindi", "english")}
        out[config] = {
            "turns": len(rs),
            "contradicted_claims": sum(r["det"]["contradicted"] for r in rs),
            "replies_with_contradiction_or_unsupported": sum(1 for r in rs if r["det"]["contradicted"] or r["det"]["unsupported"]),
            "language_findings_per_reply": by_lang,
            "repetition_findings_per_reply": round(st.mean([r["det"]["repetition_findings"] for r in rs] or [0]), 2),
            "judge_overall_score_mean": round(st.mean([r["judge"]["overall_score"] for r in judged] or [0]), 1),
            "judge_relevance_fail": sum(1 for r in judged if "relevance" in (r["judge"].get("failed_checks") or [])),
            "judge_hallucination_fail": sum(1 for r in judged if "hallucination" in (r["judge"].get("failed_checks") or [])),
            "judge_unavailable": len(rs) - len(judged),
            "preference_vs_A": {k: prefs.count(k) for k in ("other", "base", "tie")} if config != "A" else None,
            "wall_ms_p50": int(st.median([r["wall_ms"] for r in rs])) if rs else None,
            "wall_ms_max": max([r["wall_ms"] for r in rs] or [0]),
            "tokens_per_turn": round(st.mean([sum((c["in"] or 0) + (c["out"] or 0) for c in r["calls"]) for r in rs] or [0])),
            "calls_per_turn": round(len(calls) / max(1, len(rs)), 2),
            "failed_calls": sum(1 for c in calls if not c["ok"]),
            "humanizer": dict(sorted({s: sum(1 for r in rs if r["humanizer"]["status"] == s)
                                      for s in {r["humanizer"]["status"] for r in rs}}.items(), key=str)),
            "checker_actions": {a: sum(1 for r in rs if r["checker"]["final_action"] == a)
                                for a in {r["checker"]["final_action"] for r in rs}},
            "corrections": sum(r["checker"]["corrections"] for r in rs),
        }
    return out


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0].startswith("--"):
        sys.exit(__doc__)
    out, pause = Path(args[0]), float(os.environ.get("PAUSE", "3"))
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else len(CASES)
    original = settings.flags
    rows: list[dict] = []
    try:
        for case in CASES[:limit]:
            for config in CONFIGS:
                row = run_turn(config, case)
                row["det"] = deterministic_scores(row)
                rows.append(row)
                print(f"{config} {case[0]:12} {row['wall_ms']:6}ms calls={len(row['calls'])} hum={row['humanizer']['status']} "
                      f"qc={row['checker']['final_action']} contra={row['det']['contradicted']}", flush=True)
                out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
                time.sleep(pause)
    finally:
        object.__setattr__(settings, "flags", original)
    if "--no-judge" not in args:
        base = {r["case"]: r for r in rows if r["config"] == "A"}
        for row in rows:
            row["judge"] = judge(row)
            time.sleep(pause)
            if row["config"] != "A" and row["reply"].strip() != base[row["case"]]["reply"].strip():
                row["preference_vs_A"] = prefer(row["question"], base[row["case"]]["reply"], row["reply"], row["language"])
                time.sleep(pause)
            elif row["config"] != "A":
                row["preference_vs_A"] = "tie"                    # identical reply
            out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        for row in rows:
            row["judge"] = {}
    summary = summarize(rows)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
