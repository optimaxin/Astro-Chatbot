"""Per-model rate-limit control for the LLM gateway: throttle, bounded 429 retry, cooldown, counters.

Why it exists. The NVIDIA free tier gives the primary model (Super-VL) a tight, unpublished limit (no
X-RateLimit headers). In a live 84-turn run the gateway saw 40 HTTP 429s because every failed call was
retried twice on the SAME model and the answer / repair / grammar calls of one turn then hit that model
back to back: retries amplified the burst, the failure circuit opened, and turns fell to the fallback.

Three cooperating pieces, all keyed by (provider, model) and independent per model:

    token bucket   LLM_MODEL_RATE_LIMITS="model=15/min:2,..." paces requests BEFORE they are sent. A call
                   waits at most LLM_THROTTLE_MAX_WAIT_SECONDS for a token; if none comes in that time the
                   request is NOT sent (outcome `throttled`) and the gateway moves to the fallback.
    retry policy   a 429 gets at most LLM_RATE_LIMIT_MAX_RETRIES retries on the same model, exponential
                   backoff with full jitter, honouring a Retry-After header up to a cap (a longer one means
                   "do not retry"). Other retryable errors keep LLM_MAX_RETRIES. `plan_retry` is the one
                   place that decides.
    cooldown       after a 429 that exhausted its retry (or carried a Retry-After we would not wait for) the
                   model is skipped for a jittered cooldown that doubles on consecutive 429s and resets on
                   a success (outcome `rate_limit_cooldown`, no request sent).

429s do NOT count toward the failure circuit breaker (reliability.py): the cooldown handles them, the
breaker keeps judging timeouts, 5xx and connection errors exactly as before.

State is in-process and thread-safe (the app serves concurrent requests and runs background shadow work).
Clock, sleep and rng are injectable so tests run on a virtual clock. A skipped call writes no usage row,
like a circuit_open skip; the fallback's row carries the reason in `error_code`.
"""

from __future__ import annotations

import random
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable

from app.llm import reliability
from app.llm.reliability import ErrorInfo, GatewayError
from app.logging_setup import get_logger

log = get_logger("llm.rate_limits")

Key = tuple[str, str]  # (provider, model)

_ENTRY = re.compile(r"^(?P<rate>\d+(?:\.\d+)?)\s*/\s*(?P<unit>min|minute|m|s|sec|second)(?::(?P<burst>\d+))?$", re.I)


@dataclass(frozen=True)
class RateSpec:
    rate_per_second: float
    burst: int

    @property
    def per_minute(self) -> float:
        return self.rate_per_second * 60.0

    def label(self) -> str:
        return f"{self.per_minute:g}/min:{self.burst}"


@lru_cache(maxsize=64)
def parse_model_rate_limits(raw: str) -> dict[str, RateSpec]:
    """Parse `model=RATE/min:BURST,model2=RATE/s` into {model: RateSpec}.

    The model id is everything before the LAST `=` (ids may contain `/` and `:`). The rate unit is `/min`
    or `/s`; BURST defaults to 1. An empty string, or `none` / `off`, means no throttling. A malformed
    entry is skipped with a warning, never raised: a bad value degrades to "that model is unthrottled" and
    must not take the service down. The returned dict is cached: do not mutate it.
    """
    out: dict[str, RateSpec] = {}
    text = (raw or "").strip()
    if text.lower() in ("", "none", "off", "disabled"):
        return out
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        model, sep, rest = part.rpartition("=")
        match = _ENTRY.match(rest.strip()) if sep else None
        model = model.strip()
        if not model or match is None or float(match["rate"]) <= 0:
            log.warning("ignoring malformed LLM_MODEL_RATE_LIMITS entry", extra={"entry_length": len(part)})
            continue
        per_second = float(match["rate"]) / (60.0 if match["unit"].lower() in ("min", "minute", "m") else 1.0)
        out[model] = RateSpec(rate_per_second=per_second, burst=max(1, int(match["burst"] or 1)))
    return out


class TokenBucket:
    """A thread-safe token bucket with RESERVATIONS: a caller that has to wait takes its token now (the
    balance may go negative, i.e. a queue of reserved slots), so concurrent callers are served in order
    and the number of grants over any interval never exceeds `burst + rate * interval`."""

    def __init__(self, spec: RateSpec, clock: Callable[[], float] = time.monotonic) -> None:
        self.spec = spec
        self._clock = clock
        self._lock = threading.Lock()
        self._tokens = float(spec.burst)
        self._stamp = clock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._stamp)
        self._stamp = now
        self._tokens = min(float(self.spec.burst), self._tokens + elapsed * self.spec.rate_per_second)

    def reserve(self, max_wait: float) -> float | None:
        """Seconds the caller must wait before sending (0.0 = send now), or None when the wait would exceed
        `max_wait` (nothing is reserved: the request must not be sent)."""
        with self._lock:
            self._refill(self._clock())
            wait = 0.0 if self._tokens >= 1.0 - 1e-9 else (1.0 - self._tokens) / self.spec.rate_per_second
            if wait > max_wait + 1e-9:
                return None
            self._tokens -= 1.0
            return max(0.0, wait)

    def available(self) -> float:
        with self._lock:
            self._refill(self._clock())
            return self._tokens


