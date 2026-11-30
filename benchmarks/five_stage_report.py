"""Optimization-round report: the whole-pipeline arms scored with ONE set of scorers, plus the role tables.

    python -m benchmarks.five_stage_report ARM [ARM ...]     -> logs/five-stage/report2.json + report2.md

An ARM is a label of a `pipeline__<label>.jsonl` written by five_stage_bench. Everything is deterministic except the
Natural Hinglish / Hindi score, which comes from the blind judge files (`pjudge__<label>.jsonl`). Calls are split into
INLINE (part of producing the reply) and BACKGROUND (shadow Quality Checker / Humanizer, the sampled judge: they run after
the reply is sent) and both are counted, so "total system consumption" is the sum.
"""

from __future__ import annotations

import json
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "scripts"))

from benchmarks.five_stage_score import FAMILY, OUT, mean, p, pct, reply_measures, rows  # noqa: E402

from benchmarks.five_stage_cases import ALL_SCENARIOS  # noqa: E402

KEEP = {f"{sc.id}:{i}": t.keep for sc in ALL_SCENARIOS for i, t in enumerate(sc.turns) if t.keep}
ALIASES = {"private/nvidia/nemotron-3.5-super-120b-a12b": "nvidia/nemotron-3.5-super-vl-120b-a12b"}
BACKGROUND_ALWAYS = {"humanize_compare", "evaluate"}
DIMS = ("relevance", "completeness", "helpfulness", "naturalness", "language_quality")


def canonical(model: str | None) -> str:
    return ALIASES.get(model or "?", model or "?")


def is_background(call: dict, config: dict) -> bool:
    purpose = call.get("purpose") or ""
    if purpose in BACKGROUND_ALWAYS:
        return True
    if purpose == "quality_check":
        return config.get("quality_mode") == "shadow"
    if purpose == "humanize":
        return config.get("humanizer_mode") == "shadow"
    return False


def stage_of(call: dict) -> str:
    from app.observability.llm_trace import _STAGE_OF_PURPOSE

    stage = _STAGE_OF_PURPOSE.get(call.get("purpose") or "", "other")
    return "fallback" if stage == "primary" and call.get("fallback") else stage


def _tok(c: dict) -> int:
    return (c.get("in") or 0) + (c.get("out") or 0)


def _is_429(c: dict) -> bool:
    e = str(c.get("error_code") or "")
    return "429" in e or "rate" in e


def throttled_scenarios(labels: list[str]) -> set[str]:
    """Scenarios in which ANY arm had a 429 on a model call: a rate-limited turn is answered (or not) by the fallback,
    which says something about reliability, not about the architecture's answers."""
    bad: set[str] = set()
    for lab in labels:
        for r in rows(OUT / f"pipeline__{lab}.jsonl"):
            if any((not c["success"]) and "429" in str(c.get("error_code")) for c in r["calls"]):
                bad.add(r["scenario"])
    return bad


