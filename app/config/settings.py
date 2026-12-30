"""Single source of truth for every environment-driven value.

Mirrors the convention already used by the Node backend's `core/config.ts`:
nothing else in the codebase reads `os.environ` directly, so every required
variable stays discoverable in one file and `.env.example` is easy to keep
in sync.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# ai-core/app/config/settings.py -> ai-core/
BASE_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BASE_DIR / "data"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"

load_dotenv(BASE_DIR / ".env")


def _str(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _stage_model(generic: str, legacy: str, default: str = "") -> str:
    """One of the five stage models. The generic name (PRIMARY_MODEL, ...) wins over the
    provider-specific legacy name (NVIDIA_MODEL, ...), so either can be set without code changes."""
    return _str(generic) or _str(legacy, default)


def _role_mode(name: str, allowed: tuple[str, ...], aliases: dict[str, str] | None = None, default: str = "off") -> str:
    """A role switch. Unset or empty = `default`. An unrecognised value (a typo) is NOT treated as "off": that
    silently disabled a responsibility (approved 2026-11-29: do not silently turn off any of the five). It falls back
    to `default` and says so in the log. Turning a role off takes the explicit value "off", which the startup
    configuration check reports."""
    raw = _str(name).lower()
    value = (aliases or {}).get(raw, raw)
    if not value:
        return default
    if value in allowed:
        return value
    import logging

    logging.getLogger("aicore.config").warning(
        "unrecognised role mode, using the default",
        extra={"variable": name, "value": raw[:20], "default": default, "allowed": list(allowed)})
    return default


def _int(name: str, default: int) -> int:
    raw = _str(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = _str(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    raw = _str(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


_PLATFORM_MARKERS = ("RENDER", "K_SERVICE", "DYNO", "FLY_APP_NAME", "RAILWAY_ENVIRONMENT", "VERCEL",
                     "AWS_EXECUTION_ENV", "WEBSITE_SITE_NAME")


def _deployment_env() -> str:
    """"production" | "staging" | "development". AI_CORE_ENV decides; when it is unset a hosting platform's own marker
    variable means production, so a deployed service that forgot the variable fails closed
    (app/safety/data_policy.py). An unrecognised value is treated as production, never as development."""
    raw = _str("AI_CORE_ENV").lower()
    if not raw:
        return "production" if any(os.environ.get(m) for m in _PLATFORM_MARKERS) else "development"
    if raw in {"dev", "development", "local", "test"}:
        return "development"
    return "staging" if raw in {"staging", "stage"} else "production"


def _parse_prices(raw: str) -> dict[str, tuple[float, float]]:
    """Parse `model=in:out,model2=in:out` into {model: (input, output)}.

    Prices are USD per 1,000,000 tokens. Malformed entries are skipped rather
    than raising — a bad price string must never take the chatbot down, it
    only degrades a cost *estimate*.
    """
    prices: dict[str, tuple[float, float]] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        model, _, pair = entry.partition("=")
        in_price, _, out_price = pair.partition(":")
        try:
            prices[model.strip()] = (float(in_price), float(out_price))
        except ValueError:
            continue
    return prices


@dataclass(frozen=True)
class OpenRouterSettings:
    api_key: str = field(repr=False, default_factory=lambda: _str("OPENROUTER_API_KEY"))
    base_url: str = field(
        default_factory=lambda: _str("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    )
    app_url: str = field(default_factory=lambda: _str("OPENROUTER_APP_URL"))
    app_title: str = field(default_factory=lambda: _str("OPENROUTER_APP_TITLE", "Tredev Astro AI"))
    timeout_seconds: float = field(default_factory=lambda: _float("LLM_TIMEOUT_SECONDS", 60.0))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class GeminiSettings:
    """Google's Gemini API, used through its OpenAI-compatible endpoint.

    Google exposes `/v1beta/openai/`, which speaks the same chat-completions
    protocol as OpenRouter. That is why this provider needs no second SDK and
    no parallel code path in `llm_factory` — only a different base URL, key
    and model naming (`gemini-2.5-flash`, not `google/gemini-2.5-flash`).

    Added as a *testing* provider while the OpenRouter balance is empty.
    OpenRouter remains the production path; `LLM_PROVIDER` chooses.
    """

    api_key: str = field(repr=False,
        # GOOGLE_API_KEY is the name Google's own tooling uses, so it is
        # accepted as an alias rather than forcing a project-specific name.
        default_factory=lambda: _str("GEMINI_API_KEY") or _str("GOOGLE_API_KEY")
    )
    base_url: str = field(
        default_factory=lambda: _str(
            "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"
        )
    )
    timeout_seconds: float = field(default_factory=lambda: _float("LLM_TIMEOUT_SECONDS", 60.0))

    # Gemini 2.5 models "think" before answering, and those hidden reasoning
    # tokens are billed against max_tokens WITHOUT appearing in the reported
    # completion_tokens. Left on, a 700-token budget produced ~28 visible
    # tokens and replies were cut off mid-sentence (finish_reason=length).
    # Nothing this service asks of the model needs chain-of-thought, so it is
    # off by default. Set to low/medium/high to re-enable.
    reasoning_effort: str = field(
        default_factory=lambda: _str("GEMINI_REASONING_EFFORT", "none").lower()
    )

    main: str = field(default_factory=lambda: _str("GEMINI_MODEL", "gemini-2.5-flash"))
    fallback: str = field(
        default_factory=lambda: _str("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash-lite")
    )
    classifier: str = field(
        default_factory=lambda: _str("GEMINI_CLASSIFIER_MODEL", "gemini-2.5-flash-lite")
    )
    # No OpenAI model is reachable on this endpoint, so the judge falls back to
    # a Gemini model rather than the gpt-4o-mini used via OpenRouter.
    evaluator: str = field(
        default_factory=lambda: _str("GEMINI_EVALUATOR_MODEL", "gemini-2.5-flash-lite")
    )

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


def _csv(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(p.strip().lower() for p in _str(name, default).split(",") if p.strip())


@dataclass(frozen=True)
class NvidiaSettings:
    """NVIDIA's hosted inference (build.nvidia.com / NIM), OpenAI-compatible.

    The primary provider for the beta phase, chosen with `LLM_PROVIDER=nvidia`.
    OpenRouter stays fully configured alongside it and is switched back to by
    changing that one variable — no code path is removed.

    Model ids carry the vendor prefix NVIDIA's catalogue uses
    (`mistralai/...`, `nvidia/...`), verified against GET /v1/models.
    """

    api_key: str = field(repr=False, default_factory=lambda: _str("NVIDIA_API_KEY"))
    base_url: str = field(
        default_factory=lambda: _str("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    )
    # 25 s: Lightning's measured p95 is ~8 s on the free tier, but single calls
    # have stalled for ~60 s. A stall now hands over to the fallback model
    # after 25 s instead of holding the user for a minute.
    timeout_seconds: float = field(
        default_factory=lambda: _float("NVIDIA_TIMEOUT_SECONDS", 25.0)
    )

    # Primary answers: Nemotron 3.5 Super-VL (approved 2026-11-29 after the five-stage benchmark,
    # docs/nvidia-provider.md). Lightning was the primary from 2026-11-12 (Mistral Large 4 took
    # 77-181 s per reply on the free tier). Image turns still go to a vision-capable model
    # (see model_router).
    #
    # The five stage models are each set by their own variable (generic name first, the
    # older NVIDIA_* name second): INTENT_MODEL, PRIMARY_MODEL, FALLBACK_MODEL,
    # QUALITY_MODEL, HUMANIZATION_MODEL (+ INTENT_FALLBACK_MODEL for the intent backup).
    main: str = field(
        default_factory=lambda: _stage_model("PRIMARY_MODEL", "NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
    )
    # Nemotron Bolt: technical fallback for the main model, image turns, and
    # the "simple" intents listed in `light_intents`.
    fallback: str = field(
        default_factory=lambda: _stage_model("FALLBACK_MODEL", "NVIDIA_FALLBACK_MODEL", "nvidia/nemotron-3.5-bolt-e4b")
    )
    classifier: str = field(
        default_factory=lambda: _stage_model("INTENT_MODEL", "NVIDIA_CLASSIFIER_MODEL", "poolside/laguna-xs-2.1")
    )
    # Backup for the intent stage (Bolt, approved 2026-11-29). Empty = the primary model.
    classifier_fallback: str = field(
        default_factory=lambda: _stage_model("INTENT_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_FALLBACK_MODEL", "nvidia/nemotron-3.5-bolt-e4b")
    )
    evaluator: str = field(
        default_factory=lambda: _str("NVIDIA_EVALUATOR_MODEL", "nvidia/nemotron-3.5-bolt-e4b")
    )
    # Never routed to by production traffic; offered to the benchmark suite.
    # Set NVIDIA_MODEL to this to make Mistral Large 4 primary again.
    benchmark: str = field(
        default_factory=lambda: _str(
            "NVIDIA_BENCHMARK_MODEL", "mistralai/mistral-large-4-1t-a52b"
        )
    )
    # Model answering the intents below instead of `main`. Empty disables the
    # light route, so every answer goes to `main`.
    light_model: str = field(
        default_factory=lambda: _str("NVIDIA_LIGHT_MODEL", "nvidia/nemotron-3.5-bolt-e4b")
    )
    # Intents (from the classifier) treated as "simple". Default is greetings
    # and thanks only: anything that reads a chart stays on the main model.
    light_intents: tuple[str, ...] = field(
        default_factory=lambda: _csv("NVIDIA_LIGHT_INTENTS", "smalltalk")
    )
    # Independent quality checker (shadow evaluator): nvidia/nemotron-3-ultra-550b-a55b, verified
    # live 2026-11-18. Advisory only: it runs in SHADOW mode by default (approved 2026-11-29; 10% sample), never
    # changing a reply. Set QUALITY_MODEL (or NVIDIA_QUALITY_CHECKER_MODEL) to change the model.
    quality_checker: str = field(
        default_factory=lambda: _stage_model("QUALITY_MODEL", "NVIDIA_QUALITY_CHECKER_MODEL",
                                             "nvidia/nemotron-3-ultra-550b-a55b"))
    # Humanizer model (Lightning, approved 2026-11-29). Empty = the main model, with the humanizer's own
    # prompt/temperature. Only used when HUMANIZER_MODE is shadow or live (live by default).
    humanizer: str = field(default_factory=lambda: _stage_model("HUMANIZATION_MODEL", "NVIDIA_HUMANIZER_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"))
    # Models that answer the MAIN turn with Nemotron reasoning on (classifier,
    # evaluator and fallback calls of the same model stay reasoning-off).
    # Empty = off everywhere (default). RC1 evidence (docs/rc1/rag-groundedness.md):
    # Bolt with reasoning scored 120/120 on the RAG suites at ~5 s per call.
    main_reasoning_models: tuple[str, ...] = field(
        default_factory=lambda: _csv("NVIDIA_MAIN_REASONING_MODELS", "")
    )
    # Extra max_tokens for those calls: reasoning tokens count against it.
    reasoning_token_budget: int = field(
        default_factory=lambda: _int("NVIDIA_REASONING_TOKEN_BUDGET", 1500)
    )

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class ReliabilitySettings:
    """Retry, backoff and circuit-breaker policy for every LLM call.

    Applied by the gateway (`llm_factory`) to whichever provider is active, so
    the SDK's own retries are turned off — two retry layers stacked would
    multiply attempts and hide them from the usage ledger.
    """

    # Extra attempts on the SAME model after a retryable failure (timeout,
    # connection reset, 429, 5xx). 2 => at most 3 tries before fallback.
    max_retries: int = field(default_factory=lambda: max(0, _int("LLM_MAX_RETRIES", 2)))
    backoff_base_seconds: float = field(default_factory=lambda: _float("LLM_BACKOFF_BASE_SECONDS", 0.5))
    backoff_max_seconds: float = field(default_factory=lambda: _float("LLM_BACKOFF_MAX_SECONDS", 8.0))
    # Wall-clock budget for one logical call: all retries plus the fallback.
    # No new attempt starts once it is spent, so a turn can never hang.
    deadline_seconds: float = field(default_factory=lambda: _float("LLM_DEADLINE_SECONDS", 120.0))
    # Consecutive technical failures that open a model's circuit, and how long
    # it stays open before one trial request is let through.
    circuit_failure_threshold: int = field(
        default_factory=lambda: max(1, _int("LLM_CIRCUIT_FAILURE_THRESHOLD", 5))
    )
    circuit_cooldown_seconds: float = field(
        default_factory=lambda: _float("LLM_CIRCUIT_COOLDOWN_SECONDS", 30.0)
    )
    # Advisory roles (quality checker, humanizer): consecutive infrastructure failures that make
    # `reliability.RoleGuard` skip the role, and for how long (a longer Retry-After wins).
    advisory_guard_threshold: int = field(default_factory=lambda: max(1, _int("ADVISORY_GUARD_THRESHOLD", 3)))
    advisory_guard_cooldown_seconds: float = field(
        default_factory=lambda: max(1.0, _float("ADVISORY_GUARD_COOLDOWN_SECONDS", 60.0)))
    # A 429 clears in seconds (the provider's limit is a sliding ~40 requests/minute window and sends no
    # Retry-After), so a rate-limited advisory role is skipped for this long instead of the full cooldown.
    advisory_guard_rate_limit_cooldown_seconds: float = field(
        default_factory=lambda: max(1.0, _float("ADVISORY_GUARD_RATE_LIMIT_COOLDOWN_SECONDS", 15.0)))
    # An OPTIONAL call (quality checker, correction, humanizer) is never retried, except once after a 429,
    # which is rejected before any token is processed. 0 turns that single retry off.
    optional_rate_limit_retry_seconds: float = field(
        default_factory=lambda: max(0.0, _float("OPTIONAL_RATE_LIMIT_RETRY_SECONDS", 1.5)))
    # Main answer only: if the primary has not answered after this many
    # seconds, also ask the fallback and take whichever answers first.
    # 0 disables hedging. See app/llm/hedging.py.
    hedge_after_seconds: float = field(default_factory=lambda: _float("LLM_HEDGE_AFTER_SECONDS", 6.0))

    # ── per-model rate-limit control (app/llm/rate_limits.py) ────────────────────────────────────
    # Request throttle per model: `model=RATE/min:BURST,model2=RATE/min`. A model with no entry is not
    # throttled. The built-in entries cover Super-VL and Bolt: the NVIDIA free tier gives each a tight,
    # UNPUBLISHED limit (no X-RateLimit headers). Super-VL's "3 calls in ~9 s returned HTTP 429" was
    # measured once; Bolt had NO throttle at all until the post-benchmark remediation review (2026-11-29)
    # found it failing 14/80 primary-role benchmark calls (17.5%: 6 real 429s plus 8 cooldown skips) with
    # nothing pacing requests before they were sent, unlike Super-VL. Both values are CONSERVATIVE
    # ESTIMATES, not documented quotas. Override with LLM_MODEL_RATE_LIMITS; unlike most variables an
    # EMPTY value is honoured and disables every throttle (only an UNSET variable gets the built-ins).
    model_rate_limits: str = field(
        default_factory=lambda: (os.environ.get(
            "LLM_MODEL_RATE_LIMITS",
            "nvidia/nemotron-3.5-super-vl-120b-a12b=15/min:2,nvidia/nemotron-3.5-bolt-e4b=15/min:2")).strip())
    # A call waits at most this long for a token; if none is available in that time it is NOT sent and the
    # gateway goes straight to the fallback model.
    throttle_max_wait_seconds: float = field(
        default_factory=lambda: max(0.0, _float("LLM_THROTTLE_MAX_WAIT_SECONDS", 1.5)))
    # A 429 is retried at most this many times on the same model (other retryable errors keep
    # LLM_MAX_RETRIES), with exponential backoff and full jitter, honouring a Retry-After header up to
    # the cap below (a longer Retry-After means no retry: the fallback answers).
    rate_limit_max_retries: int = field(default_factory=lambda: max(0, _int("LLM_RATE_LIMIT_MAX_RETRIES", 1)))
    rate_limit_backoff_base_seconds: float = field(
        default_factory=lambda: max(0.0, _float("LLM_RATE_LIMIT_BACKOFF_BASE_SECONDS", 1.0)))
    rate_limit_backoff_max_seconds: float = field(
        default_factory=lambda: max(0.0, _float("LLM_RATE_LIMIT_BACKOFF_MAX_SECONDS", 5.0)))
    # After a 429 that exhausted its retry (or carried a Retry-After too long to wait for) the model is
    # skipped for a jittered cooldown that doubles on consecutive 429s and resets on a success.
    # A base of 0 turns the cooldown off.
    rate_limit_cooldown_base_seconds: float = field(
        default_factory=lambda: max(0.0, _float("LLM_RATE_LIMIT_COOLDOWN_BASE_SECONDS", 5.0)))
    rate_limit_cooldown_max_seconds: float = field(
        default_factory=lambda: max(0.0, _float("LLM_RATE_LIMIT_COOLDOWN_MAX_SECONDS", 60.0)))
    # Absolute cap on HTTP attempts for one logical call to one model, whatever mix of errors occurred.
    max_attempts_per_call: int = field(default_factory=lambda: max(1, _int("LLM_MAX_ATTEMPTS_PER_CALL", 4)))


@dataclass(frozen=True)
class PipelineFlags:
    """Accuracy / latency / quality switches. Each one's "off" value restores
    the behaviour from before it existed, so any change can be rolled back
    from .env without a deploy."""

    # Full structured chart (house table, lords, degrees, D9, what is NOT
    # computed) in the prompt, instead of the older compact summary.
    structured_chart_context: bool = field(
        default_factory=lambda: _bool("STRUCTURED_CHART_CONTEXT", True))
    # auto   = strip the wrong sentences when a real answer remains (no extra
    #          model call), otherwise one corrective regeneration (default
    #          since 2026-11-15: round-4 profiling showed repairs on 35% of
    #          turns at ~2.7 s each, most of them a single wrong sentence);
    # repair = always one corrective regeneration, then strip what is still wrong;
    # strip  = drop contradicting sentences (no extra model call);
    # log    = detect and record only. Validation itself is never switched off.
    chart_validation_mode: str = field(
        default_factory=lambda: _str("CHART_VALIDATION_MODE", "auto").lower())
    # hybrid = keyword classifier when it is unambiguous, LLM otherwise;
    # llm = always the LLM (previous behaviour); keyword = never the LLM.
    classifier_mode: str = field(default_factory=lambda: _str("CLASSIFIER_MODE", "hybrid").lower())
    # Run the LLM judge after the reply is returned instead of before.
    evaluation_async: bool = field(default_factory=lambda: _bool("EVALUATION_ASYNC", True))
    # Write usage rows (JSONL / Redis counters / Postgres) on a background
    # thread instead of inside every LLM call.
    metering_async: bool = field(default_factory=lambda: _bool("METERING_ASYNC", True))
    # Batch the end-of-turn Redis writes into one pipelined request.
    redis_pipeline: bool = field(default_factory=lambda: _bool("REDIS_PIPELINE", True))
    # Re-ask once when the reply's script does not match the user's
    # (e.g. Devanagari reply to a Roman-script Hinglish question).
    language_guard: bool = field(default_factory=lambda: _bool("LANGUAGE_GUARD", True))
    # Retrieved passages are tagged [K#] with real titles, the model cites
    # them, and invalid citations are removed (app/rag/grounding.py).
    grounded_citations: bool = field(default_factory=lambda: _bool("GROUNDED_CITATIONS", True))
    # footer = one "Source: …" line under the answer; metadata = API field
    # only; inline = keep the [K#] tags in the text.
    citation_display: str = field(default_factory=lambda: _str("CITATION_DISPLAY", "metadata").lower())
    # Second pass that checks a knowledge answer against its passages and
    # removes what they do not state. off | cited (only answers that cite a
    # passage) | always (every answer with retrieved passages).
    # Off by default: measured 2026-11-13 on the 40 RAG cases it gave no
    # gain for Lightning (87.5% with and without) and cost ~1.2 s per answer.
    grounding_verifier: str = field(default_factory=lambda: _str("GROUNDING_VERIFIER", "off").lower())
    # segments = 1-4 bubbles, one per topic paragraph the model wrote, split
    # only at paragraph breaks (default); single = one bubble per reply;
    # bubbles = the old 120-char splitter with a closing question (rollback).
    reply_shape: str = field(default_factory=lambda: _str("REPLY_SHAPE", "segments").lower())
    # Deterministic reply-quality fixes (unneeded closing questions, repeated
    # sentences, hybrid terms, Devanagari glosses). off = report only.
    quality_fixes: bool = field(default_factory=lambda: _bool("REPLY_QUALITY_FIXES", True))
    # Contextual Hinglish grammar layer (app/nodes/language_quality.py):
    # off | detect (measure only) | deterministic (no model call) | correct.
    hinglish_grammar: str = field(default_factory=lambda: _str("HINGLISH_GRAMMAR", "correct").lower())
    # Independent quality checker (app/nodes/quality_check.py): off | shadow (default) | live.
    # It runs BEFORE the Humanizer, on the original validated reply. shadow scores a sample
    # (default 10%) of delivered replies in the background and never changes one; live checks
    # every eligible reply before it ships and, only for a verified CONFIRMED_ERROR, makes ONE
    # bounded correction (QUALITY_CHECKER_MAX_CORRECTIONS) that is re-checked once
    # (QUALITY_CHECKER_RECHECK). Both modes need an explicit value and
    # NVIDIA_QUALITY_CHECKER_MODEL; deterministic validation always runs first.
    quality_checker_mode: str = field(
        default_factory=lambda: _role_mode("QUALITY_CHECKER_MODE", ("off", "shadow", "live"), default="shadow"))
    quality_checker_max_corrections: int = field(
        default_factory=lambda: max(0, min(2, _int("QUALITY_CHECKER_MAX_CORRECTIONS", 1))))
    quality_checker_recheck: bool = field(default_factory=lambda: _bool("QUALITY_CHECKER_RECHECK", True))
    quality_checker_timeout_seconds: float = field(
        default_factory=lambda: max(2.0, _float("QUALITY_CHECKER_TIMEOUT_SECONDS", 20.0)))
    quality_checker_sample_rate: float = field(
        default_factory=lambda: max(0.0, min(1.0, _float("QUALITY_CHECKER_SAMPLE_RATE", 0.1))))
    # Humanizer (app/nodes/humanize.py): off | shadow | live (default; "on" is accepted as live).
    # It runs AFTER the Quality Checker, on the validated reply only. shadow (explicit opt-in) runs
    # it in the background and records what it would have changed without changing the reply; live
    # ships a rewrite only if it passes the output schema and the post-humanization deterministic
    # validation (else the validated reply stays). Runs only when the reply still has language or
    # repetition issues (HUMANIZER_MIN_ISSUES) or the Quality Checker flagged wording.
    humanizer_mode: str = field(
        default_factory=lambda: _role_mode("HUMANIZER_MODE", ("off", "shadow", "live"), {"on": "live"}, default="live"))
    humanizer_timeout_seconds: float = field(
        default_factory=lambda: max(2.0, _float("HUMANIZER_TIMEOUT_SECONDS", 10.0)))
    humanizer_min_issues: int = field(default_factory=lambda: max(1, _int("HUMANIZER_MIN_ISSUES", 1)))
    # Shadow mode only: share of otherwise-eligible Hindi/Hinglish replies the grammar layer already
    # marked clean ("already_natural") that are still sent to the humanizer, and the rewrite compared
    # blind against the original by the independent judge. Measures whether the humanizer can improve
    # replies that have no known issue. Never applied to a user-facing reply (ignored in live mode).
    humanizer_clean_sample_rate: float = field(
        default_factory=lambda: max(0.0, min(1.0, _float("HUMANIZER_CLEAN_SAMPLE_RATE", 0.05))))
    # Which model calls the Humanizer role: nvidia (default, unchanged) | anthropic (Claude, via
    # AnthropicSettings.humanizer_model). Does not affect any other role or the chat model (still
    # NVIDIA-only, see LLM_PROVIDER); an unrecognised value or a missing ANTHROPIC_API_KEY falls back
    # to nvidia rather than silently disabling the Humanizer. Needs human-rated benchmark evidence
    # (benchmarks/humanizer_study.py --provider anthropic) before it is turned on anywhere live.
    humanizer_provider: str = field(
        default_factory=lambda: _role_mode("HUMANIZER_PROVIDER", ("nvidia", "anthropic"), default="nvidia"))
    # Guarded concise rewrite (app/nodes/concise.py): off (default, awaiting approval) | shadow | on.
    # Rewrites only over-long bubbles, keeps the original on any guard failure or timeout.
    concise_rewrite_mode: str = field(default_factory=lambda: _str("CONCISE_REWRITE_MODE", "off").lower())
    concise_rewrite_timeout_seconds: float = field(
        default_factory=lambda: max(1.0, _float("CONCISE_REWRITE_TIMEOUT_SECONDS", 6.0)))
    # Shadow evaluation only: also write the original and proposed reply TEXT to the
    # shadow log, for human review. Off by default: production logs keep no reply text.
    concise_shadow_log_text: bool = field(default_factory=lambda: _bool("CONCISE_SHADOW_LOG_TEXT", False))


@dataclass(frozen=True)
class AuthSettings:
    """Identity for /chat, /chart and /feedback. See app/api/auth.py."""

    # optional | required | off   (off = trust the body's user_id: rollback only)
    mode: str = field(default_factory=lambda: _str("AUTH_MODE", "optional").lower())
    # The backend that issued the access token verifies it (signature, expiry,
    # suspension, revoked sessions) — ai-core never holds JWT_SECRET.
    backend_url: str = field(
        default_factory=lambda: _str("AUTH_BACKEND_URL", _str("TREDEV_BACKEND_URL", "http://localhost:4000")))
    verify_path: str = field(default_factory=lambda: _str("AUTH_VERIFY_PATH", "/api/auth/me"))
    verify_timeout_seconds: float = field(default_factory=lambda: _float("AUTH_VERIFY_TIMEOUT_SECONDS", 3.0))
    cache_ttl_seconds: float = field(default_factory=lambda: _float("AUTH_CACHE_TTL_SECONDS", 60.0))
    # Signs anonymous session tokens. Set it in production: without it a
    # random per-process key is used and anonymous sessions reset on restart.
    session_secret: str = field(default_factory=lambda: _str("CHAT_SESSION_SECRET"))
    # Refuse to start without a shared CHAT_SESSION_SECRET (≥32 chars). With a
    # per-process key, a token issued by one worker is rejected by the next,
    # so anonymous chats silently lose their history. Set to false only for a
    # single-process local run.
    require_session_secret: bool = field(
        default_factory=lambda: _bool("AUTH_REQUIRE_SESSION_SECRET", True))


@dataclass(frozen=True)
class PlaygroundTesterSettings:
    """Playground tester authentication (M7.1): a short-lived, server-signed identity the AI Model
    Playground can use to call `POST /api/v1/personas/chat` for pre-release persona testing, WITHOUT
    a real Tredev user account and WITHOUT touching `AUTH_MODE` or `resolve_identity`'s real-user path.

    OFF by default (`PLAYGROUND_TESTER_AUTH_ENABLED=false`): with the flag off, nothing here is wired
    into any request path, and `POST /api/v1/testers/token` answers 404 like a path that does not exist.

    A tester identity is never accepted in place of a real one: `persona_chat` only falls back to a
    tester identity after the normal bearer-token check has already failed, so a signed-in Tredev user
    is completely unaffected whether this feature is on or off.
    """

    enabled: bool = field(default_factory=lambda: _bool("PLAYGROUND_TESTER_AUTH_ENABLED", False))
    # Shared between whoever is allowed to mint tester tokens (the Playground's own backend, an
    # operator) and ai-core. Doubles as both the HMAC signing key and the issuance credential, so there
    # is exactly one secret to provision and rotate, matching CHAT_SESSION_SECRET's own pattern.
    secret: str = field(default_factory=lambda: _str("PLAYGROUND_TESTER_SECRET"))
    # Mirrors AuthSettings.require_session_secret: refuse to start with the feature on but no (or a
    # short) secret configured, rather than silently signing tokens with a per-process throwaway key.
    require_secret: bool = field(default_factory=lambda: _bool("PLAYGROUND_TESTER_REQUIRE_SECRET", True))
    # Short-lived by design (a tester session, not a login). Clamped to a sane range so an env typo
    # cannot turn this into a long-lived credential or an unusable one.
    token_ttl_seconds: float = field(
        default_factory=lambda: max(60.0, min(3600.0, _float("PLAYGROUND_TESTER_TOKEN_TTL_SECONDS", 900.0))))


@dataclass(frozen=True)
class AnthropicSettings:
    """Cross-provider fallback for the main-turn answer, and (opt-in) the Humanizer's own model.

    The fallback use (`model`) is used when `LLM_PROVIDER=gemini` and Gemini's own call fails — the
    turn retries once against Claude Haiku instead of a second Gemini model, so an outage at Google
    doesn't take the whole answer path down with it. Classify and evaluate roles are unaffected and
    keep falling back within Gemini.

    `humanizer_model` is a SEPARATE opt-in: when `HUMANIZER_PROVIDER=anthropic` (see
    `PipelineFlags.humanizer_provider`, off by default — the chat model stays NVIDIA-only), the
    Humanizer role (app/nodes/humanize.py) calls this Claude model instead of the NVIDIA one for its
    language-polish rewrite. Same output contract, same post-rewrite validation either way.
    """

    api_key: str = field(repr=False, default_factory=lambda: _str("ANTHROPIC_API_KEY"))
    base_url: str = field(default_factory=lambda: _str("ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
    model: str = field(default_factory=lambda: _str("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5"))
    humanizer_model: str = field(default_factory=lambda: _str("ANTHROPIC_HUMANIZER_MODEL", "claude-sonnet-5-5"))
    timeout_seconds: float = field(default_factory=lambda: _float("LLM_TIMEOUT_SECONDS", 60.0))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class ModelSettings:
    """Per-role model configuration.

    Roles are addressed by name (`job-main-turn`, `job-classify`,
    `job-evaluate`) so nothing hard-codes a model id. Today the values come
    from env; the `llm_factory` reads this object, so moving the source to
    Postgres later means changing only this class.
    """

    main: str = field(default_factory=lambda: _str("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct"))
    fallback: str = field(
        default_factory=lambda: _str("OPENROUTER_FALLBACK_MODEL", "mistralai/mistral-small-3.2-24b-instruct")
    )
    classifier: str = field(
        default_factory=lambda: _str("CLASSIFIER_MODEL", "mistralai/mistral-small-3.2-24b-instruct")
    )
    evaluator: str = field(default_factory=lambda: _str("EVALUATOR_MODEL", "google/gemini-2.0-flash-001"))

    main_temperature: float = field(default_factory=lambda: _float("MAIN_TEMPERATURE", 0.7))
    main_max_tokens: int = field(default_factory=lambda: _int("MAIN_MAX_TOKENS", 700))
    classifier_temperature: float = field(default_factory=lambda: _float("CLASSIFIER_TEMPERATURE", 0.0))
    evaluator_temperature: float = field(default_factory=lambda: _float("EVALUATOR_TEMPERATURE", 0.0))


@dataclass(frozen=True)
class PricingSettings:
    table: dict[str, tuple[float, float]] = field(
        default_factory=lambda: _parse_prices(_str("MODEL_PRICES"))
    )
    default_input_per_1m: float = field(default_factory=lambda: _float("DEFAULT_INPUT_PRICE_PER_1M", 0.0))
    default_output_per_1m: float = field(default_factory=lambda: _float("DEFAULT_OUTPUT_PRICE_PER_1M", 0.0))

    def for_model(self, model: str) -> tuple[float, float]:
        return self.table.get(model, (self.default_input_per_1m, self.default_output_per_1m))


@dataclass(frozen=True)
class PineconeSettings:
    api_key: str = field(repr=False, default_factory=lambda: _str("PINECONE_API_KEY"))
    index_name: str = field(default_factory=lambda: _str("PINECONE_INDEX_NAME", "tredev-astro-knowledge"))
    namespace: str = field(default_factory=lambda: _str("PINECONE_NAMESPACE", "astrology-knowledge"))
    cloud: str = field(default_factory=lambda: _str("PINECONE_CLOUD", "aws"))
    region: str = field(default_factory=lambda: _str("PINECONE_REGION", "us-east-1"))
    embedding_model: str = field(default_factory=lambda: _str("EMBEDDING_MODEL", "llama-text-embed-v2"))
    embedding_dimension: int = field(default_factory=lambda: _int("EMBEDDING_DIMENSION", 1024))
    top_k: int = field(default_factory=lambda: _int("RAG_TOP_K", 4))
    # Absolute floor, calibrated against measured llama-text-embed-v2 scores:
    # a short query like "Will I get a promotion?" tops out near 0.14 against
    # these long passages, while an off-topic greeting sits below 0.09. A fixed
    # 0.15 discarded correct career hits, so this floor only removes clear
    # noise and `relative_min` below does the real filtering.
    min_score: float = field(default_factory=lambda: _float("RAG_MIN_SCORE", 0.10))
    # Keep a chunk only if it scores at least this fraction of the best hit.
    # A relative cutoff stays correct across query lengths and survives a
    # change of embedding model, which an absolute threshold does not.
    relative_min: float = field(default_factory=lambda: _float("RAG_RELATIVE_MIN_SCORE", 0.55))
    # Upper bound on one retrieval (embed + query). 0 disables the bound.
    timeout_seconds: float = field(default_factory=lambda: _float("RAG_TIMEOUT_SECONDS", 6.0))

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class PremiumKnowledgeSettings:
    """The Tradeva Premium knowledge corpus, through its existing retrieval
    service (kb_rag, `POST /api/rag/retrieve`). See app/rag/premium_knowledge.py.

    Chatbot-only configuration: the Premium report generator keeps its own
    settings and is not affected by anything here. Unset URL = off (the legacy
    `astrology-knowledge` namespace is used, exactly as before)."""

    url: str = field(default_factory=lambda: _str("PREMIUM_RAG_URL"))
    # premium = Premium corpus, legacy namespace only as fallback;
    # legacy  = previous behaviour (ignore the Premium corpus).
    source: str = field(default_factory=lambda: _str("KNOWLEDGE_SOURCE", "premium").lower())
    timeout_seconds: float = field(default_factory=lambda: _float("PREMIUM_RAG_TIMEOUT_SECONDS", 6.0))
    max_queries: int = field(default_factory=lambda: _int("PREMIUM_RAG_MAX_QUERIES", 3))
    top_k_per_query: int = field(default_factory=lambda: _int("PREMIUM_RAG_TOP_K", 2))
    max_chunks: int = field(default_factory=lambda: _int("PREMIUM_RAG_MAX_CHUNKS", 4))
    max_chars_per_chunk: int = field(default_factory=lambda: _int("PREMIUM_RAG_MAX_CHARS", 900))
    # Same calibrated floor the Premium service uses (relevant ≈0.56–0.74,
    # off-topic ≤0.46 on this index).
    min_score: float = field(default_factory=lambda: _float("PREMIUM_RAG_MIN_SCORE", 0.48))
    # Reuse identical sub-query results for this long (the corpus is static).
    # 0 disables the cache.
    cache_seconds: float = field(default_factory=lambda: _float("PREMIUM_RAG_CACHE_SECONDS", 3600.0))

    @property
    def configured(self) -> bool:
        return bool(self.url) and self.source == "premium"


@dataclass(frozen=True)
class RedisSettings:
    url: str = field(default_factory=lambda: _str("UPSTASH_REDIS_REST_URL"))
    token: str = field(default_factory=lambda: _str("UPSTASH_REDIS_REST_TOKEN"))
    max_messages: int = field(default_factory=lambda: _int("HISTORY_MAX_MESSAGES", 40))
    window: int = field(default_factory=lambda: _int("HISTORY_WINDOW", 8))
    ttl_seconds: int = field(default_factory=lambda: _int("SESSION_TTL_SECONDS", 604_800))
    # A chart is derived from immutable birth data, so it can be cached far
    # longer than a conversation. 24h bounds how long a backend correction
    # takes to propagate.
    chart_ttl_seconds: int = field(default_factory=lambda: _int("CHART_CACHE_TTL_SECONDS", 86_400))
    # Persona memory: retention of a Health conversation in ai-core's Redis memory, in seconds after its last write (default 24 h, the value
    # the Health definition always used). Bounded to 5 minutes..7 days; `ttl_seconds` still caps it from above.
    health_memory_ttl_seconds: int = field(
        default_factory=lambda: max(300, min(604_800, _int("PERSONA_HEALTH_MEMORY_TTL_SECONDS", 86_400))))

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token)


@dataclass(frozen=True)
class KundliSettings:
    source: str = field(default_factory=lambda: _str("KUNDLI_SOURCE", "sample").lower())
    backend_url: str = field(default_factory=lambda: _str("TREDEV_BACKEND_URL", "http://localhost:4000"))
    sample_path: Path = field(default_factory=lambda: DATA_DIR / "sample_kundli.json")


@dataclass(frozen=True)
class UsageStoreSettings:
    """Postgres sink for per-request AI usage, read by the admin Token Meter.

    Points at the same database the Node backend uses. Unset means the sink is
    simply off: usage still reaches the JSONL ledger and the Redis counters,
    and only the admin dashboard goes without data.
    """

    dsn: str = field(
        # DATABASE_URL is accepted as an alias so a deployment that already
        # exports the backend's connection string needs no second variable.
        default_factory=lambda: _str("AI_USAGE_DATABASE_URL") or _str("DATABASE_URL")
    )
    pool_size: int = field(default_factory=lambda: _int("AI_USAGE_POOL_SIZE", 4))
    timeout_seconds: float = field(default_factory=lambda: _float("AI_USAGE_DB_TIMEOUT", 5.0))
    # Providers publish prices in USD; the admin panel reports rupees. The rate
    # is snapshotted onto every row, so changing it here affects new rows only
    # and never rewrites what past months reportedly cost.
    usd_to_inr: float = field(default_factory=lambda: _float("USD_TO_INR", 88.0))

    @property
    def enabled(self) -> bool:
        return bool(self.dsn)


@dataclass(frozen=True)
class ApiSettings:
    """HTTP layer. Only the API reads these; the terminal REPL ignores them."""

    host: str = field(default_factory=lambda: _str("API_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: _int("API_PORT", 8000))
    # Comma-separated origins allowed to call /chat from a browser. "*" is the
    # dev default; a real deployment must list its own origins, because the
    # API is the only thing standing between a browser and the LLM key.
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip() for o in _str("API_CORS_ORIGINS", "*").split(",") if o.strip()
        )
    )
    default_persona_id: str = field(default_factory=lambda: _str("DEFAULT_PERSONA_ID", "vedic_general"))
    # auto | whatsapp_hinglish | english | hindi | formal | detailed.
    # "auto" replies in the language the user wrote in (English -> English,
    # Hinglish -> Hinglish, Devanagari -> Hindi); a concrete id pins every turn.
    default_response_style: str = field(
        default_factory=lambda: _str("DEFAULT_RESPONSE_STYLE", "auto").lower()
    )
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 20))
    rate_limit_enabled: bool = field(default_factory=lambda: _bool("RATE_LIMIT_ENABLED", True))
    max_question_chars: int = field(default_factory=lambda: _int("MAX_QUESTION_CHARS", 2000))


@dataclass(frozen=True)
class IngestionSettings:
    """Offline knowledge ingestion. Never read during a /chat request."""

    # Approximate target chunk size in tokens; converted to characters with
    # the usual ~4 chars/token heuristic at the point of use. Used only by the
    # PDF path — the curated .txt files are split on their own headings.
    chunk_size_tokens: int = field(default_factory=lambda: _int("CHUNK_SIZE", 500))
    chunk_overlap_tokens: int = field(default_factory=lambda: _int("CHUNK_OVERLAP", 60))
    chars_per_token: int = field(default_factory=lambda: _int("CHARS_PER_TOKEN", 4))

    @property
    def chunk_chars(self) -> int:
        return self.chunk_size_tokens * self.chars_per_token

    @property
    def overlap_chars(self) -> int:
        return self.chunk_overlap_tokens * self.chars_per_token


@dataclass(frozen=True)
class PersonaFlags:
    """Multi-persona feature flags (M1). ALL default OFF: with no variable set, or any value other than
    1/true/yes/on, behaviour is exactly what it was before the multi-persona work existed.

    `MULTI_PERSONA_ENABLED` is the master switch; a non-Astrology persona is available only when the master switch
    AND its own flag are on. `astrology` is the existing product and is never gated by these flags. Nothing in M1
    reads these outside `app.persona.resolver`: there is no endpoint, routing, guard, memory or retrieval behaviour
    behind them yet (M2-M6)."""

    multi_persona_enabled: bool = field(default_factory=lambda: _bool("MULTI_PERSONA_ENABLED", False))
    love_enabled: bool = field(default_factory=lambda: _bool("PERSONA_LOVE_ENABLED", False))
    career_enabled: bool = field(default_factory=lambda: _bool("PERSONA_CAREER_ENABLED", False))
    health_enabled: bool = field(default_factory=lambda: _bool("PERSONA_HEALTH_ENABLED", False))
    # M2: routing. The LLM tie-breaker for messages the deterministic lexicon cannot place. OFF by default: with it
    # off, routing never makes a model call and an unplaceable message simply gets a clarification question.
    routing_llm_fallback_enabled: bool = field(default_factory=lambda: _bool("PERSONA_ROUTING_LLM_FALLBACK", False))
    routing_llm_timeout_seconds: float = field(
        default_factory=lambda: max(1.0, min(30.0, _float("PERSONA_ROUTING_LLM_TIMEOUT", 6.0))))
    # M5: the persona chat endpoint (POST /api/v1/personas/chat). OFF by default, and independent of the persona
    # availability flags above: with it off the route answers 404 exactly like a path that does not exist.
    chat_enabled: bool = field(default_factory=lambda: _bool("PERSONA_CHAT_ENABLED", False))
    # M5: Health ANSWER GENERATION needs its own explicit opt-in on top of `health_enabled` (which only makes the persona
    # resolvable). Health is not approved for public use; turning the persona on must never silently turn on answers.
    health_chat_enabled: bool = field(default_factory=lambda: _bool("PERSONA_HEALTH_CHAT_ENABLED", False))
    # Public release of Health to the Playground: a server-signed Playground tester identity may generate Health answers
    # ONLY when this is on AND `health_chat_enabled` is on. Independent of both: it is the one switch that opens Health to
    # testers, and turning it off closes the Playground without touching signed-in users. Default OFF.
    health_tester_chat_enabled: bool = field(default_factory=lambda: _bool("PERSONA_HEALTH_TESTER_CHAT_ENABLED", False))

    def allows(self, persona_id: str) -> bool:
        """True when `persona_id` (a non-Astrology top-level persona) is switched on. Unknown ids are never allowed."""
        per_persona = {"love": self.love_enabled, "career": self.career_enabled, "health": self.health_enabled}
        return bool(self.multi_persona_enabled and per_persona.get(persona_id, False))


@dataclass(frozen=True)
class RemedySettings:
    """Shared Remedies Engine switch. OFF by default: with it off, no prompt, validator or reply changes anywhere.
    `REMEDIES_PERSONAS` narrows which of astrology / love / career use it; Health can never be listed."""

    enabled: bool = field(default_factory=lambda: _bool("REMEDIES_ENGINE_ENABLED", False))
    personas: tuple[str, ...] = field(default_factory=lambda: tuple(
        p for p in (x.strip().lower() for x in _str("REMEDIES_PERSONAS", "astrology,love,career").split(","))
        if p in ("astrology", "love", "career")))
    # Ask the model to end its reply with <remedies>["id"]</remedies> so the ids it used can be checked against the turn's
    # allowed set. OFF by default: it changes the generation prompt, so it needs a live validation run before use.
    declare_ids: bool = field(default_factory=lambda: _bool("REMEDIES_DECLARE_IDS", False))
    # Knowledge-base grounding in Astrology retrieval (app/rag/premium_knowledge.py): keep each chunk's id, gate remedy-worded
    # chunks under any facet on an explicit remedy request, and drop remedy chunks carrying a HARD exclusion
    # (app/remedies/kb_safety.py). OFF by default: with it off, legacy Kundli /chat retrieval is unchanged.
    kb_grounding: bool = field(default_factory=lambda: _bool("REMEDIES_KB_GROUNDING", False))
    # Which purchase-transparency wording to append (app/remedies/purchase.py NOTICE_WORDINGS). Neither wording is approved
    # yet (NOTICE_STATUS = pending_product_legal_review); proposed_v1 is the product owner's text, draft_v1 the Phase 5 draft.
    purchase_notice_wording: str = field(default_factory=lambda: _str("REMEDIES_PURCHASE_NOTICE_WORDING", "proposed_v1").lower())


@dataclass(frozen=True)
class VerificationSettings:
    """Universal output verification (app/verification), the final gate every AI-generated output passes.

    off     the gate does not run.
    shadow  (default) every check runs and the decision is logged with reason codes only; nothing is changed.
    enforce the gate's decision is applied (repair, one regeneration, fallback or block). Off by default: turning it on in
            staging or production needs separate approval. An unknown value is read as shadow, never as enforce."""

    mode: str = field(default_factory=lambda: (lambda v: v if v in ("off", "shadow", "enforce") else "shadow")(
        _str("OUTPUT_VERIFICATION_MODE", "shadow").lower()))
    # Time budget for ONE verification pass, checked between the gate's layers (OUTPUT_VERIFICATION_BUDGET_MS). Over it:
    # shadow records "budget_exceeded" and lets the reply through; enforce falls back. Model calls are not counted.
    budget_ms: float = field(default_factory=lambda: max(20.0, min(5000.0, _float("OUTPUT_VERIFICATION_BUDGET_MS", 250.0))))


@dataclass(frozen=True)
class Settings:
    # "nvidia" (beta default), "openrouter" (kept ready, switch back by
    # setting this) or "gemini" (testing, direct Google API). Everything else
    # about the pipeline is provider-agnostic; only `llm_factory` reads this.
    llm_provider: str = field(default_factory=lambda: _str("LLM_PROVIDER", "nvidia").lower())

    openrouter: OpenRouterSettings = field(default_factory=OpenRouterSettings)
    gemini: GeminiSettings = field(default_factory=GeminiSettings)
    nvidia: NvidiaSettings = field(default_factory=NvidiaSettings)
    reliability: ReliabilitySettings = field(default_factory=ReliabilitySettings)
    flags: PipelineFlags = field(default_factory=PipelineFlags)
    auth: AuthSettings = field(default_factory=AuthSettings)
    tester_auth: PlaygroundTesterSettings = field(default_factory=PlaygroundTesterSettings)
    anthropic: AnthropicSettings = field(default_factory=AnthropicSettings)
    models: ModelSettings = field(default_factory=ModelSettings)
    pricing: PricingSettings = field(default_factory=PricingSettings)
    pinecone: PineconeSettings = field(default_factory=PineconeSettings)
    premium_knowledge: PremiumKnowledgeSettings = field(default_factory=PremiumKnowledgeSettings)
    redis: RedisSettings = field(default_factory=RedisSettings)
    kundli: KundliSettings = field(default_factory=KundliSettings)
    api: ApiSettings = field(default_factory=ApiSettings)
    usage_store: UsageStoreSettings = field(default_factory=UsageStoreSettings)
    ingestion: IngestionSettings = field(default_factory=IngestionSettings)
    persona: PersonaFlags = field(default_factory=PersonaFlags)
    remedies: RemedySettings = field(default_factory=RemedySettings)
    verification: VerificationSettings = field(default_factory=VerificationSettings)

    # Where this process runs, and whether its LLM provider has been reviewed and approved to receive personal data
    # (birth details). In production a trial endpoint is refused outright and any other provider is refused until
    # PERSONAL_DATA_PROVIDER_APPROVED=true. See app/safety/data_policy.py.
    deployment_env: str = field(default_factory=_deployment_env)
    personal_data_provider_approved: bool = field(default_factory=lambda: _bool("PERSONAL_DATA_PROVIDER_APPROVED", False))

    # Tag for usage rows from this process when no script overrides it.
    traffic_source: str =field(default_factory=lambda: _str("AI_TRAFFIC_SOURCE", "user").lower())
    default_session_id: str = field(default_factory=lambda: _str("DEFAULT_SESSION_ID", "test-session-001"))
    default_user_id: str = field(default_factory=lambda: _str("DEFAULT_USER_ID", "test-user-001"))
    log_level: str = field(default_factory=lambda: _str("LOG_LEVEL", "INFO").upper())
    log_file: str = field(default_factory=lambda: _str("LOG_FILE", "logs/ai-core.jsonl"))
    # Size of the in-process ring buffer of recent LLM calls (app/llm/usage_tracker.py).
    # Memory only: the ledger and Postgres keep everything.
    usage_tracker_max_records: int = field(default_factory=lambda: max(1, _int("USAGE_TRACKER_MAX_RECORDS", 5000)))
    enable_rag: bool = field(default_factory=lambda: _bool("ENABLE_RAG", True))
    enable_evaluation: bool = field(default_factory=lambda: _bool("ENABLE_EVALUATION", True))
    # Fraction of turns the LLM judge actually grades, 0.0-1.0.
    #
    # Evaluation is a second LLM call per turn. Running it on every production
    # request roughly doubles cost for a metric nobody reads in real time, so
    # production samples and development sets this to 1.0. Sampling is on the
    # *judge* only — the deterministic checks are free and always run, so an
    # unsampled turn still catches a prompt leak or an invented placement.
    evaluation_sample_rate: float = field(
        default_factory=lambda: max(0.0, min(1.0, _float("EVALUATION_SAMPLE_RATE", 1.0)))
    )

    base_dir: Path = BASE_DIR
    data_dir: Path = DATA_DIR
    knowledge_dir: Path = KNOWLEDGE_DIR


settings = Settings()

__all__ = ["settings", "Settings", "BASE_DIR", "DATA_DIR", "KNOWLEDGE_DIR"]