@dataclass
class ModelStats:
    """Counters for ONE (provider, model). Never shared between models."""

    calls: int = 0               # requests admitted (sent, or about to be)
    successes: int = 0
    rate_limited: int = 0        # HTTP 429 responses received
    retries: int = 0             # same-model retries performed (any cause)
    throttle_waits: int = 0      # admitted calls that had to wait for a token
    throttle_wait_seconds: float = 0.0
    throttle_skips: int = 0      # calls refused: no token within the max wait (nothing sent)
    cooldown_skips: int = 0      # calls refused: the model is cooling down after a 429 (nothing sent)
    cooldowns_started: int = 0


@dataclass
class _Cooldown:
    consecutive: int = 0
    until: float = 0.0


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, rng: random.Random | None = None) -> None:
        self._clock = clock
        self.rng = rng or random.Random()
        self._lock = threading.Lock()
        self._buckets: dict[Key, TokenBucket] = {}
        self._cooldowns: dict[Key, _Cooldown] = {}
        self._stats: dict[Key, ModelStats] = {}

    def _stat(self, key: Key) -> ModelStats:
        return self._stats.setdefault(key, ModelStats())

    # ── before a request ──────────────────────────────────────────────────────────────────────────
    def admit(self, key: Key, cfg: Any, *, sleep: Callable[[float], None] | None = None) -> None:
        """Gate ONE outgoing request to `key` (called before every attempt, retries included).

        Returns when the request may be sent (after waiting for a token if needed, at most
        `cfg.throttle_max_wait_seconds`). Raises GatewayError(RATE_LIMIT_COOLDOWN) while the model is cooling
        down, or GatewayError(THROTTLED) when no token is available in time; in both cases NOTHING is sent
        and no token is consumed."""
        now = self._clock()
        with self._lock:
            stat = self._stat(key)
            cooldown = self._cooldowns.get(key)
            if cooldown is not None and cooldown.until > now:
                stat.cooldown_skips += 1
                remaining = cooldown.until - now
                raise GatewayError(reliability.RATE_LIMIT_COOLDOWN,
                                   f"{key[0]}/{key[1]} is rate-limited, cooling down for {remaining:.1f}s more")
            spec = parse_model_rate_limits(cfg.model_rate_limits).get(key[1])
            wait = 0.0
            if spec is not None:
                bucket = self._buckets.get(key)
                if bucket is None or bucket.spec != spec:
                    bucket = self._buckets[key] = TokenBucket(spec, self._clock)
                reserved = bucket.reserve(max(0.0, float(cfg.throttle_max_wait_seconds)))
                if reserved is None:
                    stat.throttle_skips += 1
                    raise GatewayError(reliability.THROTTLED,
                                       f"{key[0]}/{key[1]} request throttled ({spec.label()}): no token within "
                                       f"{cfg.throttle_max_wait_seconds:g}s")
                wait = reserved
            stat.calls += 1
            if wait > 0:
                stat.throttle_waits += 1
                stat.throttle_wait_seconds += wait
        if wait > 0:
            (sleep or reliability.sleep)(wait)

    # ── after a request ───────────────────────────────────────────────────────────────────────────
    def note_rate_limited(self, key: Key) -> None:
        with self._lock:
            self._stat(key).rate_limited += 1

    def note_retry(self, key: Key) -> None:
        with self._lock:
            self._stat(key).retries += 1

    def record_success(self, key: Key) -> None:
        """A request succeeded: the model is healthy, so any cooldown and its doubling history are cleared."""
        with self._lock:
            self._stat(key).successes += 1
            self._cooldowns.pop(key, None)

    def start_cooldown(self, key: Key, cfg: Any, retry_after: float | None = None) -> float:
        """Mark `key` rate-limited after a 429 that is final for its call. Returns the cooldown remaining.

        Duration: `uniform(c/2, c)` with `c = min(max, base * 2**(n-1))`, n = consecutive cooldowns without
        a success in between; a Retry-After is a floor (capped at the maximum). A 429 that arrives while
        the model is ALREADY cooling down (requests that were in flight together) does not escalate n; it
        can only lengthen the cooldown if it carries a longer Retry-After. base 0 disables the cooldown."""
        base, cap = float(cfg.rate_limit_cooldown_base_seconds), float(cfg.rate_limit_cooldown_max_seconds)
        if base <= 0 or cap <= 0:
            return 0.0
        now = self._clock()
        with self._lock:
            cooldown = self._cooldowns.setdefault(key, _Cooldown())
            if cooldown.until > now:
                if retry_after:
                    cooldown.until = max(cooldown.until, now + min(retry_after, cap))
                return cooldown.until - now
            cooldown.consecutive += 1
            ceiling = min(cap, base * (2 ** (cooldown.consecutive - 1)))
            seconds = self.rng.uniform(ceiling / 2.0, ceiling)
            if retry_after:
                seconds = max(seconds, min(retry_after, cap))
            cooldown.until = now + seconds
            self._stat(key).cooldowns_started += 1
        log.warning("model rate-limited: cooling down", extra={
            "provider": key[0], "model": key[1], "cooldown_s": round(seconds, 2),
            "consecutive": cooldown.consecutive})
        return seconds

    def cooldown_remaining(self, key: Key) -> float:
        with self._lock:
            cooldown = self._cooldowns.get(key)
            return max(0.0, cooldown.until - self._clock()) if cooldown else 0.0

    # ── reporting ─────────────────────────────────────────────────────────────────────────────────
    def snapshot(self, cfg: Any | None = None, provider: str | None = None) -> dict[str, dict[str, Any]]:
        """Counters per model, keyed `provider/model`, for /health. Models with a configured limit are
        listed even before their first call. Contains no credentials."""
        specs = parse_model_rate_limits(cfg.model_rate_limits) if cfg is not None else {}
        now = self._clock()
        with self._lock:
            keys = set(self._stats) | set(self._cooldowns)
            if provider:
                keys |= {(provider, model) for model in specs}
            out: dict[str, dict[str, Any]] = {}
            for key in sorted(keys):
                stat = self._stats.get(key) or ModelStats()
                cooldown = self._cooldowns.get(key)
                bucket = self._buckets.get(key)
                spec = specs.get(key[1])
                out[f"{key[0]}/{key[1]}"] = {
                    "limit": spec.label() if spec else None,
                    "tokens_available": round(bucket.available(), 2) if bucket and spec else None,
                    "calls": stat.calls, "successes": stat.successes, "rate_limited_429": stat.rate_limited,
                    "retries": stat.retries, "throttle_waits": stat.throttle_waits,
                    "throttle_wait_seconds": round(stat.throttle_wait_seconds, 2),
                    "throttle_skips": stat.throttle_skips, "cooldown_skips": stat.cooldown_skips,
                    "cooldowns_started": stat.cooldowns_started,
                    "cooldown_remaining_seconds": round(max(0.0, cooldown.until - now), 2) if cooldown else 0.0,
                    "consecutive_429_cooldowns": cooldown.consecutive if cooldown else 0,
                }
            return out

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._cooldowns.clear()
            self._stats.clear()


