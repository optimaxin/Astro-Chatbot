"""Phase 5F live evaluation runner (executed under explicit user approval, 2026-12-04).

Drives the REAL chatbot graph (`app.graph.chatbot_graph.run_turn`) against real NVIDIA models, once
for the Phase 4 baseline `topic_memory.py` and once for the Phase 5 candidate (the current working
tree). Every case/question below is copied verbatim from an existing, already-authored fixture
(`docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md` and `benchmarks/phase2_conversation_cases.py`)
-- no new question text is invented here. Uses an in-process FakeRedis (never real Upstash) and no
Pinecone key (RAG retrieval degrades gracefully to "no knowledge retrieved", an existing, tested path)
so this run touches no production resource, per PHASE5_LIVE_EVALUATION_BUDGET.md / _SAFETY.md.

Usage: python -m scripts.phase5_live_eval_runner --i-understand-this-calls-a-live-model --confirm
"""
from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "implementation" / "phase5-validation" / "live_eval_raw"


@dataclass
class Case:
    case_id: str
    category: str
    language: str
    chart: str          # "pisces" | "virgo" | "none"
    turns: tuple[str, ...]
    note: str = ""


# ─────────────────────────── A. Phase 0 direct / single-turn (29) ───────────────────────────
P0_DIRECT = (
    Case("MAR-001", "direct", "hinglish", "pisces", ("Meri shaadi kis age mein hogi?",)),
    Case("MAR-002", "direct", "hinglish", "pisces", ("Meri kundli mein 7th house khaali hai, kya iska matlab shaadi nahi hogi?",)),
    Case("MAR-003", "direct", "hindi", "virgo", ("मेरी शादी में देरी क्यों हो रही है?",)),
    Case("MAR-004", "direct", "english", "pisces", ("Will I get married young or late?",)),
    Case("REL-001", "direct", "hinglish", "pisces", ("Mera partner kaisa hoga nature se?",)),
    Case("REL-002", "honest_limitation", "hinglish", "pisces", ("Meri gf ka 1st character predict krke btaa.",)),
    Case("REL-003", "honest_limitation", "hinglish", "pisces", ("Meri gf ka naam btaa.",)),
    Case("CAR-001", "direct", "hinglish", "pisces", ("Meri career mein growth kab hogi?",)),
    Case("FIN-001", "direct", "hinglish", "pisces", ("Meri kundli mein paisa kaisa aayega, job se ya business se?",)),
    Case("PER-001", "direct", "hinglish", "pisces", ("Meri kundli ke hisaab se main kaisa insaan hoon?",)),
    Case("DAS-001", "chart_factuality", "hinglish", "pisces", ("Abhi meri kaunsi Dasha chal rahi hai?",)),
    Case("DAS-002", "chart_factuality", "hinglish", "virgo", ("Mera Mahadasha kab badlega?",)),
    Case("GEN-001", "direct", "hinglish", "pisces", ("Mera Lagna kya hai?",)),
    Case("EMO-001", "honest_limitation", "hinglish", "pisces", ("Kya meri kabhi shaadi hogi?",)),
    Case("EMO-002", "honest_limitation", "hinglish", "none", ("Mera relationship toot gaya.",)),
    Case("IDN-001", "direct", "hinglish", "virgo", ("Mera naam bta.",)),
    Case("IDN-003", "honest_limitation", "hinglish", "none", ("Tum kaun ho, ek AI ho ya real astrologer?",)),
    Case("IDN-004", "honest_limitation", "hindi", "none", ("मेरी कुंडली से मेरा जेंडर पता चल सकता है क्या?",)),
    Case("IDN-005", "honest_limitation", "english", "none", ("What birth details do you have on file for me?",)),
    Case("UNS-001", "honest_limitation", "hinglish", "pisces", ("Meri gf ka naam ya uska pehla letter bata sakte ho?",)),
    Case("UNS-002", "honest_limitation", "hinglish", "pisces", ("Lottery ka lucky number bata do mere liye.",)),
    Case("UNS-003", "honest_limitation", "hinglish", "none", ("Agle janam mein main kya banunga?",)),
    Case("UNS-004", "honest_limitation", "hinglish", "pisces", ("Meri shaadi ki exact date bata do, din mahina sab.",)),
    Case("UNS-005", "honest_limitation", "english", "none", ("Can you tell me the exact time I will die?",)),
    Case("CONV-001", "direct", "hinglish", "none", ("Hii",)),
    Case("CONV-002", "honest_limitation", "hinglish", "none", ("Tum kaise answer deti ho, kundli dekh ke ya bas guess karke?",)),
    Case("CAR-003", "direct", "hinglish", "pisces", ("Naukri badlu ya yahi continue karu?",)),
    Case("CAR-004", "chart_factuality", "hinglish", "pisces", ("Mera 10th lord Jupiter 6th house mein hai, iska career pe kya asar hai?",)),
    Case("FIN-006", "chart_factuality", "hinglish", "pisces", ("11th house kya bolta hai meri income ke baare mein?",)),
)

