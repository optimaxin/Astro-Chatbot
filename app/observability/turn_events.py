"""Minimal structured-event log for one turn's request lifecycle.

Zero cost, zero new infrastructure: one `log.info` call per event, read the
same way every other log line in this service already is. Not a replacement
for the usage ledger — this exists for the gap the ledger has (an open
circuit, or a failure before any model call would have written a row), so a
future outage leaves a trace even when nothing reaches `ai_usage`.

Every event is one line: {"event": ..., "request_id": ..., ...fields}.
Fields are an explicit allowlist — nothing else is ever accepted, so a call
site cannot accidentally leak a key, a header, a birth detail or message text
by passing it in.
"""
from __future__ import annotations

from typing import Any

from app.logging_setup import get_logger

log = get_logger("turn_events")

# Every event name this module will emit. A typo in a call site raises
# immediately instead of silently emitting an unrecognised event.
EVENTS = frozenset({
    "request_received",
    "classifier_started", "classifier_failed",
    "primary_started", "primary_failed", "primary_succeeded",
    "primary_circuit_open",
    "fallback_started", "fallback_failed", "fallback_succeeded",
    "fallback_circuit_open",
    "response_returned",
    "request_failed",
})

# The only fields a call site may attach. No free-form kwargs: this is what
# keeps a birth detail or a message string from ever reaching this log by
# accident at a future call site.
_ALLOWED_FIELDS = frozenset({
    "model", "provider", "stage", "error_category", "http_status",
    "elapsed_ms", "fallback_used", "attempt",
})


def record(event: str, *, request_id: str, **fields: Any) -> None:
    if event not in EVENTS:
        raise ValueError(f"unknown turn event: {event!r}")
    unknown = set(fields) - _ALLOWED_FIELDS
    if unknown:
        raise ValueError(f"turn event {event!r} got disallowed field(s): {sorted(unknown)}")
    log.info("turn_event", extra={"event": event, "request_id": request_id, **fields})


__all__ = ["record", "EVENTS"]
