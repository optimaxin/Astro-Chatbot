"""Performance and reliability harness for the persona retriever (M6.5).

FAKE PROVIDERS ONLY. The embedder and the index are in-process fakes, so these numbers are the cost of the retriever itself
(redaction, cache, validation, provenance and approval checks, thread hand-off) plus whatever latency the scenario
injects on purpose. They are not embedding latency, not Pinecone latency, not network latency, and no production figure
can be derived from them."""

from __future__ import annotations

import random
import threading
import time
import tracemalloc
from collections import Counter
from typing import Any

from app.persona.knowledge import RetrievalConfig
from benchmarks.persona_knowledge.fixtures import Rig, build_rig, foreign_canary
from benchmarks.persona_knowledge.metrics import summary

_WORDS = ("resume interview salary network feedback project skill offer plan listening trust boundary breakup budget "
          "jealousy distance appreciation family argument calm honest promise grief routine curious respect").split()


def _unique_query(i: int) -> str:
    rng = random.Random(i)
    return " ".join(rng.choice(_WORDS) for _ in range(6)) + f" case{i}"


def _timed(rig: Rig, persona: str, query: str) -> tuple[float, Any]:
    t = time.perf_counter()
    result = rig.runtime.retrieve(rig.configs[persona], query)
    return (time.perf_counter() - t) * 1000.0, result


def latency(n: int = 1500) -> dict[str, Any]:
    rig = build_rig()
    miss = [_timed(rig, "career", _unique_query(i))[0] for i in range(n)]
    warm = "how should I prepare for an interview with a strong resume"
    _timed(rig, "career", warm)
    hit = [_timed(rig, "career", warm)[0] for _ in range(n)]
    embed = []
    for i in range(n):
        t = time.perf_counter()
        rig.embedder.embed_query(_unique_query(i))
        embed.append((time.perf_counter() - t) * 1000.0)
    return {"cache_miss_ms": summary(miss), "cache_hit_ms": summary(hit), "fake_embedder_alone_ms": summary(embed),
            "searches_for_miss_phase": n, "searches_for_hit_phase": 0}


def failure_injection(n: int = 1000, rate: float = 0.10) -> dict[str, Any]:
    """A search backend that fails at random (seeded). Failures must be reported as failures, never cached, and the same
    query asked again must reach the backend again."""
    rng = random.Random(7)
    rig = build_rig(index_fail=lambda: rng.random() < rate)
    outcomes: Counter = Counter()
    failed_queries = []
    for i in range(n):
        _, r = _timed(rig, "career", _unique_query(i))
        outcomes[r.status if r.status != "failed" else f"failed:{r.reason}"] += 1
        if r.failed:
            failed_queries.append(i)
    calls_before = len(rig.index.calls)
    rng.seed(1_000_003)
    replay = Counter()
    for i in failed_queries:
        _, r = _timed(rig, "career", _unique_query(i))
        replay["served_from_cache" if r.cached else "re-queried"] += 1
    return {"injected_search_failure_rate": rate, "queries": n, "outcomes": dict(outcomes),
            "observed_failure_rate": round(outcomes.get("failed:backend_error", 0) / n, 4),
            "replayed_failed_queries": len(failed_queries), "replay": dict(replay),
            "backend_calls_during_replay": len(rig.index.calls) - calls_before}


def timeouts(calls: int = 12) -> dict[str, Any]:
    """An embedder slower than the budget: every call must time out near the budget and fail closed."""
    rig = build_rig(embed_delay=0.4, config=RetrievalConfig(timeout_seconds=0.1, max_workers=8))
    results = [_timed(rig, "career", _unique_query(i)) for i in range(calls)]
    return {"timeout_budget_ms": 100, "calls": calls, "reasons": dict(Counter(r.reason for _, r in results)),
            "latency_ms": summary([t for t, _ in results])}


