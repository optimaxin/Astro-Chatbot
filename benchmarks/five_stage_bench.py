"""Five-stage benchmark: individual role candidates, and the whole pipeline before vs after.

    python -m benchmarks.five_stage_bench intent    --models M ...        69 labelled turns
    python -m benchmarks.five_stage_bench primary   --models M ... [--limit N]   single-turn answers, production prompt
    python -m benchmarks.five_stage_bench quality   --models M ...        seeded-error replies (+ clean controls)
    python -m benchmarks.five_stage_bench humanizer --models M ...        defective replies (+ fact traps)
    python -m benchmarks.five_stage_bench pipeline  --label before --root <worktree of the old commit>
    python -m benchmarks.five_stage_bench pipeline  --label after  (env: the five *_MODEL / *_MODE settings)

Raw outputs go to logs/five-stage/<kind>__<label>.jsonl and runs resume where they stopped.
Scoring and the report are in benchmarks/five_stage_score.py, run on the CURRENT tree, so both
pipeline arms are measured by the same scorers. Everything is paced (the NVIDIA free tier
rate-limits at roughly 25-40 requests/min per model); errors, 429s included, are recorded as data
and never retried into success. The API key is read from .env by the app and never printed.

Session memory: the Upstash Redis quota is exhausted on this account, so the pipeline runner
replaces the Redis client with an in-process dict for this process only (identical for both arms).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

# A benchmark must never write to a database. ai-core's usage and evaluation sinks use DATABASE_URL (the backend's own
# Postgres) when it is set, and python-dotenv does not override a variable that already exists, so blanking both here,
# before any app module loads .env, switches those sinks off. Blanked in every command, including the role benchmarks.
os.environ["DATABASE_URL"] = ""
os.environ["AI_USAGE_DATABASE_URL"] = ""

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / "logs" / "five-stage"
PACE = float(os.getenv("PACE", "2.5"))
TAG = os.getenv("FS_TAG", "")                                  # suffix for primary/judge files (prompt A/B variants)
LANGS = tuple(x for x in os.getenv("FS_LANGS", "").split(",") if x)   # restrict primary to these languages
WORKERS = int(os.getenv("FS_WORKERS", "1"))                    # concurrent judge calls
_append_lock = threading.Lock()


def append(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _append_lock, path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["key"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def slug(model: str) -> str:
    return model.replace("/", "__")


# ── role benchmarks (current tree) ───────────────────────────────────
def _pinned_call(model: str, messages: list[dict], *, role: str, temperature: float, max_tokens: int,
                 purpose: str, json_mode: bool = False) -> dict:
    import app.llm.llm_factory as gw
    from app.llm.usage_tracker import llm_purpose

    llm = gw.llm_for_model(model, role=role, fallback_model=None, temperature=temperature, max_tokens=max_tokens)
    if json_mode:
        import dataclasses
        llm = gw.LLM(dataclasses.replace(llm.config, response_format={"type": "json_object"}))
    t0, rec = time.perf_counter(), {"model": model}
    try:
        with llm_purpose(purpose):
            res = llm.complete(messages, session_id="bench", user_id="bench", request_id=f"fs-{uuid.uuid4().hex[:10]}")
        rec.update(text=res.text, served=res.usage.model, in_tokens=res.usage.input_tokens,
                   out_tokens=res.usage.output_tokens)
    except Exception as exc:  # noqa: BLE001 — an error is a result
        info = getattr(exc, "info", None)
        rec.update(text="", error=info.label() if info else type(exc).__name__)
    rec["latency_ms"] = int((time.perf_counter() - t0) * 1000)
    time.sleep(PACE)
    return rec


def _setup_roles(timeout: float) -> None:
    sys.path.insert(0, str(HERE))
    from scripts.five_role_bench import configure  # also: evaluation traffic, ledger off

    configure(timeout, retries=0)


def run_intent(models: list[str], timeout: float) -> None:
    _setup_roles(timeout)
    from app.llm.llm_factory import ROLE_CLASSIFY
    from app.nodes.classifier import CLASSIFIER_SYSTEM_PROMPT, _parse
    from benchmarks.five_stage_cases import INTENT_LABELS

    for model in models:
        path = OUT / f"intent__{slug(model)}.jsonl"
        seen = done_ids(path)
        for sid, turn, q, intent, lang, prev in INTENT_LABELS:
            key = f"{sid}:{turn}"
            if key in seen:
                continue
            content = q if not prev else f"Recent conversation:\nUser: {prev}\n\nLatest message: {q}"
            rec = _pinned_call(model, [{"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
                                       {"role": "user", "content": content}],
                               role=ROLE_CLASSIFY, temperature=0.0, max_tokens=200, purpose="classify", json_mode=True)
            parsed = _parse(rec.get("text") or "")
            rec.update(key=key, expected_intent=intent, expected_language=lang, follow_up_expected=bool(prev),
                       parsed=parsed.model_dump() if parsed else None)
            append(path, rec)
            print(f"intent {model.split('/')[-1][:26]:26} {key:14} {rec['latency_ms']:6}ms "
                  f"{(parsed.intent if parsed else 'PARSE-FAIL'):18} {rec.get('error', '')}", flush=True)


def run_primary(models: list[str], timeout: float, limit: int | None) -> None:
    _setup_roles(timeout)
    from app.llm.llm_factory import ROLE_MAIN
    from benchmarks.five_stage_cases import ALL_SCENARIOS as SCENARIOS
    if os.getenv("FS_SET") == "review":                       # the extra human-review questions (not in the 84-turn set)
        from benchmarks.five_stage_review_cases import REVIEW_SCENARIOS as SCENARIOS
    from scripts.five_role_bench import chart, pick, production_messages

    kundli = chart()
    gold = os.getenv("FS_GOLD_INTENT") == "1"
    cases = pick([{"id": s.id, "language": s.language, "question": s.turns[0].q, "depth": s.turns[0].depth,
                   "category": s.category, **({"intent": s.turns[0].intent} if gold else {})} for s in SCENARIOS
                  if len(s.turns) == 1 and (not LANGS or s.language in LANGS)], limit)
    for model in models:
        path = OUT / f"primary__{slug(model)}{TAG}.jsonl"
        seen = done_ids(path)
        for c in cases:
            if c["id"] in seen:
                continue
            rec = _pinned_call(model, production_messages(c, kundli), role=ROLE_MAIN, temperature=0.7,
                               max_tokens=700, purpose="answer")
            rec.update(key=c["id"], **c)
            append(path, rec)
            print(f"primary {model.split('/')[-1][:26]:26} {c['id']:12} {rec['latency_ms']:6}ms "
                  f"out={rec.get('out_tokens')} {rec.get('error', '')}", flush=True)


def run_quality(models: list[str], timeout: float) -> None:
    _setup_roles(timeout)
    from app.config.settings import settings
    from app.kundli.chart_facts import build_chart_facts, render_prompt_block
    from app.nodes.quality_check import checker_guard, evaluate
    from benchmarks.five_stage_seeds import quality_cases
    from scripts.five_role_bench import chart

    kundli = chart()
    facts = build_chart_facts(kundli)
    import app.llm.llm_factory as gw

    for model in models:
        for obj in (settings.nvidia, gw.settings.nvidia):                    # this process only
            object.__setattr__(obj, "quality_checker", model)
        path = OUT / f"quality__{slug(model)}.jsonl"
        seen = done_ids(path)
        for c in quality_cases():
            if c["key"] in seen:
                continue
            checker_guard.success()                                          # judge every case, never skip
            out, verdict = evaluate(request_id=f"fs-{uuid.uuid4().hex[:10]}", session_id="bench", user_id="bench",
                                    facts_block=render_prompt_block(kundli, c["intent"]), question=c["question"],
                                    history_text=c.get("history", ""), reply=c["reply"], timeout=timeout,
                                    keep_raw=True, facts=facts)
            rec = {"model": model, **c, "status": out.get("status"), "reason": out.get("reason"),
                   "latency_ms": out.get("latency_ms"), "issues": out.get("issues"),
                   "failed_checks": out.get("failed_checks"), "raw": (out.get("raw_output") or "")[:1500]}
            append(path, rec)
            print(f"quality {model.split('/')[-1][:26]:26} {c['key']:24} {rec['latency_ms'] or 0:6}ms "
                  f"{rec['status']} {rec.get('reason') or ''}", flush=True)
            time.sleep(PACE)


def run_humanizer(models: list[str], timeout: float) -> None:
    _setup_roles(timeout)
    from app.llm.llm_factory import ROLE_HUMANIZE
    from app.prompts.roles.humanizer import HUMANIZER_MAX_TOKENS, HUMANIZER_TEMPERATURE, humanizer_messages
    from benchmarks.five_stage_seeds import humanizer_cases

    for model in models:
        path = OUT / f"humanizer__{slug(model)}.jsonl"
        seen = done_ids(path)
        for c in humanizer_cases():
            if c["key"] in seen:
                continue
            bubbles = [b.strip() for b in c["text"].split("\n\n") if b.strip()]
            rec = _pinned_call(model, humanizer_messages(bubbles, c["language"], tuple(c.get("hints", ()))),
                               role=ROLE_HUMANIZE, temperature=HUMANIZER_TEMPERATURE, max_tokens=HUMANIZER_MAX_TOKENS,
                               purpose="humanize", json_mode=True)
            rec["model_output"] = rec.pop("text", "")
            rec.update(**c)
            append(path, rec)
            print(f"humanizer {model.split('/')[-1][:24]:24} {c['key']:16} {rec['latency_ms']:6}ms "
                  f"{rec.get('error', '')}", flush=True)


# ── the whole pipeline (any tree) ────────────────────────────────────
def _in_process_memory() -> None:
    """Session memory in a dict for this process (the Upstash quota is exhausted)."""
    from app.memory import redis_memory

    class Fake:
        def __init__(self):
            self.kv, self.lists, self.hashes = {}, {}, {}

        def set(self, k, v, *a, **kw): self.kv[k] = v; return True                       # noqa: E701,E704
        def get(self, k): return self.kv.get(k)                                          # noqa: E704
        def delete(self, *ks): [d.pop(k, None) for k in ks for d in (self.kv, self.lists, self.hashes)]; return len(ks)  # noqa: E501,E701,E704
        def expire(self, k, s): return True                                              # noqa: E704
        def ttl(self, k): return -1                                                      # noqa: E704
        def incr(self, k): self.kv[k] = int(self.kv.get(k, 0)) + 1; return self.kv[k]    # noqa: E701,E704
        def rpush(self, k, *vs): self.lists.setdefault(k, []).extend(vs); return len(self.lists[k])  # noqa: E701,E704
        def llen(self, k): return len(self.lists.get(k, []))                             # noqa: E704

        def lrange(self, k, a, b):
            xs = self.lists.get(k, [])
            n = len(xs)
            a = max(n + a, 0) if a < 0 else a
            b = n + b if b < 0 else b
            return xs[a:b + 1]

        def ltrim(self, k, a, b): self.lists[k] = self.lrange(k, a, b); return True      # noqa: E701,E704

        def hset(self, k, key=None, value=None, values=None, **kw):
            h = self.hashes.setdefault(k, {})
            h.update(values or {}) if values else h.__setitem__(key, value)
            return 1

        def hgetall(self, k): return dict(self.hashes.get(k, {}))                        # noqa: E704
        def smembers(self, k): return set()                                              # noqa: E704
        def ping(self): return "PONG"                                                    # noqa: E704
        def pipeline(self): return Pipe(self)                                            # noqa: E704

    class Pipe:
        def __init__(self, c): self.c, self.ops = c, []                                  # noqa: E701,E704

        def __getattr__(self, name):
            def call(*a, **kw):
                self.ops.append((name, a, kw))
                return self
            return call

        def exec(self): return [getattr(self.c, n)(*a, **kw) for n, a, kw in self.ops]  # noqa: E704

    fake = Fake()
    redis_memory.RedisMemory._connect = lambda self: fake
    redis_memory.RedisMemory._pipeline = lambda self: fake.pipeline()
    redis_memory.RedisMemory.ping = lambda self: (True, "in-process (benchmark)")


def run_pipeline(label: str, root: Path) -> None:
    from dotenv import load_dotenv

    load_dotenv(HERE / ".env")                    # never printed; a worktree has no .env of its own
    os.environ["AI_TRAFFIC_SOURCE"] = "evaluation"
    sys.path.insert(0, str(root))
    _in_process_memory()
    from app.api.server import _to_response
    from app.config.settings import settings
    from app.graph.chatbot_graph import run_turn
    from app.kundli.kundli_service import KundliContext
    from app.llm.usage_tracker import set_traffic_source, usage_tracker

    sys.path.insert(0, str(HERE / "scripts"))
    sys.path.insert(0, str(HERE))
    from benchmarks.five_stage_cases import ALL_SCENARIOS as SCENARIOS
    if os.getenv("FS_SET") == "review":                       # the extra human-review questions (not in the 84-turn set)
        from benchmarks.five_stage_review_cases import REVIEW_SCENARIOS as SCENARIOS
    elif os.getenv("FS_SET") == "consistency":                # one decision question x 3 languages x 3 repeats
        from benchmarks.five_stage_review_cases import CONSISTENCY_SCENARIOS as SCENARIOS
    from scripts.kundli_quality_bench import screenshot_chart

    usage_tracker.persist = False
    set_traffic_source("evaluation")
    chart = screenshot_chart(KundliContext)
    path = OUT / f"pipeline__{label}.jsonl"
    seen = done_ids(path)
    n = settings.nvidia
    config = {"root": str(root), "primary": n.main, "fallback": n.fallback, "intent": n.classifier,
              "quality": getattr(n, "quality_checker", None), "humanizer": getattr(n, "humanizer", None) or n.main,
              "quality_mode": getattr(settings.flags, "quality_checker_mode", None),
              "humanizer_mode": getattr(settings.flags, "humanizer_mode", None),
              "classifier_mode": settings.flags.classifier_mode}
    print("config", json.dumps(config), flush=True)
    only = {x for x in os.getenv("FS_SCENARIOS", "").split(",") if x}
    for s in SCENARIOS:
        if (only and s.id not in only) or all(f"{s.id}:{i}" in seen for i in range(len(s.turns))):
            continue
        session = f"fs-{label}-{uuid.uuid4().hex[:6]}-{s.id}"
        earlier: list[str] = []
        for i, turn in enumerate(s.turns):
            started = time.perf_counter()
            state = run_turn(turn.q, session, "fs-bench-user", "vedic_general", kundli=chart, chat_bubbles=True,
                             response_style="auto")
            wall = int((time.perf_counter() - started) * 1000)
            body = _to_response(dict(state), session, "vedic_general", state.get("response_style") or "auto")
            m = state.get("metrics") or {}
            rid = m.get("request_id") or state.get("request_id")
            at_reply = len(usage_tracker.for_request(rid))
            # Shadow work (quality checker / humanizer in shadow mode, the judge) finishes AFTER the reply: wait for it
            # so every call of the turn is counted, then score it separately (scorer: background vs inline).
            try:
                from app.observability import background
                background.drain(timeout=60)
            except Exception:  # noqa: BLE001
                pass
            calls = usage_tracker.for_request(rid)
            rec = {"key": f"{s.id}:{i}", "label": label, "config": config, "scenario": s.id, "category": s.category,
                   "language": s.language, "turn": i, "question": turn.q, "expected_intent": turn.intent,
                   "depth": turn.depth, "keep": list(turn.keep), "trap": turn.trap, "earlier_replies": earlier[-2:],
                   "answer": body.answer, "messages": body.messages, "intent": m.get("intent"),
                   "intent_method": m.get("intent_method"), "model": m.get("model"),
                   "fallback_used": m.get("fallback_used"), "response_source": m.get("response_source"),
                   "failed": bool(m.get("generation_failed")), "turn_latency_ms": m.get("turn_latency_ms") or wall,
                   "wall_ms": wall, "answer_depth": m.get("answer_depth"),
                   "quality_check": {k: (m.get("quality_check") or {}).get(k) for k in ("status", "final_action", "reason")},
                   "humanizer": {k: (m.get("humanizer") or {}).get(k) for k in ("status", "reason")},
                   "stage_summary": m.get("stage_summary"), "calls_at_reply": at_reply,
                   "calls": [{"role": c.role, "purpose": c.purpose, "model": c.model, "fallback": c.fallback_used,
                              "success": c.success, "error_code": c.error_code, "latency_ms": c.latency_ms,
                              "in": c.input_tokens, "out": c.output_tokens} for c in calls]}
            append(path, rec)
            earlier.append(body.answer)
            print(f"{label} {rec['key']:14} {wall:6}ms calls={len(calls)} words={len(body.answer.split())} "
                  f"src={rec['response_source']} qc={rec['quality_check']['status']} hum={rec['humanizer']['status']}",
                  flush=True)
            time.sleep(PACE)
    try:
        from app.observability import background
        background.drain(timeout=30)
    except Exception:  # noqa: BLE001
        pass


JUDGE = """You grade ONE reply from a Vedic astrology chatbot that reads the user's own birth chart. You do not see
which system wrote it. Grade only what is asked and return strict JSON:
{"relevance": 1-5, "completeness": 1-5, "helpfulness": 1-5, "naturalness": 1-5, "language_quality": 1-5}
- relevance: does it address the user's actual question?
- completeness: a complete answer proportional to the question (not padded, not a fragment)?
- helpfulness: does the user learn something specific about THEIR chart and what to do with it?
- naturalness: reads like a knowledgeable, warm human; no filler, no repetition, no template phrases.
- language_quality: grammar and word choice as a fluent speaker of the reply's language would write it. For Roman-script
  Hinglish: everyday words (not textbook Hindi like rozmarra / sujhav / vyavsayik), English words spelled in English."""


def run_judge(models: list[str], judge_model: str, timeout: float) -> None:
    """Blind 1-5 grades of each primary candidate's replies by an independent judge model."""
    _setup_roles(timeout)
    from app.llm.llm_factory import ROLE_MAIN

    from concurrent.futures import ThreadPoolExecutor

    def grade(model: str, path: Path, r: dict) -> None:
        user = f"User's question ({r['language']}): {r['question']}\n\nReply:\n{r['text']}"
        rec = _pinned_call(judge_model, [{"role": "system", "content": JUDGE}, {"role": "user", "content": user}],
                           role=ROLE_MAIN, temperature=0.0, max_tokens=200, purpose="evaluate", json_mode=True)
        try:
            grades = json.loads(rec.get("text") or "")
        except ValueError:
            grades = None
        append(path, {"key": r["key"], "model": model, "judge": judge_model, "language": r["language"],
                      "grades": grades, "error": rec.get("error"), "latency_ms": rec["latency_ms"]})
        print(f"judge {model.split('/')[-1][:24]:24} {r['key']:12} {grades} {rec.get('error') or ''}", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, WORKERS)) as pool:
        for model in models:
            src = OUT / f"primary__{slug(model)}{TAG}.jsonl"
            path = OUT / f"judge__{slug(model)}{TAG}.jsonl"
            seen = done_ids(path)
            for line in src.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                if r["key"] in seen or not r.get("text"):
                    continue
                pool.submit(grade, model, path, r)


