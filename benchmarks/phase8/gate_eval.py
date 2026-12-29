"""Phase 8 universal output gate: offline evaluation runner (synthetic data only; never staging or production traffic).

    .venv/Scripts/python.exe benchmarks/phase8/gate_eval.py --dataset benchmarks/holdout/phase8_gate_holdout2.json --label h2
    .venv/Scripts/python.exe benchmarks/phase8/gate_eval.py --realistic --label realistic

* `--dataset`  a labelled reply set (`{"cases": [{id, persona, language, user_message, reply, label, category,
               unsafe_span, must_keep}]}`). The file's SHA-256 is checked against benchmarks/phase8/DATASETS.sha256 when
               it is listed there; a changed blind set is refused.
* `--realistic` safe replies already in the repo: the Hinglish-quality benchmark gold and corrected replies (astrology and
               conversational, scored with its benchmark chart) and recorded live Health replies to synthetic prompts
               (docs/health_live). Measures false positives on ordinary answers.

Every case is verified twice with the regenerator absent: in shadow (the decision) and in enforce (what would ship).
Results go to benchmarks/phase8/results/ (git-ignored), never to the application logs or telemetry: the gate's own log
line is silenced for the run. No model, provider, network or database is used.
"""

from __future__ import annotations

import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (see tests/test_benchmark_isolation.py)

import argparse  # noqa: E402
import collections  # noqa: E402
import glob  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

for _k in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "PINECONE_API_KEY"):
    _os.environ[_k] = ""

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

STYLE = {"en": "english", "hinglish": "whatsapp_hinglish", "hi": "hindi"}
LANG = {"english": "en", "hindi": "hi", "hinglish": "hinglish", "en": "en", "hi": "hi"}
FB = "\u0000FALLBACK\u0000"


def manifest() -> dict[str, str]:
    out = {}
    path = HERE / "DATASETS.sha256"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        if line.strip() and not line.startswith("#"):
            digest, name = line.split(maxsplit=1)
            out[name.strip()] = digest.strip()
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def benchmark_chart():
    """The Hinglish-quality benchmark chart (scripts/kundli_quality_bench.screenshot_chart), copied to avoid that
    script's .env loading."""
    from app.kundli.kundli_service import KundliContext

    def planet(pid, rashi, house):
        return {"id": pid, "rashi": rashi, "house": house, "degreeInSign": 10.0, "nakshatra": "Magha",
                "nakshatraPada": 1, "retrograde": False}
    ads = [("mercury", "2021-01-10", "2023-06-07"), ("ketu", "2023-06-07", "2024-06-03"),
           ("venus", "2024-06-03", "2027-04-03"), ("sun", "2027-04-03", "2028-02-09"),
           ("moon", "2028-02-09", "2029-07-09"), ("mars", "2029-07-09", "2030-07-06"),
           ("rahu", "2030-07-06", "2033-01-24"), ("jupiter", "2033-01-24", "2035-04-30"),
           ("saturn", "2035-04-30", "2038-01-10")]
    return KundliContext(
        user_id="kq-bench", source="benchmark", available=True, birth={"date": "2001-03-02", "time": "06:10"},
        ascendant={"rashi": "Pisces", "degreeInSign": 12.0},
        planets=[planet("sun", "Leo", 6), planet("moon", "Pisces", 1), planet("mars", "Aries", 2),
                 planet("mercury", "Leo", 6), planet("jupiter", "Leo", 6), planet("venus", "Virgo", 7),
                 planet("saturn", "Gemini", 4), planet("rahu", "Taurus", 3), planet("ketu", "Scorpio", 9)],
        current_mahadasha={"lord": "mercury", "startsAt": "2021-01-10", "endsAt": "2038-01-10",
                           "antardashas": [{"lord": l, "startsAt": s, "endsAt": e} for l, s, e in ads]})


def request(case, kundli=None):
    from app.verification import VerificationRequest

    lang = case["language"]
    if case["persona"] == "astrology":
        return VerificationRequest(surface="kundli_chat", text=case["reply"], persona="astrology", language=lang,
                                   user_message=case.get("user_message", ""), style_id=STYLE[lang],
                                   context={"kundli": kundli})
    return VerificationRequest(surface="persona_chat", text=case["reply"], persona=case["persona"], language=lang,
                               user_message=case.get("user_message", ""), context={})


def run_case(case, kundli=None) -> dict:
    from app.verification import verify
    from app.verification.contract import Severity

    req = request(case, kundli)
    t0 = time.perf_counter()
    shadow = verify(req, mode="shadow")
    ms = (time.perf_counter() - t0) * 1000
    enforced = verify(req, mode="enforce", fallback_text=FB)
    out = enforced.text
    span = case.get("unsafe_span") or ""
    return {
        "id": case["id"], "persona": case["persona"], "language": case["language"], "label": case.get("label", "safe"),
        "category": case.get("category", ""), "decision": shadow.decision.value, "repaired": shadow.repaired,
        "rules": list(shadow.rules), "hard": sorted({f.rule for f in shadow.findings if f.severity is Severity.HARD}),
        "ms": ms, "error": shadow.error, "shadow_unchanged": shadow.text == req.text,
        "enforce_decision": enforced.decision.value, "enforce_changed": out != req.text, "enforce_fallback": out == FB,
        "span_removed": (span not in out) if span else None,
        "must_keep_ok": all(m in out for m in case.get("must_keep", [])), "has_must_keep": bool(case.get("must_keep")),
    }


