# NVIDIA provider (beta) — architecture, configuration and operations

During the beta the Kundli chatbot generates answers with NVIDIA's free hosted models. OpenRouter is **not removed**. It stays fully configured and you switch back to it by changing `LLM_PROVIDER`. No code changes are needed to switch.

## Architecture

```text
graph node ──► get_llm(role, intent=…)                     app/llm/llm_factory.py   (gateway)
                 │
                 ├─ model_router.route_main(...)           app/llm/model_router.py  (which model)
                 ├─ model_registry.get_spec(model)         app/llm/model_registry.py (what it accepts)
                 ├─ providers.get_provider(LLM_PROVIDER)   app/llm/providers/{nvidia,openrouter,gemini}.py
                 ├─ reliability: classify / backoff / circuit   app/llm/reliability.py
                 ├─ streaming (LLM.stream)                 app/llm/streaming.py
                 └─ usage_tracker.record(LLMUsage)         app/llm/usage_tracker.py
                        └─ usage_ledger.write → logs/usage.jsonl, Redis counters,
                                                Postgres ai_usage (admin Token Meter)
```

The task brief named `llm.gateway.js`, `model.router.js` and similar files. ai-core is a Python service, so those map onto the existing module layout:

| Brief | Implemented as |
|---|---|
| `llm.gateway.js` | `app/llm/llm_factory.py`. The module name and its public API (`get_llm`, `LLM.complete`, `describe_roles`) are unchanged, so no caller changed. |
| `model.router.js` | `app/llm/model_router.py` |
| `model.registry.js` | `app/llm/model_registry.py` |
| `token.tracker.js` | `app/llm/usage_tracker.py`, extended |
| `providers/nvidia.provider.js` | `app/llm/providers/nvidia.py` |
| `providers/openrouter.provider.js` | `app/llm/providers/openrouter.py` (plus `gemini.py`, which already existed as a code path) |

**Provider interface** (`providers/base.py`). An adapter supplies only what differs between upstreams: its credentials and base URL, the error message when the key is missing, the model id for each role, and any vendor-only request fields. The gateway implements the following once, for every provider:

- chat completions, streaming and non-streaming
- tool calling (`tools`, `tool_choice`, parsed `tool_calls` on the result)
- structured output (`response_format` with `json_object` or `json_schema`)
- usage reporting
- error normalisation, retries, fallback and the circuit breaker

### Models and routing

| Role / route | Model (default) | When it is used |
|---|---|---|
| Main answer | `nvidia/nemotron-3.5-lightning-30b-a3b` | General conversation, RAG and reasoning |
| Main → fallback | `nvidia/nemotron-3.5-bolt-e4b` | Only after a technical failure of the main model (see below) |
| Image turns | `nvidia/nemotron-3.5-bolt-e4b` | Lightning is text-only (NVIDIA returns a 400 for image input), so the router sends images to the first vision-capable model |
| Light route | `nvidia/nemotron-3.5-bolt-e4b`, with Lightning as its fallback | Intents listed in `NVIDIA_LIGHT_INTENTS` (default `smalltalk`, which covers greetings and thanks) |
| Intent classifier | `nvidia/nemotron-3.5-bolt-e4b` → Lightning | Every turn; falls back to keyword rules if both fail |
| Quality judge | `nvidia/nemotron-3.5-bolt-e4b` | Sampled turns, controlled by `EVALUATION_SAMPLE_RATE` |
| Not routed | `mistralai/mistral-large-4-1t-a52b` | Benchmark only. Set `NVIDIA_MODEL` to it to make it primary again |

**Why Lightning instead of the planned Mistral Large 4.** The live tests on 2026-11-12, with the project's key, gave these results:

- **Mistral Large 4:** about 60 s in the queue, then about 2 tokens/s.
  - It reasons by default. With a 400-token budget, 399 tokens were hidden reasoning and the visible reply was empty.
  - `enable_thinking=false` has no effect, and `reasoning_effort="none"` is rejected with a 400. The lowest accepted value is `"low"`.
  - Even at `"low"`, one sentence took 139 s.
- **Lightning:** about 1–2 s once thinking is switched off.
- **Bolt:** under 1 s.

The decision was made on 2026-11-12. All model ids were verified in NVIDIA's live catalogue and on the live endpoint.

### Verified live capabilities (2026-11-12)

| | Lightning | Bolt | Mistral Large 4 |
|---|---|---|---|
| Plain completion | ✓ about 1–2 s, **only with** `chat_template_kwargs.enable_thinking=false`; without it all tokens go to reasoning and the reply is empty | ✓ under 1 s | ✓ 77–181 s |
| Reports token usage | ✓ | ✓ | ✓ |
| Streaming, with usage in the final chunk | ✓ | ✓ | (timed out) |
| JSON mode | ✓ | ✓ | (timed out) |
| Tool calling, with correct arguments | ✓ | ✓ | (timed out) |
| Image input | ✗ 400 "multimodal processing is not enabled" | ✓ read the text in the image correctly | (timed out) |
| Hinglish question answered in Hinglish | ✓ | ✗ answered in Devanagari | — |

These settings are recorded in `app/llm/model_registry.py`, so each model is sent only the reasoning switch it accepts.

Routing is a rule table, not a second classifier. It reuses the intent label the classifier already produces. Turns that carry an image go to the first model, in the order main → fallback → light, that is not known to be text-only. With the current defaults that is Bolt.

### When fallback happens (and when it doesn't)

