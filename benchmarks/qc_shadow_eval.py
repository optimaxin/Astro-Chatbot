"""Quality Checker reliability run: real answers, SHADOW mode, nothing shipped.

    python -m benchmarks.qc_shadow_eval run    OUT.json [--limit N]
    python -m benchmarks.qc_shadow_eval retry  OUT.json     (re-check, alone, the verdicts lost to 429 / guard skips)
    python -m benchmarks.qc_shadow_eval report OUT.json

`run` takes every turn of benchmarks/kundli_quality_cases.py (112 turns: English, Hinglish, Hindi, and the
multi-turn conversations with language switches), generates the answer with the production graph
(Humanizer and Quality Checker off), then hands the validated answer to `quality_check_node` in
QUALITY_CHECKER_MODE=shadow (sample rate 1.0, in this process only): the verdict is recorded and the
reply is never changed, exactly as in production shadow mode.

For a turn whose verdict is CONFIRMED_ERROR the live path is DRY-RUN on a copy (correction by the primary
model, deterministic validation, one re-check) to measure whether a correction would have succeeded.
That copy is never shipped.

Saved per turn: the answer, the verdict with every issue exactly as the checker wrote it (check, reported
and final severity, quote, evidence, description, verification flags, downgrade reason), the dry-run
correction, calls, tokens, latency, and the reliability counters (timeouts, guard activations, circuit
state). Resumes where it stopped. No environment variable or .env value is modified.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import json
import os
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

from benchmarks.audit_bench import CHART, ROOT, settings, usage_tracker
from benchmarks.replay_bench import _calls, _set, build_state, capture_turn

STYLE = {"english": "english", "hinglish": "whatsapp_hinglish", "hindi": "hindi"}


def turns() -> list[dict]:
    import importlib.util

    spec = importlib.util.spec_from_file_location("kq_cases", ROOT / "benchmarks" / "kundli_quality_cases.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kq_cases"] = mod
    spec.loader.exec_module(mod)
    out = []
    for conv in mod.CONVERSATIONS:
        for i, t in enumerate(conv.turns):
            # The Hinglish and Hindi single-turn groups both number "hi-01"...: the group is part of the id and
            # of the session (the first 2026-11-20 run shared one session between them; the saved rows keep that).
            out.append({"id": f"{conv.group}:{conv.id}#{i}", "conversation": f"{conv.group}:{conv.id}", "turn": i, "group": conv.group,
                        "question": t.question, "language": t.language, "style": STYLE[t.language], "topic": t.topic})
    return out


def _tokens(calls: list[dict], purpose: str) -> tuple[int, int]:
    mine = [c for c in calls if c["purpose"] == purpose]
    return sum(c["in"] for c in mine), sum(c["out"] for c in mine)


def run(out: Path, limit: int | None, pause: float) -> None:
    from app.llm.reliability import breaker, checker_guard
    from app.nodes.quality_check import quality_check_node

    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"rows": []}
    rows, done = data["rows"], {r["id"] for r in data["rows"]}
    original_flags, saved_eval = settings.flags, settings.enable_evaluation
    object.__setattr__(settings, "enable_evaluation", False)
    sessions: dict[str, str] = {}
    try:
        for t in turns()[:limit]:
            if t["id"] in done:
                continue
            _set(humanizer_mode="off", quality_checker_mode="off", concise_rewrite_mode="off", evaluation_async=False)
            session = sessions.setdefault(t["conversation"], f"qcs-{os.getpid()}-{t['conversation']}")
            got = capture_turn(t["question"], session, t["style"])
            item = {**t, **got}
            row: dict = {**t, "answer": got["original"], "intent": got["intent"], "source": got["source"],
                         "primary_tokens": got["primary_tokens"]}
            if got["source"] in ("primary", "fallback") and got["original"].strip():
                _set(quality_checker_mode="shadow", quality_checker_sample_rate=1.0, evaluation_async=False)
                state = build_state(item, "S")
                wall = time.perf_counter()
                qc = quality_check_node(state).get("quality_check") or {}
                row["shadow_wall_ms"] = int((time.perf_counter() - wall) * 1000)
                row["checker"] = qc
                calls = _calls(state["request_id"])
                row["checker_tokens"] = _tokens(calls, "quality_check")
                if qc.get("status") == "CONFIRMED_ERROR":
                    # What the live gate WOULD have done, on a copy: never shipped.
                    _set(quality_checker_mode="live")
                    live_state = build_state(item, "L")
                    live = quality_check_node(live_state)
                    row["dry_run"] = {"quality_check": live.get("quality_check"), "artifacts": live.get("qc_artifacts"),
                                      "final": live.get("response", item["original"])}
                    lc = _calls(live_state["request_id"])
                    row["dry_run_tokens"] = {p: _tokens(lc, p) for p in ("quality_check", "qc_correction")}
                    row["dry_run_latency_ms"] = {p: sum(c["ms"] or 0 for c in lc if c["purpose"] == p)
                                                 for p in ("quality_check", "qc_correction")}
            else:
                row["checker"] = {"status": "SKIPPED", "reason": f"not_model_generated:{got['source']}"}
            row["guard"] = {"opened": checker_guard.opened, "skipped": checker_guard.skipped, "state": checker_guard.state()}
            row["circuit"] = breaker.snapshot(settings.reliability.circuit_cooldown_seconds)
            rows.append(row)
            out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
            c = row["checker"]
            print(f"{t['id']:10} {t['language']:8} {c.get('status', '-'):17} {c.get('latency_ms', 0):6}ms "
                  f"{c.get('reason') or ''}", flush=True)
            time.sleep(pause)
    finally:
        object.__setattr__(settings, "flags", original_flags)
        object.__setattr__(settings, "enable_evaluation", saved_eval)


def retry(out: Path, pause: float, redo_dry: bool = False) -> None:
    """Re-evaluate, ALONE (no other model traffic, so no shared rate limit), the saved answers whose checker
    verdict was lost to infrastructure (429, guard skip, invalid output) or whose dry-run correction was.
    The first attempt stays in the row as `first_attempt`; nothing else about the row changes."""
    from app.llm.llm_factory import ROLE_MAIN, _role_config
    from app.llm.reliability import checker_guard
    from app.nodes.quality_check import quality_check_node

    data = json.loads(out.read_text(encoding="utf-8"))
    rows, main = data["rows"], _role_config(ROLE_MAIN).model
    original_flags = settings.flags
    try:
        for idx, row in enumerate(rows):
            qc = row.get("checker") or {}
            lost_verdict = qc.get("status") == "UNAVAILABLE"
            lost_dry = qc.get("status") == "CONFIRMED_ERROR" and (
                redo_dry or (row.get("dry_run") or {}).get("quality_check", {}).get("final_action") == "shipped_validated")
            if not (lost_verdict or lost_dry):
                continue
            history = []
            for prev in rows[:idx]:
                if prev["conversation"] == row["conversation"] and prev.get("group") == row.get("group") and prev.get("answer"):
                    history += [{"role": "user", "content": prev["question"]}, {"role": "assistant", "content": prev["answer"]}]
            item = {"id": row["id"], "question": row["question"], "style": row["style"], "intent": row.get("intent"),
                    "answer_depth": "normal", "language": {"language": row["language"]}, "model_used": main,
                    "validation": {"action": "none"}, "history": history[-4:], "original": row["answer"]}
            row.setdefault("first_attempt", {"checker": qc, "dry_run": row.get("dry_run")})
            row.setdefault("retries", []).append({"checker": qc, "policy": "single quick retry after a 429" if
                                                  settings.reliability.optional_rate_limit_retry_seconds else "none"})
            checker_guard.reset()
            _set(quality_checker_mode="shadow", quality_checker_sample_rate=1.0, evaluation_async=False)
            state = build_state(item, "R")
            wall = time.perf_counter()
            new = quality_check_node(state).get("quality_check") or {}
            row["shadow_wall_ms"] = int((time.perf_counter() - wall) * 1000)
            row["checker"] = new
            row["checker_tokens"] = _tokens(_calls(state["request_id"]), "quality_check")
            row.pop("dry_run", None)
            if new.get("status") == "CONFIRMED_ERROR":
                time.sleep(pause)
                _set(quality_checker_mode="live")
                live_state = build_state(item, "RL")
                live = quality_check_node(live_state)
                row["dry_run"] = {"quality_check": live.get("quality_check"), "artifacts": live.get("qc_artifacts"),
                                  "final": live.get("response", item["original"])}
                lc = _calls(live_state["request_id"])
                row["dry_run_tokens"] = {p: _tokens(lc, p) for p in ("quality_check", "qc_correction")}
                row["dry_run_latency_ms"] = {p: sum(c["ms"] or 0 for c in lc if c["purpose"] == p)
                                             for p in ("quality_check", "qc_correction")}
            out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{row['id']:10} {qc.get('status')}/{qc.get('reason')} -> {new.get('status')} {new.get('latency_ms', 0)}ms {new.get('reason') or ''}", flush=True)
            time.sleep(pause)
    finally:
        object.__setattr__(settings, "flags", original_flags)


def _pct(values: list[float], q: float) -> int | None:
    values = sorted(values)
    return int(values[min(len(values) - 1, int(q * len(values)))]) if values else None


def validator_agrees(quote: str) -> str:
    """Objective ground truth where the deterministic claim validator can give it."""
    from app.evaluation.chart_claims import validate_reply
    from app.kundli.chart_facts import build_chart_facts
    from app.prompts.roles.quality_checker import _BEYOND_PLACEMENT

    res = validate_reply(quote, build_chart_facts(CHART))
    if _BEYOND_PLACEMENT.search(quote) and not res.contradictions:
        return "needs_review"            # a lord / Dasha claim: the validator cannot clear it
    if res.contradictions:
        return "true_positive:validator_contradiction"
    if res.claims and all(c.status == "verified" for c in res.claims):
        return "false_positive:validator_verified"
    return "needs_review"


def reverify(rows: list[dict]) -> int:
    """Apply the CURRENT verification rules (no model call) to the issues the checker actually wrote: each
    stored issue keeps what the checker reported (check, reported severity, quote, evidence, description)
    and is re-decided. Returns how many turns changed verdict. The dry-run corrections stay as they ran."""
    from app.kundli.chart_facts import build_chart_facts
    from app.prompts.roles.quality_checker import RawIssue, RawVerdict, verify_issues

    facts, block, changed = build_chart_facts(CHART), CHART.to_prompt_block("general"), 0
    for row in rows:
        qc = row.get("checker") or {}
        if not qc.get("issues"):
            continue
        raw = RawVerdict(status="evaluated", overall_score=qc.get("overall_score") or 0, issues=[
            RawIssue(check=i["check"], severity=i["reported_severity"], quote=i["quote"], evidence=i["evidence"],
                     description=i["description"]) for i in qc["issues"]])
        v = verify_issues(raw, row["answer"], block, facts)
        new_status = v.classification
        if new_status != qc["status"]:
            changed += 1
            qc["status_before_reverify"] = qc["status"]
            qc["status"] = qc["verdict"] = new_status
        qc["issues"] = [dict(i.as_dict(), quote=i.quote[:120], evidence=i.evidence[:120]) for i in v.issues]
        qc["issue_counts"] = v.counts()
    return changed


def report(out: Path) -> dict:
    rows = json.loads(out.read_text(encoding="utf-8"))["rows"]
    changed = reverify(rows)
    checked = [r for r in rows if r["checker"].get("status") not in ("SKIPPED", None)]
    status = Counter(r["checker"]["status"] for r in checked)
    avail = [r for r in checked if r["checker"]["status"] != "UNAVAILABLE"]
    reasons = Counter(r["checker"].get("reason") for r in checked if r["checker"]["status"] == "UNAVAILABLE")
    issues = [i for r in avail for i in r["checker"].get("issues") or []]
    lat = [r["checker"]["latency_ms"] for r in avail if r["checker"].get("latency_ms")]
    tok = [sum(r["checker_tokens"]) for r in checked if r.get("checker_tokens")]
    confirmed = [(r, i) for r in avail for i in r["checker"].get("issues") or [] if i["severity"] == "CONFIRMED_ERROR"]
    dry = [r for r in rows if r.get("dry_run")]
    corr = Counter((r["dry_run"]["quality_check"] or {}).get("final_action") for r in dry)
    result = {
        "verdicts_changed_by_reverification": changed,
        "turns": len(rows), "eligible_model_answers": len(checked),
        "skipped_not_model_generated": len(rows) - len(checked),
        "verdicts": dict(status), "unavailable": len(checked) - len(avail), "unavailable_reasons": dict(reasons),
        "timeouts": reasons.get("timeout", 0),
        "guard_opened": max((r["guard"]["opened"] for r in rows if r.get("guard")), default=0),
        "guard_skipped_calls": max((r["guard"]["skipped"] for r in rows if r.get("guard")), default=0),
        "circuit_open_rows": sum(1 for r in checked if r["checker"].get("reason") == "circuit_open"),
        "issues_by_final_severity": dict(Counter(i["severity"] for i in issues)),
        "issues_by_reported_severity": dict(Counter(i["reported_severity"] for i in issues)),
        "downgrades": dict(Counter(i["downgraded"] for i in issues if i.get("downgraded"))),
        "issues_by_check": dict(Counter(i["check"] for i in issues)),
        "confirmed_error_turns": len({(r["group"], r["id"]) for r, _ in confirmed}),
        "confirmed_error_rate": f"{len({(r['group'], r['id']) for r, _ in confirmed})}/{len(avail)}",
        "confirmed_validator_triage": dict(Counter(validator_agrees(i["quote"]) for _, i in confirmed)),
        "dry_run_correction": {"attempted": len(dry), "actions": dict(corr),
                               "recheck_statuses": dict(Counter(((r["dry_run"]["quality_check"] or {}).get("correction") or {})
                                                                .get("recheck", {}).get("status") for r in dry))},
        "checker_latency_ms": {"p50": _pct(lat, .5), "p90": _pct(lat, .9), "p99": _pct(lat, .99), "max": max(lat, default=None),
                               "mean": int(st.mean(lat)) if lat else None},
        "checker_tokens_per_call": {"mean_total": int(st.mean(tok)) if tok else None,
                                    "mean_in": int(st.mean([r["checker_tokens"][0] for r in checked if r.get("checker_tokens")] or [0])),
                                    "mean_out": int(st.mean([r["checker_tokens"][1] for r in checked if r.get("checker_tokens")] or [0]))},
        "primary_tokens_per_turn_mean": int(st.mean([r["primary_tokens"] for r in rows if r.get("primary_tokens")] or [0])),
    }
    return result


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Quality Checker reliability run (shadow mode)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("out", type=Path)
    p.add_argument("--limit", type=int, default=None)
    p = sub.add_parser("report")
    p.add_argument("out", type=Path)
    p = sub.add_parser("retry")
    p.add_argument("out", type=Path)
    p.add_argument("--redo-dry", action="store_true", help="redo every CONFIRMED_ERROR dry-run with the current code")
    a = ap.parse_args()
    if a.cmd == "retry":
        retry(a.out, float(os.environ.get("PAUSE", "8")), a.redo_dry)
    elif a.cmd == "run":
        run(a.out, a.limit, float(os.environ.get("PAUSE", "1")))
    else:
        print(json.dumps(report(a.out), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
