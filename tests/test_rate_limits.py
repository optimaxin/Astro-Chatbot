"""Per-model rate-limit control in the LLM gateway (app/llm/rate_limits.py).

NOT a real integration test. Everything here runs against SIMULATED providers: a fake OpenAI-protocol
client, a virtual clock and a seeded rng. No network, no NVIDIA/OpenRouter call, no credential. It proves the
gateway's MECHANISM (bounded attempts, throttle, bounded 429 retry, cooldown, per-model isolation,
thread-safety) against a model of the provider's behaviour; it does not prove how the real NVIDIA free tier
behaves under load, which has not been load-tested.
"""

from __future__ import annotations

import json
import random
import threading
from types import SimpleNamespace

import pytest

from app.config.settings import ReliabilitySettings
from app.llm import rate_limits, reliability
from app.llm.rate_limits import RateLimiter, RateSpec, TokenBucket, limiter, parse_model_rate_limits, plan_retry
from app.llm.usage_tracker import llm_purpose
from tests.llm_fakes import _completion, http_error, reply, stream, timeout_error, use_nvidia

MAIN = "nvidia/nemotron-3.5-lightning-30b-a3b"
BOLT = "nvidia/nemotron-3.5-bolt-e4b"
SUPER_VL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MSG = [{"role": "user", "content": "career?"}]
MAIN_KEY, BOLT_KEY = ("nvidia", MAIN), ("nvidia", BOLT)
THROTTLE_MAIN = {"model_rate_limits": f"{MAIN}=15/min:2"}     # 1 token per 4 s, burst 2


class VirtualClock:
    """Time that only moves when a test (or a simulated sleep) moves it."""

    def __init__(self) -> None:
        self.now, self.sleeps, self.advance_on_sleep = 1000.0, [], True
        self._lock = threading.Lock()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(seconds)
            if self.advance_on_sleep:
                self.now += seconds


@pytest.fixture(autouse=True)
def _ledger_to_tmp(tmp_path, monkeypatch):
    """One fixed ledger file: the conftest default makes a numbered temp dir per write, which races
    when 24 threads write usage rows at once."""
    from app.llm import usage_ledger

    monkeypatch.setattr(usage_ledger, "ledger_path", lambda: tmp_path / "usage.jsonl")


@pytest.fixture
def vclock(monkeypatch) -> VirtualClock:
    clock = VirtualClock()
    monkeypatch.setattr(limiter, "_clock", clock)
    monkeypatch.setattr(limiter, "rng", random.Random(1234))
    monkeypatch.setattr(reliability, "sleep", clock.sleep)
    return clock


class SimServer:
    """A simulated rate-limited provider: per model, more than `limit` ACCEPTED requests inside any sliding
    `window` seconds of virtual time are answered 429 (the NVIDIA free tier measured 3 calls / ~9 s on
    Super-VL: the 4th is rejected). Thread-safe. Models without a limit always answer."""

    def __init__(self, clock: VirtualClock, limits: dict[str, tuple[int, float]] | None = None,
                 retry_after: str | None = None) -> None:
        self.clock, self.limits, self.retry_after = clock, limits or {}, retry_after
        self.lock = threading.Lock()
        self.accepted: dict[str, list[float]] = {}
        self.attempts: list[tuple[str, int]] = []                  # (model, status)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        model, now = kwargs["model"], self.clock()
        with self.lock:
            limit, window = self.limits.get(model, (None, 0.0))
            recent = [t for t in self.accepted.get(model, []) if now - t < window]
            if limit is not None and len(recent) >= limit:
                self.attempts.append((model, 429))
                headers = {"retry-after": self.retry_after} if self.retry_after else None
                raise http_error(429, "rate limited", headers=headers)
            self.accepted.setdefault(model, []).append(now)
            self.attempts.append((model, 200))
        return _completion(reply(f"answer from {model}"), model)

    def count(self, model: str, status: int | None = None) -> int:
        return sum(1 for m, s in self.attempts if m == model and status in (None, s))


def run_threads(n: int, fn) -> list:
    """Run fn(i) on n threads released together; return results (exceptions are returned, not raised)."""
    out, barrier = [None] * n, threading.Barrier(n)

    def work(i: int) -> None:
        barrier.wait()
        try:
            out[i] = fn(i)
        except Exception as exc:  # noqa: BLE001 - the test asserts on it
            out[i] = exc

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return out


