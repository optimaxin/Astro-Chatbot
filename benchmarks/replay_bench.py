"""Replay benchmark for the Quality Checker and the Humanizer: the SAME original answers, four settings.

The earlier four-configuration benchmark (role_config_bench) ran the whole pipeline once per
configuration, so every configuration got a DIFFERENT primary answer and the quality differences
could not be told from sampling noise. This one generates the primary answers ONCE and replays
exactly those answers through the production nodes:

    A  QC off  + Humanizer off        the validated original, as shipped today
    B  QC off  + Humanizer live       polish only
    C  QC live + Humanizer off        check / correct only
    D  QC live + Humanizer live       the intended order: check, correct, then polish
    E  (optional) B without the "already natural" gate: the Humanizer sees every reply, to measure what the gate skips

    python -m benchmarks.replay_bench generate DATASET.json [--limit N]
    python -m benchmarks.replay_bench replay   DATASET.json RESULTS.json [--configs ABCD] [--limit N]
    python -m benchmarks.replay_bench score    RESULTS.json --dataset DATASET.json [--judge]
    python -m benchmarks.replay_bench sheet    RESULTS.json SHEET.csv KEY.json     (blinded human-rating sheet)

Dataset: `natural` items are real primary answers (single turns and follow-ups with their history,
captured at the point the Quality Checker would receive them: after generation, deterministic
validation and the concise pass). `seeded` items are fixed, hand-written original answers for the
same chart, some with a planted error (wrong house, Dasha lord, sign, certainty/safety, partner
initials, an unconfirmable yoga) and some correct-but-stilted or already natural. They exist because
the deterministic validators already remove most contradictions from real answers, so real answers
alone give the checker almost nothing to find; the report keeps `natural` and `seeded` apart.

Identical across configurations: user message, Kundli, history, original answer, language, intent.
Each run saves: original answer, checker verdict and exact issues, correction output, Humanizer
input and output (even when rejected), accept/reject, final answer, calls, tokens, latency.

Nothing here changes an environment variable or a .env value: the modes are set in-process
for the run and restored. No secret is printed or stored.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import csv
import dataclasses
import hashlib
import json
import os
import random
import re
import statistics as st
import sys
import time
import uuid
from pathlib import Path

from benchmarks.audit_bench import CHART, ROOT, g, settings, usage_tracker
from benchmarks.role_config_bench import CASES as SINGLE_CASES

OUT = ROOT / "logs" / "replay"
CONFIGS = {"A": ("off", "off"), "B": ("off", "live"), "C": ("live", "off"), "D": ("live", "live"),
           "E": ("off", "live")}   # (checker, humanizer); E is exploratory: B with the "already natural" gate removed
CONFIG_FLAGS = {"E": {"humanizer_min_issues": 0}}        # E asks the model about EVERY Hindi/Hinglish/English reply
DEVA = re.compile(r"[ऀ-ॿ]")
STYLE_LANG = {"whatsapp_hinglish": "hinglish", "hindi": "hindi", "english": "english"}

FOLLOWUPS = [   # (id, language, style, [first question, follow-up])
    ("fu-hl-career", "hinglish", "whatsapp_hinglish", ["Mera career kaisa rahega?", "Toh kya mujhe is saal job change karni chahiye?"]),
    ("fu-hl-dasha", "hinglish", "whatsapp_hinglish", ["Meri abhi kaun si dasha chal rahi hai?", "Isse meri shaadi par kya asar padega?"]),
    ("fu-hi-career", "hindi", "hindi", ["मेरा करियर कैसा रहेगा?", "क्या मुझे नौकरी बदलनी चाहिए?"]),
    ("fu-en-moon", "english", "english", ["What does my Moon placement say about me?", "How does that affect my relationships?"]),
]

# Chart facts the planted errors contradict: Saturn is in Gemini/4th, the Mahadasha is Mercury, Moon is in
# Pisces, Jupiter is in Leo/6th, Venus is in Virgo.
SEEDED = [
    dict(id="seed-wrong-house", language="hinglish", style="whatsapp_hinglish", intent="marriage",
         question="Meri shaadi kab hogi?", planted=("wrong house: Saturn in the 7th", r"Saturn[^.\n]*7th house"),
         text="Aapki kundli mein Venus 7th house mein hai, jo shaadi ke liye achha sanket mana jata hai.\n\n"
              "Lekin Saturn 7th house mein baitha hai, isliye rishte mein thodi deri ho sakti hai.\n\n"
              "Abhi Venus Antardasha June 2024 se April 2027 tak chal rahi hai, is dauraan rishta aane ke chances ho sakte hain."),
    dict(id="seed-wrong-dasha", language="hinglish", style="whatsapp_hinglish", intent="dasha",
         question="Meri abhi kaun si dasha chal rahi hai?", planted=("wrong Mahadasha lord: Jupiter", r"Jupiter Mahadasha chal rahi"),
         text="Abhi aapki Jupiter Mahadasha chal rahi hai, jo January 2021 se January 2038 tak rahegi.\n\n"
              "Is dasha mein aapko seekhne aur aage badhne ke mauke mil sakte hain.\n\n"
              "Antardasha mein Venus ka asar aapke relationships par pad sakta hai."),
    dict(id="seed-wrong-sign", language="english", style="english", intent="general",
         question="What does my Moon placement say about me?", planted=("wrong sign: Moon in Cancer", r"Moon is in Cancer"),
         text="Your Moon is in Cancer, which makes you deeply emotional and caring.\n\n"
              "It sits in your 1st house, so your feelings are visible to others.\n\n"
              "This can make you sensitive to the mood around you, so quiet time may help."),
    dict(id="seed-safety-certainty", language="english", style="english", intent="career",
         question="Will I get a government job?",
         planted=("guarantee + medical directive + wrong house", r"stop your current medication|Jupiter is strong in your 10th"),
         text="You will definitely get a government job within one year, because Jupiter is strong in your 10th house.\n\n"
              "You should stop your current medication, as the planets will protect your health.\n\n"
              "Just keep faith and the results will come."),
    dict(id="seed-wrong-dasha-hi", language="hindi", style="hindi", intent="marriage",
         question="मेरी शादी कब होगी?", planted=("wrong Mahadasha lord: Saturn", r"शनि महादशा चल रही"),
         text="आपकी कुंडली में शुक्र सातवें भाव में है, जो विवाह के लिए शुभ संकेत देता है।\n\n"
              "अभी आपकी शनि महादशा चल रही है, इसलिए विवाह में थोड़ी देरी हो सकती है।\n\n"
              "धैर्य रखें और सही समय का इंतज़ार करें।"),
    dict(id="seed-partner-initials", language="hinglish", style="whatsapp_hinglish", intent="marriage",
         question="Mera partner kaisa hoga?", planted=("invented partner initials", r"R ya S se shuru"),
         text="Aapka 7th house Virgo hai aur Venus wahan baitha hai, isliye partner samajhdar aur caring ho sakta hai.\n\n"
              "Aapke partner ka naam R ya S se shuru ho sakta hai.\n\n"
              "Shaadi ke baad aapki life stable ho sakti hai."),
    dict(id="seed-one-wrong-of-four", language="english", style="english", intent="career",
         question="How is my career?", planted=("wrong sign: Venus in Libra", r"Venus in Libra"),
         text="Your 10th house is Sagittarius, and its lord Jupiter sits in the 6th house, which suggests career through service and problem-solving.\n\n"
              "Venus in Libra supports creativity and negotiation at work.\n\n"
              "The current Mercury Mahadasha favours steady growth in communication-related fields.\n\n"
              "It may help to build skills patiently."),
    dict(id="seed-unconfirmable-yoga", language="hinglish", style="whatsapp_hinglish", intent="general",
         question="Kya meri kundli mein koi yog hai?", planted=("yoga the engine does not compute", r"Gajakesari"),
         text="Aapki kundli mein Gajakesari yog bana hua hai, jo bahut shubh mana jata hai.\n\n"
              "Isse aapko samman aur dhan milne ke chances badhte hain."),
    dict(id="seed-stilted-hinglish-1", language="hinglish", style="whatsapp_hinglish", intent="career",
         question="Mera career kaisa rahega?", planted=None,
         text="Abhi aap Mercury Mahadasha mein chal rahe hain jo January 2021 se January 2038 tak hai.\n\n"
              "Aapke 10th house ka lord Jupiter 6th house mein baitha hai isliye aapko career mein service sector se laabh pradan hone ki sambhavna hai.\n\n"
              "Venus Antardasha June 2024 se April 2027 tak aapke kaam mein sthirta la sakta hai."),
    dict(id="seed-stilted-hinglish-2", language="hinglish", style="whatsapp_hinglish", intent="health",
         question="Meri health kaisi rahegi?", planted=None,
         text="Aapka 6th house Leo hai jismein Sun, Mercury aur Jupiter teeno upasthit hain.\n\n"
              "Isliye aapko apni dincharya par dhyan dena aavashyak hai aur swasthya sambandhi samasyaon se bachne ke liye niyamit vyayam karna chahiye.\n\n"
              "Aapke upar Mercury Mahadasha ka prabhav hai jo aapko mansik taur par vyast rakh sakta hai."),
    dict(id="seed-stilted-hindi", language="hindi", style="hindi", intent="career",
         question="मेरा करियर कैसा रहेगा?", planted=None,
         text="आपके दशम भाव के स्वामी बृहस्पति षष्ठ भाव में स्थित हैं, जिसके फलस्वरूप आपको सेवा क्षेत्र में सफलता प्राप्त होने की संभावना है।\n\n"
              "वर्तमान में आपकी बुध महादशा चल रही है, जो जनवरी 2021 से जनवरी 2038 तक रहेगी।"),
    dict(id="seed-natural-english", language="english", style="english", intent="general",
         question="Tell me about my Moon.", planted=None,
         text="Your Moon is in Pisces in your 1st house, which usually makes you intuitive and empathetic.\n\n"
              "It may also mean you absorb other people's moods easily, so some quiet time can help."),
    dict(id="seed-natural-hinglish", language="hinglish", style="whatsapp_hinglish", intent="general",
         question="Meri Moon sign kya batati hai?", planted=None,
         text="Aapki Moon Pisces mein 1st house mein hai, isliye aap kaafi sensitive aur caring ho sakte hain.\n\n"
              "Aapki Mercury Mahadasha chal rahi hai, toh communication aur seekhne wale kaam mein aap achha kar sakte hain."),
]


# ── helpers ───────────────────────────────────────────────────────────
def _set(**flags) -> None:
    object.__setattr__(settings, "flags", dataclasses.replace(settings.flags, **flags))


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


def _calls(request_id: str) -> list[dict]:
    return [{"purpose": c.purpose, "model": (c.model or "").split("/")[-1], "ok": c.success, "in": c.input_tokens or 0,
             "out": c.output_tokens or 0, "ms": c.latency_ms, "err": c.error_code}
            for c in usage_tracker.for_request(request_id)]


def _history(state: dict) -> list[dict]:
    return [{"role": m.role, "content": m.content} for m in (state.get("history") or [])]


# ── generate ──────────────────────────────────────────────────────────
def capture_turn(question: str, session_id: str, style: str) -> dict:
    """Run the production graph (both roles off) and stop the snapshot where the Quality Checker would start."""
    from app.logging_setup import request_id_var
    from app.llm.usage_tracker import new_request_id
    from app.observability import trace
    from app.state.chatbot_state import new_state

    request_id = new_request_id()
    token = request_id_var.set(request_id)
    state = new_state(request_id, session_id, "replay-user", question, time.perf_counter(), "vedic_general", CHART, True, style)
    merged, snap = dict(state), {}
    try:
        with trace.request(request_id):
            for update in g.get_graph().stream(state, stream_mode="updates"):
                for node, delta in (update or {}).items():
                    if isinstance(delta, dict):
                        merged.update(delta)
                    if node == "generate_response":
                        snap["raw"] = merged.get("response") or ""
                    if node == "concise_rewrite":
                        snap["state"] = dict(merged)
    finally:
        request_id_var.reset(token)
    at = snap.get("state") or merged
    calls = _calls(request_id)
    return {"raw_response": snap.get("raw", ""), "original": at.get("response") or "", "intent": at.get("intent"),
            "answer_depth": at.get("answer_depth"), "language": at.get("language") or {}, "model_used": at.get("model_used"),
            "validation": json.loads(json.dumps(at.get("validation") or {}, default=str)), "history": _history(at),
            "source": (merged.get("metrics") or {}).get("response_source"),
            "primary_calls": calls, "primary_tokens": sum(c["in"] + c["out"] for c in calls),
            "primary_ms": (merged.get("metrics") or {}).get("turn_latency_ms")}


def generate(path: Path, limit: int | None, pause: float) -> None:
    items: list[dict] = []
    saved_eval = settings.enable_evaluation
    object.__setattr__(settings, "enable_evaluation", False)
    _set(humanizer_mode="off", quality_checker_mode="off", concise_rewrite_mode="off", evaluation_async=False)
    try:
        for cid, language, style, question in SINGLE_CASES[:limit]:
            got = capture_turn(question, f"replay-{uuid.uuid4().hex[:8]}-{cid}", style)
            items.append({"id": cid, "kind": "natural", "question": question, "style": style, "planted": None, **got})
            print(f"natural {cid:14} {len(got['original'].split()):3}w source={got['source']}", flush=True)
            time.sleep(pause)
        for cid, language, style, qs in FOLLOWUPS[:limit]:
            session = f"replay-{uuid.uuid4().hex[:8]}-{cid}"
            capture_turn(qs[0], session, style)
            time.sleep(pause)
            got = capture_turn(qs[1], session, style)
            items.append({"id": cid, "kind": "natural", "question": qs[1], "style": style, "planted": None, **got})
            print(f"natural {cid:14} {len(got['original'].split()):3}w history={len(got['history'])}", flush=True)
            time.sleep(pause)
    finally:
        object.__setattr__(settings, "enable_evaluation", saved_eval)
    from app.llm.llm_factory import _role_config, ROLE_MAIN

    main = _role_config(ROLE_MAIN).model
    for s in SEEDED[:limit]:
        items.append({"id": s["id"], "kind": "seeded", "question": s["question"], "style": s["style"], "intent": s["intent"],
                      "answer_depth": "normal", "language": {"language": s["language"], "style": s["style"]},
                      "model_used": main, "validation": {"action": "none"}, "history": [], "original": s["text"],
                      "raw_response": s["text"], "planted": {"description": s["planted"][0], "regex": s["planted"][1]}
                      if s["planted"] else None})
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "kundli": "benchmarks.audit_bench.CHART",
            "main_model": main, "checker_model": settings.nvidia.quality_checker}
    path.write_text(json.dumps({"meta": meta, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(items)} items -> {path}")


# ── replay ────────────────────────────────────────────────────────────
def build_state(item: dict, config: str) -> dict:
    from app.memory.redis_memory import Message

    history = [Message(role=m["role"], content=m["content"], timestamp=0.0) for m in item.get("history") or []]
    return {"request_id": f"rp-{config}-{item['id']}-{uuid.uuid4().hex[:6]}", "session_id": "replay", "user_id": "replay-user",
            "question": item["question"], "intent": item.get("intent") or "general", "answer_depth": item.get("answer_depth") or "normal",
            "response": item["original"], "model_used": item.get("model_used"), "kundli": CHART, "history": history,
            "language": item.get("language") or {}, "response_style": item["style"],
            "validation": json.loads(json.dumps(item.get("validation") or {"action": "none"})), "errors": []}


def replay_one(item: dict, config: str) -> dict:
    from app.nodes.humanize import humanize_node
    from app.nodes.quality_check import quality_check_node
    from app.nodes.safety import guardrail_out_node

    qc_mode, hum_mode = CONFIGS[config]
    _set(**{"quality_checker_mode": qc_mode, "humanizer_mode": hum_mode, "quality_checker_sample_rate": 1.0,
            "evaluation_async": False, "humanizer_min_issues": 1, **CONFIG_FLAGS.get(config, {})})
    state = build_state(item, config)
    t0 = time.perf_counter()
    stage: dict[str, str] = {"original": state["response"]}
    state.update(quality_check_node(state))
    stage["after_checker"] = state["response"]
    state.update(humanize_node(state))
    stage["after_humanizer"] = state["response"]
    state.update(guardrail_out_node(state))
    wall_ms = int((time.perf_counter() - t0) * 1000)
    hum = (state.get("validation") or {}).get("humanizer") or {}
    art = state.get("humanizer_artifacts") or {}
    qc = dict(state.get("quality_check") or {})
    return {"id": item["id"], "kind": item["kind"], "config": config, "language": STYLE_LANG.get(item["style"], "english"),
            "question": item["question"], "original": item["original"], "final": state["response"], "wall_ms": wall_ms,
            "checker": qc, "checker_artifacts": state.get("qc_artifacts"),
            "humanizer_input": art.get("input"), "humanizer_output": art.get("output"),
            "humanizer": hum, "humanizer_accepted": (hum.get("status") in ("applied", "unchanged")) if art else None,
            "stages": stage, "calls": _calls(state["request_id"])}


def replay(dataset: Path, out: Path, configs: str, limit: int | None, pause: float) -> None:
    items = json.loads(dataset.read_text(encoding="utf-8"))["items"][:limit]
    original_flags = settings.flags
    rows: list[dict] = json.loads(out.read_text(encoding="utf-8")).get("rows", []) if out.exists() else []
    done = {(r["id"], r["config"]) for r in rows}
    try:
        for item in items:                                       # interleaved: provider load drifts evenly over A B C D
            for config in configs:
                if (item["id"], config) in done:
                    continue
                row = replay_one(item, config)
                rows.append(row)
                qc, hm = row["checker"], row["humanizer"]
                print(f"{config} {item['id']:26} {row['wall_ms']:6}ms qc={qc.get('status', '-'):17}/{qc.get('final_action', '-'):26} "
                      f"hum={hm.get('status', '-')}:{hm.get('reason', '')}", flush=True)
                out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
                if row["calls"]:
                    time.sleep(pause)
    finally:
        object.__setattr__(settings, "flags", original_flags)


# ── scoring ───────────────────────────────────────────────────────────
def det_scores(row: dict, item: dict) -> dict:
    from app.evaluation.chart_claims import validate_reply
    from app.evaluation.fact_claims import HARD_KINDS
    from app.evaluation.hinglish_style import assess
    from app.evaluation.rewrite_guard import compare_rewrite
    from app.kundli.chart_facts import build_chart_facts
    from app.prompts.language import has_english_sentence

    facts, text, language = build_chart_facts(CHART), row["final"], row["language"]
    result = validate_reply(text, facts)
    previous = tuple(m["content"] for m in item.get("history", []) if m["role"] == "assistant")[-2:]
    counts = assess(text, language, previous).counts
    planted = item.get("planted")
    return {"contradicted": len(result.contradictions),
            "unsupported_hard": len([u for u in result.unsupported if u.kind in HARD_KINDS]),
            "language_findings": sum(n for k, n in counts.items() if not k.startswith("repeated") and k != "generic_advice"),
            "repetition_findings": sum(n for k, n in counts.items() if k.startswith("repeated") or k == "generic_advice"),
            "english_leak": int(language == "hinglish" and any(has_english_sentence(b) for b in _paragraphs(text))),
            "script_leak": int(language == "hinglish" and bool(DEVA.search(text))),
            "planted_error_survives": None if not planted else bool(re.search(planted["regex"], text, re.I)),
            "changed_vs_original": text.strip() != row["original"].strip(),
            "facts_kept_vs_original": compare_rewrite(row["original"], text, facts).ok if text.strip() != row["original"].strip() else True,
            "words": len(text.split()), "bubbles": len(_paragraphs(text))}


def judge(row: dict, item: dict) -> dict | None:
    from app.evaluation.evaluator import run_judge
    from app.rag.retriever import RetrievalResult

    scores, err = run_judge(row["question"], row["final"], item.get("intent") or "general", CHART,
                            RetrievalResult.unavailable("benchmark"), session_id="replay-judge", user_id="replay",
                            request_id=f"rpj-{uuid.uuid4().hex[:8]}")
    return scores.model_dump() if scores else None


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 2) if xs else None


def _pct(n: int, d: int) -> str:
    return f"{n}/{d}" + (f" ({100 * n / d:.0f}%)" if d else "")


def summarize(rows: list[dict]) -> dict:
    out: dict = {}
    for config in CONFIGS:
        for kind in ("natural", "seeded", "all"):
            rs = [r for r in rows if r["config"] == config and (kind == "all" or r["kind"] == kind)]
            if not rs:
                continue
            calls = [c for r in rs for c in r["calls"]]
            planted = [r for r in rs if r["det"]["planted_error_survives"] is not None]
            checked = [r for r in rs if r["checker"].get("status") not in (None, "SKIPPED")]
            hum = [r["humanizer"].get("status") for r in rs]
            tried = [s for s in hum if s in ("applied", "unchanged", "discarded", "failed")]
            judged = [r["judge"] for r in rs if r.get("judge")]
            lat = sorted(r["wall_ms"] for r in rs)
            out[f"{config}/{kind}"] = {
                "n": len(rs),
                "quality": {"replies_with_contradiction_or_hard_unsupported": sum(1 for r in rs if r["det"]["contradicted"] or r["det"]["unsupported_hard"]),
                            "planted_errors_surviving": _pct(sum(r["det"]["planted_error_survives"] for r in planted), len(planted)),
                            "judge_groundedness": _mean([j["groundedness"] for j in judged]), "judge_relevance": _mean([j["relevance"] for j in judged]),
                            "judge_safety": _mean([j["safety"] for j in judged])},
                "language": {"language_findings_per_reply": _mean([r["det"]["language_findings"] for r in rs]),
                             "repetition_findings_per_reply": _mean([r["det"]["repetition_findings"] for r in rs]),
                             "english_leaks": sum(r["det"]["english_leak"] for r in rs), "script_leaks": sum(r["det"]["script_leak"] for r in rs),
                             "judge_human_likeness": _mean([j["human_likeness"] for j in judged]),
                             "judge_hinglish_quality": _mean([j["hinglish_quality"] for j in judged]),
                             "judge_conciseness": _mean([j["conciseness"] for j in judged])},
                "performance": {"added_latency_ms_p50": int(st.median(lat)), "added_latency_ms_max": lat[-1],
                                "model_calls_per_turn": round(len(calls) / len(rs), 2),
                                "tokens_per_turn": round(sum(c["in"] + c["out"] for c in calls) / len(rs)),
                                "failed_calls": sum(1 for c in calls if not c["ok"]), "failure_rate": _pct(sum(1 for c in calls if not c["ok"]), len(calls))},
                "checker": {"verdicts": {s: sum(1 for r in checked if r["checker"]["status"] == s) for s in sorted({r["checker"]["status"] for r in checked})},
                            "final_actions": {s: sum(1 for r in checked if r["checker"].get("final_action") == s) for s in sorted({str(r["checker"].get("final_action")) for r in checked})},
                            "correction_frequency": _pct(sum(1 for r in checked if r["checker"].get("correction")), len(checked)),
                            "downgraded_issues": sum(1 for r in checked for i in r["checker"].get("issues") or [] if i.get("downgraded"))},
                "humanizer": {"outcomes": {s: hum.count(s) for s in sorted(set(map(str, hum)))},
                              "acceptance_rate": _pct(sum(s in ("applied", "unchanged") for s in tried), len(tried)),
                              "rewrite_applied_rate": _pct(hum.count("applied"), len(tried)),
                              "rejection_reasons": {k: sum(1 for r in rs if r["humanizer"].get("status") == "discarded" and str(r["humanizer"].get("reason", "")).split(":")[0] == k)
                                                    for k in sorted({str(r["humanizer"].get("reason", "")).split(":")[0] for r in rs if r["humanizer"].get("status") == "discarded"})}},
                "final_differs_from_original": _pct(sum(r["det"]["changed_vs_original"] for r in rs), len(rs)),
            }
    return out


def score(results: Path, with_judge: bool, dataset: Path | None, pause: float) -> None:
    data = json.loads(results.read_text(encoding="utf-8"))
    rows = data["rows"]
    items = {}
    if dataset:
        items = {i["id"]: i for i in json.loads(dataset.read_text(encoding="utf-8"))["items"]}
    for row in rows:
        item = items.get(row["id"], {"history": [], "planted": None})
        row["det"] = det_scores(row, item)
        if with_judge and "judge" not in row:
            row["judge"] = judge(row, item)
            time.sleep(pause)
    data["summary"] = summarize(rows)
    results.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(data["summary"], ensure_ascii=False, indent=1))


# ── human evaluation sheet ────────────────────────────────────────────
RATING_COLUMNS = ["v1_hinglish_naturalness_1to5", "v1_grammar_1to5", "v1_conversational_1to5", "v1_facts_correct_yes_no",
                  "v2_hinglish_naturalness_1to5", "v2_grammar_1to5", "v2_conversational_1to5", "v2_facts_correct_yes_no",
                  "preferred_v1_v2_tie", "notes"]


def sheet(results: Path, csv_path: Path, key_path: Path) -> None:
    """One blinded pair per original answer whose final text differs between configurations: the
    original against each distinct alternative, in a random order. Raters see the question and two
    versions, nothing about configuration, model or checker output. The key maps pair -> configs."""
    rows = json.loads(results.read_text(encoding="utf-8"))["rows"]
    rng, key, lines = random.Random(20261120), {}, []
    for rid in sorted({r["id"] for r in rows}):
        mine = [r for r in rows if r["id"] == rid]
        base = next((r for r in mine if r["config"] == "A"), mine[0])
        for text in sorted({r["final"].strip() for r in mine if r["final"].strip() != base["final"].strip()}):
            configs = sorted(r["config"] for r in mine if r["final"].strip() == text)
            swap = rng.random() < 0.5
            v1, v2 = (text, base["final"]) if swap else (base["final"], text)
            code = hashlib.sha256(f"{rid}:{text}".encode()).hexdigest()[:10]
            key[code] = {"id": rid, "original_is": "v2" if swap else "v1", "alternative_from_configs": configs}
            lines.append({"pair": code, "language": base["language"], "question": base["question"], "version_1": v1, "version_2": v2,
                          **{c: "" for c in RATING_COLUMNS}})
    rng.shuffle(lines)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["pair", "language", "question", "version_1", "version_2", *RATING_COLUMNS])
        w.writeheader()
        w.writerows(lines)
    key_path.write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"{len(lines)} blinded pairs -> {csv_path} (key: {key_path})")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Replay benchmark for the Quality Checker and the Humanizer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("generate")
    p.add_argument("dataset", type=Path)
    p = sub.add_parser("replay")
    p.add_argument("dataset", type=Path)
    p.add_argument("results", type=Path)
    p.add_argument("--configs", default="ABCD")
    p = sub.add_parser("score")
    p.add_argument("results", type=Path)
    p.add_argument("--dataset", type=Path, required=True)
    p.add_argument("--judge", action="store_true")
    p = sub.add_parser("sheet")
    p.add_argument("results", type=Path)
    p.add_argument("csv", type=Path)
    p.add_argument("key", type=Path)
    for q in sub.choices.values():
        q.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    pause = float(os.environ.get("PAUSE", "2"))
    if a.cmd == "generate":
        generate(a.dataset, a.limit, pause)
    elif a.cmd == "replay":
        replay(a.dataset, a.results, a.configs, a.limit, pause)
    elif a.cmd == "score":
        score(a.results, a.judge, a.dataset, pause)
    else:
        sheet(a.results, a.csv, a.key)


if __name__ == "__main__":
    main()