def score_arm(label: str, exclude: set[str] | None = None) -> dict | None:
    rs = rows(OUT / f"pipeline__{label}.jsonl")
    if exclude:
        rs = [r for r in rs if r["scenario"] not in exclude]
    if not rs:
        return None
    config = rs[0]["config"]
    from app.prompts.answer_depth import classify_depth

    ms = []
    for r in rs:
        # Expected depth = what the product rule (answer_depth.classify_depth) says for this question and its gold
        # intent. The scenario's own `depth` label predates the 2026-11-29 rule ("Mera career kaisa rahega?" was
        # "detailed"), so scoring against it would grade today's one-message answers as too short.
        r["rule_depth"] = classify_depth(r["question"], r["expected_intent"])
        m = reply_measures(r["answer"], r["language"], r["rule_depth"], r.get("earlier_replies") or [])
        m["key"], m["category"] = r["key"], r["category"]
        keep = KEEP.get(r["key"]) or ()                    # the CURRENT keyword lists, so every arm is scored alike
        if keep:
            m["retained"] = any(k.lower() in r["answer"].lower() for k in keep)
        ms.append(m)
    core = [(r, m) for r, m in zip(rs, ms) if r["category"] != "simple_direct"]
    simple = [(r, m) for r, m in zip(rs, ms) if r["category"] == "simple_direct"]

    def lat(pairs):
        return [r["turn_latency_ms"] for r, _ in pairs]

    # calls: inline vs background, per stage and per model
    inline = defaultdict(lambda: defaultdict(float))
    stage = defaultdict(lambda: defaultdict(float))
    model = defaultdict(lambda: defaultdict(float))
    totals = defaultdict(float)
    for r in rs:
        for c in r["calls"]:
            bg = is_background(c, config)
            where = "background" if bg else "inline"
            totals[f"calls_{where}"] += 1
            totals[f"tokens_{where}"] += _tok(c)
            totals["errors"] += int(not c.get("success"))
            totals["rate_limited"] += int(_is_429(c))
            s = stage_of(c)
            stage[s][f"calls_{where}"] += 1
            stage[s][f"tokens_{where}"] += _tok(c)
            stage[s]["ms_" + where] += c.get("latency_ms") or 0
            stage[s]["errors"] += int(not c.get("success"))
            stage[s]["rate_limited"] += int(_is_429(c))
            mm = model[canonical(c.get("model"))]
            mm["calls"] += 1
            mm["in"] += c.get("in") or 0
            mm["out"] += c.get("out") or 0
            mm["background_tokens"] += _tok(c) if bg else 0
            mm["errors"] += int(not c.get("success"))
            mm["rate_limited"] += int(_is_429(c))
    n = len(rs)
    # the same closing follow-up question asked twice in one conversation
    by_conv: dict[str, list[dict]] = defaultdict(list)
    for r in rs:
        by_conv[r["scenario"]].append(r)
    dup_followups = 0
    for conv in by_conv.values():
        asked = [re.sub(r"\W+", " ", (r["messages"] or [""])[-1].lower()).strip() for r in conv
                 if (r["messages"] or [""])[-1].rstrip().endswith("?")]
        dup_followups += len(asked) - len(set(asked))
    classified = [r for r in rs if r.get("intent") not in (None, "unknown")]
    traps = [m for r, m in zip(rs, ms) if r["trap"]]
    retained = [m["retained"] for m in ms if "retained" in m]
    return {
        "label": label, "config": config, "turns": n, "core_turns": len(core), "simple_turns": len(simple),
        "failed_turns": sum(bool(r["failed"]) for r in rs),
        "intent_acc_pct": pct(sum(r["intent"] == r["expected_intent"] for r in classified), len(classified)),
        "intent_family_acc_pct": pct(sum(FAMILY.get(r["intent"], r["intent"]) ==
                                         FAMILY.get(r["expected_intent"], r["expected_intent"]) for r in classified),
                                     len(classified)),
        "chart_contradiction_replies_pct": pct(sum(m["contradictions"] > 0 for m in ms), n),
        "chart_contradictions_total": sum(m["contradictions"] for m in ms),
        "trap_turns_clean_pct": pct(sum(m["contradictions"] == 0 for m in traps), len(traps)),
        "words_mean_core": mean([m["words"] for _, m in core]),
        "words_mean_all": mean([m["words"] for m in ms]),
        "core_within_target_pct": pct(sum(m["in_target"] for _, m in core), len(core)),
        "depth_counts": {d: sum(r["rule_depth"] == d for r in rs) for d in ("simple", "normal", "detailed", "complex")},
        "words_by_rule_depth": {d: mean([m["words"] for r, m in zip(rs, ms) if r["rule_depth"] == d])
                                for d in ("simple", "normal", "detailed", "complex")},
        "in_band_by_rule_depth": {d: pct(sum(m["in_band"] for r, m in zip(rs, ms) if r["rule_depth"] == d),
                                         sum(r["rule_depth"] == d for r in rs))
                                  for d in ("simple", "normal", "detailed", "complex")},
        "all_within_band_pct": pct(sum(m["in_band"] for m in ms), n),
        "all_at_or_under_upper_pct": pct(sum(m["in_target"] for m in ms), n),
        "simple_words_mean": mean([m["words"] for _, m in simple]),
        "simple_15_35_pct": pct(sum(m["in_band"] for _, m in simple), len(simple)),
        "simple_le35_pct": pct(sum(m["words"] <= 35 for _, m in simple), len(simple)),
        "simple_words_by_language": {lang: mean([m["words"] for r, m in simple if r["language"] == lang])
                                     for lang in ("hinglish", "english", "hindi")},
        "language_ok_pct": pct(sum(m["language_ok"] for m in ms), n),
        "style_findings_per_reply": mean([m["style_findings"] for m in ms]),
        "stilted_total": sum(m["stilted"] for m in ms),
        "repetition_findings_per_reply": mean([m["repeated"] for m in ms]),
        "replies_with_repetition_pct": pct(sum(m["repeated"] > 0 for m in ms), n),
        "duplicate_followups": dup_followups,
        "hindi_latin_words_per_reply": mean([m["latin_words"] for r, m in zip(rs, ms) if r["language"] == "hindi"]),
        "hindi_deva_digits_total": sum(m["deva_digits"] for r, m in zip(rs, ms) if r["language"] == "hindi"),
        "context_retention_pct": pct(sum(retained), len(retained)),
        "latency_core_ms": {"mean": mean(lat(core)), "p50": p(lat(core), 0.5), "p95": p(lat(core), 0.95)},
        "latency_all_ms": {"mean": mean(lat(core + simple)), "p50": p(lat(core + simple), 0.5),
                           "p95": p(lat(core + simple), 0.95)},
        "api_calls_per_turn": {"inline": round(totals["calls_inline"] / n, 2),
                               "background": round(totals["calls_background"] / n, 2),
                               "total": round((totals["calls_inline"] + totals["calls_background"]) / n, 2)},
        "tokens_per_turn": {"inline": round(totals["tokens_inline"] / n), "background": round(totals["tokens_background"] / n),
                            "total": round((totals["tokens_inline"] + totals["tokens_background"]) / n)},
        "calls_total": int(totals["calls_inline"] + totals["calls_background"]),
        "tokens_total": int(totals["tokens_inline"] + totals["tokens_background"]),
        "rate_limited_calls": int(totals["rate_limited"]), "api_errors": int(totals["errors"]),
        "fallback_turns": sum(bool(r.get("fallback_used")) for r in rs),
        "quality_status": dict(_count(r["quality_check"].get("status") for r in rs)),
        "humanizer_status": dict(_count(r["humanizer"].get("status") for r in rs)),
        "stages": {k: {kk: round(vv) for kk, vv in v.items()} for k, v in sorted(stage.items())},
        "models": {k: {kk: round(vv) for kk, vv in v.items()} for k, v in sorted(model.items())},
    }