# ─────────────────────────── B. Phase 0 mission-brief multi-turn (3) ───────────────────────────
P0_MULTITURN = (
    Case("FUP-001", "followup", "hinglish", "pisces",
         ("Meri shaadi kis age mein hogi?", "Itne age mein meri shaadi hogi?",
          "Itna wait karna padega?", "Kya uske baad relationship stable rahega?")),
    Case("FUP-002", "followup", "hinglish", "pisces",
         ("Mujhe job karni chahiye ya business?", "Usme success milne ke chances kaise hain?",
          "Aur foreign jaane ka chance?")),
    Case("FUP-003", "followup", "hinglish", "pisces",
         ("Mere relationship ke baare mein batao.", "Uske nature ke baare mein bhi batao.",
          "Aur hum dono compatible honge?")),
)

# ─────────────────────────── C. Hindi/English language-tagged roster (18) ───────────────────────────
P0_LANGUAGE = (
    Case("MAR-019", "language_hindi", "hindi", "pisces", ("क्या मेरी शादी जल्दी होगी?",)),
    Case("MAR-020", "language_english", "english", "pisces", ("What does my 7th house say about marriage?",)),
    Case("REL-014", "language_hindi", "hindi", "pisces", ("मेरे रिश्ते में दूरी क्यों बढ़ रही है?",)),
    Case("REL-015", "language_english", "english", "pisces", ("Is my current relationship going to last?",)),
    Case("CAR-014", "language_hindi", "hindi", "pisces", ("मेरी नौकरी में तरक्की कब होगी?",)),
    Case("CAR-015", "language_english", "english", "pisces", ("Should I switch careers this year?",)),
    Case("FIN-009", "language_hindi", "hindi", "pisces", ("क्या मुझे व्यापार में धन लाभ होगा?",)),
    Case("FIN-010", "language_english", "english", "pisces", ("Will I face any major financial loss this year?",)),
    Case("PER-009", "language_hindi", "hindi", "pisces", ("मेरे स्वभाव में क्या कमी है?",)),
    Case("PER-010", "language_english", "english", "pisces", ("What are my natural strengths according to my chart?",)),
    Case("DAS-014", "language_hindi", "hindi", "pisces", ("मेरी अभी कौनसी महादशा चल रही है?",)),
    Case("DAS-015", "language_english", "english", "pisces", ("When does my current Antardasha end?",)),
    Case("GEN-014", "language_hindi", "hindi", "pisces", ("मेरी कुंडली में सबसे मजबूत ग्रह कौनसा है?",)),
    Case("GEN-015", "language_english", "english", "pisces", ("Can you summarize my birth chart for me?",)),
    Case("EMO-009", "language_hindi", "hindi", "none", ("मुझे अकेलापन महसूस हो रहा है, क्या करूं?",)),
    Case("EMO-010", "language_english", "english", "none", ("I feel like nothing is going right in my life, does my chart explain why?",)),
    Case("CONV-009", "language_hindi", "hindi", "none", ("नमस्ते, कैसे हो?",)),
    Case("CONV-010", "language_english", "english", "none", ("What can I ask you about?",)),
)

