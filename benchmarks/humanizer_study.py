"""Why does the Humanizer not improve replies that really contain unnatural Hinglish? An evidence study.

    python -m benchmarks.humanizer_study gate    CASES.json
    python -m benchmarks.humanizer_study run     CASES.json OUT.json --prompt v3|v4 [--split dev|held] [--provider nvidia|anthropic]
    python -m benchmarks.humanizer_study qcstyle CASES.json OUT.json --prompt current|style
    python -m benchmarks.humanizer_study report  OUT.json [OUT.json ...]

CASES.json holds generated replies (real pipeline output) annotated by a SINGLE reviewer (the author of this
change; not independent, not a native-speaker panel) with the wrong spans and their category, plus replies
with no defect. Nothing here is a substitute for the human rating package.

gate     is the Humanizer's "already natural" gate (`language_issues`) open on a reply with annotated defects?
run      ungated: ask the Humanizer about every case through the PRODUCTION attempt (same guard, same acceptance
         rules), and record whether the model changed the text, whether the rewrite was accepted, how many
         annotated spans are gone and what the deterministic detector says before and after.
qcstyle  does the Quality Checker report STYLE_ISSUE on defective replies, and not on clean ones (these
         findings are what lets a reply the detector cannot see reach the Humanizer)?

Prompt variants are applied in-process only. Dev cases may be used to write a variant; held cases are not.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import json
import os
import re
import statistics as st
import sys
import time
import uuid
from pathlib import Path

from benchmarks.audit_bench import CHART, settings
from benchmarks.replay_bench import _set

STYLE = {"english": "english", "hinglish": "whatsapp_hinglish", "hindi": "hindi"}

V4_PROMPT_ADDITION = """

HOW TO WORK (read every message, then fix, then check):
1. For each message look for these defects, which are the ones that make a reply sound machine-made:
   - an English sentence or a long English phrase inside a Hinglish/Hindi reply -> say it in the reply's own language (common English words such as career, health, partner, daily life stay);
   - a made-up or misspelt word ("samaybadh", "sambhavnaye", "laya sakti hai") -> the word a person would type;
   - a heavy, Sanskritised or Urdu-formal word nobody uses in chat ("prathamik karak", "pradan", "upasthit", "rozmarra ki zindagi") -> the everyday word ("daily life", "main karak", "milna");
   - a wrong verb form or agreement ("chali rahi hai" for a Dasha that is running now = "chal rahi hai"; "opportunities milegi" = "milenge"; "aa raha hai" for a feminine Antardasha = "aa rahi hai");
   - Hindi numerals like "1वाँ भाव" -> "पहला भाव" (pehla/doosra/teesra, or 1st/2nd in Hinglish);
   - the same opening used again and again ("Rozmarra mein iska matlab hai ...") -> vary it or drop it;
   - the same point explained twice (a placement stated, then restated) -> say it once, in the better sentence.
2. Fix every defect you found, with the smallest edit that sounds natural. Do not rewrite sentences that have no defect.
3. A message with none of these defects stays exactly as written. Only if NO message has a defect, return the reply unchanged.

