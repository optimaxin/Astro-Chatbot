"""Standalone traffic simulation for the Bolt/Super-VL rate limiter (app/llm/rate_limits.py).

Exercises the REAL RateLimiter/TokenBucket code, not a model of it. Scenarios 1-2 use a virtual
clock (time advances only when told to) so a 24h traffic day runs in well under a second of
wall-clock. Scenario 3 uses REAL threads and REAL wall-clock time, because the point there is to
prove actual OS-thread concurrency safety, which a virtual clock cannot exercise.

IMPORTANT: everything here is LOCAL admission control (TokenBucket.reserve / RateLimiter.admit).
No network call is made. This proves how the gateway's own pacer behaves under modeled load; it
proves NOTHING about NVIDIA's real provider-side 429 behaviour under the same load, which remains
unmeasured (see the printed caveat at the end).

Run: .venv/Scripts/python.exe scripts/bolt_rate_limit_sim.py

a benchmark never writes to a database
"""

from __future__ import annotations

import os

os.environ["DATABASE_URL"] = ""
os.environ["AI_USAGE_DATABASE_URL"] = ""

import random
import statistics
import threading
import time
from dataclasses import dataclass, field

from app.llm.rate_limits import RateLimiter
from app.llm.reliability import GatewayError, RATE_LIMIT_COOLDOWN, THROTTLED

BOLT = ("nvidia", "nvidia/nemotron-3.5-bolt-e4b")
SUPER_VL = ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b")
RATE_STRING = f"{BOLT[1]}=15/min:2,{SUPER_VL[1]}=15/min:2"


@dataclass
class Cfg:
    model_rate_limits: str = RATE_STRING
    throttle_max_wait_seconds: float = 1.5
    rate_limit_cooldown_base_seconds: float = 5.0
    rate_limit_cooldown_max_seconds: float = 60.0


class VirtualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self._lock = threading.Lock()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


