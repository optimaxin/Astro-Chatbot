"""Where personal data may be sent: the fail-closed gate in front of every external model call.

A birth chart is personal data: the date, time and place of birth identify a person, and a chart (lagna degree, Moon
position, dasha dates) lets a reader reconstruct most of them. NVIDIA's free endpoints (build.nvidia.com / the API
Catalog) are governed by NVIDIA's trial terms (read in full, 2026-11-29): no production use (s.2), no personal data
(s.2.6a) and NVIDIA may use submitted content to improve its models (s.3.3). So two rules, enforced in code:

  1. In PRODUCTION nothing is sent to a trial endpoint, whatever the traffic source or the key. This is not configurable.
  2. In PRODUCTION nothing is sent to any other external provider until the operator has attested, with
     PERSONAL_DATA_PROVIDER_APPROVED=true, that the provider's data-processing terms (no training on inputs, bounded
     retention, a signed DPA, an acceptable region) have been reviewed and accepted. The attestation is the human decision;
     this module only makes the absence of one visible and fail-closed.

Outside production (development, staging) calls are allowed so the team can build against the beta provider with
synthetic or its own data; the minimisation below still applies, and a warning is logged once per process.

`deployment_env` comes from AI_CORE_ENV; when that is unset, well-known hosting platforms (Render, Cloud Run, Heroku,
Fly, Railway, Vercel, AWS) imply production, so forgetting the variable on a deployed service fails closed.

Pure functions over (settings, provider, base_url): no network, no secrets read, nothing logged but a class name.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger("aicore.data_policy")

# NVIDIA's free hosted catalogue. Self-hosted NIM or a paid enterprise endpoint has a different host and is "external".
TRIAL_HOSTS = ("integrate.api.nvidia.com", "ai.api.nvidia.com", "build.nvidia.com")

CLASS_TRIAL = "trial"
CLASS_EXTERNAL = "external"
CLASS_LOCAL = "local"

_warned: set[str] = set()


def provider_class(base_url: str) -> str:
    host = (urlparse(base_url or "").hostname or "").lower()
    if host in TRIAL_HOSTS or any(host.endswith("." + h) for h in TRIAL_HOSTS):
        return CLASS_TRIAL
    if host in ("localhost", "127.0.0.1", "::1"):
        return CLASS_LOCAL            # a model served on this machine: nothing leaves it
    return CLASS_EXTERNAL


def blocked_reason(settings: Any, provider: str, base_url: str) -> str | None:
    """Why a request must NOT be sent to this provider right now, or None when it may be."""
    klass = provider_class(base_url)
    if klass == CLASS_LOCAL:
        return None
    env = getattr(settings, "deployment_env", "development")
    if env != "production":
        if klass == CLASS_TRIAL and "trial" not in _warned:
            _warned.add("trial")
            log.warning("a trial endpoint is in use outside production: it may only see synthetic or your own data "
                        "(NVIDIA trial terms forbid personal data and production use)")
        return None
    if klass == CLASS_TRIAL:
        return (f"provider '{provider}' is a free trial endpoint: its terms forbid production use and personal data, "
                "so real-user traffic is disabled. Configure an approved provider (docs/nvidia-provider.md).")
    if not getattr(settings, "personal_data_provider_approved", False):
        return (f"provider '{provider}' has not been approved for personal data. Review its data-processing terms, then "
                "set PERSONAL_DATA_PROVIDER_APPROVED=true.")
    return None


def describe(settings: Any, provider: str, base_url: str) -> dict[str, Any]:
    """For /health and the configuration check: classes and decisions only, never a URL, host or key."""
    reason = blocked_reason(settings, provider, base_url)
    return {"deployment_env": getattr(settings, "deployment_env", "development"), "provider": provider,
            "provider_class": provider_class(base_url),
            "approved_for_personal_data": bool(getattr(settings, "personal_data_provider_approved", False)),
            "real_user_traffic": "blocked" if reason else "allowed", "reason": reason}


__all__ = ["blocked_reason", "describe", "provider_class", "TRIAL_HOSTS", "CLASS_TRIAL", "CLASS_EXTERNAL", "CLASS_LOCAL"]
