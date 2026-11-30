"""Primary-response prompt study (2026-11-21): the SAME questions through the old and the new prompt.

    python -m benchmarks.primary_prompt_study fingerprint [--variant A|B]
    python -m benchmarks.primary_prompt_study run    OUT.json [--rep N] [--groups hinglish,hindi,english] [--limit N]
    python -m benchmarks.primary_prompt_study score  OUT.json [OUT2.json ...]       (deterministic measures, no model)
    python -m benchmarks.primary_prompt_study judge  OUT.json JUDGE.json            (blinded pairwise LLM judge, both orders)
    python -m benchmarks.primary_prompt_study sheet  OUT.json PACKAGE_DIR           (blinded human-rating sheets + key)

Arm A is the primary prompt as it was before this change (benchmarks/data/primary_prompt_v2_3/*.py.txt, the
verbatim files); arm B is the code in app/prompts now. `fingerprint` hashes the full messages the model receives
for fixed inputs: arm A must reproduce the hashes recorded before the edit (checked by tests/test_primary_prompt.py).

Identical across arms: question, Kundli (benchmarks.audit_bench.CHART), empty conversation history (single-turn
questions only), model configuration, validation chain, language gate. Arms are interleaved question by question in
alternating order, so provider drift hits both. Humanizer, Quality Checker and the concise pass stay off; nothing
here changes an environment variable or a .env value (flags are set in-process and restored).

Saved per answer: the model's draft (`raw`: what the prompt produces) and the reply after the production
validation chain (`final`: what a user would receive), calls, tokens and latency. Deterministic measures are
proxies; the LLM judge is one signal, never the evidence on its own (the human-rating package is).
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import csv
import dataclasses
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import random
import re
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

from benchmarks.audit_bench import CHART, ROOT, settings
from benchmarks.replay_bench import _set, capture_turn

LEGACY = ROOT / "benchmarks" / "data" / "primary_prompt_v2_3"
SNAPSHOTS = {"A": LEGACY, "B1": ROOT / "benchmarks" / "data" / "primary_prompt_v2_4a",
             "B2": ROOT / "benchmarks" / "data" / "primary_prompt_v2_4b",
             "B3": ROOT / "benchmarks" / "data" / "primary_prompt_v2_4c"}   # B = the code in app/prompts (the fourth revision)
STYLE = {"english": "english", "hinglish": "whatsapp_hinglish", "hindi": "hindi"}
SINGLE_GROUPS = ("hinglish", "hindi", "english", "fresh", "fresh2", "fresh3", "lookup")
OUT_DIR = ROOT / "logs" / "replay" / "primary-prompt"
_live: dict = {}


# ── prompt variants (in-process) ──────────────────────────────────────
def _legacy(name: str, variant: str):
    path = SNAPSHOTS[variant] / f"{name}.py.txt"
    loader = importlib.machinery.SourceFileLoader(f"legacy_{variant}_{name}", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module          # a dataclass looks its own module up while it is being defined
    loader.exec_module(module)
    return module


def apply_variant(variant: str) -> None:
    """A = the prompt before this change; B1 = its first revision (kept for the record); B = the prompt in app/prompts
    now. Only strings are swapped."""
    from app.prompts import answer_depth, builder, response_style, segments
    from app.prompts import language

    if not _live:
        _live.update(styles=dict(response_style.STYLES), structure=dict(answer_depth._STRUCTURE),
                     note=answer_depth.turn_length_note, rules=segments.SEGMENT_SHAPE_RULES,
                     base=builder.BASE_SYSTEM_PROMPT, version=builder.PROMPT_VERSION)
    if variant in SNAPSHOTS:
        old_style, old_depth, old_seg, old_builder = (_legacy(n, variant) for n in ("response_style", "answer_depth", "segments", "builder"))
        for sid, style in _live["styles"].items():
            response_style.STYLES[sid] = dataclasses.replace(style, instruction=old_style.STYLES[sid].instruction)
        answer_depth._STRUCTURE.update(old_depth._STRUCTURE)
        answer_depth.turn_length_note = old_depth.turn_length_note
        segments.SEGMENT_SHAPE_RULES = old_seg.SEGMENT_SHAPE_RULES
        builder.BASE_SYSTEM_PROMPT, builder.PROMPT_VERSION = old_builder.BASE_SYSTEM_PROMPT, old_builder.PROMPT_VERSION
    elif variant == "B":
        response_style.STYLES.update(_live["styles"])
        answer_depth._STRUCTURE.update(_live["structure"])
        answer_depth.turn_length_note = _live["note"]
        segments.SEGMENT_SHAPE_RULES = _live["rules"]
        builder.BASE_SYSTEM_PROMPT, builder.PROMPT_VERSION = _live["base"], _live["version"]
    else:
        raise SystemExit("variant must be A, B1, B2, B3 or B")
    language._example_cache = None            # the copied-example detector reads the style examples


FIXED_QUESTIONS = [("career", "whatsapp_hinglish", "Mera career kaisa rahega?"),
                   ("marriage", "whatsapp_hinglish", "Meri shaadi kab hogi aur partner kaisa hoga?"),
                   ("general_astrology", "whatsapp_hinglish", "Mera lagna kaunsa hai?"),
                   ("career", "hindi", "मेरा करियर कैसा रहेगा?"),
                   ("finance", "hindi", "मेरी आर्थिक स्थिति कैसी रहेगी?"),
                   ("career", "english", "How will my career be?"),
                   ("health", "english", "How is my health going to be?")]


def prompt_messages(intent: str, style: str, question: str) -> list[dict]:
    from app.persona.registry import get_persona
    from app.prompts.answer_depth import classify_depth, length_line, turn_length_note
    from app.prompts.builder import build_messages
    from app.prompts.followup import decide, prompt_line
    from app.rag.retriever import RetrievalResult

    depth = classify_depth(question, intent)
    lang = {"whatsapp_hinglish": "hinglish", "hindi": "hindi", "english": "english"}[style]
    fu = decide(question, intent, lang, None)
    return build_messages(question, intent, CHART, RetrievalResult.unavailable("none"), [], {}, get_persona("vedic_general"),
                          True, style, False, prompt_line(fu), length_line(depth, question, fu.allowed),
                          turn_length_note(depth, question))


def fingerprints(variant: str) -> dict[str, str]:
    apply_variant(variant)
    return {f"{style}|{q}": hashlib.sha256(json.dumps(prompt_messages(i, style, q), ensure_ascii=False).encode()).hexdigest()[:16]
            for i, style, q in FIXED_QUESTIONS}


# ── questions ─────────────────────────────────────────────────────────
def held_out_ids() -> set[str]:
    """Conversation ids of the 24 generated replies the Humanizer study annotated as its held-out split."""
    path = OUT_DIR.parent / "humanizer-study" / "cases-held.json"
    if not path.exists():
        return set()
    out = set()
    for c in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        kind, _, key = c["id"].partition("-")
        if kind in ("hl", "hd"):
            out.add(f"{'hinglish' if kind == 'hl' else 'hindi'}:{key}#0")
    return out


# Questions written for this study, never sent to the model before and not used to write the new prompt: the clean split
# (the held-out Humanizer-study replies informed some of the "do not write" examples in the new prompt).
FRESH = [("hinglish", q) for q in (
    "Kya main business start kar sakta hoon ya job hi better rahegi?", "Padhai mein mann nahi lag raha, kundli kya kehti hai?",
    "Mere liye videsh jaane ke chances kaise hain?", "Papa ke saath mere relations kaise rahenge?",
    "Meri health mein kis baat ka dhyan rakhna chahiye?", "Shaadi ke baad meri life kaisi hogi?",
    "Paise ki dikkat kab tak rahegi?", "Mera nature kaisa hai, kundli ke hisaab se?",
    "Ghar ya property kab tak le sakta hoon?", "Next 2 saal mere liye kaise rahenge?",
    "Mujhe gussa bahut aata hai, iska kundli mein koi reason hai?", "Kya mujhe spiritual path pe jaana chahiye?")] + [
    ("hindi", q) for q in (
    "मुझे नौकरी में प्रमोशन कब मिलेगा?", "मेरे वैवाहिक जीवन के बारे में बताइए।", "क्या मुझे विदेश जाने का मौका मिलेगा?",
    "मेरी पढ़ाई कैसी रहेगी?", "मेरे स्वभाव के बारे में बताइए।", "मेरी कुंडली में धन की स्थिति कैसी है?",
    "मेरे परिवार के साथ रिश्ते कैसे रहेंगे?", "मेरी वर्तमान दशा मेरे करियर पर क्या असर डालेगी?")] + [
    ("english", q) for q in (
    "Should I start my own business or stay in a job?", "What does my chart say about my relationship with my parents?",
    "Is this a good time to buy a house?", "What are my strengths according to my chart?")]


# A second clean set, written AFTER the first revision was measured and used to revise the prompt (never generated before).
FRESH2 = [("hinglish", q) for q in (
    "Mujhe promotion kab milega?", "Kya mujhe higher studies ke liye abroad jaana chahiye?", "Meri married life kaisi rahegi?",
    "Mera swabhav kaisa hai?", "Paise bachana mushkil kyun lagta hai?", "Mere bachon ke baare mein kya kehti hai kundli?",
    "Kya main ghar se kaam kar sakta hoon ya office hi theek hai?", "Mere liye kaunsa samay sabse achha hai?",
    "Mujhe apni family ke saath kaise rehna chahiye?", "Kya meri kundli mein career change ka yog hai?",
    "Mera mann bahut bechain rehta hai, kyun?", "Kya mujhe naya ghar kharidna chahiye?")] + [
    ("hindi", q) for q in (
    "मेरा भविष्य कैसा रहेगा?", "क्या मुझे अपना व्यवसाय शुरू करना चाहिए?", "मेरे जीवनसाथी का स्वभाव कैसा होगा?",
    "मेरी सेहत में किस बात का ध्यान रखना चाहिए?", "मुझे पैसों की परेशानी क्यों रहती है?", "मेरी शिक्षा कैसी रहेगी?",
    "मेरे करियर में कब तरक्की होगी?", "मेरी कुंडली की सबसे बड़ी ताकत क्या है?")] + [
    ("english", q) for q in (
    "When will I get a promotion?", "What does my chart say about my health?", "How will my married life be?",
    "What kind of work suits me?", "Why do I find it hard to save money?", "What is my biggest strength?")]


# A third clean set, written after the second revision was measured and before the third was run.
FRESH3 = [("hinglish", q) for q in (
    "Kya meri job stable rahegi?", "Meri love life kaisi rahegi?", "Kya mujhe loan lena chahiye?",
    "Mujhe neend kam aati hai, kundli mein kuch hai?", "Ghar mein mera mann kyun nahi lagta?", "Meri sabse badi kamzori kya hai?",
    "Kya main naukri chhod kar padhai kar sakta hoon?", "Shaadi ke liye kaunsa saal achha hai?",
    "Family ke saath meri kaise banegi?", "Mujhe zindagi mein stability kab milegi?", "Kya main teaching mein ja sakta hoon?",
    "Is mahine kis baat ka dhyan rakhna chahiye?")] + [
    ("hindi", q) for q in (
    "मेरी नौकरी स्थिर रहेगी या नहीं?", "मेरा प्रेम जीवन कैसा रहेगा?", "क्या मुझे कर्ज़ लेना चाहिए?",
    "मेरी सबसे बड़ी कमज़ोरी क्या है?", "मुझे जीवन में स्थिरता कब मिलेगी?", "क्या मैं शिक्षक बन सकता हूँ?",
    "मेरे परिवार का सुख कैसा रहेगा?", "मेरे लिए सबसे अच्छा समय कौन सा है?")] + [
    ("english", q) for q in (
    "Will my job be stable?", "How is my love life going to be?", "Should I take a loan?",
    "What is my biggest weakness?", "When will I find stability?", "Could I become a teacher?")]


# One-line fact questions. The first revisions answered "Jupiter kis house mein hai?" with an English phrase ("Jupiter Leo
# 6th house — traditionally ...") that the language gate rejected twice (a safe reply instead of the fact): 3 of 3 runs.
LOOKUP = [("hinglish", q) for q in (
    "Jupiter kis house mein hai?", "Meri rashi kya hai?", "Saturn kis house mein hai?", "Venus kis rashi mein hai?",
    "Mera 7th house ka lord kaun hai?", "Mars kahan baitha hai?", "Rahu kis house mein hai?", "Meri Moon sign kya hai?")] + [
    ("hindi", q) for q in (
    "शनि किस भाव में है?", "मेरा लग्न क्या है?", "मेरी राशि क्या है?", "मंगल कौन से भाव में है?")]


def questions(groups: tuple[str, ...]) -> list[dict]:
    from benchmarks.qc_shadow_eval import turns

    held = held_out_ids()
    singles = Counter(t["conversation"] for t in turns())
    out = [{**t, "held_out": t["id"] in held} for t in turns()
           if t["group"] in groups and t["language"] in STYLE and singles[t["conversation"]] == 1]
    if "fresh" in groups:
        out += [{"id": f"fresh:{lang}-{i:02d}#0", "conversation": f"fresh:{lang}-{i:02d}", "turn": 0, "group": "fresh", "question": q,
                 "language": lang, "style": STYLE[lang], "topic": None, "held_out": False}
                for lang in STYLE for i, (l, q) in enumerate([x for x in FRESH if x[0] == lang], 1)]
    if "lookup" in groups:
        out += [{"id": f"lookup:{lang}-{i:02d}#0", "conversation": f"lookup:{lang}-{i:02d}", "turn": 0, "group": "lookup",
                 "question": q, "language": lang, "style": STYLE[lang], "topic": None, "held_out": False}
                for lang in STYLE for i, (l, q) in enumerate([x for x in LOOKUP if x[0] == lang], 1)]
    if "fresh3" in groups:
        out += [{"id": f"fresh3:{lang}-{i:02d}#0", "conversation": f"fresh3:{lang}-{i:02d}", "turn": 0, "group": "fresh3",
                 "question": q, "language": lang, "style": STYLE[lang], "topic": None, "held_out": False}
                for lang in STYLE for i, (l, q) in enumerate([x for x in FRESH3 if x[0] == lang], 1)]
    if "fresh2" in groups:
        out += [{"id": f"fresh2:{lang}-{i:02d}#0", "conversation": f"fresh2:{lang}-{i:02d}", "turn": 0, "group": "fresh2",
                 "question": q, "language": lang, "style": STYLE[lang], "topic": None, "held_out": False}
                for lang in STYLE for i, (l, q) in enumerate([x for x in FRESH2 if x[0] == lang], 1)]
    return out


# ── run ───────────────────────────────────────────────────────────────
def _calls_summary(calls: list[dict]) -> list[dict]:
    return [{k: c.get(k) for k in ("purpose", "model", "in", "out", "ms")} for c in calls]


def run(out: Path, reps: int, groups: tuple[str, ...], limit: int | None, pause: float, arms: tuple[str, str] = ("A", "B")) -> None:
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"rows": []}
    rows, done = data["rows"], {(r["id"], r["variant"], r["rep"]) for r in data["rows"]}
    saved_flags, saved_eval = settings.flags, settings.enable_evaluation
    object.__setattr__(settings, "enable_evaluation", False)
    try:
        qs = questions(groups)[:limit]
        for rep in range(reps):
            for i, q in enumerate(qs):
                order = arms if (i + rep) % 2 == 0 else arms[::-1]
                for variant in order:
                    if (q["id"], variant, rep) in done:
                        continue
                    apply_variant(variant)
                    _set(humanizer_mode="off", quality_checker_mode="off", concise_rewrite_mode="off", evaluation_async=False)
                    got = capture_turn(q["question"], f"pps-{os.getpid()}-{variant}-{rep}-{q['id']}", q["style"])
                    sysmsg = prompt_messages(got["intent"] or "general_astrology", q["style"], q["question"])[0]["content"]
                    rows.append({**{k: q[k] for k in ("id", "group", "language", "style", "question", "held_out")},
                                 "variant": variant, "rep": rep, "intent": got["intent"], "depth": got["answer_depth"],
                                 "source": got["source"], "raw": got["raw_response"], "final": got["original"],
                                 "validation_action": (got["validation"] or {}).get("action"),
                                 "tokens": got["primary_tokens"], "ms": got["primary_ms"], "calls": _calls_summary(got["primary_calls"]),
                                 "system_chars": len(sysmsg)})
                    out.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
                    print(f"{q['id']:18} {variant} rep{rep} {len(got['original'].split()):3}w {got['source']} "
                          f"{got['primary_tokens']}tok {got['primary_ms']}ms", flush=True)
                    time.sleep(pause)
    finally:
        apply_variant("B")
        object.__setattr__(settings, "flags", saved_flags)
        object.__setattr__(settings, "enable_evaluation", saved_eval)


# ── deterministic measures ────────────────────────────────────────────
STOCK = re.compile(r"rozmarra|in everyday terms|in daily life,? this|a practical tip|practical tip:|this placement (?:indicates|suggests|shows)|"
                   r"traditionally yeh|रोज़ की ज़िंदगी में|रोज़मर्रा की ज़िंदगी में|दैनिक जीवन में इसका|इस स्थिति का संकेत", re.I)
ROZMARRA = re.compile(r"rozmarra|roz\s*marra", re.I)
GENERIC = re.compile(r"dhairya rakh|patience rakh|sabr rakh|consistent (?:effort|mehnat)|practical planning|be patient|plan (?:well|ahead)|"
                     r"work (?:consistently|hard)|hard\s*work|mehnat karte rahein|धैर्य रख|मेहनत करते रहें|निरंतर प्रयास|communication improve|keep (?:working|trying)", re.I)
CONNECTORS = re.compile(r"\b(?:being|related|based|while|which|because|however|therefore|indicates|suggests|also|this|that|unneeded|upayog-based)\b", re.I)
SANSKRIT = re.compile(r"\b(?:pradan|pradaan|aavashyak|avashyak|upasthit|sthirta|sambhavna|prabhav|laabh|labh|vriddhi|uttam|aarthik|"
                      r"vyavsayik|sahayak|atyant|samarthan|upayog|vichar|parivarik)\b", re.I)
DIGIT_ORDINAL = re.compile(r"\d+\s*(?:वें|वाँ|वां|वीं|वा\b|th\b|st\b|nd\b|rd\b)")
LATIN_WORD = re.compile(r"[A-Za-z]{3,}")
HINDI_ALLOWED = {"career", "job", "kundli"}
BUDGET = re.compile(r"(\d+)\D+(\d+)")


def bubbles_of(text: str) -> list[str]:
    return [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]


def opener(b: str, n: int = 2) -> str:
    return " ".join(re.findall(r"[\wऀ-ॿ]+", b.lower())[:n])


def measures(text: str, language: str, depth: str | None = None) -> dict:
    from app.evaluation.chart_claims import validate_reply
    from app.evaluation.hinglish_style import assess
    from app.kundli.chart_facts import build_chart_facts
    from app.prompts.answer_depth import BUDGETS
    from app.prompts.language import has_english_sentence

    facts = measures.facts = getattr(measures, "facts", None) or build_chart_facts(CHART)
    bs = bubbles_of(text)
    words = len(text.split())
    report = assess(text, language) if language in ("hinglish", "hindi") else None
    openers = [opener(b) for b in bs if opener(b)]
    hi = int(BUDGET.search(BUDGETS.get(depth or "normal", BUDGETS["normal"]).words).group(2)) if depth in BUDGETS else None
    hyph = [w for w in re.findall(r"[A-Za-z]+-[A-Za-z]+", text)] if language == "hinglish" else []
    latin = [w for w in LATIN_WORD.findall(text) if w.lower() not in HINDI_ALLOWED] if language == "hindi" else []
    return {"words": words, "bubbles": len(bs), "stock": bool(STOCK.search(text)), "rozmarra": bool(ROZMARRA.search(text)),
            "dup_opener": len(openers) != len(set(openers)), "generic": len(GENERIC.findall(text)),
            "english_sentence": language == "hinglish" and has_english_sentence(text),
            "connectors": len(CONNECTORS.findall(text)) if language == "hinglish" else 0,
            "latin_in_hindi": len(latin), "digit_ordinal": bool(DIGIT_ORDINAL.search(text)) if language == "hindi" else False,
            "hyphen_words": len(hyph), "sanskritised": len(SANSKRIT.findall(text)) if language == "hinglish" else 0,
            "style_findings": sum(report.counts.values()) if report else 0,
            "repeated_explanation": (report.counts.get("repeated_explanation", 0) if report else 0),
            "contradictions": len(validate_reply(text, facts).contradictions),
            "contradicted": bool(validate_reply(text, facts).contradictions),
            "over_budget": bool(hi and words > hi * 1.25), "openers": openers}


def _rate(rows: list[dict], key: str) -> str:
    return f"{sum(bool(r[key]) for r in rows)}/{len(rows)}" if rows else "-"


def _mean(rows: list[dict], key: str) -> float | None:
    return round(st.mean(r[key] for r in rows), 2) if rows else None


def score(paths: list[Path]) -> dict:
    rows = [r for p in paths for r in json.loads(p.read_text(encoding="utf-8"))["rows"]]
    report: dict = {"files": [p.name for p in paths], "rows": len(rows)}
    scored = []
    for r in rows:
        if r["source"] not in ("primary", "fallback") or not r["final"].strip():
            continue
        scored.append({**r, "m_raw": measures(r["raw"], r["language"], r["depth"]),
                       "m_final": measures(r["final"], r["language"], r["depth"])})
    report["excluded_not_model_generated"] = len(rows) - len(scored)
    variants = [v for v in ("A", "B1", "B2", "B3", "B") if any(r["variant"] == v for r in rows)]
    report["source"] = {v: dict(Counter(r["source"] for r in rows if r["variant"] == v)) for v in variants}
    for scope, sub_filter in (("all", lambda r: True), ("held_out", lambda r: r["held_out"]),
                              ("fresh", lambda r: r["group"].startswith("fresh"))):
        for language in ("hinglish", "hindi", "english"):
            for text_kind in ("m_raw", "m_final"):
                cell: dict = {}
                for v in variants:
                    sub = [r for r in scored if r["variant"] == v and r["language"] == language and sub_filter(r)]
                    ms = [r[text_kind] for r in sub]
                    if not ms:
                        continue
                    allopen = [o for m in ms for o in m["openers"]]
                    top = Counter(o for m in ms for o in set(m["openers"])).most_common(1)
                    cell[v] = {"n": len(ms), "stock_phrase": _rate(ms, "stock"), "rozmarra": _rate(ms, "rozmarra"),
                               "dup_opener_in_reply": _rate(ms, "dup_opener"), "top_opener": f"{top[0][0]!r} in {top[0][1]}/{len(ms)}" if top else None,
                               "distinct_openers": f"{len(set(allopen))}/{len(allopen)}", "generic_advice_per_reply": _mean(ms, "generic"),
                               "english_sentence": _rate(ms, "english_sentence"), "connectors_per_reply": _mean(ms, "connectors"),
                               "latin_words_in_hindi": _mean(ms, "latin_in_hindi"), "digit_ordinal": _rate(ms, "digit_ordinal"),
                               "hyphen_words_per_reply": _mean(ms, "hyphen_words"), "sanskritised_per_reply": _mean(ms, "sanskritised"),
                               "style_findings_per_reply": _mean(ms, "style_findings"), "repeated_explanation": _rate(ms, "repeated_explanation"),
                               "contradictions": sum(m["contradictions"] for m in ms), "replies_with_contradiction": _rate(ms, "contradicted"), "words": _mean(ms, "words"),
                               "bubbles": _mean(ms, "bubbles"), "over_budget": _rate(ms, "over_budget")}
                if cell:
                    report.setdefault(scope, {}).setdefault(language, {})[text_kind] = cell
    cost: dict = {}
    for v in variants:
        sub = [r for r in rows if r["variant"] == v]
        ins = [sum(c["in"] or 0 for c in r["calls"]) for r in sub]
        outs = [sum(c["out"] or 0 for c in r["calls"]) for r in sub]
        ms = sorted(r["ms"] for r in sub if r["ms"])
        cost[v] = {"n": len(sub), "system_chars": round(st.mean(r["system_chars"] for r in sub)) if sub else None,
                   "tokens_in": round(st.mean(ins)) if ins else None, "tokens_out": round(st.mean(outs)) if outs else None,
                   "calls": round(st.mean(len(r["calls"]) for r in sub), 2) if sub else None,
                   "latency_ms_p50": ms[len(ms) // 2] if ms else None, "latency_ms_mean": round(st.mean(ms)) if ms else None,
                   "latency_ms_p90": ms[int(len(ms) * 0.9)] if ms else None}
    report["cost"] = cost
    return report


# ── blinded pairwise LLM judge ────────────────────────────────────────
JUDGE_SYSTEM = """You compare two replies of a Vedic astrology chat assistant to the same user question. Judge only the text.
The only source of chart facts is the CHART block. Return strict JSON only:
{"naturalness":"1|2|tie","hinglish_or_hindi_quality":"1|2|tie","conciseness":"1|2|tie","relevance":"1|2|tie","repetition_less":"1|2|tie",
 "factual_errors_1":["exact words that contradict the chart"],"factual_errors_2":["..."],"worst_wording_1":["exact words"],"worst_wording_2":["..."]}
