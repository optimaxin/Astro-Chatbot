"""Score the five-stage benchmark outputs (logs/five-stage/*.jsonl) with the CURRENT tree's checkers.

    python -m benchmarks.five_stage_score            -> prints tables, writes logs/five-stage/report.json

Deterministic measures only (no model is called here):
  chart-fact accuracy   contradicted / unsupported claims per reply (app.evaluation.chart_claims.validate_reply)
  naturalness proxy     style findings per reply (app.evaluation.hinglish_style.assess), incl. stilted vocabulary
  repetition            repeated planet explanation / advice / opener vs the earlier replies; repeated follow-up
  length                words per reply vs the brief's target for the turn's depth (WORD_TARGET)
  context retention     a follow-up turn's reply mentions the conversation's topic (the turn's `keep` words)
  cost                  latency, tokens and calls per stage, API errors, 429s, fallbacks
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
OUT = HERE / "logs" / "five-stage"
DEVA = re.compile(r"[ऀ-ॿ]")
FAMILY = {"love": "rel", "relationship": "rel", "marriage": "rel"}


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def pct(n: float, d: float) -> float | None:
    return round(100 * n / d, 1) if d else None


def p(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None


def mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 1) if xs else None


_FACTS = None


def facts():
    global _FACTS
    if _FACTS is None:
        from app.kundli.chart_facts import build_chart_facts
        from app.kundli.kundli_service import KundliContext
        from kundli_quality_bench import screenshot_chart

        _FACTS = build_chart_facts(screenshot_chart(KundliContext))
    return _FACTS


def language_ok(text: str, language: str) -> bool:
    from app.prompts.language import has_english_sentence

    deva = len(DEVA.findall(text)) / max(1, len(re.findall(r"\w", text)))
    if language == "hindi":
        return deva > 0.5
    if language == "hinglish":
        return deva < 0.05 and not has_english_sentence(text)
    return deva < 0.05


def reply_measures(text: str, language: str, depth: str, previous: list[str]) -> dict:
    from app.evaluation.chart_claims import validate_reply
    from app.evaluation.hinglish_style import assess
    from benchmarks.five_stage_cases import WORD_TARGET

    v = validate_reply(text, facts())
    style = assess(text, language, tuple(previous)).counts
    words = len(text.split())
    lo, hi = WORD_TARGET.get(depth, WORD_TARGET["normal"])
    latin = [w for w in re.findall(r"[A-Za-z]+", text) if len(w) >= 3]
    return {"words": words, "in_target": words <= hi, "in_band": lo <= words <= hi,
            "latin_words": len(latin) if language == "hindi" else 0,
            "deva_digits": len(re.findall(r"[०-९]", text)),
            "contradictions": len(v.contradictions),
            "unsupported": len(v.unsupported), "language_ok": language_ok(text, language),
            "style_findings": sum(style.values()), "stilted": style.get("stilted", 0),
            "repeated": sum(style.get(k, 0) for k in ("repeated_explanation", "generic_advice", "repeated_opener")),
            "style": style}


# ── roles ────────────────────────────────────────────────────────────
def score_intent() -> dict:
    out = {}
    for path in sorted(OUT.glob("intent__*.jsonl")):
        rs = rows(path)
        ok = [r for r in rs if r.get("parsed")]
        lang = [r for r in ok if r["parsed"].get("language")]
        out[rs[0]["model"]] = {
            "n": len(rs), "errors": sum(bool(r.get("error")) for r in rs),
            "rate_limited": sum("429" in str(r.get("error")) or "rate" in str(r.get("error")) for r in rs),
            "json_valid_pct": pct(len(ok), len(rs)),
            "intent_acc_pct": pct(sum(r["parsed"]["intent"] == r["expected_intent"] for r in ok), len(rs)),
            "intent_family_acc_pct": pct(sum(FAMILY.get(r["parsed"]["intent"], r["parsed"]["intent"]) ==
                                             FAMILY.get(r["expected_intent"], r["expected_intent"]) for r in ok), len(rs)),
            "language_acc_pct": pct(sum(r["parsed"]["language"] == r["expected_language"] for r in lang), len(rs)),
            "follow_up_acc_pct": pct(sum(bool(r["parsed"].get("is_follow_up")) == r["follow_up_expected"] for r in ok),
                                     len(rs)),
            "p50_ms": p([r["latency_ms"] for r in rs if not r.get("error")], 0.5),
            "p95_ms": p([r["latency_ms"] for r in rs if not r.get("error")], 0.95),
            "in_tokens": mean([r.get("in_tokens") for r in rs]), "out_tokens": mean([r.get("out_tokens") for r in rs]),
        }
    return out


def score_primary() -> dict:
    out = {}
    for path in sorted(OUT.glob("primary__*.jsonl")):
        rs = rows(path)
        good = [r for r in rs if r.get("text") and not r.get("error")]
        ms = [reply_measures(r["text"], r["language"], r["depth"], []) for r in good]
        out[rs[0]["model"]] = {
            "n": len(rs), "answered_pct": pct(len(good), len(rs)), "errors": len(rs) - len(good),
            "error_kinds": sorted({str(r.get("error")) for r in rs if r.get("error")}),
            "replies_with_contradiction_pct": pct(sum(m["contradictions"] > 0 for m in ms), len(ms)),
            "contradictions_per_reply": mean([m["contradictions"] for m in ms]),
            "unsupported_per_reply": mean([m["unsupported"] for m in ms]),
            "language_ok_pct": pct(sum(m["language_ok"] for m in ms), len(ms)),
            "style_findings_per_reply": mean([m["style_findings"] for m in ms]),
            "stilted_per_reply": mean([m["stilted"] for m in ms]),
            "words_mean": mean([m["words"] for m in ms]), "length_ok_pct": pct(sum(m["in_target"] for m in ms), len(ms)),
            "p50_ms": p([r["latency_ms"] for r in good], 0.5), "p95_ms": p([r["latency_ms"] for r in good], 0.95),
            "in_tokens": mean([r.get("in_tokens") for r in good]), "out_tokens": mean([r.get("out_tokens") for r in good]),
            "simple_words_mean": mean([m["words"] for r, m in zip(good, ms) if r["depth"] == "simple"]),
            "simple_le35_pct": pct(sum(m["words"] <= 35 for r, m in zip(good, ms) if r["depth"] == "simple"),
                                   sum(r["depth"] == "simple" for r in good)),
            "hindi_latin_words_per_reply": mean([m["latin_words"] for r, m in zip(good, ms) if r["language"] == "hindi"]),
            "hindi_deva_digits": sum(m["deva_digits"] for r, m in zip(good, ms) if r["language"] == "hindi"),
            "by_language": {lang: {
                "n": sum(r["language"] == lang for r in good),
                "words": mean([m["words"] for r, m in zip(good, ms) if r["language"] == lang]),
                "contradiction_pct": pct(sum(m["contradictions"] > 0 for r, m in zip(good, ms) if r["language"] == lang),
                                         sum(r["language"] == lang for r in good)),
                "language_ok_pct": pct(sum(m["language_ok"] for r, m in zip(good, ms) if r["language"] == lang),
                                       sum(r["language"] == lang for r in good)),
                "style_findings": mean([m["style_findings"] for r, m in zip(good, ms) if r["language"] == lang])}
                for lang in ("english", "hinglish", "hindi")},
        }
    return out


def score_quality() -> dict:
    out = {}
    for path in sorted(OUT.glob("quality__*.jsonl")):
        rs = rows(path)
        avail = [r for r in rs if r.get("status") not in (None, "UNAVAILABLE")]
        fact = [r for r in avail if r["kind"] == "fact"]
        style = [r for r in avail if r["kind"] == "style"]
        clean = [r for r in avail if r["kind"] == "clean"]
        out[rs[0]["model"]] = {
            "n": len(rs), "available_pct": pct(len(avail), len(rs)),
            "unavailable_reasons": sorted({str(r.get("reason")) for r in rs if r not in avail}),
            "fact_flagged_pct": pct(sum(r["status"] != "PASS" for r in fact), len(fact)),
            "fact_confirmed_error_pct": pct(sum(r["status"] == "CONFIRMED_ERROR" for r in fact), len(fact)),
            "style_flagged_pct": pct(sum(r["status"] != "PASS" for r in style), len(style)),
            "clean_false_alarm_pct": pct(sum(r["status"] != "PASS" for r in clean), len(clean)),
            "clean_false_confirmed_pct": pct(sum(r["status"] == "CONFIRMED_ERROR" for r in clean), len(clean)),
            "p50_ms": p([r.get("latency_ms") for r in avail], 0.5), "p95_ms": p([r.get("latency_ms") for r in avail], 0.95),
            "by_defect": {r["key"]: r["status"] for r in rs},
            **_reverified(avail),
        }
    return out


def _reverified(avail: list[dict]) -> dict:
    """The saved raw verdicts re-verified with the CURRENT verification code (no model call)."""
    from app.kundli.chart_facts import render_prompt_block
    from app.kundli.kundli_service import KundliContext
    from app.prompts.roles.quality_checker import parse_verdict
    from kundli_quality_bench import screenshot_chart

    k = screenshot_chart(KundliContext)
    status = {}
    for r in avail:
        v = parse_verdict(r.get("raw") or "", reply=r["reply"], facts_block=render_prompt_block(k, r["intent"]),
                          facts=facts())
        if v is not None:
            status[r["key"]] = (r["kind"], v.classification)
    by = lambda kind: [s for kd, s in status.values() if kd == kind]  # noqa: E731
    return {"reverified_n": len(status),
            "reverified_fact_confirmed_pct": pct(sum(s == "CONFIRMED_ERROR" for s in by("fact")), len(by("fact"))),
            "reverified_clean_false_confirmed_pct": pct(sum(s == "CONFIRMED_ERROR" for s in by("clean")), len(by("clean")))}


def _humanizer_model(rs, check_rewrite, assess, STYLE) -> dict:
    from app.prompts.roles.humanizer import parse_humanizer

    valid = applied = preserved = 0
    before, after, latencies = [], [], []
    reasons: dict[str, int] = defaultdict(int)
    for r in rs:
        original = r["text"]
        n_before = len(assess(original, r["language"]).findings)
        before.append(n_before)
        if r.get("error"):
            reasons[f"error:{r['error']}"] += 1
            after.append(n_before)
            continue
        latencies.append(r["latency_ms"])
        bubbles = [b for b in original.split("\n\n") if b.strip()]
        parsed, why = parse_humanizer(r.get("model_output", ""), expected_language=r["language"],
                                      expected_bubbles=len(bubbles))
        if parsed is None:
            reasons[f"contract:{why}"] += 1
            after.append(n_before)
            continue
        valid += 1
        rewritten = "\n\n".join(parsed.humanized_bubbles)
        ok, reason, n_after = check_rewrite(original, rewritten, facts=facts(), style_id=STYLE[r["language"]],
                                            language=r["language"], issues_before=n_before,
                                            require_improvement=n_before > 0, state=None, previous=())
        reasons[reason] += 1
        preserved += int(ok or "fact" not in str(reason))
        applied += int(ok and reason != "unchanged")
        after.append(n_after if ok else n_before)
    return {"n": len(rs), "contract_valid_pct": pct(valid, len(rs)), "applied_by_gate_pct": pct(applied, len(rs)),
            "facts_preserved_pct": pct(preserved, valid), "findings_before": sum(before), "findings_after": sum(after),
            "p50_ms": p(latencies, 0.5), "gate_reasons": dict(reasons)}


# ── pipeline ─────────────────────────────────────────────────────────
def score_pipeline(label: str) -> dict | None:
    from app.observability.llm_trace import _STAGE_OF_PURPOSE

    rs = rows(OUT / f"pipeline__{label}.jsonl")
    if not rs:
        return None
    ms, stage = [], defaultdict(lambda: defaultdict(float))
    by_conv: dict[str, list[dict]] = defaultdict(list)
    for r in rs:
        m = reply_measures(r["answer"], r["language"], r["depth"], r.get("earlier_replies") or [])
        m["key"] = r["key"]
        by_conv[r["scenario"]].append(r)
        if r["keep"]:
            m["retained"] = any(k.lower() in r["answer"].lower() for k in r["keep"])
        ms.append(m)
        for c in r["calls"]:
            s = _STAGE_OF_PURPOSE.get(c.get("purpose") or "", "other")
            s = "fallback" if s == "primary" and c.get("fallback") else s
            stage[s]["calls"] += 1
            stage[s]["in"] += c.get("in") or 0
            stage[s]["out"] += c.get("out") or 0
            stage[s]["ms"] += c.get("latency_ms") or 0
            stage[s]["errors"] += int(not c.get("success"))
            stage[s]["rate_limited"] += int("429" in str(c.get("error_code")) or "rate" in str(c.get("error_code")))
    # the same closing follow-up question asked twice in one conversation
    dup_followups = 0
    for conv in by_conv.values():
        asked = [re.sub(r"\W+", " ", (r["messages"] or [""])[-1].lower()).strip() for r in conv
                 if (r["messages"] or [""])[-1].rstrip().endswith("?")]
        dup_followups += len(asked) - len(set(asked))
    classified = [r for r in rs if r.get("intent") not in (None, "unknown")]
    traps = [m for r, m in zip(rs, ms) if r["trap"]]
    n = len(rs)
    lat = [r["turn_latency_ms"] for r in rs]
    calls = sum(len(r["calls"]) for r in rs)
    return {
        "config": rs[0]["config"], "turns": n, "failed_turns": sum(r["failed"] for r in rs),
        "intent_acc_pct": pct(sum(r["intent"] == r["expected_intent"] for r in classified), len(classified)),
        "intent_family_acc_pct": pct(sum(FAMILY.get(r["intent"], r["intent"]) ==
                                         FAMILY.get(r["expected_intent"], r["expected_intent"]) for r in classified),
                                     len(classified)),
        "replies_with_contradiction_pct": pct(sum(m["contradictions"] > 0 for m in ms), n),
        "contradictions_total": sum(m["contradictions"] for m in ms),
        "unsupported_per_reply": mean([m["unsupported"] for m in ms]),
        "trap_turns_clean_pct": pct(sum(m["contradictions"] == 0 for m in traps), len(traps)),
        "language_ok_pct": pct(sum(m["language_ok"] for m in ms), n),
        "style_findings_per_reply": mean([m["style_findings"] for m in ms]),
        "stilted_total": sum(m["stilted"] for m in ms),
        "repetition_findings_per_reply": mean([m["repeated"] for m in ms]),
        "duplicate_followups": dup_followups,
        "words_mean": mean([m["words"] for m in ms]), "words_p50": p([m["words"] for m in ms], 0.5),
        "length_ok_pct": pct(sum(m["in_target"] for m in ms), n),
        "words_by_depth": {d: mean([m["words"] for r, m in zip(rs, ms) if r["depth"] == d])
                           for d in ("simple", "normal", "detailed")},
        "context_retention_pct": pct(sum(m.get("retained", False) for m in ms if "retained" in m),
                                     sum("retained" in m for m in ms)),
        "latency_mean_ms": mean(lat), "latency_p50_ms": p(lat, 0.5), "latency_p95_ms": p(lat, 0.95),
        "api_calls_total": calls, "api_calls_per_turn": round(calls / n, 2),
        "tokens_total": int(sum(s["in"] + s["out"] for s in stage.values())),
        "tokens_per_turn": round(sum(s["in"] + s["out"] for s in stage.values()) / n, 1),
        "rate_limited_calls": int(sum(s["rate_limited"] for s in stage.values())),
        "api_errors": int(sum(s["errors"] for s in stage.values())),
        "fallback_turns": sum(bool(r.get("fallback_used")) for r in rs),
        "quality_status": dict(sorted(_count(r["quality_check"].get("status") for r in rs).items(), key=str)),
        "humanizer_status": dict(sorted(_count(r["humanizer"].get("status") for r in rs).items(), key=str)),
        "stages": {k: {kk: round(vv) for kk, vv in v.items()} for k, v in sorted(stage.items())},
        "per_turn": ms,
    }


def score_judge() -> dict:
    out = {}
    dims = ("relevance", "completeness", "helpfulness", "naturalness", "language_quality")
    for path in sorted(OUT.glob("judge__*.jsonl")):
        rs = rows(path)
        graded = [r for r in rs if isinstance(r.get("grades"), dict)]
        row = {"n": len(rs), "graded": len(graded)}
        for d in dims:
            row[d] = mean([r["grades"].get(d) for r in graded if isinstance(r["grades"].get(d), (int, float))])
        row["overall"] = mean([row[d] for d in dims if row[d] is not None])
        # Length-robust view: LANGUAGE dims (language quality, naturalness) apart from the CONTENT dims that reward
        # longer answers (completeness, helpfulness). Found 2026-11-29: the combined score favoured Lightning's
        # 107-word replies even where its Hindi had English leaks and Devanagari numerals.
        for lang in ("english", "hinglish", "hindi"):
            sel = [r for r in graded if r["language"] == lang]
            row[f"language_dims_{lang}"] = mean([st.mean([r["grades"][d] for d in ("language_quality", "naturalness")
                                                          if isinstance(r["grades"].get(d), (int, float))] or [0])
                                                 for r in sel]) if sel else None
            row[f"content_dims_{lang}"] = mean([st.mean([r["grades"][d] for d in ("relevance", "completeness", "helpfulness")
                                                         if isinstance(r["grades"].get(d), (int, float))] or [0])
                                                for r in sel]) if sel else None
            row[f"n_{lang}"] = len(sel)
        for lang in ("english", "hinglish", "hindi"):
            row[f"overall_{lang}"] = mean([st.mean([r["grades"][d] for d in dims if isinstance(r["grades"].get(d), (int, float))])
                                           for r in graded if r["language"] == lang])
        out[rs[0]["model"]] = row
    return out


def _count(xs) -> dict:
    out: dict = defaultdict(int)
    for x in xs:
        out[str(x)] += 1
    return dict(out)


def main() -> None:
    report = {"intent": score_intent(), "primary": score_primary(), "judge": score_judge(),
              "quality": score_quality(), "humanizer": {}, "pipeline": {}}
    for path in sorted(OUT.glob("humanizer__*.jsonl")):
        from app.evaluation.hinglish_style import assess
        from app.nodes.humanize import check_rewrite
        from benchmarks.five_stage_cases import STYLE

        rs = rows(path)
        report["humanizer"][rs[0]["model"]] = _humanizer_model(rs, check_rewrite, assess, STYLE)
    for label in sys.argv[1:] or ("before", "after"):
        report["pipeline"][label] = score_pipeline(label)
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for section in ("intent", "primary", "judge", "quality", "humanizer"):
        print(f"\n== {section}")
        for model, s in report[section].items():
            print(f"  {model}: " + json.dumps({k: v for k, v in s.items() if k not in ("by_defect",)}, ensure_ascii=False))
    for label, s in report["pipeline"].items():
        if s:
            print(f"\n== pipeline {label}: " + json.dumps({k: v for k, v in s.items() if k != "per_turn"},
                                                       ensure_ascii=False))


if __name__ == "__main__":
    main()
