"""M4: conversation memory isolated by authenticated user AND persona.

Why this exists. The legacy memory path keys a conversation by `chat:{identity}|{session_id}:...` (see
`app.api.auth.scoped_session`). That isolates users from each other, but it has no persona in it, it joins untrusted
text with a `|` delimiter, the session id is whatever the client sends, and in `AUTH_MODE=off` the key is the bare
client string. None of that is changed here: the legacy Astrology contract is pinned by tests and stays as it is.
The four personas of the multi-persona product use THIS module instead, in a separate key space.

Design
------
* **Server-issued, signed session tokens.** A session is created by the server (`start_session`). Its token is
  `p1.<nonce>.<mac>` where `mac = HMAC(key, user_hash | persona | nonce)`. The client never chooses an id: a guessed,
  edited, replayed-for-another-persona or replayed-by-another-user token fails verification BEFORE any Redis access.
* **Collision-safe namespace.** `pmem:v1:{user_hash}:{persona}:{nonce}:{artifact}` where every component has a fixed
  alphabet that cannot contain `:` (a SHA-256 hex prefix, a catalogue persona id, URL-safe base64), so no input can
  forge or shift a component. The raw user id never appears in a key or a log line.
* **Every artifact under one boundary.** History, session state, summary and metadata all live under the same
  namespace, are written with the same TTL, and are deleted together.
* **Ownership is checked on every operation**, not once per session: persona resolved server-side with the M1
  resolver, token verified against (user, persona), and (when Redis is reachable) the stored metadata must name the
  same user and persona. Every failure is the same `MemoryAccessDenied`: callers (and therefore clients) cannot tell a
  forged token from another user's session or an expired one.
* **Persona switch = new session.** There is no API that copies, merges or summarises across sessions, and a token
  issued for one persona is rejected for any other.
* **Disjoint from legacy.** New keys start with `pmem:`, legacy keys with `chat:`; no legacy session id, however
  chosen, can name a new key, and this module never builds a `chat:` key.

Failure behaviour is the legacy one where it is safe (an unreachable Redis means reads return nothing and writes
report False) and strict where it is not (an unverifiable token never reaches Redis, and there is never a fallback to
another user's, another persona's or a global key).

M5 hardening (the live wiring in `app.persona.graph` made these necessary):
* **Stable signing secret.** Tokens are signed with `CHAT_SESSION_SECRET` (at least `MIN_SECRET_CHARS` characters). The
  per-process random key exists only for local development; outside development the store refuses to sign or verify
  (`MemoryNotConfigured`) rather than issue tokens that the next worker or restart would reject.
* **Bounded state.** `save_state` caps the field count, the key length and the total serialised size of the MERGED
  state (what is stored plus what is being added), so repeated small writes cannot grow it without limit.
* **One turn in flight per session.** `begin_turn` takes a short-lived lease (`SET NX EX`); a second concurrent turn
  in the same session is refused instead of racing the first one's history read. See "Concurrent turns" below.

Concurrent turns: a turn reads history, generates (seconds), then appends the user/assistant pair with ONE multi-value
RPUSH. Two turns of the same session therefore cannot split a pair, and with the lease they cannot overlap at all: the
second caller gets `None` from `begin_turn` and is told to retry. Different sessions (other users, other personas) never
share a lease key. If Redis is unreachable no lease can be taken and the turn proceeds unpersisted (nothing to race).
A lease that is never released (a crashed worker) expires on its own after `TURN_LEASE_SECONDS`.

Not here: vector or RAG namespaces (M6), any HTTP endpoint (the endpoint lives in `app.api.v1`), any flag.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any

from app.config.settings import settings
from app.logging_setup import get_logger
from app.memory.redis_memory import Message, memory as _redis
from app.persona.catalog import CATALOG, PersonaCatalog
from app.persona.resolver import resolve_persona

log = get_logger("persona.memory")

NAMESPACE_VERSION = "v1"
TOKEN_VERSION = "p1"
_NONCE_BYTES = 16                       # 128-bit server-generated session nonce
_MAC_CHARS = 22                         # 128 bits of HMAC, URL-safe base64, unpadded
_TOKEN_RE = re.compile(rf"^{TOKEN_VERSION}\.([A-Za-z0-9_-]{{22}})\.([A-Za-z0-9_-]{{{_MAC_CHARS}}})$")
_PERSONA_RE = re.compile(r"^[a-z_]{1,32}$")
MAX_SUMMARY_CHARS = 8_000
MAX_CONTENT_CHARS = 50_000
MIN_SECRET_CHARS = 32
MAX_STATE_FIELDS = 32
MAX_STATE_KEY_CHARS = 64
MAX_STATE_BYTES = 16_384                # serialised size of the whole merged state
TURN_LEASE_SECONDS = 150                # longer than the LLM deadline (120 s by default); expires if never released
_STATE_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_ROLES = ("user", "assistant")
_ephemeral_secret = secrets.token_bytes(32)


class MemoryNotConfigured(RuntimeError):
    """No stable shared signing secret outside development. This is a deployment problem, not a client problem: the
    caller must answer 503 and never fall back to a process-local key (tokens would break across workers)."""


class MemoryAccessDenied(Exception):
    """The one failure for every session problem: malformed, forged, wrong user, wrong persona, expired, or not an
    authenticated owner. The message is constant and `reason` is for server logs only; never put it in a response."""

    def __init__(self, reason: str = "denied") -> None:
        super().__init__("session not found")
        self.reason = reason


@dataclass(frozen=True)
class TurnLease:
    """Proof that this caller holds the one in-flight turn of a session. `held` is False when Redis is unreachable
    (nothing to protect); `lock_key` and `value` are internal."""

    lock_key: str | None
    value: str
    held: bool


@dataclass(frozen=True)
class PersonaSession:
    persona_id: str                  # canonical (a lens id has already been resolved to "astrology")
    session_token: str               # opaque to the client; the only handle it ever holds
    persisted: bool = True           # False if the session record could not be written (Redis down)


# ---------------------------------------------------------------------------------------------------------------------
# keys and tokens (pure)

def _secret() -> bytes:
    """The shared signing key. A process-local random key is accepted ONLY in development, where there is one process;
    anywhere else it would sign tokens the next worker rejects, so the store refuses instead of degrading."""
    configured = settings.auth.session_secret
    if len(configured) >= MIN_SECRET_CHARS:
        return configured.encode()
    if settings.deployment_env == "development":
        return _ephemeral_secret
    raise MemoryNotConfigured("CHAT_SESSION_SECRET (>= 32 characters, identical on every worker) is required")


def _mac_key() -> bytes:
    # Domain-separated from the anonymous-session signer that shares CHAT_SESSION_SECRET.
    return hmac.new(_secret(), b"tredev:persona-memory:" + NAMESPACE_VERSION.encode(), hashlib.sha256).digest()


def user_hash(owner_key: str) -> str:
    """Stable, non-reversible handle for an owner. A fixed-width hex string: it cannot contain a delimiter."""
    return hashlib.sha256(owner_key.encode("utf-8")).hexdigest()[:32]


def _sign(owner_hash: str, persona_id: str, nonce: str) -> str:
    digest = hmac.new(_mac_key(), f"{owner_hash}|{persona_id}|{nonce}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")[:_MAC_CHARS]


def make_token(owner_hash: str, persona_id: str) -> tuple[str, str]:
    nonce = base64.urlsafe_b64encode(secrets.token_bytes(_NONCE_BYTES)).decode().rstrip("=")
    return f"{TOKEN_VERSION}.{nonce}.{_sign(owner_hash, persona_id, nonce)}", nonce


def namespace(owner_hash: str, persona_id: str, nonce: str) -> str:
    return f"pmem:{NAMESPACE_VERSION}:{owner_hash}:{persona_id}:{nonce}"


def _fingerprint(ns: str) -> str:
    """What may appear in a log line instead of any identifier."""
    return hashlib.sha256(ns.encode()).hexdigest()[:10]


@dataclass(frozen=True)
class _Scope:
    ns: str
    persona_id: str
    owner_hash: str

    def key(self, artifact: str) -> str:
        return f"{self.ns}:{artifact}"

    @property
    def lock_key(self) -> str:
        return self.key("lock")

    @property
    def keys(self) -> tuple[str, str, str, str]:
        return tuple(self.key(a) for a in ("messages", "state", "summary", "meta"))  # type: ignore[return-value]


# ---------------------------------------------------------------------------------------------------------------------
# the store

class PersonaMemory:
    """Isolated per-(user, persona, session) memory. All methods authorise first and never raise on a Redis failure."""

    def __init__(self, redis_memory: Any = None, *, catalog: PersonaCatalog | None = None, flags: Any = None) -> None:
        self._redis = redis_memory or _redis
        self._catalog = catalog or CATALOG
        self._flags = flags

    # -- authorisation --------------------------------------------------------------------------------------------
    def _owner_hash(self, owner: object) -> str:
        key = getattr(owner, "key", None)
        kind = getattr(owner, "kind", None)
        # Only a server-verified signed-in user, or (M7.1) a server-signed Playground tester identity, owns persona
        # memory: not an anonymous visitor, not the legacy body-supplied identity of AUTH_MODE=off, and not a bare
        # string. A `kind == "tester"` Identity can only be produced by `app.api.tester_auth.resolve_tester_identity`,
        # which itself refuses to run unless PLAYGROUND_TESTER_AUTH_ENABLED is on and the caller presented a valid,
        # unexpired, correctly-audienced signed token — so trusting `kind` here is no different from already trusting
        # it for "user" (itself set only after `resolve_identity` verifies a real bearer token).
        prefix = {"user": "user:", "tester": "tester:"}.get(kind)
        if prefix is None or not isinstance(key, str) or not key.startswith(prefix) \
                or len(key) <= len(prefix) or len(key) > 512:
            raise MemoryAccessDenied("not_authenticated_owner")
        return user_hash(key)

    def _persona(self, persona_id: object) -> str:
        # PersonaNotFound / PersonaDisabled propagate on purpose: they say nothing about any session.
        return resolve_persona(persona_id, flags=self._flags, catalog=self._catalog).persona_id

    def _authorise(self, owner: object, persona_id: object, token: object, *, require_live: bool = True) -> _Scope:
        owner_hash = self._owner_hash(owner)
        persona = self._persona(persona_id)
        if not isinstance(token, str) or len(token) > 80:
            raise MemoryAccessDenied("malformed_token")
        match = _TOKEN_RE.fullmatch(token)
        if match is None:
            raise MemoryAccessDenied("malformed_token")
        nonce, mac = match.groups()
        if not hmac.compare_digest(mac, _sign(owner_hash, persona, nonce)):
            raise MemoryAccessDenied("bad_signature")       # wrong user, wrong persona, or forged: indistinguishable
        scope = _Scope(namespace(owner_hash, persona, nonce), persona, owner_hash)
        if require_live:
            self._require_live(scope)
        return scope

    def _require_live(self, scope: _Scope) -> None:
        """When Redis is reachable the session record must exist and name this user and persona. With Redis
        unreachable there is nothing to read or write, so the signature alone decides and the operation degrades."""
        client = self._redis._connect()
        if client is None:
            return
        try:
            meta = client.hgetall(scope.key("meta")) or {}
        except Exception:
            log.warning("persona memory: session lookup failed", extra={"scope": _fingerprint(scope.ns)})
            return                                           # an outage is not a denial; the operation degrades
        if not meta:
            raise MemoryAccessDenied("expired_or_unknown")
        if meta.get("o") != scope.owner_hash or meta.get("p") != scope.persona_id:
            raise MemoryAccessDenied("binding_mismatch")

    # -- lifecycle ------------------------------------------------------------------------------------------------
    def start_session(self, owner: object, persona_id: object) -> PersonaSession:
        """A new, empty conversation for this user and persona. Always fresh: nothing is copied from another session."""
        owner_hash = self._owner_hash(owner)
        persona = self._persona(persona_id)
        token, nonce = make_token(owner_hash, persona)
        scope = _Scope(namespace(owner_hash, persona, nonce), persona, owner_hash)
        persisted = False
        client = self._redis._connect()
        if client is not None:
            try:
                client.hset(scope.key("meta"), values={"o": owner_hash, "p": persona, "t": str(int(time.time()))})
                client.expire(scope.key("meta"), self._ttl(persona))
                persisted = True
            except Exception:
                log.warning("persona memory: could not persist session", extra={"scope": _fingerprint(scope.ns)})
        log.info("persona memory: session started", extra={"persona": persona, "scope": _fingerprint(scope.ns)})
        return PersonaSession(persona, token, persisted)

    def delete_session(self, owner: object, persona_id: object, token: object) -> bool:
        """Remove every artifact of the session. Ownership is verified first; a mismatch deletes nothing."""
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        if client is None:
            return False
        try:
            client.delete(*scope.keys, scope.lock_key)
            return True
        except Exception:
            log.warning("persona memory: delete failed", extra={"scope": _fingerprint(scope.ns)})
            return False

    # -- history --------------------------------------------------------------------------------------------------
    def append_turn(self, owner: object, persona_id: object, token: object, user_text: str,
                    assistant_text: str) -> bool:
        scope = self._authorise(owner, persona_id, token)
        if not (isinstance(user_text, str) and isinstance(assistant_text, str)) \
                or max(len(user_text), len(assistant_text)) > MAX_CONTENT_CHARS:
            return False
        client = self._redis._connect()
        if client is None:
            return False
        now = time.time()
        try:
            # One RPUSH with both values: the pair is appended atomically, so concurrent turns in one session can
            # interleave turn-by-turn but never split a user message from its reply.
            client.rpush(scope.key("messages"), Message("user", user_text, now).to_json(),
                         Message("assistant", assistant_text, now).to_json())
            client.ltrim(scope.key("messages"), -settings.redis.max_messages, -1)
            self._refresh(client, scope)
            return True
        except Exception:
            log.warning("persona memory: append failed", extra={"scope": _fingerprint(scope.ns)})
            return False

    def get_history(self, owner: object, persona_id: object, token: object, limit: int | None = None) -> list[Message]:
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        window = settings.redis.window if limit is None else limit
        if client is None or not isinstance(window, int) or window <= 0:
            return []
        try:
            raw = client.lrange(scope.key("messages"), -window, -1) or []
        except Exception:
            log.warning("persona memory: history read failed", extra={"scope": _fingerprint(scope.ns)})
            return []
        return [m for m in (Message.from_json(e) for e in raw) if m is not None]

    # -- state and summary ----------------------------------------------------------------------------------------
    def save_state(self, owner: object, persona_id: object, token: object, state: dict[str, Any]) -> bool:
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        if client is None or not isinstance(state, dict) or not state:
            return False
        try:
            if not all(isinstance(k, str) and _STATE_KEY_RE.fullmatch(k) for k in state):
                return False
            values = {k: json.dumps(v, ensure_ascii=False) for k, v in state.items()}
            # Limits apply to the MERGED state: what is already stored plus what is being added.
            merged = {**(client.hgetall(scope.key("state")) or {}), **values}
            if len(merged) > MAX_STATE_FIELDS or sum(len(k) + len(v) for k, v in merged.items()) > MAX_STATE_BYTES:
                log.warning("persona memory: state rejected (limits)", extra={"scope": _fingerprint(scope.ns)})
                return False
            client.hset(scope.key("state"), values=values)
            self._refresh(client, scope)
            return True
        except Exception:
            log.warning("persona memory: state write failed", extra={"scope": _fingerprint(scope.ns)})
            return False

    def get_state(self, owner: object, persona_id: object, token: object) -> dict[str, Any]:
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        if client is None:
            return {}
        try:
            raw = client.hgetall(scope.key("state")) or {}
        except Exception:
            return {}
        out: dict[str, Any] = {}
        for k, v in raw.items():
            try:
                out[k] = json.loads(v)
            except (json.JSONDecodeError, TypeError):
                out[k] = v
        return out

    def save_summary(self, owner: object, persona_id: object, token: object, summary: str) -> bool:
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        if client is None or not isinstance(summary, str) or len(summary) > MAX_SUMMARY_CHARS:
            return False
        try:
            client.set(scope.key("summary"), summary, ex=self._ttl(scope.persona_id))
            self._refresh(client, scope)
            return True
        except Exception:
            log.warning("persona memory: summary write failed", extra={"scope": _fingerprint(scope.ns)})
            return False

    def get_summary(self, owner: object, persona_id: object, token: object) -> str | None:
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        if client is None:
            return None
        try:
            value = client.get(scope.key("summary"))
        except Exception:
            return None
        return value.decode() if isinstance(value, bytes) else value

    # -- turn lease -----------------------------------------------------------------------------------------------
    def is_available(self) -> bool:
        """Whether Redis is reachable right now (the circuit may be open). Used by callers that must not run without
        durable memory (the strict-tier persona), never as an authorisation check."""
        return self._redis._connect() is not None

    def begin_turn(self, owner: object, persona_id: object, token: object) -> TurnLease | None:
        """Take the session's single in-flight-turn lease, or None when another turn holds it."""
        scope = self._authorise(owner, persona_id, token)
        client = self._redis._connect()
        value = secrets.token_urlsafe(12)
        if client is None:
            return TurnLease(None, value, False)
        try:
            if client.set(scope.lock_key, value, nx=True, ex=TURN_LEASE_SECONDS):
                return TurnLease(scope.lock_key, value, True)
            return None
        except Exception:
            log.warning("persona memory: turn lease failed", extra={"scope": _fingerprint(scope.ns)})
            return TurnLease(None, value, False)      # an outage is not a reason to refuse the user

    def end_turn(self, lease: TurnLease | None) -> None:
        """Release the lease if it is still ours. Best effort: it also expires on its own."""
        if lease is None or not lease.held or lease.lock_key is None:
            return
        client = self._redis._connect()
        if client is None:
            return
        try:
            current = client.get(lease.lock_key)
            current = current.decode() if isinstance(current, bytes) else current
            if current == lease.value:               # check-then-delete is not atomic; the TTL bounds the race
                client.delete(lease.lock_key)
        except Exception:
            log.warning("persona memory: turn lease release failed")

    # -- internals ------------------------------------------------------------------------------------------------
    def _ttl(self, persona_id: str) -> int:
        """Seconds a session of this persona lives after its last write. The process-wide `SESSION_TTL_SECONDS` for every
        persona, except that a strict-tier persona (Health: sensitive conversations) is also capped by its own
        `memory_policy.ttl_seconds`. A persona's declared TTL used to be ignored; capping only the strict tier keeps
        Love and Career exactly as they were."""
        base = settings.redis.ttl_seconds
        config = self._catalog.get(persona_id)
        if config is not None and config.safety_policy.tier == "strict":
            declared = settings.redis.health_memory_ttl_seconds if persona_id == "health" \
                else config.memory_policy.ttl_seconds
            return min(base, declared)
        return base

    def _refresh(self, client: Any, scope: _Scope) -> None:
        """Every artifact shares one TTL, refreshed together, so no artifact outlives or expires before another."""
        ttl = self._ttl(scope.persona_id)
        for key in scope.keys:
            client.expire(key, ttl)


#: Process-wide instance (uses the shared Redis client and its circuit breaker).
persona_memory = PersonaMemory()

__all__ = ["MAX_CONTENT_CHARS", "MAX_STATE_BYTES", "MAX_STATE_FIELDS", "MAX_STATE_KEY_CHARS", "MAX_SUMMARY_CHARS",
           "MIN_SECRET_CHARS", "MemoryAccessDenied", "MemoryNotConfigured", "PersonaMemory", "PersonaSession",
           "TURN_LEASE_SECONDS", "TurnLease", "namespace", "persona_memory", "user_hash"]
