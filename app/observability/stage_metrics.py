"""Running per-stage totals for the dashboard (intent / primary / fallback / quality / humanization).

Every finished turn adds its `stage_summary` (llm_trace.stage_summary) here. The totals are
in-process and reset on restart; the durable per-call record is the usage ledger / Token
Meter (one row per call, with role and purpose), which these totals are a live view of.
Nothing here holds a prompt, a reply, a user id or a credential.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from app.observability.llm_trace import STAGES

_lock = threading.Lock()
_FIELDS = ("calls", "input_tokens", "output_tokens", "total_tokens", "execution_ms", "api_errors", "rate_limited")


def _empty() -> dict[str, Any]:
    return {"since": time.time(), "turns": 0, "fallback_invocations": 0, "quality_checks": 0,
            "quality_failures": 0, "humanization_changes": 0, "snapshot_mismatches": 0,
            "stages": {s: {"models": {}, "turns_invoked": 0, **{f: 0 for f in _FIELDS}} for s in (*STAGES, "other")},
            "request": {f: 0 for f in _FIELDS}}


_totals = _empty()


def record(summary: dict[str, Any] | None) -> None:
    if not summary:
        return
    with _lock:
        _totals["turns"] += 1
        _totals["fallback_invocations"] += int(bool(summary.get("fallback_invoked")))
        _totals["quality_checks"] += int(bool(summary.get("quality_status")))
        _totals["quality_failures"] += int(bool(summary.get("quality_failed")))
        _totals["humanization_changes"] += int(bool(summary.get("humanization_changed")))
        _totals["snapshot_mismatches"] += int(summary.get("chart_snapshot_consistent") is False)
        for name, s in (summary.get("stages") or {}).items():
            agg = _totals["stages"].setdefault(name, {"models": {}, "turns_invoked": 0, **{f: 0 for f in _FIELDS}})
            agg["turns_invoked"] += int(bool(s.get("invoked")))
            for f in _FIELDS:
                agg[f] += int(s.get(f) or 0)
            for m in s.get("models") or []:
                agg["models"][m] = agg["models"].get(m, 0) + 1
        for f in _FIELDS:
            _totals["request"][f] += int((summary.get("request") or {}).get(f) or 0)


def snapshot() -> dict[str, Any]:
    """The totals plus the configured model of each stage."""
    from app.config.settings import settings

    n = settings.nvidia
    with _lock:
        out = {**_totals, "stages": {k: {**v, "models": dict(v["models"])} for k, v in _totals["stages"].items()},
               "request": dict(_totals["request"])}
    out["configured_models"] = {"intent": n.classifier, "intent_fallback": n.classifier_fallback or n.main,
                                "primary": n.main, "fallback": n.fallback, "quality": n.quality_checker,
                                "humanization": n.humanizer or n.main}
    out["modes"] = {"quality": settings.flags.quality_checker_mode, "humanization": settings.flags.humanizer_mode}
    return out


def reset() -> None:
    global _totals
    with _lock:
        _totals = _empty()


__all__ = ["record", "reset", "snapshot"]