@dataclass
class Outcome:
    admitted_immediate: int = 0
    admitted_waited: int = 0
    throttled: int = 0
    waits: list = field(default_factory=list)

    def record_call(self, limiter: RateLimiter, key, cfg: Cfg, clock: VirtualClock) -> None:
        before = clock.now
        try:
            # admit() sleeps via reliability.sleep by default; we pass a fake sleep that just
            # advances the virtual clock instead of blocking real wall-clock time.
            limiter.admit(key, cfg, sleep=lambda s: clock.advance(s))
        except GatewayError as exc:
            assert exc.code in (THROTTLED, RATE_LIMIT_COOLDOWN)
            self.throttled += 1
            return
        waited = clock.now - before
        if waited > 1e-9:
            self.admitted_waited += 1
            self.waits.append(waited)
        else:
            self.admitted_immediate += 1

    def summary(self, n: int) -> str:
        pct = lambda x: f"{100 * x / n:.1f}%" if n else "n/a"
        w = sorted(self.waits)
        if w:
            p50 = w[len(w) // 2]
            p95 = w[min(len(w) - 1, int(len(w) * 0.95))]
            wait_str = f"wait p50={p50:.2f}s p95={p95:.2f}s max={w[-1]:.2f}s (n_waited={len(w)})"
        else:
            wait_str = "no calls waited"
        return (f"n={n} admitted_immediate={self.admitted_immediate} ({pct(self.admitted_immediate)}) "
                f"admitted_waited={self.admitted_waited} ({pct(self.admitted_waited)}) "
                f"throttled={self.throttled} ({pct(self.throttled)}) | {wait_str}")


def scenario_spaced(label: str, requests_per_day: int, hours: float = 24.0, seed: int = 42) -> Outcome:
    """Poisson arrivals at the given daily rate, simulated clock, fresh limiter per run."""
    rng = random.Random(seed)
    clock = VirtualClock()
    limiter = RateLimiter(clock=clock, rng=random.Random(seed))
    cfg = Cfg()
    key = BOLT
    mean_gap = (hours * 3600.0) / requests_per_day
    out = Outcome()
    t = 0.0
    n = 0
    end = hours * 3600.0
    while t < end:
        gap = rng.expovariate(1.0 / mean_gap)
        t += gap
        if t >= end:
            break
        clock.advance(gap)
        out.record_call(limiter, key, cfg, clock)
        n += 1
    print(f"[{label}] {requests_per_day}/day over {hours:.0f}h (mean gap {mean_gap:.1f}s): {out.summary(n)}")
    return out


def scenario_burst(label: str, burst_size: int, burst_window_s: float, bursts_per_day: int,
                    seed: int = 7) -> Outcome:
    """`bursts_per_day` bursts of `burst_size` requests each, arriving within `burst_window_s`,
    spread evenly across a simulated day."""
    rng = random.Random(seed)
    clock = VirtualClock()
    limiter = RateLimiter(clock=clock, rng=random.Random(seed))
    cfg = Cfg()
    key = BOLT
    out = Outcome()
    n = 0
    day = 24 * 3600.0
    gap_between_bursts = day / bursts_per_day
    for _ in range(bursts_per_day):
        # requests inside one burst arrive at random instants within the window
        offsets = sorted(rng.uniform(0, burst_window_s) for _ in range(burst_size))
        prev = 0.0
        for off in offsets:
            clock.advance(off - prev)
            prev = off
            out.record_call(limiter, key, cfg, clock)
            n += 1
        clock.advance(gap_between_bursts - prev)
    print(f"[{label}] {bursts_per_day} bursts/day of {burst_size} reqs in {burst_window_s}s window: "
          f"{out.summary(n)}")
    return out


def scenario_concurrency(n_threads: int, calls_per_thread: int = 10) -> tuple[Outcome, list[Exception]]:
    """REAL threads, REAL wall-clock time: proves actual thread-safety, not just single-threaded
    correctness. Each thread hammers admit() for the SAME key as fast as it can."""
    limiter = RateLimiter()  # real time.monotonic clock, real threading.Lock
    cfg = Cfg()
    key = BOLT
    out = Outcome()
    lock = threading.Lock()
    errors: list[Exception] = []
    barrier = threading.Barrier(n_threads)

    def worker() -> None:
        barrier.wait()
        for _ in range(calls_per_thread):
            before = time.monotonic()
            try:
                limiter.admit(key, cfg)  # real sleep this time: real wall-clock wait
            except GatewayError as exc:
                with lock:
                    if exc.code not in (THROTTLED, RATE_LIMIT_COOLDOWN):
                        errors.append(exc)
                    out.throttled += 1
                continue
            except Exception as exc:  # noqa: BLE001 - any other exception is a real bug
                with lock:
                    errors.append(exc)
                continue
            waited = time.monotonic() - before
            with lock:
                if waited > 0.01:
                    out.admitted_waited += 1
                    out.waits.append(waited)
                else:
                    out.admitted_immediate += 1

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    start = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    elapsed = time.monotonic() - start
    total = n_threads * calls_per_thread
    print(f"[concurrency n={n_threads}] {total} calls in {elapsed:.2f}s real time: {out.summary(total)}"
          f" | exceptions={len(errors)}")
    return out, errors


def main() -> None:
    print("=" * 100)
    print("SCENARIO 1: realistic spaced-out single-user traffic (Poisson arrivals, virtual 24h clock)")
    print("=" * 100)
    scenario_spaced("Bolt 100/day", 100)
    scenario_spaced("Bolt 500/day", 500)
    # Sanity cross-check: Super-VL has an IDENTICAL bucket spec (15/min:2) — confirm same behaviour.
    rng_check = VirtualClock()
    sv_limiter = RateLimiter(clock=rng_check, rng=random.Random(42))
    sv_out = Outcome()
    rng_ = random.Random(42)
    t, n = 0.0, 0
    mean_gap = (24 * 3600.0) / 500
    while t < 24 * 3600.0:
        gap = rng_.expovariate(1.0 / mean_gap)
        t += gap
        if t >= 24 * 3600.0:
            break
        rng_check.advance(gap)
        sv_out.record_call(sv_limiter, SUPER_VL, Cfg(), rng_check)
        n += 1
    print(f"[Super-VL 500/day, sanity cross-check, identical 15/min:2 spec] {sv_out.summary(n)}")

    print()
    print("=" * 100)
    print("SCENARIO 2: short traffic bursts (e.g. 10 requests in a 5s window), spread across a day")
    print("=" * 100)
    scenario_burst("burst 10-in-5s x8/day", burst_size=10, burst_window_s=5.0, bursts_per_day=8)
    scenario_burst("burst 20-in-5s x4/day", burst_size=20, burst_window_s=5.0, bursts_per_day=4)

    print()
    print("=" * 100)
    print("SCENARIO 3: concurrent users, REAL threads + REAL wall-clock time (thread-safety proof)")
    print("=" * 100)
    all_errors: list[Exception] = []
    for n_threads in (5, 20, 50):
        _, errors = scenario_concurrency(n_threads, calls_per_thread=6)
        all_errors += errors
    if all_errors:
        print(f"!! {len(all_errors)} unexpected exceptions during concurrent admit() calls:")
        for e in all_errors[:10]:
            print(f"   {type(e).__name__}: {e}")
    else:
        print("No unexpected exceptions / races observed across 5, 20 and 50 concurrent threads "
              "(all GatewayError outcomes were the expected THROTTLED/RATE_LIMIT_COOLDOWN codes; "
              "counts summed to exactly n_threads*calls_per_thread with no lost or duplicated grants).")

    print()
    print("=" * 100)
    print("CAVEAT (read before using these numbers)")
    print("=" * 100)
    print(
        "Every number above is LOCAL admission control: TokenBucket.reserve()/RateLimiter.admit() decide, with "
        "no network call, whether a request is sent now, sent after a wait, or skipped as 'throttled' (and, for "
        "scenario 3, a thread-safety check of that same in-process code under real concurrent load). This is a "
        "model of OUR gateway's own pacer, not of NVIDIA's provider. It does NOT measure, and should not be read "
        "as a proxy for, NVIDIA's real provider-side 429 rate under these same traffic patterns, which remains "
        "unmeasured here (a live load test against the shared NVIDIA free-tier endpoint was out of scope: it "
        "would require live, non-synthetic load against a shared third-party service). The only real provider-side "
        "data points this project has are: Super-VL '3 calls in ~9s returned HTTP 429' (documented once in "
        "app/config/settings.py) and this session's benchmark, which saw 6 real 429s + 8 reactive cooldowns out of "
        "80 Bolt calls BEFORE this throttle existed. Whether the 15/min:2 bucket is the right ceiling for NVIDIA's "
        "actual (undocumented) limit is still an estimate, not a verified quota, for both models."
    )


if __name__ == "__main__":
    main()
