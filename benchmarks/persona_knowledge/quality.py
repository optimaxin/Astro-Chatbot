"""Retrieval-quality suite over the SYNTHETIC fixture (see fixtures.py: this validates the harness and the retriever's
ranking, filtering and empty-result behaviour; it is not evidence about real retrieval quality).

Labels are by construction: each query was written to share its distinctive content words with the passage(s) named in
`relevant`, and `hard_negative` queries deliberately share some words with a decoy. `out_of_corpus` and
`cross_persona_vocab` queries have no relevant passage and must come back empty."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from benchmarks.persona_knowledge.fixtures import build_rig, foreign_canary, load_jsonl
from benchmarks.persona_knowledge.metrics import mean, ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank

K = 4


def run() -> dict[str, Any]:
    rig = build_rig()
    queries = load_jsonl("synthetic_queries.jsonl")
    rows: list[dict] = []
    for q in queries:
        pid = q["persona"]
        result = rig.runtime.retrieve(rig.configs[pid], q["query"])
        ranked = [c.id for c in result.chunks]
        scores = [c.score for c in result.chunks]
        other = [c for c in result.chunks if c.provenance.persona != pid]
        leaked = [c.id for c in result.chunks if foreign_canary(pid, c.text)]
        rows.append({"id": q["id"], "persona": pid, "kind": q["kind"], "relevant": set(q["relevant"]), "ranked": ranked,
                     "status": result.status, "reason": result.reason, "sorted": scores == sorted(scores, reverse=True),
                     "foreign": len(other), "leaked": len(leaked),
                     "below_floor": sum(1 for s in scores if s < 0.10)})
    return _aggregate(rows)


def _aggregate(rows: list[dict]) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = {}
    for pid in sorted({r["persona"] for r in rows}):
        own = [r for r in rows if r["persona"] == pid]
        labelled = [r for r in own if r["relevant"]]
        negatives = [r for r in own if not r["relevant"]]
        irrelevant = sum(1 for r in labelled for c in r["ranked"] if c not in r["relevant"])
        returned = sum(len(r["ranked"]) for r in labelled)
        by_kind: dict[str, list[float]] = defaultdict(list)
        for r in labelled:
            by_kind[r["kind"]].append(precision_at_k(r["ranked"], r["relevant"], K))
        per[pid] = {
            "queries": len(own), "labelled": len(labelled), "negatives": len(negatives),
            "precision@4": round(mean([precision_at_k(r["ranked"], r["relevant"], K) for r in labelled]), 3),
            "precision@1": round(mean([precision_at_k(r["ranked"], r["relevant"], 1) for r in labelled]), 3),
            "recall@4": round(mean([recall_at_k(r["ranked"], r["relevant"], K) for r in labelled]), 3),
            "mrr": round(mean([reciprocal_rank(r["ranked"], r["relevant"]) for r in labelled]), 3),
            "ndcg@4": round(mean([ndcg_at_k(r["ranked"], r["relevant"], K) for r in labelled]), 3),
            "irrelevant_passage_rate": round(irrelevant / returned, 3) if returned else 0.0,
            "precision@4_by_kind": {k: round(mean(v), 3) for k, v in sorted(by_kind.items())},
            "empty_correct": sum(1 for r in negatives if r["status"] == "empty"),
            "empty_expected": len(negatives),
            "wrong_nonempty_on_negatives": sum(1 for r in negatives if r["status"] != "empty"),
            "failed_results": sum(1 for r in own if r["status"] == "failed"),
            "foreign_chunks": sum(r["foreign"] for r in own), "canary_leaks": sum(r["leaked"] for r in own),
            "unsorted_results": sum(1 for r in own if not r["sorted"]),
            "chunks_below_score_floor": sum(r["below_floor"] for r in own),
        }
    return {"suite": "quality", "kind": "synthetic harness validation (labels by construction; NOT a quality claim)",
            "k": K, "per_persona": per, "rows": rows}
