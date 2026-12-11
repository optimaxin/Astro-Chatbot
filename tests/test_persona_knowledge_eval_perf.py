"""M6.5: reliability properties of the retriever under fake-provider stress. Structural assertions only: no latency
threshold is asserted, because a number measured against fakes is not a production figure and would only be flaky."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.persona_knowledge import perf                       # noqa: E402


def test_injected_search_failures_are_reported_never_cached_and_always_requeried():
    r = perf.failure_injection(n=200, rate=0.10)
    assert set(r["outcomes"]) <= {"ok", "empty", "failed:backend_error"}
    assert r["outcomes"]["failed:backend_error"] > 0
    assert set(r["replay"]) <= {"re-queried"} and r["replayed_failed_queries"] > 0
    assert r["backend_calls_during_replay"] >= r["replayed_failed_queries"]


def test_a_slow_provider_times_out_near_the_budget_and_fails_closed():
    r = perf.timeouts(calls=6)
    assert r["reasons"] == {"timeout": 6}
    assert r["latency_ms"]["p50"] < 1000 and r["latency_ms"]["max"] < 2000


def test_a_stuck_provider_exhausts_the_pool_but_calls_still_return_and_the_retriever_recovers():
    r = perf.pool_saturation()
    assert r["stuck_call_reasons"] == {"timeout": 8} and r["queued_call_reasons"] == {"timeout": 4}
    assert r["queued_latency_ms"]["max"] < 2000                        # queued calls do not hang past their budget
    assert r["recovered_after_ms"] is not None and r["worker_threads_held_while_stuck"] >= 1


def test_concurrent_requests_across_personas_never_cross():
    r = perf.concurrency(threads=8, per_thread=25)
    assert r["foreign_in_results"] == 0 and r["requests"] == 200
    assert set(r["outcomes"]) <= {"ok", "empty"} and sum(r["outcomes"].values()) == 200


def test_repeated_distinct_requests_do_not_grow_the_cache_past_its_bound():
    r = perf.memory(requests=2400)
    assert all(n <= r["cache_limit_per_persona"] for n in r["cache_entries_per_persona"].values())
    assert set(r["cache_entries_per_persona"]) == {"career", "love"}
    first, last = r["samples"][0]["traced_kib"], r["samples"][-1]["traced_kib"]
    assert last - first < 1024                                         # with the fake's own call log cleared, growth stays < 1 MiB


def test_a_cache_hit_issues_no_search_and_no_embedding():
    from benchmarks.persona_knowledge.fixtures import build_rig
    rig = build_rig()
    q = "how should I prepare my resume for an interview"
    rig.runtime.retrieve(rig.configs["career"], q)
    calls, embeds = len(rig.index.calls), rig.embedder.calls
    again = rig.runtime.retrieve(rig.configs["career"], q)
    assert again.cached and len(rig.index.calls) == calls and rig.embedder.calls == embeds