def _main(factory, **kw):
    return factory.get_llm(factory.ROLE_MAIN).complete(MSG, **kw)


# ── configuration ─────────────────────────────────────────────────────────────────────────────────────
def test_the_shipped_default_throttles_super_vl_and_bolt(monkeypatch) -> None:
    # Bolt joined the default 2026-11-29 (post-benchmark remediation): the primary-role benchmark
    # measured 14/80 Bolt calls (17.5%) failing on rate limits with no throttle pacing it at all,
    # unlike Super-VL.
    monkeypatch.delenv("LLM_MODEL_RATE_LIMITS", raising=False)
    specs = parse_model_rate_limits(ReliabilitySettings().model_rate_limits)
    assert specs == {SUPER_VL: RateSpec(rate_per_second=15 / 60, burst=2),
                     BOLT: RateSpec(rate_per_second=15 / 60, burst=2)}
    assert (ReliabilitySettings().throttle_max_wait_seconds, ReliabilitySettings().rate_limit_max_retries) == (1.5, 1)


def test_an_empty_value_disables_every_throttle_and_an_override_replaces_the_default(monkeypatch) -> None:
    monkeypatch.setenv("LLM_MODEL_RATE_LIMITS", "")
    assert parse_model_rate_limits(ReliabilitySettings().model_rate_limits) == {}
    monkeypatch.setenv("LLM_MODEL_RATE_LIMITS", "a/b=30/min:4")
    assert parse_model_rate_limits(ReliabilitySettings().model_rate_limits) == {"a/b": RateSpec(0.5, 4)}


def test_the_rate_limit_syntax() -> None:
    specs = parse_model_rate_limits("a/one=15/min:2, b/two=30/min, c/three:free=2/s:5, ,junk, d/x=0/min, e/y=5/h")
    assert specs == {"a/one": RateSpec(0.25, 2), "b/two": RateSpec(0.5, 1), "c/three:free": RateSpec(2.0, 5)}, \
        "ids may contain ':'; burst defaults to 1; malformed and zero-rate entries are skipped, never raised"
    assert specs["a/one"].label() == "15/min:2"
    assert parse_model_rate_limits("none") == parse_model_rate_limits("") == {}


# ── token bucket ──────────────────────────────────────────────────────────────────────────────────────
def test_bucket_grants_the_burst_then_paces_and_a_refused_request_reserves_nothing() -> None:
    clock = VirtualClock()
    bucket = TokenBucket(RateSpec(rate_per_second=0.25, burst=2), clock)
    assert [bucket.reserve(1.5), bucket.reserve(1.5)] == [0.0, 0.0]
    assert bucket.reserve(1.5) is None, "next token is 4 s away: more than the 1.5 s max wait"
    assert bucket.reserve(1.5) is None, "the refusal reserved nothing, so it is refused again, not queued"
    assert bucket.reserve(4.0) == pytest.approx(4.0), "a longer patience is served, after the wait"
    clock.advance(4.0)
    assert bucket.reserve(0.0) is None, "the reserved slot used the refill"
    clock.advance(100.0)
    assert bucket.available() == 2, "capped at the burst"


def test_bucket_never_grants_more_than_the_rate_allows_under_threads() -> None:
    clock = VirtualClock()
    bucket = TokenBucket(RateSpec(rate_per_second=1.0, burst=2), clock)       # time is frozen
    waits = run_threads(24, lambda i: bucket.reserve(max_wait=10.0))
    granted = sorted(w for w in waits if w is not None)
    # burst 2 free + one slot per second over the 10 s patience = exactly 12, whatever the interleaving
    assert len(granted) == 12 and granted == [0.0, 0.0] + [float(s) for s in range(1, 11)]
    now = run_threads(24, lambda i: bucket.reserve(max_wait=0.0))
    assert all(w is None for w in now), "the 12 reserved slots are still queued: nothing free right now"


