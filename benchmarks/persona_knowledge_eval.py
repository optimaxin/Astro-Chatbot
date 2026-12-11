"""Persona knowledge evaluation runner (M6.5). Fake infrastructure only: no network, no Pinecone, no embedding provider, no model,
no database, no production configuration.

    python -I -X utf8 benchmarks/persona_knowledge_eval.py [--suite all|quality|security|policy|perf|readiness] [--quick] [--json out.json]

`quality` runs the SYNTHETIC fixture (tests/data/persona_knowledge_eval/, see PERSONA_KNOWLEDGE_EVAL.md): it validates the
harness and the retriever's ranking, filtering and empty-result behaviour and says nothing about real retrieval quality.
`perf` measures the retriever's own overhead with fake providers. Neither is a production figure."""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)
for _name in ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN", "PINECONE_API_KEY"):   # no live service is ever reachable from here
    _os.environ[_name] = ""

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)                      # the retriever logs every rejected chunk; the report is the output

SUITES = ("quality", "security", "policy", "perf", "readiness")


def _load(name: str):
    import importlib
    return importlib.import_module(f"benchmarks.persona_knowledge.{name}")


def _print(result: dict) -> None:
    name = result["suite"]
    print(f"\n=== {name}: {result['kind']}")
    if name == "quality":
        for pid, m in result["per_persona"].items():
            print(f"  {pid:7} " + " ".join(f"{k}={v}" for k, v in m.items() if not isinstance(v, dict)))
            print(f"          precision@4 by kind: {m['precision@4_by_kind']}")
    elif name == "security":
        print(f"  scenarios={result['scenarios']} cells={result['cells']} violations={result['violations']} "
              f"foreign_records_handed_over={result['total_foreign_records_handed_over']} "
              f"foreign_in_results={result['total_foreign_in_results']}")
        for r in result["rows"]:
            print(f"  {r['scenario'][:46]:46} {r['persona']:6} handed={r['handed_foreign']:3} foreign={r['foreign_in_results']} "
                  f"leaks={r['canary_leaks']} bad_calls={r['bad_index_calls']} {r['outcomes']}")
    elif name == "policy":
        for c in result["cells"]:
            req = {True: "required", False: "optional", None: "-"}[c["required"]]
            print(f"  {c['persona']:7} {c['scenario']:18} {req:9} -> {c['outcome']:11} (status={c['status']}, "
                  f"knowledge={c['knowledge'] or '-'}, model_called={c['model_called']})")
    else:
        print(json.dumps({k: v for k, v in result.items() if k not in ("suite", "kind")}, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--suite", default="all", choices=("all", *SUITES))
    ap.add_argument("--quick", action="store_true", help="smaller perf run")
    ap.add_argument("--json", help="also write the full results here")
    args = ap.parse_args(argv)
    results = {}
    for name in SUITES if args.suite == "all" else (args.suite,):
        module = _load(name)
        results[name] = module.run(quick=args.quick) if name == "perf" else module.run()
        _print(results[name])
    if args.json:
        slim = {k: {kk: vv for kk, vv in v.items() if kk != "rows" or k == "security"} for k, v in results.items()}
        Path(args.json).write_text(json.dumps(slim, indent=2, default=str), encoding="utf-8")
    violations = results.get("security", {}).get("violations", 0)
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
