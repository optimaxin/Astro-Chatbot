# Tradeva Phase 5F.1 — Pre-Live-Evaluation Audit

No external LLM call was made to produce this document. Every value below was read from the live,
resolved `settings` object in this dev environment (never from `.env`'s raw text) or from source code
directly.

## 1. Current LLM Provider Configuration (resolved, not assumed)

| Setting | Value |
|---|---|
| Active provider (`active_provider()`) | `nvidia` |
| `settings.deployment_env` | `development` |
| `settings.nvidia.configured` | `True` (an `NVIDIA_API_KEY` is set) |
| `settings.anthropic.configured` | `True` (an `ANTHROPIC_API_KEY` is also set in this dev environment) |
| `settings.flags.humanizer_provider` | `nvidia` |
| `settings.flags.quality_checker_mode` | `shadow` |
| `settings.flags.humanizer_mode` | `live` |

## 2. Model IDs by Role (resolved)

| Role | Model |
|---|---|
| Primary (`ROLE_MAIN`) | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Fallback (main + image + "light" intents) | `nvidia/nemotron-3.5-bolt-e4b` |
| Classifier (`ROLE_CLASSIFY`) | `poolside/laguna-xs-2.1` |
| Classifier fallback | `nvidia/nemotron-3.5-bolt-e4b` |
| Evaluator (`ROLE_EVALUATE`, RAG groundedness judge) | `nvidia/nemotron-3.5-bolt-e4b` |
| Quality Checker (`ROLE_QUALITY`) | `nvidia/nemotron-3-ultra-550b-a55b` |
| Humanizer (`ROLE_HUMANIZE`) | `nvidia/nemotron-3.5-lightning-30b-a3b` |
| Benchmark-only (never routed to by production traffic) | `mistralai/mistral-large-4-1t-a52b` |

**Correction to an assumption carried in earlier phases' prose**: the classifier's model is
`poolside/laguna-xs-2.1`, not a Nemotron model — confirmed by reading `app/config/settings.py:225-227`
directly. This does not affect any Phase 1–5 finding (none depended on the classifier's specific model
id), but is noted here because a live evaluation run's per-role model log must show this correctly,
not a copy-pasted assumption.

## 3. Anthropic Confirmed Functionally Disabled (brief F1.3)

An `ANTHROPIC_API_KEY` IS present in this dev environment (`settings.anthropic.configured == True`),
but `settings.flags.humanizer_provider == "nvidia"` — the only opt-in switch that would route the
Humanizer role to Claude. **No code path in this codebase sends a chat-pipeline call to Anthropic
unless an operator explicitly sets `HUMANIZER_PROVIDER=anthropic`**, confirmed by reading
`app/llm/llm_factory.py:206` (`if settings.flags.humanizer_provider == "anthropic" and ...`) — the
only such gate in the file. A live evaluation run under the current, default configuration will not
call Anthropic at all. This will be re-confirmed at the start of execution (not merely asserted here)
by logging `settings.flags.humanizer_provider` at the top of the run's own output.

## 4. Quality Checker Is in `shadow` Mode — a Finding the Brief Did Not Anticipate, Surfaced Here

`settings.flags.quality_checker_mode == "shadow"` (the default). Read `app/nodes/quality_check.py:205-
223`: in `shadow` mode, the checker runs on only a SAMPLE of turns, asynchronously, and **never alters
the shipped reply** — only `live` mode's `_live()` path can trigger `qc_correction.py`'s rewrite.
**This means the Phase 1 directness-correction mechanism and the Phase 4A chart-correction-framing
fix's interaction with the Quality Checker are not visibly exercised in a live run under today's
default configuration** (the chart-claim validator itself, `chart_claims.py`, is a SEPARATE,
always-on, deterministic check — unaffected by `quality_checker_mode` — so Phase 4A's actual fix IS
still exercised on every turn; only the Quality-Checker-triggered REWRITE path is gated by this flag).
**Per the brief's explicit instruction ("Do not change provider configuration to make evaluation
easier"), this mode is NOT changed for the live evaluation.** The live run will therefore measure the
system exactly as a real user would experience it today, including this gating — and this document
records the gating so a reader of the eventual results does not mistakenly conclude the Quality
Checker's correction path was absent or broken.

## 5. Existing Evaluation Scripts and Fixtures Inspected for Live-Call Risk

- `benchmarks/phase2_conversation_cases.py`, `benchmarks/phase3_consolidated_eval.py` — both confirmed
  (again) to contain **zero** LLM client construction or network call; every case calls a pure function
  (`resolve_reference`, `validate_reply`, `repeats_recent`, `scoped_session`, etc.) directly. Safe to
  import for case-ID/text reuse without risk of an accidental call.
- `benchmarks/hinglish_quality/` (`data_english.py`, `data_hindi.py`, `data_hinglish_astro.py`,
  `data_hinglish_chat.py`, `rules.py`) — pure data + a deterministic `check()` function. Confirmed
  no network code.
- `tests/llm_fakes.py` (`FakeClient`, `use_nvidia`) — a test double; constructing it does not reach the
  network. Any test file that uses it (the vast majority) is safe by construction.
- `tests/test_integration.py` — the one standing exception (`@needs_openrouter`), which does not
  reliably skip in this dev `.env` (both NVIDIA and OpenRouter are configured). **Not touched, not
  imported, not run** — unchanged standing rule since the Phase 1 incident.
- `scripts/qc_human_eval.py`, `scripts/phase3_human_eval_prep.py` — read; both are offline data-prep
  utilities (format/export existing recorded data), neither makes a live call.

**No script in this repository, other than the real chat pipeline itself
(`app.graph.chatbot_graph.run_turn`) invoked deliberately, would make a live call.** A live evaluation
run's ONLY source of real API calls is `run_turn` itself, called the number of times this plan's
case/turn count specifies — nothing runs implicitly or by accident.

## 6. Comparing Phase 4 Baseline vs Phase 5 Candidate Without Overwriting Either

The working tree currently holds ONLY the Phase 5 candidate state (Phase 4's state is not separately
materialized anywhere). To compare both without touching the live, uncommitted working tree:

**Proposed method**: `git worktree add` a second, isolated checkout of the SAME uncommitted working
tree state, then REVERT only the Phase 5-specific diff in that second worktree (the three files listed
in `PHASE5_PHASE4_COMPARISON.md`: `app/nodes/topic_memory.py`, `benchmarks/phase2_conversation_cases.py`
case text, `tests/test_conversation_continuity.py`) to reconstruct the exact Phase 4 end-state, using
`git stash`/`git diff`/patch application — never `git checkout --`/`git reset` on the PRIMARY working
tree, and never touching the primary tree's own uncommitted state. This has been verified as POSSIBLE
(the exact 3-file diff is small and fully known) but has **not been executed** — it is the first actual
step of F3, gated behind approval like everything else in this document.

## 7. No Production Data Confirmed

Every case in `PHASE5_LIVE_BENCHMARK_SELECTION.md` traces to a synthetic fixture (`Chart-Pisces`/
`Chart-Virgo`, both fabricated in Phase 0, confirmed never matching any real user) or a synthetic
question bank (Phase 0's 150-case roster, also fabricated for this project). No real user id, birth
detail, or conversation is read or referenced anywhere in this plan.

## 8. Proposed API Usage and Cost Budget

See `PHASE5_LIVE_EVALUATION_BUDGET.md` for the full, itemised proposal.

## 9. Rate Limits, Retries, Timeouts, Failure Handling (resolved from `settings.reliability`)

| Setting | Value |
|---|---:|
| `model_rate_limits` | `nvidia/nemotron-3.5-super-vl-120b-a12b=15/min:2`, `nvidia/nemotron-3.5-bolt-e4b=15/min:2` |
| `max_attempts_per_call` | 4 |
| `max_retries` | 2 |
| `rate_limit_max_retries` | 1 |
| `backoff_base_seconds` / `backoff_max_seconds` | 0.5 / 8.0 |
| `rate_limit_backoff_base_seconds` / `_max_seconds` | 1.0 / 5.0 |
| `rate_limit_cooldown_base_seconds` / `_max_seconds` | 5.0 / 60.0 |
| `circuit_failure_threshold` / `circuit_cooldown_seconds` | 5 / 30.0 |
| `deadline_seconds` (whole-turn) | 120.0 |
| `hedge_after_seconds` | 6.0 |
| `nvidia.timeout_seconds` (per HTTP call) | 25.0 |

These are the project's own, pre-existing, unmodified values — **not changed for this evaluation**, per
the brief's explicit instruction not to alter provider configuration to make evaluation easier. A live
run will be bounded by them automatically (e.g., the primary model's 15-requests-per-minute rate limit
naturally paces the run; no separate external rate limiter needs to be built).