EXAMPLES (wording only; not chart data)
Input: ["Rozmarra ki zindagi mein iska matlab hai ki aapko paisay ke liye mehnat karni padti hai.", "Is samay aap samaybadh tareeke se kaam karenge, isliye kharcha unneeded na badhayein."]
Output: ["Daily life mein iska matlab hai ki aapko paise ke liye mehnat karni padti hai.", "Is samay aap time par kaam karenge, isliye kharcha zyada na badhayein."]
Input: ["Aapko apni baat clear tareeke se rakhni chahiye.", "Apni baat clear rakhna zaroori hai, isse galatfehmi kam hoti hai.", "Keep your tone calm and polite.", "Ye cheez aapke liye faydemand sabit hoti rahi hai."]
Output: ["Aapko apni baat clear tareeke se rakhni chahiye, isse galatfehmi kam hoti hai.", "Apna tone shaant aur polite rakhein.", "Ye cheez aapke liye faydemand rahi hai."]
Input: ["आपके लिए 1वाँ और 6वाँ भाव महत्वपूर्ण है।"]
Output: ["आपके लिए पहला और छठा भाव महत्वपूर्ण है।"]"""

STYLE_QC_RULE = ("- Report each real wording defect as a STYLE_ISSUE (at most 3, with the exact words in \"quote\"): an English sentence "
                 "inside a Hinglish or Hindi reply, a made-up or misspelt word, a heavy Sanskritised word nobody uses in chat, a wrong "
                 "verb form or gender, the same opening or explanation repeated. A natural reply has none. Do not report the same "
                 "problem twice.")


def load(path: Path, split: str | None) -> list[dict]:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    return [c for c in cases if split in (None, c.get("split"))]


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[\wऀ-ॿ]+", s.lower()))


def detector(text: str, language: str, previous: tuple[str, ...] = ()) -> list[str]:
    from app.evaluation.hinglish_style import assess

    return [f.category for f in assess(text, language, previous).findings]


def gate(cases: list[dict]) -> dict:
    rows = [(c, detector(c["text"], c["language"])) for c in cases if c["language"] != "english"]
    bad = [(c, f) for c, f in rows if c["defects"]]
    clean = [(c, f) for c, f in rows if not c["defects"]]
    by_cat: dict[str, list[int]] = {}
    for c, f in bad:
        for d in c["defects"]:
            v = by_cat.setdefault(d["category"], [0, 0])
            v[1] += 1
            v[0] += bool(f)
    return {"defective_replies": len(bad), "gate_open_on_defective": sum(bool(f) for _, f in bad),
            "clean_replies": len(clean), "gate_open_on_clean": sum(bool(f) for _, f in clean),
            "annotated_defects": sum(len(c["defects"]) for c, _ in bad),
            "defects_the_detector_names_at_all": sum(1 for c, f in bad for d in c["defects"] if f and _span_in_findings(d, c)),
            "recall_by_category_replies_with_any_finding": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())},
            "findings_seen": sorted({x for _, f in bad for x in f})}


def _span_in_findings(defect: dict, case: dict) -> bool:
    from app.evaluation.hinglish_style import assess

    spans = [_norm(f.span) for f in assess(case["text"], case["language"], ()).findings]
    d = _norm(defect["span"])
    return any(d and (d in s or s in d) for s in spans if s)


def run(cases_path: Path, out: Path, prompt: str, split: str | None, pause: float, hints_from: Path | None = None,
       provider: str = "nvidia") -> None:
    from app.llm.usage_tracker import usage_tracker
    from app.nodes import humanize
    from app.kundli.chart_facts import build_chart_facts
    from app.prompts.roles import humanizer as role

    base = role.HUMANIZER_SYSTEM_PROMPT
    if prompt == "v4":
        role.HUMANIZER_SYSTEM_PROMPT = base.replace("Do NOT force a rewrite. If a message is already natural, keep it exactly as it is. "
                                                    "If the whole reply is already natural, return it unchanged: that is the right answer.",
                                                    "Do NOT rewrite what is already natural.") + V4_PROMPT_ADDITION
        assert role.HUMANIZER_SYSTEM_PROMPT != base
    facts, rows = build_chart_facts(CHART), []
    hints_by_id: dict[str, tuple[str, ...]] = {}
    if hints_from:
        # The Quality Checker's style findings, in the production format (check: description), only for the
        # replies it flagged. Only those replies are run: this measures what the hint path would deliver.
        from app.nodes.qc_correction import _states_no_chart_claim

        for r in json.loads(hints_from.read_text(encoding="utf-8"))["rows"]:
            hs = tuple(f"{i['check']}: {i['description']}"[:200] for i in r["style_issues"]
                       if _states_no_chart_claim(i["description"], facts))[:4]
            if hs:
                hints_by_id[r["id"]] = hs
    original_flags = settings.flags
    _set(humanizer_mode="live", evaluation_async=False, humanizer_min_issues=1, humanizer_provider=provider)
    saved_rel = settings.reliability
    import dataclasses

    object.__setattr__(settings, "reliability", dataclasses.replace(saved_rel, advisory_guard_threshold=10_000))
    try:
        for c in load(cases_path, split):
            if hints_from and c["id"] not in hints_by_id:
                continue
            lang = c["language"]
            before = detector(c["text"], lang)
            rid = f"hs-{uuid.uuid4().hex[:8]}"
            for attempt in range(4):
                # The study measures what the model does when it answers, not the provider's bad minutes: an
                # infrastructure failure (429, 5xx, timeout) is waited out and asked again, up to 3 times.
                report, rewritten = humanize._attempt(
                    mode="live", text=c["text"], language=lang, issues=len(before), facts=facts, style_id=STYLE[lang],
                    request_id=rid, session_id="hs", user_id="hs", question=c["question"],
                    state={"question": c["question"], "history": [], "kundli": CHART}, previous=(),
                    hints=hints_by_id.get(c["id"], ()))
                if report["status"] not in ("failed", "skipped"):
                    break
                print(f"   infrastructure failure ({report.get('reason')}), waiting", flush=True)
                time.sleep(20)
            changed = bool(rewritten) and " ".join(rewritten.split()) != " ".join(c["text"].split())
            spans = [d for d in c["defects"] if _norm(d["span"]) in _norm(c["text"])]
            fixed = [d for d in spans if rewritten and _norm(d["span"]) not in _norm(rewritten)]
            # Real usage for this case's humanizer call(s), keyed by the same request_id passed to
            # `_attempt` above — not an estimate (see `usage.py`'s `run` subcommand for the aggregate).
            calls = [u for u in usage_tracker.for_request(rid) if u.purpose == "humanize"]
            usage = {"model": calls[-1].model if calls else None,
                     "input_tokens": sum(u.input_tokens or 0 for u in calls),
                     "output_tokens": sum(u.output_tokens or 0 for u in calls),
                     "cost_usd": sum(u.total_cost_usd or 0.0 for u in calls),
                     "calls": len(calls)}
            rows.append({"id": c["id"], "language": lang, "split": c.get("split"), "prompt": prompt, "provider": provider,
                         "defects": len(c["defects"]),
                         "gate_open": bool(before), "status": report["status"], "reason": report.get("reason"),
                         "changed": changed, "accepted": report["status"] in ("applied", "unchanged"),
                         "applied": report["status"] == "applied", "spans_fixed": len(fixed), "spans_present": len(spans),
                         "findings_before": len(before), "findings_after": report.get("issues_after"),
                         "text": c["text"], "rewritten": rewritten, "ms": report.get("ms"), "usage": usage})
            print(f"{c['id']:14} {lang:8} gate={bool(before)!s:5} {report['status']:10} {str(report.get('reason'))[:28]:28} "
                  f"fixed {len(fixed)}/{len(spans)}", flush=True)
            out.write_text(json.dumps({"prompt": prompt, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
            time.sleep(pause)
    finally:
        role.HUMANIZER_SYSTEM_PROMPT = base
        object.__setattr__(settings, "flags", original_flags)
        object.__setattr__(settings, "reliability", saved_rel)
        usage_rows = [r["usage"] for r in rows if r.get("usage")]
        in_tok = sum(u["input_tokens"] for u in usage_rows)
        out_tok = sum(u["output_tokens"] for u in usage_rows)
        cost = sum(u["cost_usd"] for u in usage_rows)
        models = sorted({u["model"] for u in usage_rows if u["model"]})
        usage_summary = {"provider": provider, "cases": len(rows), "calls": sum(u["calls"] for u in usage_rows),
                         "models": models, "input_tokens": in_tok, "output_tokens": out_tok,
                         "cost_usd": cost, "cost_is_priced": cost > 0 or (in_tok == 0 and out_tok == 0)}
        out.with_name(out.stem + "-usage.json").write_text(json.dumps(usage_summary, indent=1), encoding="utf-8")
        print(f"usage: {in_tok} in / {out_tok} out tokens, ${cost:.4f} "
              f"({'priced' if usage_summary['cost_is_priced'] else 'UNPRICED — $0 is not a real cost'}), models={models}",
              flush=True)


def qcstyle(cases_path: Path, out: Path, prompt: str, split: str | None, pause: float) -> None:
    from app.kundli.chart_facts import build_chart_facts
    from app.nodes.quality_check import evaluate
    from app.prompts.roles import quality_checker as role

    base = role.QUALITY_SYSTEM_PROMPT
    if prompt == "style":
        old = "- Do not report style as an error. Do not report the same problem twice."
        assert old in base
        role.QUALITY_SYSTEM_PROMPT = base.replace(old, STYLE_QC_RULE)
    import dataclasses

    facts, rows = build_chart_facts(CHART), []
    saved_rel = settings.reliability
    object.__setattr__(settings, "reliability", dataclasses.replace(saved_rel, advisory_guard_threshold=10_000))
    try:
        for c in load(cases_path, split):
            for attempt in range(4):
                o, v = evaluate(request_id=f"qs-{uuid.uuid4().hex[:8]}", session_id="qs", user_id="qs",
                                facts_block=CHART.to_prompt_block("general"), question=c["question"], history_text="",
                                reply=c["text"], timeout=40, facts=facts)
                if o["status"] != "UNAVAILABLE" or o.get("reason") == "invalid_output":
                    break
                print(f"   infrastructure failure ({o.get('reason')}), waiting", flush=True)
                time.sleep(15)
            style = [i for i in (o.get("issues") or []) if i["severity"] == "STYLE_ISSUE"]
            rows.append({"id": c["id"], "language": c["language"], "defects": len(c["defects"]), "prompt": prompt,
                         "status": o["status"], "reason": o.get("reason"), "style_issues": style,
                         "other": [i for i in (o.get("issues") or []) if i["severity"] != "STYLE_ISSUE"],
                         "style_quote_hits": sum(1 for d in c["defects"] for i in style
                                                 if _norm(d["span"]) and (_norm(d["span"]) in _norm(i["quote"]) or _norm(i["quote"]) in _norm(d["span"]))),
                         "tokens": [x for x in [o.get("latency_ms")]]})
            print(f"{c['id']:14} defects={len(c['defects'])} style={len(style)} {o['status']} {o.get('reason') or ''}", flush=True)
            out.write_text(json.dumps({"prompt": prompt, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
            time.sleep(pause)
    finally:
        role.QUALITY_SYSTEM_PROMPT = base
        object.__setattr__(settings, "reliability", saved_rel)


def report(paths: list[Path]) -> dict:
    out = {}
    for p in paths:
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data["rows"]
        if rows and "style_issues" in rows[0]:
            bad, clean = [r for r in rows if r["defects"]], [r for r in rows if not r["defects"]]
            out[p.name] = {"defective": len(bad), "flagged_style": sum(bool(r["style_issues"]) for r in bad),
                           "style_quotes_hitting_an_annotated_span": sum(r["style_quote_hits"] for r in bad),
                           "clean": len(clean), "clean_flagged_style": sum(bool(r["style_issues"]) for r in clean),
                           "unavailable": sum(r["status"] == "UNAVAILABLE" for r in rows)}
            continue
        bad, clean = [r for r in rows if r["defects"]], [r for r in rows if not r["defects"]]
        out[p.name] = {
            "prompt": data["prompt"], "defective": len(bad), "clean": len(clean),
            "defective_changed_by_model": sum(r["changed"] for r in bad), "defective_accepted": sum(r["applied"] for r in bad),
            "defective_unchanged_ok": sum(r["status"] == "unchanged" for r in bad),
            "defective_rejected": {k: sum(1 for r in bad if r["status"] == "discarded" and str(r["reason"]).split(":")[0] == k)
                                   for k in sorted({str(r["reason"]).split(":")[0] for r in bad if r["status"] == "discarded"})},
            "annotated_spans_fixed_in_applied": f"{sum(r['spans_fixed'] for r in bad if r['applied'])}/{sum(r['spans_present'] for r in bad)}",
            "annotated_spans_fixed_in_all_model_output": f"{sum(r['spans_fixed'] for r in bad)}/{sum(r['spans_present'] for r in bad)}",
            "clean_changed_by_model": sum(r["changed"] for r in clean), "clean_applied": sum(r["applied"] for r in clean),
            "clean_rejected": sum(r["status"] == "discarded" for r in clean),
            "failed_calls": sum(r["status"] in ("failed", "skipped") for r in rows),
            "latency_ms_p50": int(st.median([r["ms"] for r in rows if r["ms"]] or [0]))}
    return out


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Humanizer evidence study")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate"); g.add_argument("cases", type=Path)
    r = sub.add_parser("run"); r.add_argument("cases", type=Path); r.add_argument("out", type=Path)
    r.add_argument("--prompt", choices=["v3", "v4"], default="v3"); r.add_argument("--split", default=None)
    r.add_argument("--hints-from", type=Path, default=None)
    r.add_argument("--provider", choices=["nvidia", "anthropic"], default="nvidia")
    q = sub.add_parser("qcstyle"); q.add_argument("cases", type=Path); q.add_argument("out", type=Path)
    q.add_argument("--prompt", choices=["current", "style"], default="current"); q.add_argument("--split", default=None)
    p = sub.add_parser("report"); p.add_argument("outs", type=Path, nargs="+")
    a = ap.parse_args()
    pause = float(os.environ.get("PAUSE", "3"))
    if a.cmd == "gate":
        print(json.dumps(gate(load(a.cases, None)), ensure_ascii=False, indent=1))
    elif a.cmd == "run":
        run(a.cases, a.out, a.prompt, a.split, pause, a.hints_from, a.provider)
    elif a.cmd == "qcstyle":
        qcstyle(a.cases, a.out, a.prompt, a.split, pause)
    else:
        print(json.dumps(report(a.outs), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
