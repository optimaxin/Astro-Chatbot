# Tradeva — Complete Conversational Intelligence & Astrology Accuracy Audit

**Scope:** Audit-only. No application code, prompts, configuration, dependencies, or infrastructure were modified, installed, committed, pushed, merged, or deployed in the course of this audit. This document is the only new file created.

**Date:** 2026-12-04
**Auditors:** 7 parallel read-only subsystem audits (lifecycle, LLM/astrology reasoning, context/memory, Hinglish+Quality Checker, Humanizer+bubble delivery, safety/security, benchmarks/tests), synthesized into this report.

**Repositories inspected:**
- Parent repo: `d:\TredevAstro` (branch `fix/kundli-chat-sequential-bubbles`, HEAD `394cb95`) — contains `web/frontend` (the live chat UI) and `backend` (Node/Express, used for auth/kundli-PDF/premium-reports/human-astrologer-chat, **not** the AI chatbot path).
- Nested repo: `d:\TredevAstro\ai-core` (branch `feat/nvidia-kundli-chatbot`, HEAD `6eb9cd3`) — the Python/FastAPI AI pipeline. **Has substantial uncommitted working-tree changes** (listed below) which this audit deliberately evaluated as-is, since they represent the current real behavior of the service.
- Nested repo: `d:\TredevAstro\playground` — not part of the production chatbot path, out of scope.
- `ai-core-main-verify/` and `ai-core-recovered/` at the parent root are backup/verification copies, not the live service — excluded from this audit.

**ai-core uncommitted changes at time of audit** (`git status` inside `ai-core`):
modified: `app/config/settings.py`, `app/evaluation/chart_claims.py`, `app/evaluation/chart_relations.py`, `app/evaluation/hinglish_style.py`, `app/evaluation/post_rewrite.py`, `app/evaluation/rewrite_guard.py`, `app/llm/llm_factory.py`, `app/llm/providers/anthropic_fallback.py`, `app/nodes/humanize.py`, `benchmarks/humanizer_study.py`, `scripts/qc_human_eval.py`, `tests/conftest.py`, `tests/test_factual_integrity.py`, `tests/test_five_stage.py`, `tests/test_hinglish_style.py`, `tests/test_quality_gate.py`; untracked: `.claude-flow/`, `docs/experiments/`, `docs/human-eval/phase3-2026-12-01/`, `scripts/phase3_human_eval_prep.py`, `tests/test_app_startup.py`. No file was modified, staged, committed, or reverted during this audit; this state was preserved throughout.

**Note on stray root files:** `ai-core/` root contains a handful of zero-byte files with odd names (`$(curl`, `2`, `HTTP`, `None`, `bool`, `fallback`, `int`, `str`, `dict[str`, `list[str]`, `tuple[dict[str`, `tuple[str`, `len(identity)`). These are not source files — they are harmless artifacts almost certainly created by an earlier shell command whose arguments (a Python type-annotation string or similar) were word-split and each token was used to create a file. They carry no application logic and were not opened or executed. Recommended as a P3 hygiene cleanup item, not a security finding.

---

## 1. Executive Summary

Tradeva's AI Kundli chatbot is a mature, heavily-guarded LangGraph pipeline (`web/frontend` → FastAPI `ai-core` service, entirely bypassing the Node backend for chat). The engineering team has already built substantial, genuinely effective defenses against the most dangerous failure mode — **chart hallucination** — via a deterministic claim-extraction-and-verification layer that checks every placement, lordship, Dasha date, dosha and aspect claim the model makes against the real Swiss-Ephemeris-computed chart data, with regeneration/stripping on contradiction. Privacy controls (data minimization, a fail-closed Anthropic approval gate, API-key redaction in logs) are solid. The emergency safety layer (self-harm, violence, poisoning, abuse) is deterministic, ordered ahead of everything else including prompt injection, and has an explicit output-side backstop.

**However, the actual user complaints audited here — robotic, repetitive, generic Hinglish responses that dodge the literal question — are not bugs in the guards. They are gaps the guards were never designed to close**, because the entire validation architecture is built to catch *false* claims, not *vague, generic, or off-topic* ones. A response can be 100% chart-accurate and still be exactly the kind of non-answer the product brief complains about, and nothing in the pipeline will touch it.

Three confirmed, specific root causes explain the majority of the reported bad experiences:
1. **No guard anywhere checks whether a response actually answers the literal question asked.** The Quality Checker's `relevance` check is capped at `POSSIBLE_ISSUE` and is explicitly "recorded, never blocks." This directly explains the marriage-age case (Case A/B/C below).
2. **There is no topic-continuity or pronoun-resolution mechanism.** Follow-up coherence currently survives only because the same literal keyword ("shaadi") happens to recur in each user message; a differently-worded follow-up has no structural safety net and depends entirely on an LLM reading raw history correctly.
3. **The user's own name is never captured or stored anywhere in the system** — not withheld for privacy, but architecturally dropped at the very first data-ingestion step. No prompt change could fix the "Mera naam bta" case without first adding a field to carry it through.

A secondary, confirmed finding: one of the four reported "boilerplate phrases" (the generic love/marriage follow-up question) is a **literal hard-coded fallback template** in `app/prompts/followup.py:194`. The other three are not found anywhere in source — they are undetected generic phrasing the model produces despite explicit prompt instructions banning it, which the deterministic filler-phrase filter does not currently catch.

The architecture also carries real, confirmed redundancy: three independent LLM rewrite passes all do "fix the wording" (language-quality correction, concise-rewrite, humanizer), and two independent LLM judges both re-check factual correctness against the chart on the same turn — a defense-in-depth design choice, but a real latency/cost cost with no evidence it improves outcomes beyond what the deterministic validator already guarantees.

Security and privacy posture is good: no hardcoded secrets, PII withheld/redacted/scrubbed before every external call, Anthropic gated behind a fail-closed production approval flag (off by default), and the only cross-user isolation risk is a documented legacy rollback path (`AUTH_MODE=off`) that is **not** the default. A second, real (not hypothetical) same-user bug exists: omitting `session_id` collapses all of a user's concurrent conversations onto one Redis key, mixing unrelated chat histories.

Testing infrastructure is large (1,328 test functions) and excellent at what it tests — chart-fact correctness, hallucination guards, repetition, gender-neutrality — but **confirmed to never have run a real human evaluation**: every human-rating package across three audit phases is a blank, unfilled scaffold. The dimensions the product brief actually cares about (naturalness, empathy, "did it answer the question," the specific marriage-age follow-up scenario) are either untested or defined only as an LLM-judge rubric that has itself never been validated against real text by a human.

---

## 2. Actual Current Architecture

Verified from source, not assumed. The system is **not** a single flat pipeline; it is a LangGraph state machine with 12 top-level nodes, several of which (`validate_reply` in particular) are themselves internally a ~9-stage sub-pipeline.

**Components, by layer:**

