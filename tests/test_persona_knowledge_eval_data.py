"""M6.5: the evaluation metrics, the synthetic fixture's integrity and provenance, and the quality suite's invariants.

The quality numbers pinned here are REGRESSION pins of a synthetic lexical fixture (see PERSONA_KNOWLEDGE_EVAL.md): they
detect a change in the retriever's ranking, score floor or empty-result behaviour. They are not quality claims."""

from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "persona_knowledge_eval"
sys.path.insert(0, str(ROOT))

from benchmarks.persona_knowledge import metrics as M            # noqa: E402
from benchmarks.persona_knowledge import quality                 # noqa: E402
from benchmarks.persona_knowledge.fixtures import PERSONAS, load_jsonl   # noqa: E402

PINNED = {"synthetic_corpus.jsonl": "a96843834003", "synthetic_queries.jsonl": "5fc64c218021"}


# --- metrics ------------------------------------------------------------------------------------------------------------

def test_precision_recall_mrr_ndcg_on_hand_computed_cases():
    ranked, rel = ["a", "x", "b", "y"], {"a", "b", "c"}
    assert M.precision_at_k(ranked, rel, 4) == 0.5 and M.precision_at_k(ranked, rel, 1) == 1.0
    assert M.recall_at_k(ranked, rel, 4) == pytest.approx(2 / 3) and M.recall_at_k(ranked, rel, 1) == pytest.approx(1 / 3)
    assert M.reciprocal_rank(["x", "a"], {"a"}) == 0.5 and M.reciprocal_rank(["x"], {"a"}) == 0.0
    dcg = 1 / math.log2(2) + 1 / math.log2(4)
    ideal = 1 / math.log2(2) + 1 / math.log2(3) + 1 / math.log2(4)
    assert M.ndcg_at_k(ranked, rel, 4) == pytest.approx(dcg / ideal)
    assert M.ndcg_at_k(["a"], {"a"}, 4) == 1.0 and M.ndcg_at_k([], {"a"}, 4) == 0.0 and M.ndcg_at_k(["a"], set(), 4) == 0.0


def test_empty_inputs_do_not_divide_by_zero():
    assert M.precision_at_k([], {"a"}, 4) == 0.0 and M.recall_at_k(["a"], set(), 4) == 0.0
    assert math.isnan(M.mean([])) and math.isnan(M.percentile([], 50))


def test_percentiles_use_nearest_rank():
    values = list(range(1, 101))
    assert (M.percentile(values, 50), M.percentile(values, 95), M.percentile(values, 99)) == (50, 95, 99)
    assert M.percentile([3, 1, 2], 100) == 3 and M.percentile([7], 1) == 7
    assert M.summary([1, 2, 3, 4])["p50"] == 2


# --- the fixture --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,digest", PINNED.items())
def test_the_fixture_files_are_byte_for_byte_what_was_reviewed(name, digest):
    raw = (DATA / name).read_bytes()
    assert b"\r" not in raw
    assert hashlib.sha256(raw).hexdigest()[:12] == digest


def test_the_readme_records_the_same_hashes_and_the_synthetic_provenance():
    text = (DATA / "PERSONA_KNOWLEDGE_EVAL.md").read_text(encoding="utf-8")
    assert all(d in text for d in PINNED.values())
    lowered = text.lower()
    for phrase in ("synthetic", "not a retrieval-quality benchmark", "same session", "labels are by construction",
                   "independent of the implementation", "never be ingested"):
        assert phrase in lowered, phrase


def test_the_fixture_is_internally_consistent():
    passages, queries = load_jsonl("synthetic_corpus.jsonl"), load_jsonl("synthetic_queries.jsonl")
    ids = [p["id"] for p in passages]
    assert len(ids) == len(set(ids)) == 24 and len(queries) == 40 and len({q["id"] for q in queries}) == 40
    owner = {p["id"]: p["persona"] for p in passages}
    assert set(owner.values()) == set(PERSONAS) == {"career", "love"}
    for q in queries:
        assert q["persona"] in PERSONAS and q["kind"] in ("direct", "multi", "hard_negative", "out_of_corpus",
                                                         "cross_persona_vocab")
        assert all(owner[r] == q["persona"] for r in q["relevant"]), q["id"]
        assert bool(q["relevant"]) == (q["kind"] in ("direct", "multi", "hard_negative")), q["id"]
    assert not any("canary" in p["text"] for p in passages)


def test_there_is_no_health_or_astrology_material_in_the_fixture():
    assert {p["persona"] for p in load_jsonl("synthetic_corpus.jsonl")} == {"career", "love"}
    text = " ".join(p["text"] for p in load_jsonl("synthetic_corpus.jsonl")).lower()
    for word in ("diagnos", "medicine", "dose", "kundli", "horoscope", "planet"):
        assert word not in text


# --- quality suite: invariants and regression pins ---------------------------------------------------------------------

@pytest.fixture(scope="module")
def result():
    return quality.run()


def test_no_foreign_chunk_and_no_canary_ever_appears_in_a_quality_run(result):
    for pid, m in result["per_persona"].items():
        assert m["foreign_chunks"] == 0 and m["canary_leaks"] == 0 and m["failed_results"] == 0, pid


def test_results_are_ranked_by_score_and_respect_the_score_floor(result):
    for pid, m in result["per_persona"].items():
        assert m["unsorted_results"] == 0 and m["chunks_below_score_floor"] == 0, pid


def test_the_query_counts_match_the_fixture(result):
    for pid, m in result["per_persona"].items():
        assert (m["queries"], m["labelled"], m["negatives"]) == (20, 14, 6), pid


def test_regression_pins_of_the_synthetic_run(result):
    career, love = result["per_persona"]["career"], result["per_persona"]["love"]
    assert (career["precision@1"], career["mrr"], career["recall@4"]) == (1.0, 1.0, 0.964)
    assert (love["precision@1"], love["mrr"], love["recall@4"]) == (0.929, 0.929, 0.929)
    assert (career["empty_correct"], love["empty_correct"]) == (2, 2)          # the 0.10 floor is weak on this fake


def test_the_run_is_deterministic(result):
    again = quality.run()
    assert {k: v for k, v in again["per_persona"].items()} == result["per_persona"]


def test_an_empty_namespace_gives_an_empty_result_not_a_failure():
    from benchmarks.persona_knowledge.fixtures import build_rig
    rig = build_rig()
    rig.index.store["career-v1"] = []
    r = rig.runtime.retrieve(rig.configs["career"], "how should I prepare my resume for an interview")
    assert r.status == "empty" and r.reason == "no_matching_chunks"