def plan_retry(info: ErrorInfo, *, attempt: int, rate_limit_retries: int, cfg: Any,
               rng: random.Random | None = None) -> float | None:
    """Seconds to wait before the next attempt on the SAME model, or None = give up on this model.

    `attempt` is the number of retries already made (any cause), `rate_limit_retries` how many of them
    answered a 429. The rules, in one place:
      * not retryable (timeout, 4xx, empty reply, ...)           -> None
      * `cfg.max_attempts_per_call` HTTP attempts reached        -> None (absolute cap)
      * 429: at most `cfg.rate_limit_max_retries`, full-jitter backoff, Retry-After honoured and capped,
        a Retry-After longer than the cap                         -> None
      * other retryable errors (5xx, connection): `cfg.max_retries` with the classic backoff.
    """
    if not info.retryable or attempt + 1 >= cfg.max_attempts_per_call:
        return None
    if info.code == reliability.RATE_LIMITED:
        if rate_limit_retries >= cfg.rate_limit_max_retries:
            return None
        return reliability.rate_limit_backoff(
            rate_limit_retries + 1, base=cfg.rate_limit_backoff_base_seconds,
            cap=cfg.rate_limit_backoff_max_seconds, retry_after=info.retry_after, rng=rng or limiter.rng)
    if attempt >= cfg.max_retries:
        return None
    return reliability.backoff_delay(attempt + 1, base=cfg.backoff_base_seconds, cap=cfg.backoff_max_seconds,
                                     retry_after=info.retry_after)


limiter = RateLimiter()

__all__ = ["RateSpec", "TokenBucket", "ModelStats", "RateLimiter", "limiter", "parse_model_rate_limits",
           "plan_retry"]