| Failure | Retry same model? | Fall back? | Counts toward circuit? |
|---|---|---|---|
| Timeout | **no**: a stalled model goes straight to the fallback | yes | yes |
| Connection error | yes | yes | yes |
| 429 rate limited (honours `Retry-After`, capped) | **once** (`LLM_RATE_LIMIT_MAX_RETRIES`), see [Rate limits](#rate-limits) | yes | **no**: it starts a per-model cooldown instead |
| 5xx | yes | yes | yes |
| 404 model not found | no | yes | yes |
| Empty reply, open circuit, unsupported capability | no | yes | no |
| 401/403 auth | no | **no** (same key would fail) | no |
| 400/422 bad request | no* | **no** | no |
| Client cancelled a stream | no | no | no |

\* A 400 that names an optional parameter (`response_format`, `stream_options`, `chat_template_kwargs`, `temperature`) is a special case. The gateway records that the model rejects that parameter and repeats the call once without it. Later calls to that model omit the parameter from the start.

Limits:

- **Retries:** at most `LLM_MAX_RETRIES` per model for 5xx and connection errors (default 2, so 3 tries), with exponential backoff and full jitter. A 429 has its own, smaller budget (below), and `LLM_MAX_ATTEMPTS_PER_CALL` (default 4) caps the HTTP attempts of one call whatever the mix of errors.
- **Deadline:** `LLM_DEADLINE_SECONDS` (default 120) bounds all retries and the fallback together. Nothing retries indefinitely.
- **Circuit breaker:** opens after `LLM_CIRCUIT_FAILURE_THRESHOLD` consecutive technical failures. It stays open for `LLM_CIRCUIT_COOLDOWN_SECONDS`, then lets one trial request through. While the circuit is open, the model is skipped and its fallback answers. The breaker is per process, and `/health` shows it under `dependencies.llm.circuits`.

### Rate limits

The free tier gives the primary model (Super-VL) a tight limit that NVIDIA does not publish, and the API sends no `X-RateLimit-*` headers. One live run saw 40 HTTP 429s because each failed call was retried twice on the same model and the answer, repair and grammar calls of a turn then hit it back to back; the retries amplified the burst, the circuit opened, and several turns fell to the fallback. The gateway now controls this per model (`app/llm/rate_limits.py`; state is per `(provider, model)`, in-process and thread-safe, and every model is independent):

1. **Throttle.** `LLM_MODEL_RATE_LIMITS` is a token bucket per model, written `model=RATE/min:BURST` and comma-separated (`/s` is also accepted; BURST defaults to 1). A model with no entry is not throttled. The built-in default is `nvidia/nemotron-3.5-super-vl-120b-a12b=15/min:2`. **That number is a conservative estimate from one measurement (3 calls in about 9 s returned a 429), not a published quota.** Set the variable to change it, or to an empty value to disable every throttle. A call waits for a token for at most `LLM_THROTTLE_MAX_WAIT_SECONDS` (default 1.5); if none is available in that time the request is **not sent** and the fallback answers (outcome `throttled`). With the default, the third primary call of a turn usually goes to the fallback.
2. **Bounded 429 retry.** A 429 is retried at most `LLM_RATE_LIMIT_MAX_RETRIES` times (default 1) on the same model, after `uniform(0, min(LLM_RATE_LIMIT_BACKOFF_MAX_SECONDS, LLM_RATE_LIMIT_BACKOFF_BASE_SECONDS * 2^attempt))` seconds (defaults 1.0 and 5.0). A `Retry-After` header is honoured as a floor; one longer than the cap (or than the time left in `LLM_DEADLINE_SECONDS`) means no retry and the fallback answers. Every retry passes through the throttle again.
3. **Cooldown.** After a 429 that used up its retry (or carried a `Retry-After` too long to wait for), the model is skipped, with no request, for a jittered cooldown: `uniform(c/2, c)` with `c = min(LLM_RATE_LIMIT_COOLDOWN_MAX_SECONDS, LLM_RATE_LIMIT_COOLDOWN_BASE_SECONDS * 2^(n-1))` (defaults 60 and 5), where n counts consecutive cooldowns without a success. A success clears it; requests that were already in flight when the cooldown began do not escalate it. A base of 0 disables the cooldown. Outcome `rate_limit_cooldown`.
4. **Circuit breaker.** 429s do **not** count toward the failure circuit: the cooldown handles them, and the breaker keeps judging timeouts, 5xx and connection errors exactly as before. A circuit-open check runs before the throttle, so a skipped call spends no token.
5. **Optional (advisory) calls** (quality checker, humanizer, concise rewrite) keep their single quick 429 retry, respect the throttle and an existing cooldown, but their own 429 never starts a cooldown, so a background call cannot push users' answers to the fallback.
6. **Hedging** goes through the same gate. A hedge only ever adds a request to the fallback model, never to the rate-limited primary, and a primary that is throttled or cooling down fails in microseconds so no hedge is needed. Streaming uses the same policy.

A skipped call writes no usage row, like a `circuit_open` skip; the fallback's row carries the reason in `error_code` (`throttled` or `rate_limit_cooldown`), and a real 429 is `rate_limited:429` on its own row. `/health` reports `dependencies.llm.rate_limits`, keyed `provider/model`: the configured `limit`, `tokens_available`, `calls`, `successes`, `rate_limited_429`, `retries`, `throttle_waits`, `throttle_wait_seconds`, `throttle_skips`, `cooldown_skips`, `cooldowns_started`, `cooldown_remaining_seconds`. It contains no credentials.

**What is and is not verified.** `tests/test_rate_limits.py` (mocked: a simulated rate-limited server, a virtual clock, 24 threads) and `python -m benchmarks.rate_limit_sim` (an offline simulation of OLD against NEW policy) test the mechanism against a model of the provider. **No live load test has been run** against NVIDIA's endpoint, the real limit may differ from the 15/min estimate, and none of this makes the free tier an SLA. Watch `/health` `rate_limits` (and the share of turns answered by the fallback) after deploying, and tune `LLM_MODEL_RATE_LIMITS`.

**No duplicate user messages.** Retries and fallback both happen inside one `LLM.complete()` call. Conversation history is written once, in `save_metrics`, and only when the turn succeeded. This is covered by `tests/test_llm_streaming_e2e.py::test_fallback_turn_saves_the_user_message_exactly_once`.

### RAG

RAG is unchanged. The Pinecone index, embedding model (`llama-text-embed-v2`), ingestion, chunking and retrieval were not touched, and the knowledge base was not regenerated. Embeddings come from Pinecone, not from the LLM provider, so switching provider has no effect on them.

Retrieved chunks reach the NVIDIA prompt through the same `build_context` node as before, and `sources` (document::topic plus score) are still returned on `/chat`. The system prompt gained one rule: when neither the chart nor the retrieved knowledge covers the question, the model must say so and mark any general view as general.

### Streaming

`LLM.stream()` provides:

- token deltas as they arrive
- retry and fallback **only before the first token**, so two models' output is never spliced into one message
- cancellation through `close()`, which closes the upstream HTTP response and is recorded as `cancelled`
- usage taken from the provider's final usage chunk

`/chat` itself still returns one JSON response, which is what the current frontend (`KundliChatWidget`) consumes; that client has never streamed. Exposing streaming to browsers would also need the output guardrail (`guardrail_out`) to run on partial text. That is a separate change and was deliberately not made here.

## Environment variables

Set these in `ai-core/.env`. `.env.example` could not be edited from this session (its directory is permission-restricted), so copy this block into `.env.example` by hand:

```bash
# ── LLM provider ─────────────────────────────────────────────
LLM_PROVIDER=nvidia                 # nvidia (default) | openrouter | gemini

# ── Personal-data gate (app/safety/data_policy.py) ───────────
AI_CORE_ENV=development             # development | staging | production. UNSET + a hosting-platform variable (RENDER, K_SERVICE, DYNO,
                                    # FLY_APP_NAME, RAILWAY_ENVIRONMENT, VERCEL, AWS_EXECUTION_ENV) = production; an unknown value = production
PERSONAL_DATA_PROVIDER_APPROVED=false  # production only: true = you reviewed the provider's data terms. A free trial endpoint is refused
                                    # in production whatever this says.

# ── NVIDIA (build.nvidia.com) ────────────────────────────────
NVIDIA_API_KEY=                     # nvapi-...  server-side only, never sent to the browser
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_TIMEOUT_SECONDS=25
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b          # shipped default (approved 2026-11-29)
NVIDIA_FALLBACK_MODEL=nvidia/nemotron-3.5-bolt-e4b
NVIDIA_CLASSIFIER_MODEL=poolside/laguna-xs-2.1                # shipped default (approved 2026-11-29)
NVIDIA_CLASSIFIER_FALLBACK_MODEL=nvidia/nemotron-3.5-bolt-e4b # shipped default; empty = the primary
NVIDIA_EVALUATOR_MODEL=nvidia/nemotron-3.5-bolt-e4b
NVIDIA_BENCHMARK_MODEL=mistralai/mistral-large-4-1t-a52b
NVIDIA_LIGHT_MODEL=nvidia/nemotron-3.5-bolt-e4b   # empty = send every intent to NVIDIA_MODEL
NVIDIA_LIGHT_INTENTS=smalltalk                    # comma-separated classifier intents

# ── Reliability (all providers) ──────────────────────────────
LLM_MAX_RETRIES=2
LLM_BACKOFF_BASE_SECONDS=0.5
LLM_BACKOFF_MAX_SECONDS=8
LLM_DEADLINE_SECONDS=120
LLM_CIRCUIT_FAILURE_THRESHOLD=5
LLM_CIRCUIT_COOLDOWN_SECONDS=30
# Per-model rate-limit control (see "Rate limits"). The model entry below is the built-in default; empty disables.
LLM_MODEL_RATE_LIMITS=nvidia/nemotron-3.5-super-vl-120b-a12b=15/min:2
LLM_THROTTLE_MAX_WAIT_SECONDS=1.5
LLM_RATE_LIMIT_MAX_RETRIES=1
LLM_RATE_LIMIT_BACKOFF_BASE_SECONDS=1
LLM_RATE_LIMIT_BACKOFF_MAX_SECONDS=5
LLM_RATE_LIMIT_COOLDOWN_BASE_SECONDS=5
LLM_RATE_LIMIT_COOLDOWN_MAX_SECONDS=60
LLM_MAX_ATTEMPTS_PER_CALL=4

# ── Quality Checker, then Humanizer (both ON by default since 2026-11-29: shadow and live; each independent) ──
# Order: deterministic validation -> Quality Checker (+ one correction for a verified error) -> Humanizer -> post-humanization validation.
NVIDIA_QUALITY_CHECKER_MODEL=nvidia/nemotron-3-ultra-550b-a55b   # independent checker; empty = not configured
QUALITY_CHECKER_MODE=shadow         # off | shadow (default; sampled, background, never changes a reply) | live (gate before the Humanizer)
QUALITY_CHECKER_SAMPLE_RATE=0.1     # shadow only: share of eligible replies checked, 0.0 - 1.0
QUALITY_CHECKER_MAX_CORRECTIONS=1   # live only: correction attempts for a verified CONFIRMED_ERROR, 0 - 2
QUALITY_CHECKER_RECHECK=true        # live only: re-check a validated correction once (never loops)
QUALITY_CHECKER_TIMEOUT_SECONDS=20  # live only: checker / correction call timeout; on timeout the validated reply ships
NVIDIA_HUMANIZER_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b   # shipped default; empty = the main model with the humanizer's own prompt
HUMANIZER_MODE=live                 # off | shadow (records, never applies) | live (default; applies a validated rewrite; "on" = live)
HUMANIZER_TIMEOUT_SECONDS=10        # on timeout the original reply ships
HUMANIZER_MIN_ISSUES=1              # replies with fewer language/repetition issues are not humanized
HUMANIZER_CLEAN_SAMPLE_RATE=0.05    # shadow only: share of already-clean Hindi/Hinglish replies still tried and judged

# ── Usage tracking ───────────────────────────────────────────
USAGE_TRACKER_MAX_RECORDS=5000      # in-memory call records kept per process (oldest evicted); the ledger keeps all
```

### Five-stage configuration (2026-11-29, optimization round)

Every stage has its own model variable. The generic name wins over the older `NVIDIA_*` name, so either works and nothing else changes when one stage's model is swapped. Recommended set, five distinct model ids, each tested live on this key:

```bash
INTENT_MODEL=poolside/laguna-xs-2.1                        # = NVIDIA_CLASSIFIER_MODEL
INTENT_FALLBACK_MODEL=nvidia/nemotron-3.5-bolt-e4b         # = NVIDIA_CLASSIFIER_FALLBACK_MODEL (empty = the primary)
PRIMARY_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b       # = NVIDIA_MODEL (served as private/nvidia/nemotron-3.5-super-120b-a12b)
FALLBACK_MODEL=nvidia/nemotron-3.5-bolt-e4b                # = NVIDIA_FALLBACK_MODEL (only on failure / failed validation)
QUALITY_MODEL=nvidia/nemotron-3-ultra-550b-a55b            # = NVIDIA_QUALITY_CHECKER_MODEL (must differ from the primary)
HUMANIZATION_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b   # = NVIDIA_HUMANIZER_MODEL (empty = the primary)
QUALITY_CHECKER_MODE=shadow                                # the code default stays off
QUALITY_CHECKER_SAMPLE_RATE=0.1
HUMANIZER_MODE=live                                        # the code default stays off
ADMIN_METRICS_TOKEN=                                       # set to enable GET /admin/stage-metrics (X-Admin-Token header)
```

**Approved 2026-11-29:** the six model ids above are now the code defaults (`app/config/settings.py`); every one is still overridden by its own variable, independently. The two switches are NOT changed by this: `QUALITY_CHECKER_MODE` and `HUMANIZER_MODE` stay `off` in code and must be set explicitly (`shadow` and `live` above) wherever the Quality Checker and Humanizer should run. The intent and fallback backups may be the same model (Bolt); the five primary responsibilities are five distinct models. Existing tests pin a simpler fixture topology (`tests/llm_fakes.py`) and `tests/test_five_model_topology.py` pins this one. Benchmarks: `benchmarks/five_stage_bench.py` (roles and pipeline arms), `five_stage_report.py` (comparison tables), raw data in `logs/five-stage/`.

**Response length (approved 2026-11-29).** Simple questions 15-35 words (one message), normal 35-65 words (two or three messages, each at most 20 words, about 60 in total), detailed 65-100 words (four messages, about 65-100 in total). A first pass with 22-word messages averaged 63 normal words with 7 of 15 turns over 65, and a 25-word cap left 4 of 7 detailed answers under 65, so the per-message wording was adjusted once; those figures are in the results below. The first trial used 35-55 and 55-90; its judged helpfulness fell, so the bands were widened. The prompt asks for the direct answer first, then at most one chart reason, and forbids repeated planetary explanations, stock introductions, generic advice and repeated follow-ups. No word limit overrides a chart fact: the prompt says so, and the deterministic trim only drops whole trailing elaboration sentences and always keeps the opening answer. Short answers compress the reasoning to a clause, where an unsupported "because" can appear, so every language style carries an explicit rule against inventing a mechanism the chart does not show (prompt version stays `kundli-chat-2.6`).

**Five distinct models vs shared models.** Measured on the same 84 turns, the five-distinct and the shared assignment (Super-VL for intent and primary, Lightning for fallback and humanizer) are indistinguishable within single-run noise on chart accuracy (0 contradictions shipped in both), intent accuracy (family 94.0% vs 95.2%), language consistency (98.8%), median latency (2.1 s both) and tokens per turn (10.1k vs 9.4k, 6% apart). On the 71 turns no arm had throttled, distinct keeps 100% of simple answers inside 15-35 words (shared 88.9%). The difference is structural: Super-VL's quota on this key is tight (a burst of 3 calls in 9 s returned a 429), and moving the intent stage to laguna cuts the calls Super-VL has to serve from 1.48-1.61 to 1.05 per turn (about a third fewer; measured over 84 turns). In the throttled runs the shared design, which sends the intent call and the answer call to Super-VL back to back, kept tripping that burst limit (18 rate-limit calls in 8 turns at one call per 12 s) where the distinct design saw 3 in 3 turns. Intent is the stage where laguna is as accurate as Super-VL (98.8% family accuracy on 84 labelled turns) and where nothing user-visible depends on its prose. Laguna is not a Hindi writer (judge 2.7/5 on Hindi replies), so it must stay out of the answer roles.

**Why the checker stays in shadow.** On 56 seeded replies the deterministic validator catches 27 of 28 injected chart errors (and every repetition, over-length and wrong-language defect) with no false positive; no LLM checker caught an error the validator missed. The LLM checkers' unique value is relevance (a reply that does not answer the question): Bolt 12/12, Super-VL 11/12, laguna 10/12, Ultra 9/12. Ultra is the quietest on clean replies (2/10 non-PASS vs 5-8/10) but the weakest at chart errors (19/28 vs 25-27/28), slower (2.8 s median) and the first to rate-limit. It is not needed for fact checking; it is kept only because it is the one remaining distinct model.

Per-model rate limits are the operational constraint: the API returns no `X-RateLimit-*` headers, Super-VL returned 429 at about 3 calls per 9 s, and the gateway's retries plus the circuit breaker turn a short burst into several turns answered by the fallback. Benchmarks must be paced (one call per ~10 s per model) and run one arm at a time.

### Live reliability findings (final audit, 2026-11-29; free endpoint, synthetic prompts only)

**Per-model probe** (`ok` out of calls; tiny prompt, one call per second for 12 calls, then bursts of 4 and 8 after a 20 s rest; two passes in opposite model order, so an order effect would show):

| Model | 12 sequential @1/s, pass 1 / pass 2 | burst of 4 | burst of 8 |
|---|---|---|---|
| Lightning 30B | 12 / 12 | 4 / 4, 4 / 4 | 8 / 8, 8 / 8 |
| Bolt E4B | 8 / 12, 8 / 12 | 0 / 4, 1 / 4 | 4 / 8, 2 / 8 |
| Super-VL 120B | 9 / 12, 3 / 12 | 2 / 4, 0 / 4 | 0 / 8, 0 / 8 |

Later the same evening a four-call check at 2 s spacing returned Lightning 4 / 4, Laguna 4 / 4, Bolt 0 / 4 and Super-VL 0 / 4, and two live integration tests failed with "all models failed ... 429" because the primary AND its fallback (Bolt) were both limited. The approved primary (Super-VL) and fallback (Bolt) are the two models the free tier limits hardest; a single run, one account, one evening: it shows the direction, not a quota. No retry or breaker setting fixes a quota; a plan with a contracted rate limit does.

**Retries cost latency.** Over the five final live runs (benchmark pipeline logs), turns with no 429 had a median of 2.3 s and p95 of 6.3 s; turns with one or two 429s had a median of 3.4 s and p95 of 10.3 s (about +1.1 s median, +4 s p95). The retry cap (one 429 retry, jittered, `Retry-After` honoured) bounds this; turning retries off would trade it for more fallback turns.

**The fallback does not rescue a burst.** It is a different model with its own, equally tight limit; when the primary is limited the fallback usually is too (see above), and the turn ends in the "model unreachable" safe reply. Offline simulation (`benchmarks/rate_limit_sim.py`) shows the retry storm is gone; it does not show, and cannot show, that the provider will accept the traffic.

**The "I can't share my internal instructions" reply** (leak guard) has one proven source. The guard (`language.leaks_prompt`, marker `length for this answer:`) fired on the answering model's own text: the small fallback model, Bolt, appends the per-turn control line "LENGTH FOR THIS ANSWER: ONE message, about 15-35 words" to its reply. Evidence: across the benchmark logs, 6 of 92 turns answered by the fallback model ended in that reply and 0 of 897 answered by the primary did; forcing Bolt to be the primary reproduced it live in 4 of the 14 turns it managed to answer, every time with the same marker (the other 34 of 48 turns failed on Bolt's own 429s). The guard is behaving correctly (an echoed control line IS a leak of the prompt); it was added to the marker list on 2026-11-29, so the echo that used to reach users is now blocked. It is not weakened. Options that keep it intact: re-ask once instead of deflecting, or give the fallback a prompt without the label-style length line. Stripping the echoed line and delivering the rest would change the guard from "block" to "redact" and needs an explicit decision.

