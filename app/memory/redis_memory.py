"""Conversation memory and session state on Upstash Redis.

Two keys per session:

    chat:{session_id}:messages  — a LIST of JSON message objects
    chat:{session_id}:state     — a HASH of arbitrary session state

Sessions are isolated by construction (the id is part of every key) and both
keys carry a TTL so abandoned terminal sessions expire on their own.

Message history is capped at `HISTORY_MAX_MESSAGES` in Redis, and
`get_history()` returns only the most recent `HISTORY_WINDOW` by default —
the whole transcript is deliberately never pasted into a prompt.

Every method degrades gracefully: if Upstash is unreachable the chatbot keeps
working statelessly rather than crashing (Phase 18). Chart facts cached here
are always a cache of the authoritative source (the kundli engine / Tredev
backend), never the only copy — a Redis outage can only ever make this
service forget things, never invent them.

Resilience layer (this module, not per-method): every REST call made through
the client `_connect()` returns is tracked by one shared circuit breaker.
Three consecutive failures open it; while open, `_connect()` returns None
immediately — exactly like "Redis not configured" — so every method's
existing `if client is None: return <default>` already protects the turn,
with no per-call-site change needed. A monthly-quota error ("max requests
limit exceeded") is recognised specially: retrying it is pointless until the
quota resets, so it gets a much longer cooldown than a transient outage,
instead of the circuit flapping open/closed every few seconds. The
underlying `upstash_redis` client hardcodes an UNBOUNDED HTTP timeout
(`httpx.Client(timeout=None)` — confirmed in its source, no public kwarg to
change it), so `_connect()` also sets a short one directly on the
constructed client; if that ever fails (a future library version moving
things around), it is caught and skipped rather than blocking startup.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal

from app.config.settings import settings
from app.observability.trace import traced
from app.logging_setup import get_logger

log = get_logger("memory")

Role = Literal["user", "assistant"]

# ── resilience: timeouts, quota detection, circuit breaker ──────────────────
_CONNECT_TIMEOUT_SECONDS = 3.0
_READ_TIMEOUT_SECONDS = 4.0
# Consecutive failures (across any operation) that open the circuit.
_FAILURE_THRESHOLD = 3
# A transient outage (connection refused, timeout, 5xx): retried this soon.
_COOLDOWN_SECONDS = 30.0
# A monthly-quota error specifically: not worth retrying for a long while.
_QUOTA_COOLDOWN_SECONDS = 1800.0
# Upstash's own wording for an exhausted plan quota ("ERR max requests limit
# exceeded..."); matched case-insensitively, substring only, on purpose — the
# exact phrasing is not a documented contract, so this errs toward catching
# near-variants rather than missing them.
_QUOTA_MARKERS = ("max requests limit", "request limit exceeded", "quota exceeded")


def _is_quota_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in _QUOTA_MARKERS)


@dataclass
class _Circuit:
    """One shared breaker for the whole Upstash connection (there is only
    ever one). In-process only, like the LLM gateway's breaker
    (`app.llm.reliability.CircuitBreaker`) — each worker learns about an
    outage on its own; that costs at most `_FAILURE_THRESHOLD` failed calls
    per worker, which is cheap next to a stuck, unbounded-timeout request."""

    failures: int = 0
    opened_at: float | None = None
    quota_until: float | None = None
    trial_in_flight: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def allow(self, clock: Callable[[], float]) -> bool:
        with self.lock:
            now = clock()
            if self.quota_until is not None:
                if now < self.quota_until:
                    return False
                self.quota_until = None
                self.failures = 0
            if self.opened_at is None:
                return True
            if now - self.opened_at < _COOLDOWN_SECONDS:
                return False
            if self.trial_in_flight:
                return False
            self.trial_in_flight = True  # half-open: exactly one probe at a time
            return True

    def record_success(self) -> None:
        with self.lock:
            self.failures = 0
            self.opened_at = None
            self.quota_until = None
            self.trial_in_flight = False

    def record_failure(self, exc: BaseException, clock: Callable[[], float]) -> None:
        with self.lock:
            now = clock()
            self.trial_in_flight = False
            if _is_quota_error(exc):
                # A quota error is decisive on its own — no need to wait for
                # the usual failure count, and it gets the long cooldown.
                self.quota_until = now + _QUOTA_COOLDOWN_SECONDS
                self.opened_at = now
                return
            self.failures += 1
            if self.failures >= _FAILURE_THRESHOLD:
                self.opened_at = now

    def snapshot(self, clock: Callable[[], float]) -> dict[str, Any]:
        with self.lock:
            now = clock()
            if self.quota_until is not None and now < self.quota_until:
                state = "open_quota"
            elif self.opened_at is not None and now - self.opened_at < _COOLDOWN_SECONDS:
                state = "open"
            else:
                state = "closed"
            return {
                "state": state, "failures": self.failures,
                "quota_cooldown_remaining_s": round(max(0.0, (self.quota_until or now) - now), 1)
                if self.quota_until else 0.0,
            }


class _GuardedClient:
    """Wraps the real Upstash client so every REST call (direct, or inside a
    pipeline's `.exec()`) updates the shared circuit breaker above, without
    changing any call site below. Non-callable attributes and anything that
    is not a real network call (building a pipeline object, queuing a
    command onto it) pass straight through; only calling a method actually
    talks to Upstash, which is exactly what should flip the breaker."""

    __slots__ = ("_inner", "_circuit", "_clock")

    def __init__(self, inner: Any, circuit: _Circuit, clock: Callable[[], float]) -> None:
        self._inner = inner
        self._circuit = circuit
        self._clock = clock

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def guarded(*args: Any, **kwargs: Any) -> Any:
            try:
                result = attr(*args, **kwargs)
            except Exception as exc:
                self._circuit.record_failure(exc, self._clock)
                raise
            self._circuit.record_success()
            if name == "pipeline":
                return _GuardedClient(result, self._circuit, self._clock)
            return result

        return guarded


@dataclass
class Message:
    role: Role
    content: str
    timestamp: float

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @staticmethod
    def from_json(raw: str) -> "Message | None":
        try:
            data = json.loads(raw)
            return Message(
                role=data["role"],
                content=data["content"],
                timestamp=float(data.get("timestamp", 0.0)),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            log.warning("discarded malformed history entry")
            return None


class RedisMemory:
    """Thin, failure-tolerant wrapper over the Upstash REST client."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._client: Any | None = None
        self._available: bool | None = None
        self._circuit = _Circuit()
        self._clock = clock

    # ── connection ────────────────────────────────────────────────────
    @property
    def configured(self) -> bool:
        return settings.redis.configured

    def circuit_state(self) -> dict[str, Any]:
        """For /health and tests: the breaker's current state, no secrets."""
        return self._circuit.snapshot(self._clock)

    def _connect(self) -> Any | None:
        if not self.configured:
            self._available = False
            return None
        if not self._circuit.allow(self._clock):
            # Open (or cooling down after a quota error): skip the attempt
            # entirely, exactly as if Redis were not configured. Every
            # method below already handles a None client safely.
            return None
        if self._client is not None:
            return self._client
        try:
            from upstash_redis import Redis

            real = Redis(
                url=settings.redis.url,
                token=settings.redis.token,
            )
            try:
                import httpx

                real._http._client.timeout = httpx.Timeout(
                    _READ_TIMEOUT_SECONDS, connect=_CONNECT_TIMEOUT_SECONDS)
            except Exception:  # noqa: BLE001 — best-effort; an unbounded timeout is worse, not fatal
                log.warning("could not set an explicit Upstash HTTP timeout")
            self._client = _GuardedClient(real, self._circuit, self._clock)
            return self._client
        except Exception as exc:
            log.exception("upstash client construction failed")
            self._available = False
            self._circuit.record_failure(exc, self._clock)
            return None

    def ping(self) -> tuple[bool, str]:
        """Round-trips a real write+read. Used by scripts/test_connections.py."""
        if not self.configured:
            return False, "UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN are not set"
        client = self._connect()
        if client is None:
            state = self.circuit_state()
            if state["state"] == "open_quota":
                return False, (f"circuit open: monthly quota exceeded, "
                               f"retrying in {state['quota_cooldown_remaining_s']:.0f}s")
            if state["state"] == "open":
                return False, f"circuit open after {state['failures']} consecutive failures, retrying shortly"
            return False, "could not construct the Upstash client"
        probe_key = "tredev:ai-core:healthcheck"
        try:
            client.set(probe_key, str(time.time()), ex=60)
            value = client.get(probe_key)
            if value is None:
                return False, "write succeeded but read returned nothing"
            self._available = True
            return True, "read/write round-trip OK"
        except Exception as exc:  # noqa: BLE001 — surface the provider's message
            self._available = False
            return False, f"{type(exc).__name__}: {exc}"

    # ── keys ──────────────────────────────────────────────────────────
    @staticmethod
    def _messages_key(session_id: str) -> str:
        return f"chat:{session_id}:messages"

    @staticmethod
    def _state_key(session_id: str) -> str:
        return f"chat:{session_id}:state"

    @staticmethod
    def _chart_key(user_id: str) -> str:
        return f"chart:{user_id}"

    # ── chart facts cache ─────────────────────────────────────────────
    # Keyed by user, not session: a chart belongs to a person and does not
    # change between their sessions. Caching it is what lets an API client
    # send only {user_id, question} instead of re-uploading the whole chart
    # on every turn. The cache stores the compact `to_facts()` view, never a
    # full backend payload, so a stale entry can only ever be missing data —
    # never carry invented data.
    @traced("redis.get_chart_facts")
    def get_chart_facts(self, user_id: str) -> dict[str, Any] | None:
        client = self._connect()
        if client is None:
            return None
        try:
            raw = client.get(self._chart_key(user_id))
        except Exception:
            log.exception("get_chart_facts failed", extra={"user_id": user_id})
            return None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            log.warning("discarded malformed chart cache entry", extra={"user_id": user_id})
            return None

    @traced("redis.save_chart_facts")
    def save_chart_facts(self, user_id: str, facts: dict[str, Any], ttl_seconds: int | None = None) -> bool:
        client = self._connect()
        if client is None or not facts:
            return False
        try:
            client.set(
                self._chart_key(user_id),
                json.dumps(facts, ensure_ascii=False),
                ex=ttl_seconds or settings.redis.chart_ttl_seconds,
            )
            return True
        except Exception:
            log.exception("save_chart_facts failed", extra={"user_id": user_id})
            return False

    def clear_chart_facts(self, user_id: str) -> bool:
        client = self._connect()
        if client is None:
            return False
        try:
            client.delete(self._chart_key(user_id))
            return True
        except Exception:
            log.exception("clear_chart_facts failed", extra={"user_id": user_id})
            return False

    # ── rate limiting ─────────────────────────────────────────────────
    @traced("redis.check_rate_limit")
    def check_rate_limit(self, identifier: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Fixed-window counter. Returns (allowed, remaining).

        Fails *open*: if Redis is unreachable the request is allowed through.
        A memory outage taking the chatbot down would be a worse failure than
        briefly un-enforced quotas, and nothing here guards a paid resource
        that an attacker could reach without an LLM key anyway.
        """
        client = self._connect()
        if client is None:
            return True, limit
        key = f"ratelimit:{identifier}:{int(time.time()) // window_seconds}"
        try:
            count = int(client.incr(key) or 1)
            if count == 1:
                client.expire(key, window_seconds)
            return count <= limit, max(0, limit - count)
        except Exception:
            log.exception("check_rate_limit failed", extra={"identifier": identifier})
            return True, limit

    # ── conversation history ──────────────────────────────────────────
    @traced("redis.save_message")
    def save_message(self, session_id: str, role: Role, content: str) -> bool:
        client = self._connect()
        if client is None:
            return False
        key = self._messages_key(session_id)
        message = Message(role=role, content=content, timestamp=time.time())
        try:
            client.rpush(key, message.to_json())
            # Keep only the newest N entries so a long session cannot grow
            # without bound.
            client.ltrim(key, -settings.redis.max_messages, -1)
            client.expire(key, settings.redis.ttl_seconds)
            return True
        except Exception:
            log.exception("save_message failed", extra={"session_id": session_id})
            return False

    @traced("redis.get_history")
    def get_history(self, session_id: str, limit: int | None = None) -> list[Message]:
        """Most recent `limit` messages, oldest first. Empty list on failure."""
        client = self._connect()
        if client is None:
            return []
        window = settings.redis.window if limit is None else limit
        if window <= 0:
            return []
        try:
            raw_entries = client.lrange(self._messages_key(session_id), -window, -1) or []
        except Exception:
            log.exception("get_history failed", extra={"session_id": session_id})
            return []
        parsed = (Message.from_json(entry) for entry in raw_entries)
        return [m for m in parsed if m is not None]

    def count_messages(self, session_id: str) -> int:
        client = self._connect()
        if client is None:
            return 0
        try:
            return int(client.llen(self._messages_key(session_id)) or 0)
        except Exception:
            log.exception("count_messages failed", extra={"session_id": session_id})
            return 0

    def clear_session(self, session_id: str) -> bool:
        client = self._connect()
        if client is None:
            return False
        try:
            client.delete(self._messages_key(session_id), self._state_key(session_id))
            return True
        except Exception:
            log.exception("clear_session failed", extra={"session_id": session_id})
            return False

    # ── request ownership (for /feedback) ─────────────────────────────
    def set_request_owner(self, request_id: str, owner_key: str, ttl_seconds: int = 7 * 86_400) -> bool:
        client = self._connect()
        if client is None:
            return False
        try:
            client.set(f"request_owner:{request_id}", owner_key, ex=ttl_seconds)
            return True
        except Exception:  # noqa: BLE001 — ownership is best-effort bookkeeping
            log.warning("set_request_owner failed")
            return False

    def get_request_owner(self, request_id: str) -> str | None:
        client = self._connect()
        if client is None:
            return None
        try:
            value = client.get(f"request_owner:{request_id}")
            return value.decode() if isinstance(value, bytes) else value
        except Exception:  # noqa: BLE001
            return None

    # ── batched turn I/O ──────────────────────────────────────────────
    # Upstash is HTTP-per-command, so the per-call methods above cost one
    # network round trip each. A turn needs 3 reads at the start and up to 8
    # writes at the end; these pipeline each group into ONE request.
    # Same keys and encodings as the per-call methods; any failure falls back
    # to them, so behaviour is identical with REDIS_PIPELINE=false.
    def _pipeline(self) -> Any | None:
        client = self._connect()
        if client is None or not settings.flags.redis_pipeline or not hasattr(client, "pipeline"):
            return None
        try:
            return client.pipeline()
        except Exception:  # noqa: BLE001
            return None

    @traced("redis.load_turn")
    def load_turn(self, session_id: str, user_id: str, *, want_chart: bool = True,
                  ) -> tuple[list[Message], dict[str, Any], dict[str, Any] | None] | None:
        """(history, session_state, cached chart facts) in one round trip, or
        None when pipelining is unavailable — the caller then uses the
        per-call methods and their existing error reporting."""
        pipe = self._pipeline()
        window = settings.redis.window
        if pipe is not None and window > 0:
            try:
                pipe.lrange(self._messages_key(session_id), -window, -1)
                pipe.hgetall(self._state_key(session_id))
                if want_chart:
                    pipe.get(self._chart_key(user_id))
                results = pipe.exec()
                raw_history = results[0] or []
                raw_state = results[1] or {}
                if isinstance(raw_state, list):  # some clients return a flat [k, v, ...]
                    raw_state = dict(zip(raw_state[::2], raw_state[1::2]))
                history = [m for m in (Message.from_json(e) for e in raw_history) if m is not None]
                state: dict[str, Any] = {}
                for key, value in raw_state.items():
                    try:
                        state[key] = json.loads(value)
                    except (json.JSONDecodeError, TypeError):
                        state[key] = value
                chart = None
                if want_chart and results[2]:
                    try:
                        chart = json.loads(results[2])
                    except (json.JSONDecodeError, TypeError):
                        chart = None
                return history, state, chart
            except Exception:  # noqa: BLE001 — fall back to the per-call path
                log.warning("pipelined load failed; falling back", extra={"session_id": session_id})
        return None

    @traced("redis.save_turn")
    def save_turn(self, session_id: str, user_text: str, assistant_text: str,
                  state: dict[str, Any]) -> bool:
        """Both messages plus session state in one round trip."""
        pipe = self._pipeline()
        if pipe is not None:
            try:
                key = self._messages_key(session_id)
                now = time.time()
                pipe.rpush(key, Message(role="user", content=user_text, timestamp=now).to_json())
                pipe.rpush(key, Message(role="assistant", content=assistant_text, timestamp=now).to_json())
                pipe.ltrim(key, -settings.redis.max_messages, -1)
                pipe.expire(key, settings.redis.ttl_seconds)
                if state:
                    skey = self._state_key(session_id)
                    pipe.hset(skey, values={k: json.dumps(v, ensure_ascii=False) for k, v in state.items()})
                    pipe.expire(skey, settings.redis.ttl_seconds)
                pipe.exec()
                return True
            except Exception:  # noqa: BLE001
                log.warning("pipelined save failed; falling back", extra={"session_id": session_id})
        ok = self.save_message(session_id, "user", user_text)
        ok = self.save_message(session_id, "assistant", assistant_text) and ok
        return self.save_session_state(session_id, state) and ok

    # ── session state ─────────────────────────────────────────────────
    @traced("redis.save_session_state")
    def save_session_state(self, session_id: str, state: dict[str, Any]) -> bool:
        """Merge-writes arbitrary JSON-serialisable session facts.

        Used for things the assistant learned and should not re-ask — e.g.
        `{"occupation": "software developer", "last_intent": "career"}`.
        """
        client = self._connect()
        if client is None or not state:
            return False
        key = self._state_key(session_id)
        try:
            client.hset(
                key,
                values={k: json.dumps(v, ensure_ascii=False) for k, v in state.items()},
            )
            client.expire(key, settings.redis.ttl_seconds)
            return True
        except Exception:
            log.exception("save_session_state failed", extra={"session_id": session_id})
            return False

    @traced("redis.get_session_state")
    def get_session_state(self, session_id: str) -> dict[str, Any]:
        client = self._connect()
        if client is None:
            return {}
        try:
            raw = client.hgetall(self._state_key(session_id)) or {}
        except Exception:
            log.exception("get_session_state failed", extra={"session_id": session_id})
            return {}
        state: dict[str, Any] = {}
        for key, value in raw.items():
            try:
                state[key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                state[key] = value
        return state


memory = RedisMemory()

__all__ = ["RedisMemory", "Message", "memory"]
