# Tradeva Phase 6 — Anthropic Provider Audit

Every claim below was checked against the live source, not assumed from the brief.

| Brief claim | Verified against | Result |
|---|---|---|
| NVIDIA, OpenRouter and Gemini are registered provider adapters | `app/llm/providers/__init__.py:10-12`: `PROVIDERS = {p.name: p for p in (NvidiaProvider(), OpenRouterProvider(), GeminiProvider())}` | **Confirmed** |
| Anthropic is not registered as a standalone primary provider | Same dict — no `AnthropicProvider` entry anywhere in `PROVIDERS`; `get_provider("anthropic")` falls through to `DEFAULT_PROVIDER = "nvidia"` (line 19) rather than raising | **Confirmed** |
| Anthropic is implemented as a cross-provider fallback for the main-answer role when `LLM_PROVIDER=gemini` | `app/llm/llm_factory.py:147-156`: `if active_provider() == PROVIDER_GEMINI and settings.anthropic.configured: return RoleConfig(..., fallback_model=settings.anthropic.model, fallback_provider=PROVIDER_ANTHROPIC)` — gated strictly on `role == ROLE_MAIN` and `active_provider() == "gemini"` | **Confirmed** |
| Existing settings include `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_FALLBACK_MODEL` | `app/config/settings.py` `AnthropicSettings`: `api_key` ← `ANTHROPIC_API_KEY`, `base_url` ← `ANTHROPIC_BASE_URL` (default `https://api.anthropic.com`), `model` ← `ANTHROPIC_FALLBACK_MODEL` | **Confirmed** |
| Current Anthropic fallback model default is `claude-haiku-5-5` | `model: str = field(default_factory=lambda: _str("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5"))` | **Confirmed** |
| Anthropic is not automatically used when `LLM_PROVIDER=nvidia` | `active_provider()` resolves to `"nvidia"` (the configured/default provider in this checkout); the ONLY gate that activates the Anthropic fallback (`llm_factory.py:148`) requires `active_provider() == PROVIDER_GEMINI`, which is false; the SEPARATE Humanizer opt-in (`settings.flags.humanizer_provider`) is independently gated and defaults to `"nvidia"`, confirmed in `PHASE5_PRE_LIVE_AUDIT.md` §1/§3 | **Confirmed** |

## Additional, Unprompted Finding

`settings.anthropic.configured` is **`True`** in this dev checkout (an `ANTHROPIC_API_KEY` value is
present in the local `.env` — its contents were not read, only the resolved boolean). This means the
`LLM_PROVIDER=gemini` cross-provider fallback path WOULD activate if `LLM_PROVIDER` were ever set to
`gemini` in this environment. It is not set to `gemini` (`active_provider() == "nvidia"`, confirmed),
so this has no effect today, but is noted for completeness — the key being present does not mean
Anthropic is in use.

## What This Phase Did and Did Not Do

- **Did**: read and verify the six claims above against the live implementation.
- **Did not**: add `LLM_PROVIDER=anthropic` (no such value is even a valid key in `PROVIDERS` or
  `DEFAULT_PROVIDER` — it would silently resolve to `nvidia` via `get_provider`'s fallback, exactly as
  today).
- **Did not**: change any Render/production environment variable.
- **Did not**: alter provider or model routing in the Phase 5 release commit — `app/llm/llm_factory.py`
  and `app/config/settings.py`'s Anthropic-related changes are PRE-EXISTING, unrelated modifications
  from a separate project (the Humanizer-provider A/B comparison work, dated 2026-11-20/21 in its own
  `docs/experiments/` notes — see `PHASE6_RELEASE_BOUNDARY.md` Category B) and are explicitly NOT staged
  in this release.

## If Anthropic-as-Primary Is Wanted Later

Making Anthropic a full, standalone primary provider (not just the Gemini-fallback/Humanizer-opt-in
paths that already exist) would require writing a new `AnthropicProvider(ProviderAdapter)` class
(implementing `configured`, `missing_key_message`, `client_kwargs`, `role_models`, `prepare` — the same
interface `NvidiaProvider`/`OpenRouterProvider`/`GeminiProvider` already implement), registering it in
`PROVIDERS`, and a full regression/evaluation pass against it (model IDs, pricing, rate limits, and a
repeat of this project's own Phase 0–5 validation methodology). This is a genuinely new feature, out of
Phase 6's scope by the brief's own explicit boundary ("Not authorized: ... Switching NVIDIA to
Anthropic ... New chatbot features"). **Not proposed or started here** — if the user wants this, it
should be scoped as its own phase with its own explicit authorization, as the brief itself anticipates.