def pool_saturation() -> dict[str, Any]:
    """Eight stuck embeddings fill the worker pool; later calls queue and must still return `timeout` within budget,
    and the retriever must recover once the provider unblocks."""
    gate = threading.Event()
    rig = build_rig(embed_block=gate, config=RetrievalConfig(timeout_seconds=0.15, max_workers=8))
    threads_before = threading.active_count()
    stuck = [_timed(rig, "career", _unique_query(i)) for i in range(8)]            # each times out, worker stays busy
    queued = [_timed(rig, "career", _unique_query(100 + i)) for i in range(4)]     # pool is full: these never start
    threads_while_stuck = threading.active_count() - threads_before
    gate.set()
    deadline = time.perf_counter() + 5
    recovered_ms = None
    started = time.perf_counter()
    while time.perf_counter() < deadline:
        rig.embedder.block = None
        _, r = _timed(rig, "career", "recovery probe about a resume and an interview")
        if r.status in ("ok", "empty"):
            recovered_ms = (time.perf_counter() - started) * 1000
            break
        time.sleep(0.05)
    return {"stuck_call_reasons": dict(Counter(r.reason for _, r in stuck)),
            "queued_call_reasons": dict(Counter(r.reason for _, r in queued)),
            "queued_latency_ms": summary([t for t, _ in queued]), "recovered_after_ms": recovered_ms and round(recovered_ms, 1),
            "worker_threads_held_while_stuck": threads_while_stuck}


def concurrency(threads: int = 16, per_thread: int = 150) -> dict[str, Any]:
    rig = build_rig(contaminate=True)
    lat: list[float] = []
    out: Counter = Counter()
    foreign = [0]
    lock = threading.Lock()

    def work(k: int) -> None:
        persona = ("career", "love")[k % 2]
        for i in range(per_thread):
            ms, r = _timed(rig, persona, _unique_query(k * 10_000 + i))
            bad = sum(1 for c in r.chunks if c.provenance.persona != persona or foreign_canary(persona, c.text))
            with lock:
                lat.append(ms)
                out[r.status] += 1
                foreign[0] += bad

    started = time.perf_counter()
    pool = [threading.Thread(target=work, args=(k,)) for k in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join(120)
    wall = time.perf_counter() - started
    return {"threads": threads, "requests": threads * per_thread, "outcomes": dict(out), "foreign_in_results": foreign[0],
            "latency_ms": summary(lat), "throughput_per_s": round(len(lat) / wall, 1)}


def memory(requests: int = 20000) -> dict[str, Any]:
    cfg = RetrievalConfig(timeout_seconds=2.0, cache_max_entries=512)
    rig = build_rig(config=cfg)
    tracemalloc.start()
    samples = []
    for i in range(requests):
        rig.runtime.retrieve(rig.configs[("career", "love")[i % 2]], _unique_query(i))
        rig.index.calls.clear()   # the fake index logs every query (~0.55 KiB each); that log is the harness, not the retriever
        if (i + 1) % (requests // 4) == 0:
            samples.append({"after_requests": i + 1, "traced_kib": round(tracemalloc.get_traced_memory()[0] / 1024)})
    peak = round(tracemalloc.get_traced_memory()[1] / 1024)
    tracemalloc.stop()
    sizes = {pid: len(r._cache) for pid, r in rig.runtime._retrievers.items()}
    return {"requests": requests, "samples": samples, "peak_kib": peak, "cache_entries_per_persona": sizes,
            "cache_limit_per_persona": cfg.cache_max_entries}


def run(quick: bool = False) -> dict[str, Any]:
    n = 300 if quick else 1500
    return {"suite": "perf", "kind": "FAKE providers: retriever overhead only, not provider or network latency",
            "latency": latency(n), "failure_injection": failure_injection(300 if quick else 1000), "timeouts": timeouts(),
            "pool_saturation": pool_saturation(), "concurrency": concurrency(8 if quick else 16, 40 if quick else 150),
            "memory": memory(4000 if quick else 20000)}