# ── backoff and Retry-After ───────────────────────────────────────────────────────────────────────────
def test_full_jitter_stays_within_zero_and_the_cap_and_is_never_negative() -> None:
    rng, seen = random.Random(7), []
    for n in range(1, 10):
        for _ in range(200):
            d = reliability.rate_limit_backoff(n, base=1.0, cap=5.0, rng=rng)
            assert 0.0 <= d <= min(5.0, 1.0 * 2 ** (n - 1))
            seen.append(d)
    assert min(seen) < 0.3 and max(seen) > 4.5, "it is full jitter, not a fixed delay"
    assert reliability.rate_limit_backoff(1, base=0.0, cap=5.0) == 0.0
    assert reliability.rate_limit_backoff(1, base=1.0, cap=0.0) == 0.0


def test_retry_after_is_a_floor_capped_and_longer_than_the_cap_means_no_retry() -> None:
    assert reliability.rate_limit_backoff(1, base=1.0, cap=5.0, retry_after=3.0) == 3.0
    assert reliability.rate_limit_backoff(1, base=1.0, cap=5.0, retry_after=5.0) == 5.0
    assert reliability.rate_limit_backoff(1, base=1.0, cap=5.0, retry_after=5.1) is None
    assert reliability.rate_limit_backoff(1, base=1.0, cap=5.0, retry_after=300.0) is None


def test_plan_retry_rules() -> None:
    cfg = ReliabilitySettings()
    rl = reliability.classify_error(http_error(429))
    five = reliability.classify_error(http_error(503))
    assert plan_retry(rl, attempt=0, rate_limit_retries=0, cfg=cfg) is not None
    assert plan_retry(rl, attempt=1, rate_limit_retries=1, cfg=cfg) is None, "ONE 429 retry"
    assert plan_retry(five, attempt=1, rate_limit_retries=0, cfg=cfg) is not None, "5xx keep LLM_MAX_RETRIES=2"
    assert plan_retry(five, attempt=2, rate_limit_retries=0, cfg=cfg) is None
    assert plan_retry(reliability.classify_error(timeout_error()), attempt=0, rate_limit_retries=0, cfg=cfg) is None
    cap = ReliabilitySettings(max_attempts_per_call=2, max_retries=9)
    assert plan_retry(five, attempt=0, rate_limit_retries=0, cfg=cap) is not None
    assert plan_retry(five, attempt=1, rate_limit_retries=0, cfg=cap) is None, "absolute cap on attempts"


# ── the gateway: throttle ─────────────────────────────────────────────────────────────────────────────
def test_a_throttled_call_is_not_sent_and_goes_straight_to_the_fallback(monkeypatch, vclock) -> None:
    vclock.advance_on_sleep = False
    factory, client = use_nvidia(monkeypatch, [reply("a"), reply("b"), reply("c from bolt")],
                                 reliability={**THROTTLE_MAIN, "throttle_max_wait_seconds": 0.0})
    assert [_main(factory).text for _ in range(2)] == ["a", "b"]
    out = _main(factory, request_id="r-thr")
    assert client.models == [MAIN, MAIN, BOLT], "the 3rd call never reached the throttled model"
    assert out.text == "c from bolt" and out.usage.fallback_used and out.usage.error_code == "throttled"
    assert vclock.sleeps == [] and reliability.breaker.state(MAIN_KEY, 30) == "closed"
    snap = limiter.snapshot(factory.settings.reliability, "nvidia")[f"nvidia/{MAIN}"]
    assert (snap["calls"], snap["throttle_skips"], snap["rate_limited_429"]) == (2, 1, 0)


def test_a_short_wait_for_a_token_is_slept_and_then_the_request_is_sent(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [reply("1"), reply("2"), reply("3")],
                                 reliability={**THROTTLE_MAIN, "throttle_max_wait_seconds": 5.0})
    for _ in range(3):
        _main(factory)
    assert client.models == [MAIN] * 3 and vclock.sleeps == [pytest.approx(4.0)]
    snap = limiter.snapshot(factory.settings.reliability, "nvidia")[f"nvidia/{MAIN}"]
    assert (snap["throttle_waits"], snap["throttle_wait_seconds"]) == (1, 4.0)


def test_throttling_is_off_when_the_value_is_empty_and_for_models_without_an_entry(monkeypatch, vclock) -> None:
    vclock.advance_on_sleep = False
    factory, client = use_nvidia(monkeypatch, [reply("x")] * 30, reliability={"model_rate_limits": ""})
    for _ in range(30):
        _main(factory)
    assert client.models == [MAIN] * 30 and vclock.sleeps == []
    factory, client = use_nvidia(monkeypatch, [reply("x")] * 10, reliability={"model_rate_limits": f"{BOLT}=1/min:1"})
    for _ in range(10):
        _main(factory)
    assert client.models == [MAIN] * 10, "only models with an entry are throttled"