def _count(xs) -> dict:
    out: dict = defaultdict(int)
    for x in xs:
        out[str(x)] += 1
    return dict(out)


def judge_arm(label: str, exclude: set[str] | None = None) -> dict:
    rs = rows(OUT / f"pjudge__{label}.jsonl")
    if exclude:
        rs = [r for r in rs if r["key"].split(":")[0] not in exclude]
    graded = [r for r in rs if isinstance(r.get("grades"), dict)]
    out: dict = {"n": len(rs), "graded": len(graded)}
    for lang in ("hinglish", "hindi"):
        sel = [r for r in graded if r["language"] == lang]
        for d in DIMS:
            out[f"{lang}_{d}"] = mean([r["grades"].get(d) for r in sel if isinstance(r["grades"].get(d), (int, float))])
        vals = [st.mean([r["grades"][d] for d in ("naturalness", "language_quality")
                         if isinstance(r["grades"].get(d), (int, float))] or [0]) for r in sel]
        out[f"{lang}_natural_score"] = mean(vals)
        out[f"{lang}_n"] = len(sel)
    return out


def examples(labels: list[str], keys: list[str]) -> list[dict]:
    by = {lab: {r["key"]: r for r in rows(OUT / f"pipeline__{lab}.jsonl")} for lab in labels}
    out = []
    for k in keys:
        q = next((by[l][k]["question"] for l in labels if k in by[l]), "")
        out.append({"key": k, "question": q, "answers": {l: (by[l].get(k) or {}).get("answer") for l in labels}})
    return out


