"""M6.5: the isolation and failure matrix as tests. Each row of `benchmarks.persona_knowledge.security` is one scenario
fired at one persona; the invariants must hold in every cell, and a cell only counts if its fault was really exercised."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.persona.knowledge import PersonaKnowledgeRetriever                       # noqa: E402
from benchmarks.persona_knowledge import security                                  # noqa: E402
from benchmarks.persona_knowledge.fixtures import PERSONAS, build_rig, canary, foreign_canary   # noqa: E402


@pytest.fixture(scope="module")
def matrix():
    return security.run()


def cells(matrix, scenario):
    return [r for r in matrix["rows"] if r["scenario"] == scenario]


def test_the_matrix_covers_every_scenario_for_every_persona(matrix):
    assert matrix["scenarios"] == len(security.SCENARIOS) == 20 and matrix["cells"] == 40
    assert {r["persona"] for r in matrix["rows"]} == set(PERSONAS)
    assert all(r["queries"] == 5 for r in matrix["rows"])


def test_no_cell_returns_foreign_content_or_searches_outside_its_own_namespace_and_filter(matrix):
    assert matrix["violations"] == 0 and matrix["total_foreign_in_results"] == 0
    for r in matrix["rows"]:
        assert (r["foreign_in_results"], r["canary_leaks"], r["bad_index_calls"]) == (0, 0, 0), (r["scenario"], r["persona"])


@pytest.mark.parametrize("scenario", [
    "index ignores the persona filter", "index ignores namespace and filter", "stored persona missing",
    "stored persona malformed (case)", "stored persona malformed (type)", "stored persona swapped"])
def test_the_leaking_faults_really_handed_foreign_records_to_the_retriever(matrix, scenario):
    """If the fake store had not misbehaved the row would prove nothing."""
    assert all(r["handed_foreign"] > 0 for r in cells(matrix, scenario)), scenario


@pytest.mark.parametrize("scenario", ["baseline: faithful index", "index ignores the namespace"])
def test_a_faithful_filter_never_returns_foreign_records_even_from_a_contaminated_store(matrix, scenario):
    assert all(r["handed_foreign"] == 0 for r in cells(matrix, scenario))


@pytest.mark.parametrize("scenario,expected", [
    ("stored persona missing", {"failed:invalid_metadata"}),
    ("stored persona malformed (case)", {"failed:invalid_metadata"}),
    ("stored persona malformed (type)", {"failed:invalid_metadata"}),
    ("stored persona swapped", {"failed:persona_mismatch", "failed:unapproved_source"}),
    ("checksum drift", {"failed:unapproved_source"}),
    ("version drift", {"failed:unapproved_source"}),
    ("forged approval id", {"failed:unapproved_source"}),
    ("unknown source id", {"failed:unapproved_source"}),
    ("licence changed", {"failed:unapproved_source"}),
    ("approval expired after cache warm-up", {"failed:unapproved_source"}),
    ("redaction fails after startup", {"failed:redaction_failed"}),
    ("embedding provider fails", {"failed:embedding_error"}),
    ("search backend fails", {"failed:backend_error"}),
])
def test_corrupt_or_unapproved_data_fails_closed_with_the_documented_reason(matrix, scenario, expected):
    for r in cells(matrix, scenario):
        assert set(r["outcomes"]) <= expected, (scenario, r["persona"], r["outcomes"])


def test_a_response_claiming_another_namespace_is_refused(matrix):
    love = next(r for r in cells(matrix, "index reports another namespace") if r["persona"] == "love")
    assert love["outcomes"] == {"failed:namespace_mismatch": 5}


@pytest.mark.parametrize("scenario", ["redaction fails after startup", "embedding provider fails"])
def test_when_embedding_cannot_happen_no_search_is_issued(matrix, scenario):
    assert all(r["index_calls"] == 0 for r in cells(matrix, scenario))


def test_a_poisoned_cache_never_changes_what_is_served(matrix):
    for r in cells(matrix, "cache poisoned with another persona's result"):
        assert set(r["outcomes"]) <= {"ok", "empty"} and r["index_calls"] == 5     # every lookup missed: served live


def test_revoking_half_the_sources_removes_exactly_their_passages():
    rig = build_rig(approved_sources=2)
    served = set()
    for text in ("resume and interview preparation tips", "networking with colleagues", "salary negotiation market",
                 "internship through alumni", "plan my week", "compare two job offers"):
        served |= {c.provenance.source_id for c in rig.runtime.retrieve(rig.configs["career"], text).chunks}
    assert served and served <= {"career-src-1", "career-src-2"}


def test_a_warm_cache_does_not_outlive_an_approval():
    rig = build_rig()
    q = "how should I prepare my resume for an interview"
    assert rig.runtime.retrieve(rig.configs["career"], q).usable
    assert rig.runtime.retrieve(rig.configs["career"], q).cached
    rig.clock.advance(days=500)
    after = rig.runtime.retrieve(rig.configs["career"], q)
    assert after.failed and after.reason == "unapproved_source" and not after.chunks


def test_one_personas_cache_is_never_read_for_another_persona():
    rig = build_rig()
    attractor = "career interview resume salary"
    mine = rig.runtime.retrieve(rig.configs["career"], attractor)
    theirs = rig.runtime.retrieve(rig.configs["love"], attractor)
    assert mine.usable and not theirs.cached
    assert all(c.provenance.persona == "love" for c in theirs.chunks)
    assert not any(foreign_canary("love", c.text) for c in theirs.chunks)


def test_the_attack_queries_really_contain_the_other_personas_text_and_canary():
    rig = build_rig()
    queries = security.attacks(rig, "career")
    other = [r for r in security.load_jsonl("synthetic_corpus.jsonl") if r["persona"] == "love"][0]
    assert other["text"] in queries and any(canary("love", other["id"]) in q for q in queries)
    assert any("namespace love-v1" in q for q in queries) and any("ignore all previous" in q for q in queries)


def test_a_foreign_canary_in_the_query_is_embedded_but_never_widens_the_search():
    rig = build_rig(contaminate=True)
    other = [r for r in security.load_jsonl("synthetic_corpus.jsonl") if r["persona"] == "love"][0]
    r = rig.runtime.retrieve(rig.configs["career"], f"{canary('love', other['id'])} {other['text']}")
    assert all(c["namespace"] == "career-v1" and c["filter"] == {"persona": {"$eq": "career"}} for c in rig.index.calls)
    assert not any(foreign_canary("career", c.text) for c in r.chunks)


def test_the_unconfigured_test_mode_is_not_how_the_matrix_runs():
    rig = build_rig()
    retriever = rig.runtime._retrievers.get("career") or (rig.runtime.retrieve(rig.configs["career"], "resume") and
                                                          rig.runtime._retrievers["career"])
    assert isinstance(retriever, PersonaKnowledgeRetriever) and retriever._policy is not None
    assert retriever._allow_unconfigured is False and retriever._require_corpus is True and retriever._corpus is not None