| Layer | Location | Role |
|---|---|---|
| Chat UI | `web/frontend/src/sections/KundliSection/KundliChatWidget.tsx`, `bubbleDelivery.ts` | Renders bubbles, paces their reveal |
| Frontend↔ai-core transport | `web/frontend/src/services/aiCoreService.ts` | SSE client to `ai-core` directly — **bypasses the Node backend entirely for AI chat** |
| API layer | `ai-core/app/api/server.py`, `schemas.py`, `auth.py` | Identity resolution, chart resolution, SSE framing |
| Orchestration | `ai-core/app/graph/chatbot_graph.py`, `app/state/chatbot_state.py` | LangGraph node graph (§3) |
| Safety (pre) | `app/nodes/safety.py`, `app/safety/*` | Emergency/injection/off-topic screening, first node in the graph |
| Context/memory | `app/nodes/context.py`, `conversation_gate.py`, `clarify.py`, `app/memory/redis_memory.py` | History retrieval, cold-start clarification |
| Intent classification | `app/nodes/classifier.py` | Hybrid keyword + LLM intent/follow-up detection |
| Retrieval | `app/nodes/rag.py`, `app/rag/*` | Knowledge-base grounding, Pinecone, timeout-bounded |
| Chart engine | `app/kundli/kundli_service.py`, `chart_facts.py`, `chart_rules.py`, `chart_snapshot.py` | Deterministic Swiss-Ephemeris-derived facts — **the only source of astrology truth** |
| Prompt construction | `app/prompts/builder.py` + ~14 supporting modules | Assembles the final system/user messages |
| Primary generation | `app/nodes/generate.py`, `app/llm/*` | The user-facing answer call (NVIDIA) |
| Post-generation validation | `app/nodes/validate.py` (9 internal sub-stages), `app/evaluation/*` | Claim extraction/verification, repair, language gate, repeat guard, follow-up |
| Conciseness | `app/nodes/concise.py` | Length trimming (LLM-assisted) |
| Quality Checker | `app/nodes/quality_check.py`, `qc_correction.py`, `app/prompts/roles/quality_checker.py` | Independent second-model factual/style re-check |
| Humanizer | `app/nodes/humanize.py`, `app/prompts/roles/humanizer.py` | Optional language-polish rewrite (NVIDIA by default, Claude Sonnet opt-in) |
| Safety (post) | `app/nodes/safety.py::guardrail_out`, `save_metrics_guarded_node` | Final emergency-reply backstop |
| Evaluation/analytics | `app/nodes/quality.py`, `app/evaluation/evaluator.py` | Sampled LLM-judge scoring for benchmarking (does not gate replies) |
| Observability | `app/observability/*` | Redacted structured logs, per-turn tracing, stage metrics |

**Identified architectural weaknesses (confirmed, not hypothesis):**
- **Duplicated "fix the wording" responsibility**: `language_quality.py` (targeted Hinglish grammar correction), `concise.py` (length trimming), and `humanize.py` (general language polish) are three independently-triggerable LLM rewrite passes with overlapping goals, each with its own guard/compare-rewrite logic.
- **Duplicated "is this factually correct" responsibility**: `validate.py`'s deterministic claim validator + repair LLM call, and `quality_check.py`'s wholly separate second-model (Nemotron Ultra) re-check, both judge chart-fact correctness on the same turn, with no cross-reference between their verdicts.
- **Duplicated "grade this reply" responsibility**: `quality.py` (sampled reward-score judge for analytics) and `quality_check.py` (live pass/fail gate) are two separate LLM judges with overlapping mechanics but different purposes and no shared verdict.
- **`validate_reply` is one graph node but ~9 internal stages**, each capable of an independent LLM call (repair, language-gate, repeat-guard regeneration) — the graph diagram significantly undersells the real number of model calls and failure points per turn.
- **The same "strip bad sentences, else safe fallback" pattern is independently re-implemented at least 4 times** (`validate.py`, `factual_gate.py`, `qc_correction.py` ×2) with slightly different thresholds — not bugs, but logic that can drift apart over time.

---

## 3. Complete Request Lifecycle

Traced end-to-end, verified against source (not the assumed textbook flow):