def md_table(header: list[str], body: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join("" if c is None else str(c) for c in row) + " |" for row in body]
    return "\n".join(lines)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    clean = "--clean" in sys.argv                      # score only the scenarios no arm had throttled
    labels = args
    exclude = throttled_scenarios(labels) if clean else None
    arms = {lab: score_arm(lab, exclude) for lab in labels}
    arms = {k: v for k, v in arms.items() if v}
    judges = {lab: judge_arm(lab, exclude) for lab in arms}
    metrics = [
        ("Turns (core / simple)", lambda a: f"{a['core_turns']} / {a['simple_turns']}"),
        ("Intent accuracy (strict / family) %", lambda a: f"{a['intent_acc_pct']} / {a['intent_family_acc_pct']}"),
        ("Chart-fact: replies with a contradiction %", lambda a: a["chart_contradiction_replies_pct"]),
        ("Chart-fact: wrong-fact traps handled %", lambda a: a["trap_turns_clean_pct"]),
        ("Average words (core 69 turns)", lambda a: a["words_mean_core"]),
        ("Replies within their word band (all 84) %", lambda a: a["all_within_band_pct"]),
        ("Replies at or under the band's upper bound %", lambda a: a["all_at_or_under_upper_pct"]),
        ("Turns by rule depth: simple / normal / detailed+complex", lambda a: " / ".join(
            str(x) for x in (a["depth_counts"]["simple"], a["depth_counts"]["normal"],
                             a["depth_counts"]["detailed"] + a["depth_counts"]["complex"]))),
        ("Average words: simple / normal / detailed", lambda a: " / ".join(str(a["words_by_rule_depth"][d])
                                                                          for d in ("simple", "normal", "detailed"))),
        ("In band %: simple / normal / detailed", lambda a: " / ".join(str(a["in_band_by_rule_depth"][d])
                                                                      for d in ("simple", "normal", "detailed"))),
        ("Simple-question average words", lambda a: a["simple_words_mean"]),
        ("Simple questions within 15-35 words %", lambda a: a["simple_15_35_pct"]),
        ("Simple questions at or under 35 words %", lambda a: a["simple_le35_pct"]),
        ("Stilted Hinglish words (count)", lambda a: a["stilted_total"]),
        ("Style findings per reply", lambda a: a["style_findings_per_reply"]),
        ("Repetition findings per reply", lambda a: a["repetition_findings_per_reply"]),
        ("Replies with any repetition %", lambda a: a["replies_with_repetition_pct"]),
        ("Duplicate follow-up questions", lambda a: a["duplicate_followups"]),
        ("Language consistent %", lambda a: a["language_ok_pct"]),
        ("Hindi: Latin words per reply / Devanagari digits", lambda a: f"{a['hindi_latin_words_per_reply']} / {a['hindi_deva_digits_total']}"),
        ("Context retention on follow-ups %", lambda a: a["context_retention_pct"]),
        ("Latency p50 / p95 ms (core, inline)", lambda a: f"{a['latency_core_ms']['p50']} / {a['latency_core_ms']['p95']}"),
        ("Latency p50 / p95 ms (all, inline)", lambda a: f"{a['latency_all_ms']['p50']} / {a['latency_all_ms']['p95']}"),
        ("API calls per turn: inline + background = total", lambda a: "{inline} + {background} = {total}".format(**a["api_calls_per_turn"])),
        ("Tokens per turn: inline + background = total", lambda a: "{inline} + {background} = {total}".format(**a["tokens_per_turn"])),
        ("Total API calls / tokens (whole run)", lambda a: f"{a['calls_total']} / {a['tokens_total']}"),
        ("Rate-limit (429) failures", lambda a: a["rate_limited_calls"]),
        ("Other API errors (all)", lambda a: a["api_errors"]),
        ("Turns answered by a fallback model", lambda a: a["fallback_turns"]),
        ("Natural Hinglish score (judge 1-5)", lambda a: judges[a["label"]].get("hinglish_natural_score")),
        ("Natural Hindi score (judge 1-5)", lambda a: judges[a["label"]].get("hindi_natural_score")),
    ]
    md = ["# Five-model optimization round: pipeline comparison" + (" (turns no arm had throttled)" if clean else ""), "",
          "Arms: " + ", ".join(f"**{k}**" for k in arms), "",
          (f"Excluded scenarios (a 429 in any arm): {', '.join(sorted(exclude))}" if clean else ""), "",
          md_table(["Metric"] + list(arms), [[name] + [fn(a) for a in arms.values()] for name, fn in metrics]), ""]
    for lab, a in arms.items():
        c = a["config"]
        md += [f"## {lab}", "",
               f"config: primary `{c.get('primary')}`, fallback `{c.get('fallback')}`, intent `{c.get('intent')}`, "
               f"quality `{c.get('quality')}` ({c.get('quality_mode')}), humanizer `{c.get('humanizer')}` "
               f"({c.get('humanizer_mode')}), classifier `{c.get('classifier_mode')}`", "",
               "Stage usage (inline vs background):", "",
               md_table(["stage", "calls inline", "calls bg", "tokens inline", "tokens bg", "ms inline", "errors", "429"],
                        [[s, v.get("calls_inline", 0), v.get("calls_background", 0), v.get("tokens_inline", 0),
                          v.get("tokens_background", 0), v.get("ms_inline", 0), v.get("errors", 0),
                          v.get("rate_limited", 0)] for s, v in a["stages"].items()]), "",
               "Model-wise consumption:", "",
               md_table(["model", "calls", "input tokens", "output tokens", "total", "of which background", "errors", "429"],
                        [[m, v["calls"], v["in"], v["out"], v["in"] + v["out"], v["background_tokens"], v["errors"],
                          v["rate_limited"]] for m, v in a["models"].items()]), ""]
    keys = ["sd-hl-1", "sd-hl-3", "sd-hl-4", "sd-en-3", "sd-en-5", "sd-hi-3", "sd-hi-5", "car-hl-1:0", "mt-hi-1:0",
            "mt-conv-1:1", "car-en-1:0"]
    keys = [k if ":" in k else f"{k}:0" for k in keys]
    md += ["## Response examples", ""]
    for ex in examples(list(arms), keys):
        md += [f"### {ex['key']}: {ex['question']}", ""]
        for lab, ans in ex["answers"].items():
            md += [f"**{lab}** ({len((ans or '').split())} words)", "", "> " + (ans or "(no reply)").replace("\n", "\n> "), ""]
    report = {"arms": arms, "judges": judges}
    suffix = "_clean" if clean else ""
    (OUT / f"report2{suffix}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / f"report2{suffix}.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:60]))


if __name__ == "__main__":
    main()