def test_an_open_circuit_is_checked_before_the_throttle_and_consumes_no_token(monkeypatch, vclock) -> None:
    vclock.advance_on_sleep = False
    factory, client = use_nvidia(monkeypatch, [reply("bolt")] * 3, reliability={**THROTTLE_MAIN, "throttle_max_wait_seconds": 0})
    reliability.breaker.record_failure(MAIN_KEY, threshold=1)
    for _ in range(3):
        _main(factory)
    assert client.models == [BOLT] * 3
    assert limiter.snapshot(factory.settings.reliability, "nvidia")[f"nvidia/{MAIN}"]["calls"] == 0


# ── the gateway: bounded 429 retry, Retry-After, cooldown ────────────────────────────────────────────
def test_a_429_gets_at_most_one_retry_then_the_fallback(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429)] * 2 + [reply("bolt")])
    out = _main(factory, request_id="r-429")
    assert client.models == [MAIN, MAIN, BOLT] and out.usage.fallback_used
    assert out.usage.error_code == "rate_limited:429"
    assert len(vclock.sleeps) == 1 and 0.0 <= vclock.sleeps[0] <= 1.0, "full jitter below base*2^0 = 1 s"


def test_a_429_that_clears_on_the_retry_is_answered_by_the_primary_without_a_cooldown(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429), reply("ok")])
    assert _main(factory).text == "ok" and client.models == [MAIN, MAIN]
    assert limiter.cooldown_remaining(MAIN_KEY) == 0


def test_the_429_retry_budget_is_configurable_and_zero_means_no_retry(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429), reply("bolt")], reliability={"rate_limit_max_retries": 0})
    assert _main(factory).text == "bolt" and client.models == [MAIN, BOLT]


def test_retry_after_is_honoured_when_it_fits_the_cap(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429, headers={"retry-after": "3"}), reply("ok")])
    assert _main(factory).text == "ok" and client.models == [MAIN, MAIN]
    assert vclock.sleeps == [3.0]


def test_a_retry_after_longer_than_the_cap_skips_the_retry_and_starts_a_long_cooldown(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429, headers={"retry-after": "30"}), reply("bolt")])
    assert _main(factory).text == "bolt" and client.models == [MAIN, BOLT]
    assert vclock.sleeps == [] and limiter.cooldown_remaining(MAIN_KEY) == pytest.approx(30.0)


def test_a_retry_after_longer_than_the_remaining_deadline_means_no_retry(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429, headers={"retry-after": "4"}), reply("bolt")],
                                 reliability={"deadline_seconds": 2.0})
    assert _main(factory).text == "bolt" and client.models == [MAIN, BOLT] and vclock.sleeps == []