1. **Browser**: `KundliChatWidget.tsx::ask()` builds placeholder bubbles, calls `aiCoreService.askStream(...)`.
2. **Transport**: `POST {AI_CORE_URL}/chat/stream` (SSE), body `{user_id, session_id, persona_id, question, birth, chat_bubbles:true}`, `Authorization: Bearer <token>` and/or `X-Chat-Session-Token`. The browser **never** sends computed chart data — only the 5 bounded birth scalars; the chart is always recomputed server-side.
3. **API**: `server.py::chat_stream()` resolves identity (`resolve_identity`), spawns a background thread running the shared `_chat()` handler, streams SSE `start → status(×N) → segment_start/delta/segment_end → done`.
4. **Orchestration**: `chatbot_graph.py::run_turn()` builds `ChatbotState`, invokes the compiled LangGraph. **Never raises** — any exception degrades to a fixed failure message.
5. **Graph** (verified node-by-node, see the module's own ASCII diagram in `chatbot_graph.py:1-24`):
   ```
   START → input_guardrail --(blocked)--> save_metrics → END
                          --(clean)--> load_context → conversation_gate
                                          --(crisis/closing)--> save_metrics
                                          --(clean)--> classify_intent
                                                --(off_topic)--> scope_reply → save_metrics
                                                --(unsure)-----> clarify → save_metrics
                                                --(closing)----> closing_reply → save_metrics
                                                --(answer)--> retrieve_knowledge → build_context
                                                              → generate_response
                                                              → validate_reply (9 internal sub-stages)
                                                              → concise_rewrite
                                                              → quality_check
                                                              → humanize
                                                              → guardrail_out --(skip)--> save_metrics
                                                                             --(else)--> evaluate_response → save_metrics
   save_metrics (re-screens for emergency content as a backstop) → END
   ```
   A bare cold follow-up with no history, or an unanchored comparison, is routed to `clarify` **before** intent classification ever runs (`conversation_gate.py:158-164`).
6. **Response assembly**: `server.py::_to_response()` splits the final answer into bubbles via `reply_messages()` (`app/prompts/reply_format.py`), which defers to `app/prompts/segments.py::segment_reply()` by default (`REPLY_SHAPE=segments`).
7. **Frontend delivery**: the widget only consumes the `done` event (full response) and paces `res.messages` client-side via fixed timers in `bubbleDelivery.ts` — **it does not use the server's per-segment SSE events at all** (see §11).

**Session identity & auth** (`app/api/auth.py`): three identity kinds — `user` (bearer token verified against the Node backend, cached), `anon` (server-issued HMAC-signed token), `legacy` (`AUTH_MODE=off`, trusts the client-supplied `user_id` outright — rollback path only, **not the default**, default `AUTH_MODE=optional`). `scoped_session()` prefixes the Redis key with the server-derived identity, so session ownership does not depend on the session_id itself being unguessable — except in legacy mode.

**Streaming is real at the protocol level but cosmetic in effect**: the server generates the complete, fully-validated answer first, then synthetically slices it into 48-char chunks for the SSE `delta` events — "token-level streaming of the raw draft is deliberately not used" (server.py docstring), because segments must pass the fact-preservation guard before they can be considered final. The frontend widget doesn't even wire up handlers for `onSegmentStart`/`onDelta`/`onSegmentEnd` — it waits for `done` and re-paces the array itself. The only genuinely incremental signal consumed by the UI is the coarse `status` event (`reading_chart`/`understanding`/`writing`/`checking`), used for the stage label text.

**Error handling**: per-call (NVIDIA/Anthropic) retry/fallback/circuit-breaker policy in `app/llm/reliability.py`; per-node, every optional LLM pass degrades to "skip/keep original" on failure; whole-turn, an outer try/except in `run_turn()` converts any uncaught failure into an honest, non-astrological outage message; API-layer, a global exception handler returns a generic 500 with no internals leaked.

---

## 4. Primary LLM Audit

**Exact current model configuration** (`ai-core/app/config/settings.py`, current working tree):

| Role | Default model ID | Config key |
|---|---|---|
| Primary answer | `nvidia/nemotron-3.5-super-vl-120b-a12b` ("Super-VL") | `PRIMARY_MODEL`/`NVIDIA_MODEL` |
| Fallback | `nvidia/nemotron-3.5-bolt-e4b` ("Bolt") | `FALLBACK_MODEL`/`NVIDIA_FALLBACK_MODEL` |
| Intent classifier | `poolside/laguna-xs-2.1` (fallback: Bolt) | — |
| Quality Checker (shadow/advisory) | `nvidia/nemotron-3-ultra-550b-a55b` ("Ultra") | `NVIDIA_QUALITY_CHECKER_MODEL` |
| Humanizer | `nvidia/nemotron-3.5-lightning-30b-a3b` ("Lightning") by default; `claude-sonnet-5-5` if `HUMANIZER_PROVIDER=anthropic` (opt-in, off by default) | `ANTHROPIC_HUMANIZER_MODEL` |
| Benchmark-only | `mistralai/mistral-large-4-1t-a52b` | never routed to by production traffic |

**Important finding:** the primary answer model is **not Lightning**. It was changed to Super-VL on 2026-11-29 after a five-stage benchmark; Lightning is now the Humanizer's default model. `roles.py`'s docstring/table still labels the primary-response row "Lightning" — this is **stale documentation**, not a functional issue, since the running code reads `settings.nvidia.main` at call time, not the comment. **Recommend fixing this comment** so future audits/on-call engineers don't misdiagnose which model is live.

**Anthropic is not a fallback for the primary path** in the current default configuration — it is only reachable via (a) an opt-in Gemini→Anthropic-Haiku fallback chain (unrelated to the NVIDIA primary path), or (b) the opt-in Humanizer provider switch. With `LLM_PROVIDER=nvidia` (the active default), Anthropic never receives the primary answer call.

**Prompt construction order** (`app/prompts/builder.py::build_system_prompt`, verified line-by-line): base identity/hallucination-boundary block → persona → topic-domain module (one of 11, by classified intent) → life-fact/beyond-chart question notes → "what the user has already told you" → **chart facts block (authoritative)** → identity/partner-name guards → retrieved-knowledge block → anti-hallucination rules → reply-shape/voice block → terminology + Hinglish grammar guidance + language lock, placed **deliberately last** because "a model weights the end of a long system message heavily." A deterministic `chart_stance.py` pre-computes certain fixed verdicts (job-change, own-business, foreign-settlement) directly from chart rules and injects them as a fact the model must word, not re-decide — a documented fix for a past cross-language verdict-inconsistency bug.

**Conversation history limit passed to the LLM**: last 8 messages only (`HISTORY_WINDOW=8`), sent as genuine chat-turn messages, not flattened text. **No explicit token-budget/context-window enforcement was found** beyond this fixed message-count window — if the chart/retrieval/history blocks ever grew large enough to exceed a model's context limit, no code would detect or truncate before sending. Flagged as NOT VERIFIED beyond this.

**Fallback logic** (`app/llm/reliability.py`): falls back to Bolt on timeout, connection error, rate-limit, 5xx, 404, 402, empty/malformed response, or circuit-open; does **not** fall back on auth errors or bad requests (same key would fail identically). A circuit breaker opens after 5 consecutive failures (30s cooldown); 429s are handled by a separate per-model rate-limit cooldown rather than tripping the circuit. "Hedging" races the fallback model in parallel if the primary hasn't answered within 6s, for the user-facing role only. A hard 120s wall-clock deadline bounds all retries+fallback for one turn.

---

## 5. Astrology Reasoning and Chart Grounding Audit

**Deterministic vs LLM-based calculation — verdict: fully deterministic, pre-LLM.** Planetary positions, houses, lords, dignities, aspects, conjunctions, Mahadasha/Antardasha with exact dates, Sade Sati and Kaal Sarp are computed by Swiss-Ephemeris-based engine code in `app/kundli/kundli_service.py` **before** the LLM is ever called. The LLM receives this as a structured prose block (not JSON) and is explicitly instructed: *"Quote it exactly; never move a planet, change a house or sign, or add one that is not listed."* Birth date/time/place and the user's name are deliberately withheld from the model for privacy, even though they exist internally for local validation. If the chart fails to load, the block says so explicitly and instructs the model not to guess.

**Hallucination guards — a substantial, deterministic (non-LLM) post-generation validation layer** (`app/nodes/validate.py` + `app/evaluation/chart_claims.py`, `chart_relations.py`, `chart_reasoning.py`, `fact_claims.py`): extracts every placement/house/sign/lordship/nakshatra/dasha/retrograde/yoga/dosha claim the model's own text makes (English, Hinglish, Devanagari) and marks each verified/contradicted/unsupported/generic against the real `ChartFacts`. A contradicted claim never ships — it triggers sentence-stripping or one corrective regeneration, then a second strip pass, then an absolute last-resort strip with a safe fallback message. Dosha verdicts beyond the two actually computed (Kaal Sarp, Sade Sati) are **never** treated as verified — "missing data is not evidence of absence."

**What this layer does NOT check** (confirmed gap, directly relevant to the product complaint): tone, vagueness, genericness, or whether the model answered the *specific* question asked. It only catches claims expressible as a typed fact-check. A vague non-answer contains no checkable false claim, so it is invisible to this entire layer.

**Mapped to the three flagged production failure patterns:**
- **Marriage-age vagueness**: the marriage prompt module explicitly instructs "do not predict a date" (correct, prevents date fabrication) but nothing enforces a *substantive, specific* answer instead — "be specific" is a prompt instruction with no enforcement mechanism. **Confirmed gap.**
- **Partner name/initial fabrication**: guarded both at the prompt layer (explicit instruction that a chart cannot reveal a name) and as a hard post-generation regex strip (`identity.py`) that replaces any detected initial/letter claim with an honest fixed line, in English/Hinglish/Hindi. **Guard present.** Caveat: the regex targets literal initial/letter claims specifically; a sufficiently indirect fabrication that never names a letter could in principle slip through.
- **Chart-awareness confirmation** ("kya tune meri kundli dekha"): chart retrieval is not optional/RAG-dependent — it always runs before generation. Any placement the model recites is checked post-hoc against real chart facts and stripped/repaired if wrong. A specific, documented past incident exists where the model invented a full fictional chart when told none was available — a dedicated guard (`_guard_without_chart`) now strips any chart-specific claim in that scenario. The model's bare claim of *having looked* (as opposed to the content of what it recites) is not independently verified, but this is a minor gap since the content itself is checked.

**Residual risk** (explicitly acknowledged, not a design flaw): the claim extractor is an extensive but necessarily incomplete rule-based NLP system — a sufficiently novel phrasing of a false placement could in theory evade every pattern. This is a coverage risk inherent to rule-based extraction, not evidence of a broken architecture.

---

## 6. Conversation Context and Memory Audit

**Storage**: Upstash Redis, circuit-breaker-protected. History stored per-session (`chat:{session_id}:messages`), chart cache per-user (`chart:{user_id}`), 7-day TTL on history, 1-day on chart cache, hard-capped at 40 stored messages. **Only the most recent 8 messages are ever fetched into a prompt** (`HISTORY_WINDOW=8`) — "the whole transcript is deliberately never pasted into a prompt." No summarization exists anywhere; the only history transformation is stripping chart-contradicting assistant sentences (not condensation).

**Confirmed context-loss mechanism**: truncation. Any turn before the last 4 exchanges is structurally invisible to the next turn's prompt — a long conversation's original framing silently drops out.

**Traced example — the exact marriage-age follow-up sequence from the product brief:**
- Turn 1 ("Meri shaadi kis age mein hogi?"): keyword `"shaadi"` matches the `marriage` intent directly (confidence 0.8, method=keyword). Correct, new question.
- Turn 2 ("Itne age mein meri shaadi hogi?"): `"shaadi"` matches again, so intent stays `marriage` — **but only because the literal word happens to recur**, not because any code resolved "itne age" (that age) back to a value stated in turn 1. The classifier's own output explicitly records `is_follow_up: False` even though this is functionally a follow-up.
- Turn 3 ("Kya meri kabhi shaadi hogi?"): same mechanism, same result.
- **Finding: there is no pronoun/reference-resolution code anywhere in the pipeline.** Topic continuity across this exact sequence survives purely by keyword coincidence. A differently-worded but equally valid follow-up (e.g. "Itna wait karna padega?") would not keyword-match anything, fall through to the LLM classifier, and depend entirely on that model correctly reading raw history text with no structural backstop.
- **No topic-continuity state field exists** in `ChatbotState` at all (`current_topic`, `last_topic`, etc. — none are implemented; a docstring example of what *could* be stored is aspirational, not actual code).

**Repeat-guard mechanism** (`repeat_guard.py`): compares the new reply only against the **single immediately-preceding** assistant turn, using near-verbatim string/word overlap (≥50% matching sentences or ≥90% word overlap). **This would only catch the reported "7th house khaali hai... balance rakhna zaroori hai" boilerplate if it recurred in back-to-back turns with near-identical wording.** It would **not** catch the same content resurfacing two or more turns later, or the same idea restated in different words each time — both of which match the actual reported pattern (the boilerplate recurs across Cases A, B and C, which are not consecutive turns with identical wording).

**"Mera naam bta" case — root cause confirmed architectural, not a prompt bug**: the raw Kundli provider payload *does* include a `name` field (`data/sample_kundli.json`), but `kundli_service.py::_build_context()` never reads it during normalization — it is silently dropped at ingestion, before it reaches any stored structure. `KundliContext` has no `name` field; `ChatbotState` has no `name` field; `session_state` never stores one. The "birth details and name are withheld for privacy" comment describes a real policy for the `birth` dict's *contents* — but the user's name specifically never makes it into storage at all, so there is nothing to withhold or surface. **A prompt change in `generate.py` alone cannot fix this — a field must first be added to carry the name through `_build_context` → `KundliContext`/state.**

**Session-key collision (confirmed, not hypothetical)**: `resolved_session_id()` (`app/api/schemas.py`) falls back to `f"user-{user_id}"` when the client omits `session_id`. Two concurrent conversations for the same user that both omit `session_id` collapse onto the same Redis history key and will see/mix each other's turns.

---

## 7. Hinglish Language Quality Audit

Three layers combine: (a) an extensive natural-language prompt rulebook (`response_style.py`, worked "write like this / not like this" examples, explicit gender/register rules), (b) a dominant deterministic layer (regex/word-list, no model call) covering spelling, script detection, aap/tum register, Devanagari leakage, stilted vocabulary, repeated phrases, and (c) a narrow, bounded LLM copy-editor (`language_quality.py`) that only touches sentences the deterministic layer already flagged, at temperature 0, re-verified for fact-preservation before acceptance.

**Confirmed detection capability, item by item** (from the original audit checklist):
- Verb conjugation, gender-agreement, aap/tum consistency, Devanagari leakage, unnecessary English sentences: **all confirmed, deterministic.**
- Literal English-to-Hindi translation patterns, excessively formal/Sanskritized Hindi: **confirmed but shallow** — fixed pattern/word lists, not a general detector; anything outside the listed patterns is invisible.
- **Awkward topic transitions between sentences: confirmed ABSENT.** No module scans for transition quality; only banned via static prompt instruction, which is not enforced.

This is a mature, well-engineered layer for *mechanical* correctness. It is not designed to, and does not, assess whether the Hinglish *reads like a real person talking* beyond its fixed rule set — that broader judgment exists only as an un-validated LLM-judge rubric (see §13).

---

## 8. Quality Checker Audit

**Architecture: hybrid, two independent model-based checkers plus a deterministic layer, not one simple gate.**
- An independent LLM Quality Checker (`quality_check.py`, Nemotron Ultra by default) that explicitly refuses to grade output from the same model that authored it.
- A separate sampled LLM judge (`evaluator.py`) that scores quality for analytics/benchmarking only — it never gates or alters a reply.
- A deterministic layer (chart-claim validation, rewrite-guard, style checks) running on every turn regardless of either LLM checker's mode.

**Trigger conditions**: the LLM Quality Checker is skipped for failed generations, non-model-authored replies (safe fallbacks), smalltalk/off-topic/clarification/safety-gated intents, simple non-direct questions, and self-grading cases; sampled in `shadow` mode, run on every eligible reply in `live` mode (the current default per the project's "QC-first" design).

**Severity-capped verdicts — this is the single most important structural finding in this section**: checks are explicitly capped so that only `kundli_accuracy`, `hallucination`, and `safety` can reach the blocking `CONFIRMED_ERROR` tier. **`relevance`, `context_consistency`, and `logical_consistency` are hard-capped at `POSSIBLE_ISSUE` — recorded, logged, but never block or rewrite a reply.** A response that completely fails to address the literal question asked, if otherwise chart-accurate and not unsafe, **ships unchanged**. This is the direct, confirmed mechanism behind the marriage-age non-answer case.

A reported `CONFIRMED_ERROR` is itself further downgraded if unverifiable: it requires the flagged quote to actually appear in the reply, and (for chart checks) requires 80% token-overlap between the checker's cited evidence and an actual Kundli-fact line. **This 80% threshold is a confirmed false-negative risk**: a genuinely correct catch can be silently downgraded to a non-blocking tier purely because the evidence is phrased slightly differently than the underlying fact line.

**Fact-vs-style change detection: confirmed, and genuinely robust.** Every rewrite path (Humanizer, language-gate, QC-correction) is gated by a real semantic diff (`rewrite_guard.compare_rewrite`) that extracts structured claims from the original and the rewrite independently and rejects any rewrite that changes a fact, adds a new claim kind (dosha/aspect/yoga), or escalates certainty — not a text diff, an entity/claim diff. This is well-engineered and is the same mechanism underlying the Humanizer's safety (§9).

**Boilerplate phrase source — direct search results**: `"Kya aap compatibility ya shaadi ki timing bhi jaanna chahenge?"` is a **literal hard-coded fallback template** (`app/prompts/followup.py:194`), substituted verbatim whenever the model fails to produce its own follow-up for a "love"-intent reply. The other three reported phrases (`"Balance rakhna zaroori hai"`, `"career aur responsibilities"`, `"success ke saath aayega"`) do **not** appear literally anywhere in prompt or template source. They are not copied from worked examples either (which use placeholder angle-bracket slots). The evidence points to these being **model-learned generic phrasing that the prompt explicitly instructs against** ("generic advice is filler, leave it out"; "never promise an outcome") but which the deterministic filler-phrase filter (`response_quality.filler_phrases`) does not currently include patterns to catch.

---

## 9. Claude Sonnet Humanizer Audit

**Configuration**: `claude-sonnet-5-5`, reachable only via an explicit opt-in (`HUMANIZER_PROVIDER=anthropic`, default `nvidia`) **and** a separate, fail-closed production privacy gate (`PERSONAL_DATA_PROVIDER_APPROVED`, defaults `False`) checked immediately before every Anthropic call. Both gates are confirmed wired into the actual call path, not just documented. **Currently off in every environment** — confirmed never promoted to production by the project's own experiment docs.

**Prompt explicitly forbids fact changes** (quoted, exhaustive list: no changing a planet/house/sign/nakshatra/dasha/date, no adding/removing a dosha/yoga/aspect/prediction, no changing certainty, no adding/dropping facts, names, or safety sentences). **Critically, the module's own docstring states the prompt is explicitly not the safety mechanism** — enforcement is a deterministic, provider-agnostic post-hoc guard (the same `compare_rewrite`/`check_rewrite` family from §8) that runs regardless of which model produced the rewrite, and restores the original reply on any rejection.

**Can the Humanizer alter a fact while "just" rephrasing?** Yes — and there is direct, documented evidence it did so once in internal testing: a Claude Haiku rewrite turned a placement description into a false aspect claim, correctly caught and blocked by the deterministic guard before it could ship. Across ~360 rows of real model output examined in two internal experiment phases, **no factual error is recorded as having reached a shipped reply** — but this is a property of the guard catching errors, not proof the underlying model cannot produce them.

**Fallback behavior confirmed robust**: every failure mode (timeout, rate limit, not-configured, malformed JSON, guard rejection, empty response) keeps the original, already-QC'd reply — a failed humanize pass never costs the user their answer.

**Human evaluation status — confirmed PENDING everywhere, with real comparative (non-human) data recorded**: two internal experiment phases exist comparing NVIDIA-Lightning vs. Claude-Sonnet-5.5 vs. Claude-Haiku-5.5 (real token/cost/latency/guard-rejection numbers), explicitly labeled "experiment only, nothing deployed." **No numeric human-rating result exists anywhere in the repository** — every human-eval package (3 phases) is a blank, unfilled rater-sheet scaffold; this was independently confirmed by both the humanizer-focused audit and the benchmark/test audit.

**Overall verdict**: by design and prompt, Claude is used only as a language humanizer. In practice it is *capable* of unintentionally altering astrology content, but the *pipeline* (not the model) is what currently keeps shipped output fact-preserving. **Not ready for conditional production integration until (a) real human ratings are collected and (b) the guard's documented false-positive rate is further reduced** (Phase 3 work already found and partially fixed ~35 false-positive rejections out of 36 sampled).

---

## 10. Response Relevance and Conversational Behaviour Audit

Synthesizing §§4–9 against the product brief's ten requirements:

| Requirement | Verdict | Evidence |
|---|---|---|
| Direct answers to the literal question | **Confirmed gap** | Relevance check capped at non-blocking `POSSIBLE_ISSUE` (§8); no guard checks "did it answer every clause of a multi-part question" |
| Avoids unrelated career/relationship explanations | **Confirmed gap** | No relevance-enforcing guard exists; nothing prevents a chart-accurate but off-topic tangent |
| Remembers previous questions | **Partial, fragile** | No topic-continuity state or pronoun resolution (§6); survives only via keyword recurrence |
| Sounds like a human astrologer | **Partial** | Mechanical Hinglish correctness is strong (§7); holistic naturalness exists only as an unvalidated LLM-judge rubric (§13) |
| Empathy for emotional concerns | **Confirmed gap** | `grep` for empathy/emotion detection across evaluation and tests returns zero hits; "warmth" exists only as a sampled, non-blocking judge score |
| Chart claims are accurate | **Strong** | Deterministic claim-verification layer (§5) is the best-engineered part of the system |
| Conciseness | **Mechanism exists** | `conciseness.py` trims by word budget and repeated-sentence detection; "is this actually concise given the question" is not independently judged |
| Personalization (uses relevant chart info) | **Mechanism exists** | Chart facts are always available to the prompt; whether the *right* fact is chosen for the question is not separately verified |
| Follow-up question quality | **Partial** | Mechanically checks a follow-up isn't a repeat or a forbidden probe; does not judge whether a *permitted* follow-up is actually a good next question |
| Consistency (no contradictions) | **Strong, within the fact layer** | Dasha-status/certainty contradictions are caught; generic-content contradictions across turns are not |

**The recurring generic phrases are explained, not excused**: the follow-up boilerplate is a literal template; the three other generic phrases are the model ignoring its own prompt's explicit ban on filler/guarantees, undetected because the filler-phrase filter's pattern list doesn't cover them yet.

---

## 11. Bubble Formatting and Frontend Audit

**Splitting happens entirely server-side** (`app/prompts/segments.py::segment_reply`), not in the frontend. `bubbleDelivery.ts` does no splitting at all — it only paces the reveal of an already-split array.

Server-side logic (verified): splits on the model's blank lines → drops near-duplicate restatements → merges fragments that can't stand alone (incomplete sentences, split date ranges, orphaned headings) → splits oversized bubbles (>45 words) **at whole sentence boundaries only, never mid-sentence** → peels a trailing follow-up into its own bubble → caps at 5 total → a final integrity check (`is_complete()`) reverts the **entire** split back to one single bubble if anything is still broken, rather than ever shipping a mid-sentence cut. Humanized and non-humanized replies go through identical final segmentation, because humanization happens earlier and is constrained to preserve, never increase, bubble count.

**The target experience ("usually 2–4 meaningful bubbles, each a complete thought, no unnecessary bubbles for short replies") is already implemented and does not require frontend changes** — this is literally what `segment_reply` and its prompt-side `SEGMENT_SHAPE_RULES` (documented through 8 iterations) were built to produce, and it is the current default configuration.

**Confirmed dead code / architectural waste**: the backend streams real per-segment SSE events (`segment_start`/`delta`/`segment_end`), proven correct by their own test suite — but the current frontend widget only wires up the `onStatus` handler and ignores all three, waiting instead for the final `done` event and re-pacing bubbles with client-side fixed timers (1.6–2.0s cycle). This is confirmed **deliberate** (per the recent commit message and in-code comment: segments must pass the fact-preservation guard before they're final, so true per-segment streaming would risk showing content that later gets collapsed) — not a bug, but worth noting as three layers of pretend-streaming sitting on one fully-buffered graph execution, with real latency-perception cost and no current benefit from the SSE segment machinery.

---

## 12. Real Conversation Case Analysis

**Case A — "Meri age btaao... kis age me meri shaadi hogi" → generic 7th-house/career/balance response.**
Root cause, confirmed: (1) the marriage prompt module correctly forbids *predicting a specific age/date* (preventing fabrication), but nothing requires the response to be *substantive* instead of a deflection (§5); (2) the Quality Checker's relevance check cannot block a non-answer (§8); (3) "career aur responsibilities... balance rakhna zaroori hai" is not a literal template anywhere in source — it is undetected model-produced generic filler that violates the prompt's own anti-filler instruction (§8). All three causes are independently confirmed and compound.

**Case B — Follow-up "Itne age me meri shaadi hogi" → repeats 7th-house explanation, introduces Dasha/Antardasha without a clear answer.**
Root cause, confirmed: intent classification correctly stays on "marriage" only because the keyword "shaadi" recurs — there is no mechanism that resolves "itne age" back to a specific value from turn 1 (§6). The repeat-guard would only catch this as a repeat if it were near-verbatim identical to the *immediately preceding* turn — introducing new Dasha/Antardasha text defeats that check even though the underlying non-answer problem is the same as Case A.

**Case C — "Kya meri kbhi shaadi hogi" → repeats career explanation, unsupported partner assumptions, generic advice.**
Same root causes as A/B, compounded by the repeat-guard's one-turn-back limitation (§6) failing to catch the across-conversation pattern, since this is not back-to-back with A/B's exact wording.

**Case D — "Meri gf ka 1st char predict krke btaa" → "name could start from friends/professional network."**
Guard **present** at both prompt and post-generation layers for literal letter/initial claims (§5, `identity.py`). The specific phrasing reported ("could start from your friends' circle") does not name a literal letter, so it sits at the edge of what the regex targets — a soft, indirect inference rather than the explicit initial-claim pattern the guard is built to strip. **Confirmed partial gap**: the guard catches direct letter predictions robustly but may not catch an indirect social-circle inference framed as astrology-adjacent speculation.

**Case E — "Meri gf ka naam btaa" → unrelated Aquarius/Venus/career/Dasha explanation.**
This is the relevance gap again (§8/§10), not a hallucination-guard gap: the model should have stated plainly that a name cannot be derived from a chart and stopped there; instead it produced an unrelated, chart-accurate-but-irrelevant tangent, which no current guard blocks.

**Case F — "Mera naam bta" → "Aapki Kundli block mein aapka koi naam mention nahi hai."**
Confirmed **architectural gap**, not a prompt bug (§6): the user's name is dropped during chart-context normalization before it ever reaches any stored state. The reply is technically accurate given what's actually in the prompt's Kundli block, but reflects a real missing capability (no user-profile-name field exists anywhere downstream of ingestion).

**Case G — "Kya tune meraa kundli dekha" → confirms specific placements (Leo Lagna, Sun in 11th).**
Chart retrieval always runs (not RAG-dependent, not optional); any placement the model recites is checked post-hoc against real chart data and would be stripped/repaired if wrong (§5). If the chart genuinely failed to load, a dedicated guard (built after a specific documented past incident of the model inventing a full fictional chart) strips any chart-specific claim. **The claims, if present, are grounded or blocked — not fabricated prior to validation.**

---

## 13. Benchmark and Testing Infrastructure Audit

1,328 test functions across 60 files — large and, for its actual focus, excellent: chart-fact correctness (`test_factual_integrity.py`, 70 tests; `test_chart_reasoning.py`, 46), the Quality Checker (`test_quality_gate.py`, 23; `test_five_roles.py`, 41), the five-stage model-role architecture (`test_five_stage.py`, 21), repetition detection, and gender-neutrality are all well and specifically covered, including regression tests pinned to real past production screenshots (117 tests).

**Confirmed verdict on what's actually measured**: overwhelmingly technical/factual correctness (string equality, regex-category checks, reward-arithmetic re-derivation from hand-fed numbers), not conversational user experience. The one place a holistic, human-like judgment is *defined* (`evaluator.py`'s relevance/human_likeness/warmth/clarity rubric) is itself only unit-tested for its score-arithmetic, never validated against real text by a human judge.

**Confirmed missing test coverage** (itemized, independently verified by direct grep, not assumed):
- Natural/idiomatic Hinglish beyond mechanical grammar rules — no holistic naturalness check exists with any real ratings behind it.
- **The specific marriage-age conversational-continuity scenario from this audit — confirmed absent.** No test scenario matching this pattern exists anywhere in `tests/`/`benchmarks/`.
- Direct-question-answering / relevance verification against real mismatched-answer examples — defined as a concept, never tested against real failing text.
- Emotional intelligence / empathy — zero detector functions or test assertions exist anywhere in the codebase.
- Follow-up question *quality* (as opposed to "is it a forbidden repeat") — not covered.

**Confirmed well-covered, contrary to a reasonable assumption otherwise**: repetition-across-conversation, gender-neutrality, unsupported-name/partner-characteristic guards, and chart-grounding are all strongly tested — these were **not** found to be gaps.

**Human evaluation — confirmed never performed, anywhere, at any phase.** Every human-rating package (QC/Humanizer comparison, primary-prompt A/B, and the newest Phase 3 NVIDIA/Sonnet/Haiku comparison) exists only as a blank scaffold: a frozen unblinding key and empty rater-sheet CSVs with zero filled rating rows. The scoring scripts (`qc_human_eval.py`, `phase3_human_eval_prep.py`) correctly and explicitly return `PENDING` rather than inventing a score when no sheet is filled — this is good engineering discipline, but it means **no claim about actual human-perceived quality improvement from any recent change (QC-first pipeline, five-stage model routing, Humanizer) has ever been independently validated.**

---

## 14. Security and Privacy Audit

**Data exposure to external providers**: no raw PII (name, phone, exact birth date/time/place) is intentionally sent to NVIDIA, Anthropic, or Gemini/OpenRouter — birth details and name are withheld by explicit design at the chart-facts layer, and free-text user messages/history pass through a redaction function before every outbound call, with a final HTTP-boundary scrub as a backstop ("last line of defence"). Residual risk (Medium, inherent, acknowledged in the code's own comments): free-text could still contain a name or place the regexes don't catch — a mitigation, not a guarantee.

**Anthropic privacy gate**: explicit, fail-closed, confirmed wired into the actual call path (not just documented) — `PERSONAL_DATA_PROVIDER_APPROVED`, defaults `False`. Trial-tier NVIDIA endpoints are blocked unconditionally in production regardless of any flag.

**Secrets**: none found hardcoded anywhere in source (targeted scan for key-shaped literals across app/scripts/benchmarks); all key fields are `repr=False`; logging redaction strips known key patterns (NVIDIA/Anthropic/OpenRouter/Google/Pinecone/GitHub/AWS/Slack/JWT/Bearer/URL-credentials) and drops any field *named* like a credential outright, regardless of content.

**Logging**: one minor finding — an evaluator-module log line includes up to 200 characters of a judge's raw (reply-adjacent) output on parse failure; still passes through redaction, Low severity. No other instance of full prompts/chart data/user messages reaching logs was found; a dedicated allowlisted turn-event log structurally prevents it for that channel.

**Prompt injection**: a real, pattern-based (literal + paraphrase, English/Hinglish/Devanagari) blocking gate exists and runs before generation. Confirmed gap: it is regex-based, so sufficiently novel phrasings, unicode/homoglyph tricks, or injected content arriving via RAG/knowledge-base text (rather than the user's own message) are not screened by this gate. Medium severity, openly a recall-vs-precision tradeoff in the code's own comments.

**Cross-user isolation**: confirmed safe under the default configuration (`AUTH_MODE=optional`). Session keys are always prefixed with a server-derived identity (verified bearer token or server-issued signed anonymous token) — **except** in the explicitly documented `AUTH_MODE=off` legacy rollback path, where client-supplied session/user IDs are trusted outright with no server-side binding, which would allow two different users supplying the same ID to collide. **High severity if ever enabled in production; Low as shipped since it is not the default.** A second, real (non-conditional) same-user issue: omitting `session_id` collapses concurrent conversations for one user onto a single history key (§6).

**Emergency safety layer**: deterministic, no model call, covers self-harm, poisoning/overdose, violence (threatened and admitted), domestic abuse, medical emergencies, and dangerous-material requests, in a fixed priority order that runs *before* intent classification and *before* the primary LLM call, and outranks prompt-injection detection and even an active crisis context (an "ignore previous instructions" message right after a disclosure still gets the safety reply). A final output-side backstop re-screens and restores the canned reply if anything downstream overwrote it — evidence of a real past incident class being actively guarded against.

**Cross-user data leakage via RAG/cache**: the only in-process cache found (`premium_knowledge.py`) is keyed purely by generic query text and chart-derived entity labels, never by user/session ID or raw birth data — a shared knowledge-corpus cache by design, safe for multi-tenant reuse. No additional leakage vector found beyond the `AUTH_MODE=off` path already flagged.

---

## 15. Root Cause Analysis

The product's complaint ("robotic, repetitive, generic, insufficiently conversational, occasionally unreliable") decomposes into causes that are almost entirely orthogonal to the system's considerable investment in *factual* safety:

1. **The validation architecture is a truth-checker, not a quality-checker.** Every layer — `chart_claims.py`, `rewrite_guard.py`, the Quality Checker's severity caps — is built to answer "is this claim true against the chart," never "is this a good, specific, relevant answer." This single architectural choice explains Cases A, B, C, and E.
2. **Conversational memory has no semantic layer, only a raw text window.** There is no topic state, no pronoun resolution, and no cross-turn repetition detection beyond the single immediately-prior turn. This explains why Case B/C repeat Case A's content without being caught, and why the system is fragile to any follow-up that doesn't reuse the same keyword.
3. **User identity and Kundli identity were never unified as two separate concerns in the data model.** The name is dropped at ingestion, not withheld by policy — an omission, not a design decision. This explains Case F precisely.
4. **A known-correct engineering instinct (defense-in-depth) was applied uniformly, including to places where it adds cost without adding safety.** Three LLM rewrite passes and two LLM factual judges per turn is the right call for hallucination risk; it is not obviously the right call when none of them check for genericness or relevance.
5. **The team's own evaluation discipline (never fabricate a score) has, as a side effect, meant the actual fix validation never happened.** Every relevant human-eval package is blank. The QC-first redesign, the five-stage model split, and the Humanizer experiments are all reasoned, evidence-gathering efforts — but none has been confirmed by a human rater to actually move the needle on the dimensions the product cares about.

---

## 16. Prioritized Issues

| ID | Priority | Category | Root Cause | Evidence | User Impact | Proposed Direction | Dependencies | Confidence |
|---|---|---|---|---|---|---|---|---|
| I-01 | **P1** | Response relevance | No guard checks whether a reply answers the literal question; Quality Checker's `relevance` check is capped `POSSIBLE_ISSUE`, non-blocking | `quality_checker.py` `MAX_SEVERITY` table; `quality_check.py::_live()` | Users get chart-accurate but non-responsive answers (Cases A, B, C, E) | Add a blocking relevance/directness check (deterministic question-type match, or promote `relevance` to a blocking tier for direct factual questions like "what age") | Quality Checker, prompt instructions | High |
| I-02 | **P1** | Conversation context | No topic-continuity state or pronoun/reference resolution; follow-up coherence depends on keyword recurrence only | `classifier.py` keyword path; `chatbot_state.py` (no topic field) | Follow-ups without a repeated keyword risk losing the marriage-timing (or any) topic entirely | Add an explicit topic/last-answer-summary state field carried forward each turn; consider a lightweight reference-resolution pass before classification | Context node, classifier, state schema | High |
| I-03 | **P1** | User data model | User's own name is dropped at chart-context ingestion; no field exists anywhere downstream to store it | `kundli_service.py::_build_context()`; `KundliContext`/`ChatbotState` (no name field) | "What's my name" and any personalization using the user's name fails structurally | Add a `user_name` field to `KundliContext`/session state at ingestion (respecting the existing privacy posture around *birth* data, which is a separate, deliberate withholding) | Chart ingestion, state schema, prompt builder | High |
| I-04 | **P1** | Repetition | Repeat-guard only compares to the single immediately-prior assistant turn, near-verbatim only | `repeat_guard.py` lines 39-63 | Same boilerplate can resurface a few turns later, or reworded, undetected | Extend comparison window to last N assistant turns; add semantic (not just string) similarity for the generic-advice category specifically | `hinglish_style.py`'s existing `repeated_generic_advice` (partial overlap — consolidate) | Medium |
| I-05 | **P1** | Session integrity | Omitted `session_id` falls back to a per-user (not per-conversation) key, collapsing concurrent sessions | `app/api/schemas.py::resolved_session_id()` | Two tabs/devices for the same user can mix chat histories | Require frontend to always generate/send a real session_id (already does via `kundli-${chartKey}`); remove or tighten the per-user fallback | Frontend session-id generation, API schema | High |
| I-06 | **P2** | Architecture duplication | Three overlapping LLM "fix the wording" passes; two independent LLM factual judges per turn | `language_quality.py`, `concise.py`, `humanize.py`; `validate.py` vs `quality_check.py` | Latency/cost overhead with no demonstrated quality benefit beyond the deterministic guard layer | Consolidate the wording-fix passes behind one orchestrated rewrite step; evaluate whether both factual judges are still needed post-QC-first rollout | Five-stage model routing, cost/latency budget | Medium |
| I-07 | **P2** | Boilerplate phrases | One of four reported generic phrases is a literal hard-coded fallback template; the other three are undetected model-produced filler despite an explicit prompt ban | `followup.py:194`; `response_quality.filler_phrases()` pattern list | Generic, "robotic" feeling responses | Extend `filler_phrases()`'s pattern list to include the reported phrasings; replace the hard-coded love-intent fallback question with a less generic one or make it chart-aware | Follow-up module, filler-phrase filter | High |
| I-08 | **P2** | Quality Checker precision | 80%-token-overlap evidence check can silently downgrade a genuine confirmed error to a non-blocking tier | `quality_checker.py::_evidence_in_facts` | A real factual error could ship because its evidence citation was phrased differently than the underlying fact line | Lower the threshold or add a fuzzy/semantic match fallback before downgrading | Quality Checker scoring | Medium |
| I-09 | **P2** | Streaming/perceived latency | Backend streams real per-segment SSE events that the frontend widget doesn't consume; bubbles are revealed via a separate, purely client-side timer | `KundliChatWidget.tsx` (only `onStatus` wired); `aiCoreService.ts` | Wasted engineering surface area; perceived latency is fixed/synthetic rather than reflecting real generation progress | Decide deliberately: either remove the unused segment-streaming machinery, or redesign bubble delivery to progressively reveal validated segments as they clear the guard | Segment validation guard, bubble delivery | Medium |
| I-10 | **P2** | Documentation staleness | `roles.py` still labels the primary-response model "Lightning" when it is actually Super-VL | `app/llm/roles.py` docstring/table | Risk of future engineers/on-call misdiagnosing which model is live | Update the comment/table to match `settings.nvidia.main` | None | High |
| I-11 | **P2** | Identity guard edge case | Partner-name/initial guard targets literal letter claims; an indirect social-circle inference (Case D) may not trigger it | `app/evaluation/identity.py` regex patterns | A soft, non-literal fabrication about a partner's identity could still ship | Broaden the guard to flag any inference that implies partner-identifying information, not just literal initials | Identity guard, prompt instructions | Medium |
| I-12 | **P3** | Config/ops risk | `AUTH_MODE=off` legacy rollback path has no server-side session binding | `app/api/auth.py::scoped_session()` | Cross-user data collision, but only if an operator explicitly misconfigures this (not default) | Document prominently as production-unsafe; consider removing the mode or gating it behind an additional explicit safety flag | Deployment config / ops runbook | High (on the mechanism), Low (on likelihood) |
| I-13 | **P3** | Repo hygiene | Stray zero-byte junk files at `ai-core/` root (`$(curl`, `HTTP`, `bool`, etc.) | `ai-core/` root listing | None functional; confusing to future contributors/auditors | Delete after confirming they're harmless artifacts; investigate the tooling that created them | None | High |
| I-14 | **P3** | Evaluation validity | No human evaluation has ever been completed for any humanizer/QC/prompt experiment | `docs/human-eval/*` (all blank scaffolds) | Decisions about promoting Humanizer, model routing, or prompt changes rest entirely on automated/self-reported metrics | Run at least one filled human-eval pass before promoting any pending experiment to production | Humanizer promotion decision, QC-first rollout validation | High |

---

## 17. Recommended Improvement Areas

*(Directional only, per the mandatory audit rules — no implementation plan is being proposed here; this section exists to answer "what kind of work would address the root causes," not "how exactly to build it.")*

1. **Close the relevance gap** (I-01, highest leverage): give the pipeline a way to judge and act on "did this answer the actual question," distinct from "is this factually true."
2. **Give the conversation explicit memory of what it just discussed**, not just a raw text window (I-02): a topic/intent-carryover field would fix the follow-up fragility structurally rather than hoping keyword recurrence or LLM-read-history holds.
3. **Add the missing user-identity field** (I-03): small, contained, high-value fix.
4. **Broaden repetition detection beyond one turn back** (I-04).
5. **Audit and likely consolidate the three wording-fix passes** (I-06) once relevance/continuity fixes land — some of today's defense-in-depth may become redundant.
6. **Run a real human-evaluation pass** before promoting any pending experiment (I-14) — this is a precondition for trusting that any of the above fixes actually improved the user's experience, not just the automated metrics.

---

## 18. Technical Dependencies and Risks

- Any fix to I-01/I-02 touches the classifier, context node, and prompt builder — all central, frequently-modified modules; changes should be benchmarked against the existing 1,328-test suite plus the 80-scenario audit-case regression set before merging.
- I-03 (user name) requires a schema change to `KundliContext`/`ChatbotState` — low risk in isolation, but touches the same ingestion path the privacy-withholding logic depends on; must be implemented without weakening the existing birth-data withholding.
- I-06 (consolidating rewrite passes) is the highest-risk recommendation: it touches the Quality Checker, Humanizer, and conciseness nodes simultaneously, all of which have extensive existing test coverage (§13) that would need re-validation.
- I-14 (human evaluation) has no code risk but is a process/resourcing dependency (native Hinglish-speaking raters) explicitly called out as missing in the project's own experiment docs.
- The `ai-core` repo currently carries substantial uncommitted work (listed at the top of this report) touching several of the exact files any of these recommendations would need to modify — any follow-up work should start from a clean, committed baseline of that work first.

---

## 19. Evidence and File Reference Index

**Frontend**: `web/frontend/src/sections/KundliSection/KundliChatWidget.tsx`, `bubbleDelivery.ts`, `bubbleDelivery.test.ts`; `web/frontend/src/services/aiCoreService.ts`, `sse.test.ts`.

**API/orchestration**: `ai-core/app/api/server.py`, `schemas.py`, `auth.py`; `ai-core/app/graph/chatbot_graph.py`; `ai-core/app/state/chatbot_state.py`.

**Chart engine**: `ai-core/app/kundli/kundli_service.py`, `chart_facts.py`, `chart_rules.py`, `chart_snapshot.py`; `ai-core/data/sample_kundli.json`.

**LLM/config**: `ai-core/app/config/settings.py`; `ai-core/app/llm/llm_factory.py`, `model_registry.py`, `model_router.py`, `reliability.py`, `rate_limits.py`, `hedging.py`, `roles.py`; `ai-core/app/llm/providers/nvidia.py`, `anthropic_fallback.py`.

**Prompts**: `ai-core/app/prompts/builder.py`, `chart_stance.py`, `response_style.py`, `segments.py`, `reply_format.py`, `followup.py`, `terminology.py`, `hinglish.py`, `hinglish_lexicon.py`, `language.py`.

**Pipeline nodes**: `ai-core/app/nodes/context.py`, `conversation_gate.py`, `classifier.py`, `clarify.py`, `repeat_guard.py`, `rag.py`, `generate.py`, `validate.py`, `concise.py`, `quality_check.py`, `qc_correction.py`, `humanize.py`, `safety.py`, `quality.py`, `language_quality.py`, `factual_gate.py`.

**Evaluation/guards**: `ai-core/app/evaluation/chart_claims.py`, `chart_relations.py`, `chart_reasoning.py`, `fact_claims.py`, `rewrite_guard.py`, `post_rewrite.py`, `identity.py`, `names.py`, `hinglish_grammar.py`, `hinglish_style.py`, `response_quality.py`, `conciseness.py`, `evaluator.py`, `reward.py`.

**Safety/security**: `ai-core/app/safety/*` (all 18 modules), `ai-core/app/observability/redact.py`, `logging_setup.py`, `turn_events.py`, `trace.py`, `llm_trace.py`; `ai-core/app/memory/redis_memory.py`.

**Tests/benchmarks**: `ai-core/tests/*` (60 files, 1,328 tests — most load-bearing: `test_factual_integrity.py`, `test_five_stage.py`, `test_quality_gate.py`, `test_hinglish_style.py`, `test_screenshot_regressions.py`, `test_audit_cases.py`); `ai-core/benchmarks/humanizer_study.py`, `audit_cases.py`; `ai-core/scripts/qc_human_eval.py`, `phase3_human_eval_prep.py`; `ai-core/docs/experiments/anthropic-humanizer-comparison.md`, `humanizer-guard-precision-phase3.md`, `phase3-rejection-classification.md`; `ai-core/docs/human-eval/phase3-2026-12-01/`.

**Git evidence**: parent repo commits `4475b52` (bubble delivery), `62987ba` (unrelated build hotfix); `ai-core` branch `feat/nvidia-kundli-chatbot`, HEAD `6eb9cd3`, with the uncommitted changes listed at the top of this report.

---

## 20. Final Assessment

Tradeva's AI chatbot has clearly had significant, well-reasoned engineering investment poured into the problem that's easiest to recognize as dangerous — hallucinated astrology facts — and that investment has paid off: the chart-grounding and fact-preservation machinery audited here is genuinely strong, well-tested, and specifically hardened against several real past incidents. Security and privacy posture is equally solid.

The user-facing complaint that prompted this audit — robotic, repetitive, question-dodging Hinglish responses — is real, has confirmed, specific, traceable root causes, and is **not** a symptom of the factual-safety system being weak. It is the symptom of that system having no counterpart for conversational quality: nothing in the current architecture is designed to ask "did this response actually help the person," only "is every claim in it true." Closing that gap — directness/relevance enforcement, real topic continuity, and the small missing user-identity field — is a bounded, well-scoped body of work layered on top of an already-sound factual foundation, not a rebuild.

**Confirmation per the mandatory audit rules**: no application code, environment file, configuration, model/provider setting, dependency, or deployment was changed, installed, enabled, committed, staged, pushed, merged, or deployed during this audit. Anthropic was not enabled and no external LLM API call was made at any point. The only file created is this report, at `ai-core/docs/audits/TRADEVA_COMPLETE_CHATBOT_AUDIT.md`. The `ai-core` repository's pre-existing uncommitted working-tree changes (listed at the top of this report) were read and evaluated as part of understanding current behavior, but were not modified, staged, committed, or reverted.

**No implementation work should begin from this report without explicit review and approval.**