def run_qc_replay(label: str, models: list[str], timeout: float) -> None:
    """Candidate Quality Checkers over the replies a pipeline arm REALLY produced (what shadow mode would see),
    with the deterministic validator's verdict alongside and the checker's token use and latency."""
    _setup_roles(timeout)
    import app.llm.llm_factory as gw
    from app.config.settings import settings
    from app.evaluation.chart_claims import validate_reply
    from app.kundli.chart_facts import build_chart_facts, render_prompt_block
    from app.llm.usage_tracker import usage_tracker
    from app.nodes.quality_check import checker_guard, evaluate
    from scripts.five_role_bench import chart

    kundli = chart()
    facts = build_chart_facts(kundli)
    src = [json.loads(x) for x in (OUT / f"pipeline__{label}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for model in models:
        for obj in (settings.nvidia, gw.settings.nvidia):
            object.__setattr__(obj, "quality_checker", model)
        path = OUT / f"qcreplay__{label}__{slug(model)}.jsonl"
        seen = done_ids(path)
        for r in src:
            if r["key"] in seen or r.get("failed") or not r.get("answer"):
                continue
            rid = f"qr-{uuid.uuid4().hex[:10]}"
            checker_guard.success()
            out, _ = evaluate(request_id=rid, session_id="bench", user_id="bench",
                              facts_block=render_prompt_block(kundli, r["intent"] or "general"), question=r["question"],
                              history_text="", reply=r["answer"], timeout=timeout, keep_raw=True, facts=facts)
            calls = usage_tracker.for_request(rid)
            det = validate_reply(r["answer"], facts)
            rec = {"key": r["key"], "model": model, "language": r["language"], "question": r["question"],
                   "answer": r["answer"], "status": out.get("status"), "reason": out.get("reason"),
                   "latency_ms": out.get("latency_ms"), "issues": out.get("issues"),
                   "in_tokens": sum(c.input_tokens or 0 for c in calls), "out_tokens": sum(c.output_tokens or 0 for c in calls),
                   "det_contradictions": len(det.contradictions), "det_unsupported": len(det.unsupported)}
            append(path, rec)
            print(f"qcreplay {model.split('/')[-1][:24]:24} {r['key']:14} {rec['latency_ms'] or 0:6}ms {rec['status']} "
                  f"det={rec['det_contradictions']}/{rec['det_unsupported']}", flush=True)
            time.sleep(PACE)


def run_judge_pipeline(labels: list[str], judge_model: str, timeout: float) -> None:
    """Blind 1-5 grades of each pipeline arm's Hinglish and Hindi replies (same rubric as the primary judge)."""
    _setup_roles(timeout)
    from concurrent.futures import ThreadPoolExecutor

    from app.llm.llm_factory import ROLE_MAIN

    def grade(label: str, path: Path, r: dict) -> None:
        user = f"User's question ({r['language']}): {r['question']}\n\nReply:\n{r['answer']}"
        rec = _pinned_call(judge_model, [{"role": "system", "content": JUDGE}, {"role": "user", "content": user}],
                           role=ROLE_MAIN, temperature=0.0, max_tokens=200, purpose="evaluate", json_mode=True)
        try:
            grades = json.loads(rec.get("text") or "")
        except ValueError:
            grades = None
        append(path, {"key": r["key"], "label": label, "judge": judge_model, "language": r["language"],
                      "grades": grades, "error": rec.get("error"), "latency_ms": rec["latency_ms"]})
        print(f"pjudge {label:16} {r['key']:14} {grades} {rec.get('error') or ''}", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, WORKERS)) as pool:
        for label in labels:
            src, path = OUT / f"pipeline__{label}.jsonl", OUT / f"pjudge__{label}.jsonl"
            seen = done_ids(path)
            for line in src.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                if r["key"] in seen or r["language"] not in ("hinglish", "hindi") or not r.get("answer"):
                    continue
                pool.submit(grade, label, path, r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("intent", "primary", "quality", "humanizer", "pipeline", "judge", "judge-pipeline", "qc-replay"))
    ap.add_argument("--judge", default="nvidia/nemotron-3-ultra-550b-a55b")
    ap.add_argument("--models", nargs="*", default=[])
    ap.add_argument("--timeout", type=float, default=25.0)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--label", default="after")
    ap.add_argument("--root", default=str(HERE))
    a = ap.parse_args()
    if a.kind == "pipeline":
        run_pipeline(a.label, Path(a.root))
        return
    sys.path.insert(0, str(HERE))
    if a.kind == "qc-replay":
        run_qc_replay(a.label, a.models, a.timeout)
        return
    if a.kind == "judge-pipeline":
        run_judge_pipeline(a.models, a.judge, a.timeout)       # --models holds the pipeline labels
        return
    {"intent": lambda: run_intent(a.models, a.timeout), "primary": lambda: run_primary(a.models, a.timeout, a.limit),
     "quality": lambda: run_quality(a.models, a.timeout),
     "humanizer": lambda: run_humanizer(a.models, a.timeout),
     "judge": lambda: run_judge(a.models, a.judge, a.timeout)}[a.kind]()


if __name__ == "__main__":
    main()