def test_a_429_cooldown_skips_the_model_with_no_request_then_recovers(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(monkeypatch, [http_error(429)] * 2 + [reply("b1"), reply("b2"), reply("main again")])
    _main(factory)                                   # MAIN, MAIN (429, 429), BOLT
    first = limiter.cooldown_remaining(MAIN_KEY)
    assert 2.5 <= first <= 5.0
    out = _main(factory, request_id="r-cd")          # cooling down: BOLT only, nothing sent to MAIN
    assert client.models == [MAIN, MAIN, BOLT, BOLT] and out.usage.error_code == "rate_limit_cooldown"
    vclock.advance(first + 0.1)
    assert _main(factory).text == "main again"       # the model is tried again once the cooldown ends
    assert client.models == [MAIN, MAIN, BOLT, BOLT, MAIN] and limiter.cooldown_remaining(MAIN_KEY) == 0


def test_cooldown_doubles_on_consecutive_429s_and_resets_after_a_success() -> None:
    clock = VirtualClock()
    lim = RateLimiter(clock=clock, rng=random.Random(5))
    cfg = ReliabilitySettings(rate_limit_cooldown_base_seconds=5.0, rate_limit_cooldown_max_seconds=60.0)
    durations = []
    for _ in range(6):
        durations.append(lim.start_cooldown(MAIN_KEY, cfg))
        clock.advance(durations[-1] + 0.01)           # it expires; the next 429 arrives after it
    for d, ceiling in zip(durations, [5, 10, 20, 40, 60, 60]):
        assert ceiling / 2 <= d <= ceiling, (durations, ceiling)
    lim.record_success(MAIN_KEY)
    assert 2.5 <= lim.start_cooldown(MAIN_KEY, cfg) <= 5.0, "a success resets the doubling"


def test_429s_that_were_in_flight_together_do_not_escalate_the_cooldown() -> None:
    clock = VirtualClock()
    lim = RateLimiter(clock=clock, rng=random.Random(9))
    cfg = ReliabilitySettings()
    first = lim.start_cooldown(MAIN_KEY, cfg)
    for _ in range(10):
        lim.start_cooldown(MAIN_KEY, cfg)
    assert lim.cooldown_remaining(MAIN_KEY) == pytest.approx(first), "no escalation while already cooling down"
    assert lim.start_cooldown(MAIN_KEY, cfg, retry_after=40.0) == pytest.approx(40.0), "a longer Retry-After extends it"


def test_a_zero_cooldown_base_turns_the_cooldown_off() -> None:
    lim = RateLimiter(clock=VirtualClock())
    assert lim.start_cooldown(MAIN_KEY, ReliabilitySettings(rate_limit_cooldown_base_seconds=0.0)) == 0.0
    assert lim.cooldown_remaining(MAIN_KEY) == 0.0


# ── the gateway: per-model isolation, circuit breaker, attempt cap ───────────────────────────────────
def test_a_429_storm_on_one_model_does_not_slow_throttle_or_count_against_another(monkeypatch, vclock) -> None:
    factory, client = use_nvidia(
        monkeypatch, [http_error(429)] * 2 + [reply("bolt-%d" % i) for i in range(6)],
        reliability={"model_rate_limits": f"{MAIN}=15/min:2,{BOLT}=600/min:50"})
    _main(factory)                                   # the MAIN storm: MAIN, MAIN, then BOLT
    for _ in range(5):
        assert factory.llm_for_model(BOLT).complete(MSG).text.startswith("bolt-")
    assert limiter.cooldown_remaining(BOLT_KEY) == 0 and limiter.cooldown_remaining(MAIN_KEY) > 0
    snap = limiter.snapshot(factory.settings.reliability, "nvidia")
    main, bolt = snap[f"nvidia/{MAIN}"], snap[f"nvidia/{BOLT}"]
    assert (main["calls"], main["rate_limited_429"], main["retries"], main["cooldowns_started"]) == (2, 2, 1, 1)
    assert (bolt["calls"], bolt["rate_limited_429"], bolt["throttle_skips"], bolt["cooldown_skips"]) == (6, 0, 0, 0)
    assert bolt["throttle_waits"] == 0 and bolt["successes"] == 6 and bolt["limit"] == "600/min:50"
    assert main["limit"] == "15/min:2" and main["cooldown_remaining_seconds"] > 0


def test_429s_never_count_toward_the_circuit_but_5xx_and_timeouts_still_do(monkeypatch, vclock) -> None:
    from app.llm.llm_factory import LLMCallFailed

    rel = {"max_retries": 0, "rate_limit_max_retries": 0, "circuit_failure_threshold": 2,
           "rate_limit_cooldown_base_seconds": 0.0}
    factory, client = use_nvidia(monkeypatch, [http_error(429)] * 12 + [reply("x")], reliability=rel)
    llm = factory.llm_for_model(MAIN)
    for _ in range(12):
        with pytest.raises(LLMCallFailed):
            llm.complete(MSG)
    assert client.models == [MAIN] * 12, "no circuit opened and no cooldown: every call was still sent"
    assert reliability.breaker.state(MAIN_KEY, 30) == "closed" and reliability.breaker.snapshot(30) == {}

    for status_error in (http_error(503), timeout_error()):
        reliability.breaker.reset()
        factory, client = use_nvidia(monkeypatch, [status_error, reply("bolt"), status_error, reply("bolt")] + [reply("bolt")],
                                     reliability=rel)
        for _ in range(3):
            _main(factory)
        assert client.models == [MAIN, BOLT, MAIN, BOLT, BOLT], "5xx / timeouts open the circuit exactly as before"
        assert reliability.breaker.state(MAIN_KEY, 30) == "open"


def test_the_absolute_attempt_cap_bounds_any_mix_of_errors(monkeypatch, vclock) -> None:
    from app.llm.llm_factory import LLMCallFailed

    script = [http_error(503), http_error(429), http_error(503), http_error(503)]
    factory, client = use_nvidia(monkeypatch, script, reliability={"max_retries": 9, "max_attempts_per_call": 3,
                                                                   "model_rate_limits": ""})
    with pytest.raises(LLMCallFailed):
        factory.llm_for_model(MAIN).complete(MSG)
    assert client.models == [MAIN] * 3


def test_an_optional_call_respects_a_cooldown_but_its_own_429_starts_none(monkeypatch, vclock) -> None:
    from app.llm.llm_factory import LLMCallFailed, optional_llm

    factory, client = use_nvidia(monkeypatch, [http_error(429)] * 3 + [reply("x")],
                                 reliability={"optional_rate_limit_retry_seconds": 0.0})
    llm = optional_llm(factory.ROLE_MAIN, timeout=5.0)
    with pytest.raises(LLMCallFailed):
        llm.complete(MSG)
    assert limiter.cooldown_remaining(MAIN_KEY) == 0, "an advisory 429 must not push users' answers to the fallback"
    limiter.start_cooldown(MAIN_KEY, factory.settings.reliability)
    with pytest.raises(LLMCallFailed) as err:
        llm.complete(MSG)
    assert err.value.info.code == "rate_limit_cooldown" and client.models == [MAIN]


# ── simulated rate-limited server, many threads ──────────────────────────────────────────────────────
def test_24_concurrent_callers_against_a_rate_limited_server_cannot_cause_a_retry_storm(monkeypatch, vclock) -> None:
    """The throttle is deliberately looser than the simulated server (60/min:6 vs 3 per 9 s) so the server DOES
    answer 429s and the retry / cooldown path is what keeps the attempts bounded."""
    factory, _ = use_nvidia(monkeypatch, [], reliability={"model_rate_limits": f"{MAIN}=60/min:6"})
    server = SimServer(vclock, {MAIN: (3, 9.0)})
    monkeypatch.setattr(factory, "_openai_client", lambda: server)
    start = vclock.now
    out = run_threads(24, lambda i: _main(factory, request_id=f"c{i}"))
    assert all(hasattr(o, "text") for o in out), [o for o in out if not hasattr(o, "text")]
    assert {o.usage.model for o in out} <= {MAIN, BOLT}
    main_attempts, rejected = server.count(MAIN), server.count(MAIN, 429)
    assert main_attempts <= 24 * 2, "never more than 1 try + 1 retry per caller (the old policy allowed 3 each = 72)"
    assert main_attempts <= 6 + 1.0 * (vclock.now - start) + 1e-6, "no more requests than the token bucket granted"
    assert server.count(BOLT) == sum(1 for o in out if o.usage.model == BOLT) and server.count(BOLT, 429) == 0
    snap = limiter.snapshot(factory.settings.reliability, "nvidia")[f"nvidia/{MAIN}"]
    assert snap["calls"] == main_attempts and snap["rate_limited_429"] == rejected
    assert server.count(MAIN, 200) >= 1 and rejected < main_attempts
    assert reliability.breaker.state(MAIN_KEY, 30) == "closed"


def test_callers_that_cannot_get_a_token_fall_back_without_sending_a_request(monkeypatch, vclock) -> None:
    vclock.advance_on_sleep = False                  # time frozen: the bucket's 2 tokens are all there is
    factory, _ = use_nvidia(monkeypatch, [], reliability={**THROTTLE_MAIN, "throttle_max_wait_seconds": 0.0})
    server = SimServer(vclock)
    monkeypatch.setattr(factory, "_openai_client", lambda: server)
    out = run_threads(24, lambda i: _main(factory, request_id=f"t{i}"))
    assert all(hasattr(o, "text") for o in out)
    assert server.count(MAIN) == 2 and server.count(BOLT) == 22 and server.count(MAIN, 429) == 0
    snap = limiter.snapshot(factory.settings.reliability, "nvidia")[f"nvidia/{MAIN}"]
    assert (snap["calls"], snap["throttle_skips"]) == (2, 22)
    assert sorted(o.usage.error_code for o in out if o.usage.fallback_used) == ["throttled"] * 22


# ── hedging and streaming go through the same gate ───────────────────────────────────────────────────
class _ThreadSafeClient:
    def __init__(self) -> None:
        self.calls, self.lock = [], threading.Lock()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        with self.lock:
            self.calls.append(kwargs["model"])
        return _completion(reply(f"from {kwargs['model']}"), kwargs["model"])


@pytest.mark.parametrize("blocked", ["cooldown", "throttle"])
def test_hedging_does_not_bypass_the_gate_or_add_requests_to_a_limited_model(monkeypatch, vclock, blocked) -> None:
    vclock.advance_on_sleep = False
    rel = {"hedge_after_seconds": 0.5, "throttle_max_wait_seconds": 0.0,
           "model_rate_limits": f"{MAIN}=1/min:1" if blocked == "throttle" else ""}
    factory, _ = use_nvidia(monkeypatch, [], reliability=rel)
    client = _ThreadSafeClient()
    monkeypatch.setattr(factory, "_openai_client", lambda: client)
    if blocked == "cooldown":
        limiter.start_cooldown(MAIN_KEY, factory.settings.reliability)
    else:
        limiter.admit(MAIN_KEY, factory.settings.reliability)        # use up the only token
    with llm_purpose("answer"):
        out = _main(factory)
    assert client.calls == [BOLT] and out.text == f"from {BOLT}", "answered by the fallback, nothing sent to MAIN"
    assert out.usage.error_code == ("rate_limit_cooldown" if blocked == "cooldown" else "throttled")


def test_streaming_uses_the_same_bounded_429_policy_cooldown_and_throttle(monkeypatch, vclock) -> None:
    vclock.advance_on_sleep = False
    factory, client = use_nvidia(monkeypatch, [http_error(429), http_error(429), stream(["bo", "lt"]), stream(["next"])],
                                 reliability={"throttle_max_wait_seconds": 0.0})
    assert "".join(factory.get_llm(factory.ROLE_MAIN).stream(MSG)) == "bolt"
    assert client.models == [MAIN, MAIN, BOLT], "one 429 retry, then the fallback (it used to be two retries)"
    assert limiter.cooldown_remaining(MAIN_KEY) > 0 and reliability.breaker.state(MAIN_KEY, 30) == "closed"
    assert "".join(factory.get_llm(factory.ROLE_MAIN).stream(MSG)) == "next"
    assert client.models == [MAIN, MAIN, BOLT, BOLT], "the cooling-down model is skipped with no request"


# ── observability ────────────────────────────────────────────────────────────────────────────────────
def test_the_health_block_lists_every_model_separately_and_holds_no_secret(monkeypatch, vclock) -> None:
    factory, _ = use_nvidia(monkeypatch, [http_error(429)] * 2 + [reply("b")], reliability={"model_rate_limits": f"{MAIN}=15/min:2,{SUPER_VL}=15/min:2"})
    _main(factory)
    block = factory.describe_rate_limits()
    assert set(block) >= {f"nvidia/{MAIN}", f"nvidia/{BOLT}", f"nvidia/{SUPER_VL}"}
    assert block[f"nvidia/{SUPER_VL}"]["calls"] == 0 and block[f"nvidia/{SUPER_VL}"]["limit"] == "15/min:2"
    assert block[f"nvidia/{BOLT}"]["limit"] is None and block[f"nvidia/{BOLT}"]["successes"] == 1
    text = json.dumps(block)
    assert "nvapi" not in text and "api_key" not in text


def test_rate_limit_error_codes_are_gateway_codes_that_fall_back_and_never_trip_the_circuit() -> None:
    for code in (reliability.THROTTLED, reliability.RATE_LIMIT_COOLDOWN):
        info = reliability.classify_error(reliability.GatewayError(code, "x"))
        assert (info.code, info.retryable, info.fallback_ok, info.trips_circuit) == (code, False, True, False)
    assert (reliability.THROTTLED, reliability.RATE_LIMIT_COOLDOWN) == ("throttled", "rate_limit_cooldown")
    assert reliability.classify_error(http_error(429)).trips_circuit is False
    assert rate_limits.limiter is limiter