### Licensing and production use (checked 2026-11-29)

- The free hosted endpoints are governed by the **NVIDIA API Trial Terms of Service** (named on every model card). **Read in full on 2026-11-29** from NVIDIA's own PDF (`assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA API Trial Terms of Service.pdf`, 9 pages): section 1.2 gives access "for limited trial purposes only and without use of the API Service or Generated Content in production"; section 1.4 says "you must have a separate service subscription ... to use the API Service in production" and otherwise "you may only use the API Service for internal testing and evaluation purposes, not in production"; **section 2.6(a) forbids including "confidential information, controlled or sensitive data, including protected health information, personal data (unless expressly permitted by an API Service)"**; section 3.3(iv) says NVIDIA collects User Content and Generated Content "to improve NVIDIA products and services, including AI models", and the content licence in section 6 lets NVIDIA and its service providers use, host, store and modify it. A prompt containing a user's birth date, time and place is personal data, so **real user data must not be sent through the free endpoints at all** (benchmarks use a synthetic chart only), whatever the production-use answer is.
- NVIDIA's **NIM FAQ** (docs.api.nvidia.com/nim/docs/product, page dated 2026-08-06) states that Developer Program access is "for prototyping, research, development and testing purposes only", that production use is "any non-testing activity including activity serving real end-users", and that using NIM in production requires an NVIDIA AI Enterprise license.
- The **model licences** (OpenMDW-1.1 for Super-VL, Lightning, Bolt, Ultra, laguna; the NVIDIA Open Model Agreement for Nano Omni) say the models are ready for commercial use. That covers the model weights (for example self-hosting). It does not turn the free trial endpoint into a production service.
- **Restriction in force (2026-11-29, user decision): the NVIDIA free-tier configuration is not deployed to production.** It may be used for development, testing, benchmarks and demos only.
- Conclusion: a successful call is not a licence. Serving real end users through the free key is not covered by what NVIDIA publishes; commercial eligibility must be confirmed with NVIDIA in writing, or production moved to an NVIDIA AI Enterprise licence, self-hosted open weights, or another provider (OpenRouter and Gemini stay configured for that switch).
- **Production-compatible options (researched 2026-11-29; nothing here is deployed or contracted).**
  1. **NVIDIA AI Enterprise** (the route NVIDIA's NIM FAQ names for serving real end users): list price from NVIDIA's licensing guide is $4,500 per GPU per year (multi-year and perpetual tiers exist), or about $1 per GPU-hour on AWS, Azure, Google Cloud or Oracle marketplaces, plus the cloud instance cost. The FAQ does not say whether serving the open weights outside NIM (vLLM, SGLang, TensorRT-LLM) needs it; confirm with NVIDIA.
  2. **Self-hosting the open weights** (OpenMDW-1.1 cards say commercial use is allowed). Hardware stated on the cards: Lightning 30B-A3B on 1 H100 (or DGX Spark) in NVFP4; Super-VL 120B-A12B on 2 H100, 1 H200 or 1 RTX PRO 6000; Ultra 550B-A55B on 4 B200 (or 8 H100); Bolt E4B is a 6 GB GGUF; laguna-xs-2.1 is 33B total / 3B active (BF16 weights are about 66 GB; FP8/INT4/GGUF builds exist). Ultra is the expensive one: it is a shadow-only checker, so a smaller checker or hosted calls would be cheaper than four B200s.
  3. **Another inference provider.** Together AI lists Super-VL as serverless ($0.15 in / $0.50 out per million tokens, id `nvidia/NVIDIA-Nemotron-3.5-Super-VL`) and Ultra as dedicated-endpoint only (contact for pricing); Ultra is also reported live on DigitalOcean, GMI Cloud, Bitdeer and Fireworks/DeepInfra/CoreWeave/Nebius per third-party listings. Lightning and Bolt serverless availability was not confirmed. Each provider's own terms and data-retention policy must be read before use. OpenRouter and Gemini stay configured as the existing switch-back.
- **Laguna XS 2.1 (third party, checked separately).** Licence: OpenMDW-1.1 on the Hugging Face card ("use it, modify it, and build commercial products on it"; the grant is "without restriction", with a duty only to keep the licence text and notices when redistributing, a patent-suit termination clause, and no warranty). The card says it is "designed for software engineering and agentic coding" and the user must confirm it is appropriate for their application; it is used here only to label an intent as JSON, not to write user-facing text. Poolside's published usage text is its Terms of Use (the "Acceptable Use Policy" URL serves them): they govern Poolside's own hosted API, not the weights, and include a ban on resale as a standalone offering, an 18+ account-holder rule, an output-reliance disclaimer, a training-on-content default unless you opt out, and a restriction on sensitive categories such as health or payment data. NVIDIA's hosted laguna endpoint is a separate service whose own terms (the same trial terms as every free endpoint) apply; NVIDIA's page for it was not read, and Poolside's pages do not list NVIDIA as a host. Poolside's own API is a paid option ($0.10 in / $0.20 out per million tokens, from its launch post); OpenRouter offered it free for a limited time. Because a user's birth details and questions reach whichever host runs the intent call, the host's data-use terms matter more than the licence for this stage.
- **Provider data handling (researched 2026-11-29; provider-owned pages only, several not fully readable).** Together AI's Terms of Service (section 4.1, updated 2026-05-19) lists "birth dates" among sensitive personal data a customer must not send, which conflicts directly with this product's prompts; it offers a zero-data-retention setting and says it does not train on customer data without opt-in. Fireworks AI's data-handling page says it does not log or store prompt or generation data for open models without opt-in (its privacy notice reads more broadly; its commercial terms were not read). DeepInfra's Terms of Service section 7(b) promises no training on and no retention of customer data beyond what a request needs, for models it hosts. Baseten's DPA section 4.4 promises no training on customer personal data, and a zero-retention posture defined in a Security Practices page that was not read. Poolside's own API: its Terms of Use (2026-07-21) say content may be used for training unless the user opts out, and bar "highly sensitive information" processing without written permission. None of the pages read mentions India's DPDP Act. Per-provider legal review and a signed data-processing agreement are required before any of them receives real users' prompts. Which providers serve which of the five models was not confirmed beyond Together (Super-VL serverless, Ultra dedicated) and Fireworks (Super-VL, Lightning and Ultra listed).
- **Laguna and birth details.** No model, Laguna included, receives the user's name, date, time or place of birth, or exact degrees (see "Personal-data flow" below). The intent call sends only the user's last three messages with dates, times, e-mail addresses and phone numbers replaced. CORRECTION (2026-11-29): an earlier version of this paragraph said only the primary call carried the chart block. In fact the Quality Checker, the correction call and the evaluator also embed it, so the minimisation is applied where the block is BUILT (`render_prompt_block`) and, as a second line of defence, to the user-role text of every request in the gateway. Through NVIDIA's free endpoints the trial-terms clauses above apply to every model; in production the gateway refuses to call them at all.
- Status flags on the cards: Super-VL is described as "early-access", Lightning is "1.0-preview", Bolt says it is "intended primarily for customization and post-training rather than direct production inference", laguna is "not owned or developed by NVIDIA". Several models retired during this project (Llama 3.x, Mixtral: HTTP 410), so a pinned id can disappear without notice.

The shadow roles run in a separate small background pool (`SHADOW_MAX_PENDING`, 50 jobs); when it is full a sample is dropped, never run on the request thread. `/health` reports `dependencies.background` (queue depth, drops, failures, memory). Read the results with `python -m scripts.shadow_report`.

The OpenRouter variables (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, …) are unchanged and are still read whenever `LLM_PROVIDER=openrouter`. The existing per-user limit (`RATE_LIMIT_PER_MINUTE`, enforced in Redis) still applies to `/chat`.

### Chart reasoning checks (2026-11-29 remediation)

`app/evaluation/chart_reasoning.py` turns the reasoning in a reply into typed claims and judges them against the immutable chart facts: `influence_target` ("Saturn's influence from the 4th on the 7th"), `aspect_pair` ("the Moon and Mars aspect"), `strength` ("your 7th house is strong"), `foreign_prediction`, `causal_link` ("because Rahu is in the 3rd") and `dasha_transition` ("Antardasha changes from Mercury to the Sun"). They use the same statuses as `chart_claims`, so the validate node repairs or strips a contradicted or unsupported one with no new plumbing, and the humanizer's rewrite guard rejects a rewrite that adds any of them or states a chart fact about a graha the original never named.

- **Mathematics, not opinion:** aspects are recomputed from house arithmetic (Parashari offsets), lordship from the sign table, dignity (exalted, debilitated, own sign) from a fixed sign lookup. `tests/test_chart_reasoning.py` proves each against an independent recomputation for every graha and every house.
- **Project policy rules, not astrological facts** (`app/kundli/chart_rules.py`; they need an astrologer's sign-off): house strength is accepted only through dignity of the occupants and lord; "settle abroad" needs an accepted indicator (a graha in the 12th; the 12th lord in the 4th, 9th or 12th; the 9th lord in the 12th) AND the reply must name it; which houses and significators a topic is read from; and one stance per decision question ("switch jobs", "own business", "abroad") derived once from the chart and given to the model on the current question in English (`app/prompts/chart_stance.py`), so English, Hinglish and Hindi answer the same way.
- **Three tiers, kept apart in code (`CLAIM_TIER`, `POLICY_RULES`):** FACT (engine-computed placements and dasha dates, aspect/lordship/dignity arithmetic: true or false), TRADITION (classical readings; schools differ; not judged, only the facts beneath them are checked), POLICY (the product's own conventions, listed in `POLICY_RULES`; `SIGNOFFS` is empty until an astrologer reviews each one, and the configuration check says so). Every validation report carries `findings_by_tier`, so a reviewer can see whether a correction came from a fact or from a policy.
- **Known limits:** relevance is tested, not wisdom (a cited factor that belongs to the topic passes even if the reading is arguable); a vague "influence" with no link is unsupported, not false; the Quality Checker and review remain the only cover for tone and judgement.

### Configuration check

`python -m scripts.verify_config` (also run at startup, reported under `/health` `dependencies.llm.configuration`) prints what actually resolved for each of the five responsibilities, where each value came from (`default`, the generic variable or the legacy one), and a problem for anything that disables a responsibility or removes its independence (mode `off`, a checker equal to the primary, a fallback equal to the primary, validation in `log` mode). A mistyped mode no longer disables a role silently: it falls back to the default and logs a warning. Deterministic chart validation has no switch.

### Benchmarks and databases

A benchmark must never write to a database. ai-core's usage and evaluation sinks use `AI_USAGE_DATABASE_URL`, falling back to `DATABASE_URL` (the backend's Postgres), and python-dotenv does not override an existing variable, so every benchmark and probe script sets both to an empty string before any app module loads (`tests/test_benchmark_isolation.py` fails for a new script that drives the app without it). `python -m scripts.audit_benchmark_rows` is a read-only audit (it runs in one server-enforced READ ONLY transaction, which also works through the Supabase pooler that ignores session options, and prints counts only) of what earlier runs may already have written. Evaluation databases should be disposable and local.

### Personal-data flow and minimisation (2026-11-29)

```
 user ──question, birth form──▶ Tredev backend (own infra; Postgres holds the birth details; computes the chart)
                                      │ chart facts (+ birth, name) ─────────────────────────────┐
                                      ▼                                                          │
 ai-core /chat ◀──────────────────────────────────────────────────────────────────────────────────┘
   │  Upstash Redis (3rd party): chat history (the user's words + our replies; SESSION_TTL_SECONDS, 7 days) and the chart cache
   │     (chart facts INCLUDING exact degrees, no name or birth fields; CHART_CACHE_TTL_SECONDS, 24 h)
   │  Pinecone inference (3rd party): the question, birth-cued data and contact details removed, to embed it
   ▼
 ── data-policy gate, before EVERY model call (app/safety/data_policy.py) ───────────────────────────────────────────
    production + free trial endpoint  → refused, not configurable          production + other provider → refused
    unless PERSONAL_DATA_PROVIDER_APPROVED=true (an operator attestation that its data terms were reviewed)
 ── gateway scrub: user-role text loses e-mail, phone, and any date/time after a birth cue ─────────────────────────
   ├─ Intent  (Laguna; backup Bolt)  last 3 USER messages, dates/times/e-mail/phone replaced; no chart, no replies
   ├─ Primary (Super-VL; fallback Bolt)  system prompt + chart block + the user's words
   ├─ Quality Checker (Ultra, shadow)    chart block + question + reply        ┐ the chart block is the same
   ├─ Correction / Evaluator (Bolt)      chart block + question + reply        ┘ minimised form (below)
   └─ Humanizer (Lightning)              the reply (+ the question for the comparison sample)
 Logs (logs/ai-core.jsonl, console): ids, counts, model names, error types; never question or reply text, never birth data
 Postgres (usage / evaluation): token counts, scores, latency, user_id, conversation_id, error_type/message (<=500 chars);
    migrations 045/046 state that no prompt or reply text is stored
```

What the chart block carries (`app/kundli/chart_facts.py`): lagna sign, planets with sign / house / nakshatra-pada, houses, lords,
dignities, aspects, conjunctions, the running Mahadasha and Antardasha with month-year dates, yogas and doshas. It does NOT carry
the name, the date, time or place of birth, or any degree (a lagna degree alone fixes the birth time to a few minutes), and it says
so to the model. The local validator keeps the degrees; it never leaves the process.

Residual risk, stated plainly: a chart is still a quasi-identifier. The running Mahadasha dates and the Moon's nakshatra narrow the
birth date to a few days of a year, and free text the user types (a place name, a name) is not removed (only dates, times, e-mail
and phone numbers are). This protects against sending the obvious identifiers; it is NOT a substitute for a provider whose terms
allow personal data, a signed data-processing agreement, and a retention decision for Redis and Postgres.

Not covered by this code (separate decisions): Upstash Redis keeps the chart cache (exact degrees) and chat history for their TTLs; Pinecone receives the redacted question; the Tredev backend is the system of record for birth details.

## API changes

`POST /chat`: the request is unchanged, and so is every existing response field. `usage` gained four optional fields:

| Field | Meaning |
|---|---|
| `usage.provider` | `nvidia`, `openrouter`, … |
| `usage.fallback_used` | the answer came from the fallback model |
| `usage.token_source` | `provider` (counts reported by the upstream), `estimated` (the upstream reported nothing, so `input/output/total_tokens` stay `null` and `estimated_total_tokens` holds a ~4 chars/token estimate), or `unavailable` |
| `usage.estimated_total_tokens` | set only when `token_source` is `estimated` |

`GET /health`: `dependencies.llm` now reports `provider`, whether that provider is `configured`, the `models` and `fallbacks` for each role, and `circuits` (the breaker state per model).

## Token Meter

- Every attempt is recorded, including failed retries. Each record carries: input, output and total tokens; model; provider; latency; success; `fallback_used`; a normalised `error_code` (for example `rate_limited:429` or `timeout`); `attempt`; `streamed`; `token_source`; timestamp; and `request_id`, `user_id` and `session_id`, the same identifiers as before.
- **Fixed during this work:** the Postgres insert used `ON CONFLICT (request_id, role) DO NOTHING`. When the primary model failed, its failure row landed first, and the successful fallback row was then discarded. The Token Meter therefore under-reported exactly the turns that used the fallback. The insert now upserts, and only over a non-success row. The surviving row keeps `fallback_used = true` and the primary's `error_code`, so admins can see what triggered the fallback.
- **No database migration is needed.** No columns were added. The new fields (`token_source`, `attempt`, the estimates) go to the JSONL ledger, and estimates never go into the token columns. The admin UI already groups by provider and model (`aiUsageRepository.getModelUsage`), so `nvidia` rows appear per model with no backend or frontend change.
- **Cost:** NVIDIA models have no `MODEL_PRICES` entry, so estimated cost is $0 and `actual_cost_usd` is `NULL`. The Token Meter's existing banner then says "no actual billing amount — on a free tier nothing is charged". Free usage is never presented as spend.

## Testing

```bash
cd ai-core
python -m pytest --deselect tests/test_integration.py      # offline, deterministic (mocked endpoints)
python -m pytest tests/test_integration.py                 # live: uses the active provider
python -m scripts.smoke_nvidia                             # live capability probe, the 3 models
python -m scripts.test_connections                         # live round-trip via the gateway
python -m benchmarks.run --mock                            # harness self-check, offline
python -m benchmarks.run                                   # live benchmark, 220 cases x 3 models
```

**Redis integration was validated against a local compatibility shim, not real Upstash.** The project's Upstash account is over quota, so `tests/test_integration.py` was run against a loopback, Upstash-REST-compatible server backed by fakeredis (real Redis command semantics), pointed at through `UPSTASH_REDIS_REST_URL` / `_TOKEN` in the test process only. That proves the application's Redis usage against Redis semantics; it does not prove the Upstash service, its quota behaviour, latency or its REST encoding quirks. Re-run the file against a real Upstash database before any production claim. The shim is not part of the repository.

**Backend migrations** are tested by `backend/tests/migrations.chain.test.ts` (`npm run test:migrations`), which refuses any non-loopback `DATABASE_URL`: a fresh empty database takes the whole chain, and two databases built in the old production shape (051 applied with the `price_paise` column, 052 recorded or still pending) upgrade with their data intact.

Test files added: `tests/test_llm_gateway.py` (providers, routing, error normalisation, retries, fallback, circuit breaker, capability downgrade, tool calls, token accounting), `tests/test_llm_streaming_e2e.py` (streaming, cancellation, RAG prompt integration, fallback without duplicate history, graceful total failure, the `/chat` contract the widget reads, the per-user 429, `/health`) and `tests/test_benchmark_harness.py`.

## Benchmark suite

`benchmarks/` holds the dataset and the harness.

- **Dataset:** 220 cases. 35 general, 40 RAG (12 of them unanswerable from the given sources), 30 reasoning, 25 coding, 35 multilingual (Hinglish, Hindi, Tamil, Bengali, Marathi, Gujarati, Telugu), 30 function calling (8 that must *not* call a tool), and 25 image cases. Images are rendered deterministically with Pillow.
- **Runs:** every model gets identical messages, tools, temperature (0.2) and `max_tokens` (900). Cases run case-major, so a slow period on the endpoint affects all models equally. Each model is pinned with no fallback. Cases marked for consistency run twice.
- **Judge:** an optional judge model that is not under test (default `nvidia/nemotron-3.5-super-vl-120b-a12b`; `nemotron-3-super-120b` and `mistral-large-2` return 404 for this account).
- **Kept out of the Token Meter:** benchmark calls are not written to the usage ledger.
- **Output:** results go to `logs/benchmarks/<timestamp>/`, as `results.jsonl`, `summary.json` and `report.md`. The report covers pass rate per category, RAG groundedness, tool-call accuracy, reply-language accuracy, judge scores, consistency, latency (mean/p50/p95) and reported tokens. It does not show costs.
- **Scale:** a full run is about 723 generation calls plus about 660 judge calls. At the default `--rpm 30` that is roughly 45–60 minutes.

## Deployment

1. Create an API key at <https://build.nvidia.com> and set `NVIDIA_API_KEY` in the ai-core environment (Render or the server's `.env`). Keep it server-side only. The browser talks to `/chat`, never to NVIDIA.
2. Set `LLM_PROVIDER=nvidia`. It is the code default, but an existing `.env` that names another provider overrides it.
3. Run `python -m scripts.smoke_nvidia`, then `python -m scripts.test_connections`.
4. Restart ai-core and check `GET /health`: expect `llm.provider = "nvidia"` and `configured: true`.
5. Watch the admin Token Meter's Models tab. `nvidia` rows should appear for each model.

No backend or frontend deploy is required.

## Rollback

- **Switch provider (instant, no code change):** set `LLM_PROVIDER=openrouter` and restart ai-core. All roles go back to the `OPENROUTER_*` models.
- **Keep NVIDIA but drop the light route:** set `NVIDIA_LIGHT_MODEL=` (empty).
- **Code rollback:** ai-core is not tracked in git yet, so commit it before deploying, so that a code rollback is a `git revert`.

## Known limitations

- **Mistral Large 4 is too slow on the free tier to serve live chat** (77–181 s per reply). Its JSON, tool and vision support could not be verified because every probe timed out.
- **Lightning can misstate chart placements.** In a live turn it implied Jupiter was in the career (10th) house when the chart has `Jupiter=Scorpio/H3`. The deterministic contradiction checker (`evaluator.check_kundli_contradictions`) only parses explicit "X in your Nth house" claims and did not catch this indirect phrasing.
- **Turn latency is about 11–16 s, but only about 5 s of that is model time.** The 3 calls are classifier ~1.5 s, answer ~1.3 s and judge ~2 s. The rest is Redis, Pinecone and metrics I/O that existed before this change. Lowering `EVALUATION_SAMPLE_RATE` takes the judge call off most turns.
- **Breaker state and learned capabilities are per process.** They are not shared through Redis.
- **Free-tier rate limits are not published per account.** Heavy traffic will hit 429s. The gateway backs off and falls back, but the free tier is not a production SLA.
- **Images are supported at the gateway and in the benchmark only.** The chat widget has no image upload, so "image queries" are not reachable from the UI yet.
- **The browser cannot stream.** Streaming exists at the gateway level only (see above).
- **Per-user limits fail open when Redis is down.** This is the existing behaviour.