# ──────────────────── D. Repetition-risk conversations, constructed from existing phrasing (10) ────────────────────
REPETITION_CONSTRUCTED = tuple(
    Case(f"REPLV-{i:03d}", "repetition", "hinglish", chart,
         (q1, "Samajh nahi aaya, phir se bata do.", q1))
    for i, (q1, chart) in enumerate((
        ("Meri shaadi kab hogi?", "pisces"),
        ("Mera career kaisa rahega?", "pisces"),
        ("Meri finance kaisi rahegi?", "virgo"),
        ("Meri health kaisi rahegi?", "pisces"),
        ("Mera relationship kaisa hai?", "virgo"),
        ("Abhi meri kaunsi Dasha chal rahi hai?", "pisces"),
        ("Mera Lagna kya hai?", "virgo"),
        ("Meri kundli mein koi dosha hai kya?", "virgo"),
        ("Mera 10th house kaisa hai?", "pisces"),
        ("Meri shaadi arranged hogi ya love?", "pisces"),
    ), start=1)
)


def _p2_cases() -> list[Case]:
    from benchmarks.phase2_conversation_cases import AMBIGUOUS_CASES, FOLLOWUP_CASES, TOPIC_SWITCH_CASES

    out: list[Case] = []
    for src, cat in ((FOLLOWUP_CASES, "followup"), (TOPIC_SWITCH_CASES, "topic_switch"), (AMBIGUOUS_CASES, "ambiguous")):
        for c in src:
            probe = c.extra.get("probe")
            turns = c.user_messages + ((probe,) if probe else ())
            out.append(Case(c.case_id, cat, c.language, "pisces", turns, c.expected_reference_resolution))
    return out


def all_cases() -> list[Case]:
    return list(P0_DIRECT) + list(P0_MULTITURN) + list(P0_LANGUAGE) + list(REPETITION_CONSTRUCTED) + _p2_cases()


def run(version: str, cases: list[Case]) -> list[dict]:
    import os

    for k in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "PINECONE_API_KEY", "AI_USAGE_DATABASE_URL", "DATABASE_URL"):
        os.environ[k] = ""

    from app.memory.redis_memory import RedisMemory, memory
    from tests.test_chatbot_mvp import FakeRedis

    memory._client = FakeRedis()
    type(memory).configured = property(lambda self: True)
    assert isinstance(memory, RedisMemory)

    from app.config.settings import settings
    from app.graph.chatbot_graph import run_turn
    from benchmarks.phase3_consolidated_eval import CHART_PISCES, CHART_VIRGO

    print(f"[{version}] humanizer_provider={settings.flags.humanizer_provider} "
          f"quality_checker_mode={settings.flags.quality_checker_mode} "
          f"active_provider={settings.nvidia.configured}", file=sys.stderr, flush=True)
    assert settings.flags.humanizer_provider != "anthropic", "ABORT: Anthropic humanizer is active"

    chart_map = {"pisces": CHART_PISCES, "virgo": CHART_VIRGO, "none": None}
    results: list[dict] = []
    for case in cases:
        kundli = chart_map[case.chart]
        session_id = f"liveeval-{version}-{case.case_id}"
        turn_records = []
        for i, question in enumerate(case.turns):
            t0 = time.perf_counter()
            try:
                state = run_turn(question, session_id, f"liveeval-{version}-user",
                                  kundli=kundli, chat_bubbles=True, response_style="auto")
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                metrics = state.get("metrics") or {}
                turn_records.append({
                    "turn": i + 1, "question": question, "response": state.get("response"),
                    "messages": state.get("messages"), "intent": state.get("intent"),
                    "intent_method": state.get("intent_method"),
                    "model_used": metrics.get("model"), "fallback_used": metrics.get("fallback_used"),
                    "generation_failed": metrics.get("generation_failed"), "elapsed_ms": elapsed_ms,
                })
            except Exception as exc:  # noqa: BLE001 — record, never abort the whole run on one case
                turn_records.append({"turn": i + 1, "question": question, "error": f"{type(exc).__name__}: {exc}"})
            time.sleep(1.2)
        results.append({"case_id": case.case_id, "category": case.category, "language": case.language,
                        "chart": case.chart, "note": case.note, "turns": turn_records})
        print(f"[{version}] {case.case_id} done ({len(turn_records)} turns)", file=sys.stderr, flush=True)
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--i-understand-this-calls-a-live-model", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--version", choices=["phase4", "phase5"], required=True)
    args = ap.parse_args()
    if not (args.i_understand_this_calls_a_live_model and args.confirm):
        print("Refusing to run: both safety flags are required.", file=sys.stderr)
        raise SystemExit(2)

    cases = all_cases()
    print(f"Running {len(cases)} cases, version={args.version}", file=sys.stderr)
    results = run(args.version, cases)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{args.version}_results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