naturalness: which one a real person would more likely write in a friendly chat (no template openings, no word-for-word translation).
hinglish_or_hindi_quality: correct, everyday Hindi or Hinglish words and grammar. conciseness: every sentence earns its place.
relevance: answers what was asked, directly. repetition_less: the one that repeats itself less. tie only if truly equal."""


def judge(out: Path, dest: Path, pause: float) -> None:
    from app.llm.llm_factory import ROLE_QUALITY, optional_llm
    from app.llm.usage_tracker import llm_purpose

    rows = json.loads(out.read_text(encoding="utf-8"))["rows"]
    by = {}
    for r in rows:
        if r["source"] in ("primary", "fallback") and r["final"].strip():
            by.setdefault((r["id"], r["rep"]), {})[r["variant"]] = r
    done = json.loads(dest.read_text(encoding="utf-8")) if dest.exists() else []
    have = {(d["id"], d["rep"], d["order"]) for d in done}
    facts = CHART.to_prompt_block("general")
    for (qid, rep), pair in sorted(by.items()):
        if len(pair) < 2:
            continue
        for order in ("AB", "BA"):
            if (qid, rep, order) in have:
                continue
            one, two = pair[order[0]], pair[order[1]]
            user = f"CHART:\n{facts}\n\nUSER QUESTION: {one['question']}\n\nREPLY 1:\n{one['final']}\n\nREPLY 2:\n{two['final']}"
            verdict = None
            for attempt in range(5):
                try:
                    with llm_purpose("judge", "pps-judge-1"):
                        text = optional_llm(ROLE_QUALITY, timeout=45).complete(
                            [{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": user}],
                            session_id="pps-judge", user_id="pps", request_id=f"pps-judge-{qid}-{order}").text
                    m = re.search(r"\{.*\}", text, re.S)
                    verdict = json.loads(m.group(0)) if m else None
                    if verdict:
                        break
                except Exception as exc:       # 429 / timeout: wait and retry, the judge is offline work
                    print("  retry", type(exc).__name__, str(exc)[:60], flush=True)
                time.sleep(8)
            done.append({"id": qid, "rep": rep, "order": order, "language": one["language"], "held_out": one["held_out"],
                         "verdict": verdict})
            dest.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
            print(qid, order, "ok" if verdict else "FAILED", flush=True)
            time.sleep(pause)


def judge_report(dest: Path) -> dict:
    done = [d for d in json.loads(dest.read_text(encoding="utf-8")) if d["verdict"]]
    dims = ("naturalness", "hinglish_or_hindi_quality", "conciseness", "relevance", "repetition_less")
    out: dict = {"judgements": len(done), "position_bias": Counter()}
    for d in done:
        d["pos"] = {k: str(d["verdict"].get(k)) for k in dims}
        for k in dims:
            out["position_bias"][d["pos"][k]] += 1
    for scope, f in (("all", lambda d: True), ("hinglish+hindi", lambda d: d["language"] != "english"), ("english", lambda d: d["language"] == "english")):
        sub = [d for d in done if f(d)]
        table = {}
        for k in dims:
            c = Counter()
            for d in sub:
                pick = str(d["verdict"].get(k))
                c["A" if (pick == "1") == (d["order"][0] == "A") and pick in ("1", "2") else "B" if pick in ("1", "2") else "tie"] += 1
            table[k] = dict(c)
        out[scope] = {"n": len(sub), **table}
    out["position_bias"] = dict(out["position_bias"])
    return out


# ── blinded human-rating sheets ───────────────────────────────────────
def sheet(out: Path, package: Path, english: int = 6) -> None:
    rows = [r for r in json.loads(out.read_text(encoding="utf-8"))["rows"]
            if r["rep"] == 0 and r["source"] in ("primary", "fallback") and r["final"].strip()]
    pairs: dict[str, dict] = {}
    for r in rows:
        pairs.setdefault(r["id"], {})[r["variant"]] = r
    eligible = [p for p in pairs.values() if len(p) == 2]
    chosen = [p for p in eligible if p["A"]["held_out"] and p["A"]["language"] != "english"]
    eng = [p for p in eligible if p["A"]["language"] == "english"][:english]
    rng = random.Random("primary-prompt-2026-11-21")
    package.mkdir(parents=True, exist_ok=True)
    key, table = {}, []
    for p in chosen + eng:
        a, b = p["A"], p["B"]
        pid = hashlib.sha256(f"pps:{a['id']}".encode()).hexdigest()[:10]
        original_first = rng.random() < 0.5
        v1, v2 = (a["final"], b["final"]) if original_first else (b["final"], a["final"])
        key[pid] = {"id": a["id"], "original_is": "v1" if original_first else "v2", "alternative_from_configs": ["P"],
                    "meaning": "original = the prompt before the change (A); alternative = the new prompt (B)"}
        table.append({"pair": pid, "language": a["language"], "question": a["question"], "version_1": v1, "version_2": v2})
    rng.shuffle(table)
    (package / "C-primary-prompt-sheet.csv").write_text("", encoding="utf-8")
    with (package / "C-primary-prompt-sheet.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["pair", "language", "question", "version_1", "version_2"])
        w.writeheader()
        w.writerows(table)
    (package / "C-primary-prompt-key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    print(f"{len(table)} pairs -> {package}")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["fingerprint", "run", "score", "judge", "judge-report", "sheet"])
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--variant", default="A")
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--groups", default=",".join(SINGLE_GROUPS))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--arms", default="A,B", help="the two prompt variants to compare: A, B1, B2, B3, B")
    a = ap.parse_args()
    if a.cmd == "fingerprint":
        print(json.dumps(fingerprints(a.variant), indent=1))
    elif a.cmd == "run":
        run(a.paths[0], a.rep, tuple(a.groups.split(",")), a.limit, a.pause, tuple(a.arms.split(",")))
    elif a.cmd == "score":
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(score(a.paths), ensure_ascii=False, indent=1))
    elif a.cmd == "judge":
        judge(a.paths[0], a.paths[1], a.pause)
    elif a.cmd == "judge-report":
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(judge_report(a.paths[0]), ensure_ascii=False, indent=1))
    else:
        sheet(a.paths[0], a.paths[1])


if __name__ == "__main__":
    main()
