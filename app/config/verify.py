"""Is the approved five-responsibility configuration actually in effect?

The five responsibilities (approved 2026-11-29): Intent, Primary, Fallback, Quality Checker, Humanizer, plus the
always-on deterministic chart validation. Each model id and mode is read from the environment (or the shipped
default), so a typo, an empty value or a stale `.env` can quietly change what runs. This module reports what really
resolved, where each value came from, and anything that turns a responsibility off or removes its independence.

Run at startup (a WARNING per problem, never a crash: a misconfigured optional role must not take the service down)
and by `python -m scripts.verify_config`. It reads settings only: no network, no secret values, no model call.
"""

from __future__ import annotations

import os
from typing import Any

from app.config.settings import settings as _settings

# role -> (generic variable, legacy variable)
_MODEL_VARS = {
    "intent": ("INTENT_MODEL", "NVIDIA_CLASSIFIER_MODEL"),
    "intent_backup": ("INTENT_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_FALLBACK_MODEL"),
    "primary": ("PRIMARY_MODEL", "NVIDIA_MODEL"),
    "fallback": ("FALLBACK_MODEL", "NVIDIA_FALLBACK_MODEL"),
    "quality_checker": ("QUALITY_MODEL", "NVIDIA_QUALITY_CHECKER_MODEL"),
    "humanizer": ("HUMANIZATION_MODEL", "NVIDIA_HUMANIZER_MODEL"),
}
_APPROVED_DEFAULTS = {
    "intent": "poolside/laguna-xs-2.1", "intent_backup": "nvidia/nemotron-3.5-bolt-e4b",
    "primary": "nvidia/nemotron-3.5-super-vl-120b-a12b", "fallback": "nvidia/nemotron-3.5-bolt-e4b",
    "quality_checker": "nvidia/nemotron-3-ultra-550b-a55b", "humanizer": "nvidia/nemotron-3.5-lightning-30b-a3b",
}
_BLOCKING_VALIDATION_MODES = ("log",)        # detect-only: a contradicted reply would still be delivered


def _source(generic: str, legacy: str) -> str:
    if os.environ.get(generic, "").strip():
        return f"env:{generic}"
    if os.environ.get(legacy, "").strip():
        return f"env:{legacy}"
    return "default"


def verify_configuration(settings: Any = None) -> dict[str, Any]:
    s = settings or _settings
    nv, flags = s.nvidia, s.flags
    models = {"intent": nv.classifier, "intent_backup": nv.classifier_fallback, "primary": nv.main,
              "fallback": nv.fallback, "quality_checker": nv.quality_checker, "humanizer": nv.humanizer}
    roles: dict[str, dict[str, Any]] = {}
    for role, model in models.items():
        generic, legacy = _MODEL_VARS[role]
        roles[role] = {"model": model or None, "source": _source(generic, legacy),
                       "is_approved_default": model == _APPROVED_DEFAULTS[role]}
    roles["quality_checker"]["mode"] = flags.quality_checker_mode
    roles["humanizer"]["mode"] = flags.humanizer_mode
    roles["intent"]["mode"] = flags.classifier_mode
    roles["validation"] = {"mode": flags.chart_validation_mode, "model": None, "source": "deterministic"}

    problems: list[str] = []
    warnings: list[str] = []
    for role in ("intent", "primary", "fallback", "quality_checker"):
        if not models[role]:
            problems.append(f"{role}: no model configured")
    if flags.quality_checker_mode == "off":
        problems.append("quality_checker: mode is OFF (QUALITY_CHECKER_MODE=off), so the responsibility is disabled")
    if flags.humanizer_mode == "off":
        problems.append("humanizer: mode is OFF (HUMANIZER_MODE=off), so the responsibility is disabled")
    if flags.humanizer_mode != "off" and not models["humanizer"]:
        warnings.append("humanizer: no HUMANIZATION_MODEL, so the primary model rewrites its own replies")
    if models["primary"] and models["quality_checker"] == models["primary"]:
        problems.append("quality_checker: same model as the primary (the checker must be independent)")
    if models["primary"] and models["fallback"] == models["primary"]:
        problems.append("fallback: same model as the primary (there is no real fallback)")
    if flags.chart_validation_mode in _BLOCKING_VALIDATION_MODES:
        problems.append(f"validation: CHART_VALIDATION_MODE={flags.chart_validation_mode} only records contradicted "
                        "replies, it does not repair them")
    distinct = {models[r] for r in ("intent", "primary", "fallback", "quality_checker", "humanizer") if models[r]}
    if len(distinct) < 5:
        warnings.append(f"the five responsibilities use {len(distinct)} distinct models (the approved set uses 5)")
    if not nv.configured:
        warnings.append("NVIDIA_API_KEY is not set: model calls will fail until it is")
    from app.kundli.chart_rules import policy_status

    policies = policy_status()
    if policies["pending_signoff"]:
        warnings.append(f"chart policies: {len(policies['pending_signoff'])} of {policies['rules']} project prediction "
                        "policies have no astrologer sign-off (app/kundli/chart_rules.py POLICY_RULES / SIGNOFFS)")
    from app.safety import data_policy

    provider = getattr(s, "llm_provider", "nvidia")
    group = getattr(s, provider, None)
    privacy = data_policy.describe(s, provider, getattr(group, "base_url", "") or "")
    if privacy["real_user_traffic"] == "blocked":
        problems.append(f"data policy: real-user traffic is BLOCKED ({privacy['reason']})")
    elif privacy["provider_class"] == data_policy.CLASS_TRIAL:
        warnings.append("data policy: a trial endpoint is in use; fine for development with synthetic or your own data, "
                        "never for real users (it is refused automatically in production)")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "roles": roles, "data_policy": privacy,
            "chart_policies": policies,
            "deterministic_validation": "always on (validate_reply runs on every turn; it has no off switch)"}


__all__ = ["verify_configuration"]
