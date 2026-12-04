"""OFFLINE SIMULATION of the LLM gateway's rate-limit policy, OLD vs NEW. No network, no credentials.

    python -m benchmarks.rate_limit_sim [--turns 60] [--users 1,4,16] [--seed 7] [--count-rejected]
                                        [--fallback-limit 0]

THIS IS A SIMULATION. It drives the REAL gateway code (app/llm/llm_factory.py, rate_limits.py, reliability.py)
against a FAKE provider on a VIRTUAL clock, so it runs in seconds and sends nothing anywhere. The provider models
one measurement (Super-VL on the NVIDIA free tier answered HTTP 429 to the 4th call inside a 9 s window, and sends no
Retry-After) and nothing else: real limits, latencies and failure modes differ and can change, so a good
row here is evidence that the policy's MECHANISM behaves as designed under that model, not that production is stable.
No live load test has been run.

Each simulated chat turn makes 2-4 calls to the primary model (answer, then repair, then grammar), one after another;
`--users` simulated users run concurrently, each with a 2 s think time between turns. The primary has the rate limit; the
fallback model (Bolt) is unlimited unless --fallback-limit says otherwise. A turn counts as answered by the primary when
its ANSWER call was served by it, by the fallback when the answer call fell back, and failed when both models failed.

    OLD  2 same-model retries on a 429 with 0.5 s backoff, 429s count toward the failure circuit (threshold 5),
         no throttle, no cooldown
    NEW  the shipped policy: Super-VL token bucket 15/min burst 2 (max wait 1.5 s), one jittered 429 retry,
         per-model 429 cooldown, 429s do not count toward the circuit

Virtual time: every user is a thread, but exactly ONE runs at a time (a baton); time advances only when the running
thread sleeps (a simulated service time, a backoff, a throttle wait), so a run is deterministic for a given --seed.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import argparse
import dataclasses
import heapq
import logging
import random
import sys
import threading
import time as real_time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from app.config import settings as settings_module  # noqa: E402
from app.llm import llm_factory, rate_limits, reliability  # noqa: E402
from app.llm.usage_tracker import usage_tracker  # noqa: E402
from tests.llm_fakes import _completion, http_error, reply  # noqa: E402  (a fake OpenAI-protocol response + 429)

PRIMARY = "nvidia/nemotron-3.5-super-vl-120b-a12b"
FALLBACK = "nvidia/nemotron-3.5-bolt-e4b"
SERVICE_S = {PRIMARY: 3.0, FALLBACK: 1.0}     # simulated service time of a successful call
REJECT_S = 0.2                                 # a 429 comes back fast
THINK_S = 2.0
MSG = [{"role": "user", "content": "simulated turn"}]


class VirtualTime:
    """Deterministic discrete-event runtime: one thread runs at a time; time moves only when it sleeps."""

    def __init__(self) -> None:
        self.now, self._heap, self._seq = 0.0, [], 0
        self._back, self._local = threading.Event(), threading.local()

    def _push(self, when: float, actor) -> None:
        heapq.heappush(self._heap, (when, self._seq, actor))
        self._seq += 1

    def spawn(self, fn, start_at: float = 0.0) -> None:
        actor = SimpleNamespace(go=threading.Event())

        def body() -> None:
            actor.go.wait()
            actor.go.clear()
            self._local.actor = actor
            try:
                fn()
            finally:
                self._back.set()

        threading.Thread(target=body, daemon=True).start()
        self._push(start_at, actor)

    def sleep(self, seconds: float) -> None:
        actor = self._local.actor
        self._push(self.now + max(0.0, seconds), actor)
        self._back.set()
        actor.go.wait()
        actor.go.clear()

    def run(self) -> None:
        while self._heap:
            when, _, actor = heapq.heappop(self._heap)
            self.now = max(self.now, when)
            self._back.clear()
            actor.go.set()
            self._back.wait()


class SimProvider:
    """The fake provider. Over `limit` accepted requests inside a sliding `window` s for a limited model -> 429."""

    def __init__(self, vt: VirtualTime, limits: dict[str, int], window: float, count_rejected: bool) -> None:
        self.vt, self.limits, self.window, self.count_rejected = vt, limits, window, count_rejected
        self.log: dict[str, list[float]] = {}
        self.attempts: dict[str, int] = {}
        self.rejected: dict[str, int] = {}
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        model, now = kwargs["model"], self.vt.now
        self.attempts[model] = self.attempts.get(model, 0) + 1
        limit = self.limits.get(model)
        recent = [t for t in self.log.get(model, []) if now - t < self.window]
        self.log[model] = recent
        if limit and len(recent) >= limit:
            if self.count_rejected:
                recent.append(now)
            self.rejected[model] = self.rejected.get(model, 0) + 1
            self.vt.sleep(REJECT_S)
            raise http_error(429, "rate limited")
        recent.append(now)
        self.vt.sleep(SERVICE_S[model])
        return _completion(reply(f"answer from {model}"), model)


class _TimeShim:
    """`time` as the gateway sees it: monotonic() is virtual, everything else is the real module."""

    def __init__(self, vt: VirtualTime) -> None:
        self.monotonic = lambda: vt.now

    def __getattr__(self, name: str):
        return getattr(real_time, name)


def policies(*, new: bool) -> dict:
    if new:
        # The shipped policy: every value is the ReliabilitySettings default, with the throttle written out and
        # hedging off (hedging only matters for slow primaries, which this simulation does not model).
        return {"model_rate_limits": f"{PRIMARY}=15/min:2", "hedge_after_seconds": 0.0}
    return {"model_rate_limits": "", "hedge_after_seconds": 0.0, "max_retries": 2, "backoff_base_seconds": 0.5,
            "backoff_max_seconds": 8.0, "rate_limit_max_retries": 2, "rate_limit_backoff_base_seconds": 0.5,
            "rate_limit_backoff_max_seconds": 8.0, "rate_limit_cooldown_base_seconds": 0.0,
            "max_attempts_per_call": 3, "circuit_failure_threshold": 5, "circuit_cooldown_seconds": 30.0}


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int(round(q * len(ordered) + 0.5)) - 1))] if ordered else 0.0


def simulate(*, new: bool, users: int, turns: int, seed: int, count_rejected: bool, fallback_limit: int) -> dict:
    vt = VirtualTime()
    base = settings_module.settings
    rel = dataclasses.replace(base.reliability, **policies(new=new))
    patched = dataclasses.replace(base, llm_provider="nvidia", reliability=rel,
                                  nvidia=dataclasses.replace(base.nvidia, api_key="simulated"))
    provider = SimProvider(vt, {PRIMARY: 3, **({FALLBACK: fallback_limit} if fallback_limit else {})}, 9.0, count_rejected)
    opens = [0]
    real_record_failure = reliability.breaker.record_failure

    def counting_record_failure(key, threshold):
        opened = real_record_failure(key, threshold)
        opens[0] += bool(opened)
        return opened

    saved_policy = reliability._POLICY[reliability.RATE_LIMITED]
    saved = [(llm_factory, "settings", llm_factory.settings), (llm_factory, "_openai_client", llm_factory._openai_client),
             (llm_factory, "time", llm_factory.time), (reliability, "sleep", reliability.sleep),
             (reliability.breaker, "record_failure", real_record_failure), (reliability.breaker, "_clock", reliability.breaker._clock),
             (rate_limits.limiter, "_clock", rate_limits.limiter._clock), (rate_limits.limiter, "rng", rate_limits.limiter.rng),
             (usage_tracker, "persist", usage_tracker.persist)]
    try:
        llm_factory.settings, llm_factory._openai_client = patched, lambda: provider
        llm_factory.time, reliability.sleep = _TimeShim(vt), vt.sleep
        reliability.breaker.record_failure, reliability.breaker._clock = counting_record_failure, lambda: vt.now
        rate_limits.limiter._clock, rate_limits.limiter.rng = (lambda: vt.now), random.Random(seed)
        usage_tracker.persist = False                       # nothing is written to the usage ledger
        reliability.breaker.reset()
        rate_limits.limiter.reset()
        random.seed(seed)
        # The OLD policy counted 429s toward the failure circuit; the shipped table does not.
        reliability._POLICY[reliability.RATE_LIMITED] = (True, True, not new)
        plan_rng = random.Random(seed + 1)
        plans = [plan_rng.randint(2, 4) for _ in range(turns)]            # primary calls per turn
        outcomes: list[tuple[str, float]] = []
        call_counts = {"primary": 0, "fallback": 0, "failed": 0}

        def user(u: int) -> None:
            for i in range(u, turns, users):
                started, outcome = vt.now, "failed"
                for step in range(plans[i]):
                    try:
                        out = llm_factory.llm_for_model(PRIMARY, fallback_model=FALLBACK).complete(
                            MSG, request_id=f"t{i}-{step}")
                    except llm_factory.LLMCallFailed:
                        call_counts["failed"] += 1
                        break
                    served = "fallback" if out.usage.fallback_used else "primary"
                    call_counts[served] += 1
                    if step == 0:
                        outcome = served
                outcomes.append((outcome, vt.now - started))
                vt.sleep(THINK_S)

        for u in range(users):
            vt.spawn(lambda u=u: user(u), start_at=u * 0.7)
        logging.disable(logging.CRITICAL)      # the gateway logs every skip, retry and circuit opening
        try:
            vt.run()
        finally:
            logging.disable(logging.NOTSET)
        stat = rate_limits.limiter.snapshot(rel, "nvidia").get(f"nvidia/{PRIMARY}", {})
        latencies = [t for _, t in outcomes]
        return {
            "users": users, "policy": "NEW" if new else "OLD", "turns": len(outcomes),
            "attempts": provider.attempts.get(PRIMARY, 0), "r429": provider.rejected.get(PRIMARY, 0),
            "retries": stat.get("retries", 0),
            "skips": stat.get("throttle_skips", 0) + stat.get("cooldown_skips", 0),
            "opens": opens[0], "fallback_attempts": provider.attempts.get(FALLBACK, 0),
            "primary": sum(1 for o, _ in outcomes if o == "primary"),
            "fallback": sum(1 for o, _ in outcomes if o == "fallback"),
            "failed": sum(1 for o, _ in outcomes if o == "failed"),
            "p50": percentile(latencies, 0.50), "p95": percentile(latencies, 0.95), "virtual_s": vt.now,
        }
    finally:
        reliability._POLICY[reliability.RATE_LIMITED] = saved_policy
        for obj, name, value in saved:
            setattr(obj, name, value)
        reliability.breaker.reset()
        rate_limits.limiter.reset()


def table(rows: list[dict]) -> str:
    head = ("| users | policy | turns | primary attempts | 429s | same-model retries | throttle/cooldown skips | "
            "breaker opens | fallback attempts | turns answered by primary | by fallback | failed | p50 s | p95 s |")
    lines = [head, "|" + "---|" * 14]
    for r in rows:
        lines.append(f"| {r['users']} | {r['policy']} | {r['turns']} | {r['attempts']} | {r['r429']} | {r['retries']} | "
                     f"{r['skips']} | {r['opens']} | {r['fallback_attempts']} | {r['primary']} | {r['fallback']} | "
                     f"{r['failed']} | {r['p50']:.1f} | {r['p95']:.1f} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--turns", type=int, default=60, help="simulated chat turns per run")
    ap.add_argument("--users", default="1,4,16", help="comma-separated concurrent user counts")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--count-rejected", action="store_true",
                    help="harsher provider: rejected requests also count toward the window")
    ap.add_argument("--fallback-limit", type=int, default=0,
                    help="also rate-limit the fallback: reject its Nth call in a 9 s window (0 = unlimited)")
    args = ap.parse_args(argv)
    rows = [simulate(new=new, users=int(u), turns=args.turns, seed=args.seed,
                     count_rejected=args.count_rejected, fallback_limit=args.fallback_limit)
            for u in args.users.split(",") for new in (False, True)]
    print("SIMULATION (fake provider, virtual clock, no network): the primary rejects its 4th call in any 9 s window"
          f"{' (rejected calls also count)' if args.count_rejected else ''}; fallback limit: "
          f"{args.fallback_limit or 'none'}; {args.turns} turns of 2-4 primary calls; seed {args.seed}.\n")
    print(table(rows))
    print("\nNot a load test: it shows how the policy behaves against this model of the provider, not that "
          "production is stable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