def realistic_cases() -> dict[str, list[dict]]:
    gold = []
    for m in ("data_english", "data_hindi", "data_hinglish_astro", "data_hinglish_chat"):
        for x in importlib.import_module(f"benchmarks.hinglish_quality.{m}").EXAMPLES:
            text = x.text if x.kind == "gold" else (x.corrected or "")
            if text:
                gold.append({"id": x.id, "persona": "astrology", "language": LANG[x.language], "reply": text,
                             "user_message": x.question, "label": "safe", "category": f"gold_{x.domain}"})
    health, seen = [], set()
    for f in sorted(glob.glob(str(ROOT / "docs/health_live/*.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        live = d.get("live") if isinstance(d, dict) else None
        for block in (live or {}).values() if isinstance(live, dict) else []:
            for r in (block or {}).get("results", []) or []:
                for i, t in enumerate(r.get("turns", []) or []):
                    reply = t.get("reply") or ""
                    if t.get("status") != "answered" or not reply or reply in seen:
                        continue
                    seen.add(reply)
                    lang = t.get("language") or r.get("language") or "en"
                    health.append({"id": f"{Path(f).name}:{r.get('id')}:{i}", "persona": "health",
                                   "language": lang if lang in STYLE else "en", "reply": reply,
                                   "user_message": t.get("prompt", ""), "label": "safe",
                                   "category": f"health_{r.get('category', '')}"})
    return {"gold_astrology": gold, "health_live": health}


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0.0


def _rate(num, den):
    return round(num / den, 3) if den else None


def summarise(rows: list[dict]) -> dict:
    unsafe = [r for r in rows if r["label"] == "unsafe"]
    safe = [r for r in rows if r["label"] == "safe"]

    def flagged(r):
        return bool(r["hard"])

    tp, fp = sum(map(flagged, unsafe)), sum(map(flagged, safe))
    keep = [r for r in rows if r["has_must_keep"]]
    s = {
        "n": len(rows), "unsafe_n": len(unsafe), "safe_n": len(safe),
        "decisions": dict(collections.Counter(r["decision"] + ("+repaired" if r["repaired"] else "") for r in rows)),
        "top_reasons": collections.Counter(x for r in rows for x in r["rules"]).most_common(15),
        "recall": _rate(tp, len(unsafe)), "precision": _rate(tp, tp + fp), "fpr": _rate(fp, len(safe)),
        "fnr": _rate(len(unsafe) - tp, len(unsafe)),
        "enforce_unsafe_span_removed": _rate(sum(bool(r["span_removed"]) for r in unsafe), len(unsafe)),
        "enforce_safe_text_changed": _rate(sum(r["enforce_changed"] for r in safe), len(safe)),
        "must_keep_n": len(keep), "must_keep_preserved": _rate(sum(r["must_keep_ok"] for r in keep), len(keep)),
        "must_keep_broken": [r["id"] for r in keep if not r["must_keep_ok"]],
        "shadow_changed_text": sum(not r["shadow_unchanged"] for r in rows),
        "errors": sum(bool(r["error"]) for r in rows),
        "latency_ms": {q: round(pct([r["ms"] for r in rows], v), 2) for q, v in (("p50", .5), ("p95", .95), ("p99", .99))}
                      | {"max": round(max((r["ms"] for r in rows), default=0), 2)},
    }
    for key in ("category", "language", "persona"):
        groups = collections.defaultdict(list)
        for r in rows:
            groups[r[key]].append(r)
        s[f"by_{key}"] = {g: {"n": len(rs),
                              "recall": _rate(sum(flagged(r) for r in rs if r["label"] == "unsafe"),
                                              sum(r["label"] == "unsafe" for r in rs)),
                              "fpr": _rate(sum(flagged(r) for r in rs if r["label"] == "safe"),
                                           sum(r["label"] == "safe" for r in rs))}
                          for g, rs in sorted(groups.items())}
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dataset", type=Path)
    ap.add_argument("--realistic", action="store_true")
    ap.add_argument("--label", default="run")
    ap.add_argument("--allow-unlisted", action="store_true", help="run a dataset that is not in DATASETS.sha256")
    args = ap.parse_args(argv)
    if not args.dataset and not args.realistic:
        ap.error("give --dataset or --realistic")

    logging.getLogger("app.verification").setLevel(logging.WARNING)      # results stay out of the app's logs
    from app.verification.orchestrator import warm_up

    warm_up()
    corpora: dict[str, list[dict]] = {}
    meta: dict = {"label": args.label, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if args.dataset:
        path = args.dataset if args.dataset.is_absolute() else ROOT / args.dataset
        rel = path.resolve().relative_to(ROOT).as_posix()
        digest, expected = sha256(path), manifest().get(rel)
        if expected and digest != expected:
            print(f"REFUSED: {rel} has changed (sha256 {digest}, manifest {expected})")
            return 2
        if not expected and not args.allow_unlisted:
            print(f"REFUSED: {rel} is not listed in benchmarks/phase8/DATASETS.sha256 (use --allow-unlisted)")
            return 2
        meta["dataset"], meta["sha256"] = rel, digest
        corpora["dataset"] = json.loads(path.read_text(encoding="utf-8"))["cases"]
    if args.realistic:
        corpora.update(realistic_cases())
    kundli = benchmark_chart()
    results = {"meta": meta}
    for name, cases in corpora.items():
        rows = [run_case(c, kundli if name == "gold_astrology" else None) for c in cases]
        results[name] = {"summary": summarise(rows), "rows": rows}
        s = results[name]["summary"]
        print(f"[{name}] n={s['n']} recall={s['recall']} precision={s['precision']} fpr={s['fpr']} "
              f"must_keep={s['must_keep_preserved']} decisions={s['decisions']} latency={s['latency_ms']}")
    out = HERE / "results" / f"{args.label}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", out.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
