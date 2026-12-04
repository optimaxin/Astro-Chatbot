# Tradeva Phase 5A — Pre-Implementation Audit

No application code was changed to produce this document. All claims below were verified by reading
the actual source this session (file paths and line context given), not assumed from the brief or from
memory of earlier phases.

## 1. Architecture Re-Confirmed

- Frontend: React/Vite, at `d:\TredevAstro\web\frontend` (the brief's `frontend/` guess does not exist
  as the chat caller; a separate, unrelated `frontend/` directory exists at the parent repo root and
  contains no chat code — confirmed by grep, zero matches for `session_id`/`chat/stream` there).
- The one production AI-chat caller: `web/frontend/src/services/aiCoreService.ts` + its only consumer
  `web/frontend/src/sections/KundliSection/KundliChatWidget.tsx`. Talks straight to ai-core's
  `POST /chat/stream` (SSE) with a plain `POST /chat` fallback — confirmed by reading both files in
  full.
- ai-core: Python/FastAPI, `d:\TredevAstro\ai-core`. Owns the LLM, Pinecone and Redis keys, as
  documented in `aiCoreService.ts`'s own header comment.
- Redis holds conversation history (`app/memory/redis_memory.py::RedisMemory`); Pinecone is used for
  knowledge retrieval (unchanged, not touched this phase).

## 2. Phase 0–4 Reports Inspected

Read in full before any change: `PHASE2_LIMITATIONS.md`, `PHASE2_PRE_IMPLEMENTATION_AUDIT.md`,
`PHASE2_BENCHMARK_RESULTS.md`, `PHASE2_REGRESSION_RESULTS.md` (Phase 2); `PHASE3_FAILURE_ANALYSIS.md`,
`PHASE3_SECURITY_REVIEW.md` (Phase 3); all 10 Phase 4 documents (Phase 4). Findings that directly
shaped this phase's scope:

- `PHASE2_LIMITATIONS.md` §1 already named BOTH `TSW2-004` and the `AMB2-008` class as known,
  deliberately-deferred limitations, with the exact reasoning for not fixing them in Phase 2 (see
  `PHASE5_TOPIC_CONTINUITY_INVESTIGATION.md` for how Phase 5B's fix differs from what Phase 2
  explicitly considered and rejected).
- `PHASE2_LIMITATIONS.md` §3 already named the omitted-`session_id` same-user collision and explicitly
  deferred it as "open for an explicit product/API decision" — re-investigated fresh in Phase 5C, not
  assumed still true (see `PHASE5_SESSION_ISOLATION_INVESTIGATION.md`).
- `PHASE4_CHART_VALIDATOR_IMPLEMENTATION.md` and `PHASE4_AUTH_GUARD_IMPLEMENTATION.md`: read and
  re-verified against the live `chart_claims.py`/`chart_reasoning.py`/`auth.py`/`server.py` source
  (not merely trusted) — confirmed byte-identical to what those reports describe (see
  `PHASE5_REPOSITORY_BASELINE.md`: `ai-core` HEAD and modified-file list are unchanged from the end of
  Phase 4).

## 3. Chart-Validator Remediation — Re-Confirmed Intact

Re-read `app/evaluation/chart_claims.py::_defuse_attributed_premise`/`_ATTRIBUTION_MARKER`/
`_CORRECTION_MARKER` and `app/evaluation/chart_reasoning.py::house_empty_claims`'s negation check in
full: unchanged from Phase 4's own description. See `PHASE5_OFFLINE_REGRESSION_RESULTS.md` for the
re-executed test evidence (not merely re-reading the code).

## 4. Authentication Guard — Re-Confirmed Intact

Re-read `app/api/auth.py::AuthConfigurationError`/`enforce_safe_auth_mode_for_deployment` and its
`app/api/server.py::lifespan()` wiring in full: unchanged from Phase 4B. Re-executed
`tests/test_auth_production_guard.py` (11/11 passing) as part of Phase 5B — see
`PHASE5_OFFLINE_REGRESSION_RESULTS.md`.

## 5. Session Lifecycle Traced End to End (required by brief §5A.C)

1. `ChatRequest` (`app/api/schemas.py:65-109`) validates the incoming body; `session_id` is
   `str | None`, `max_length=128`, defaults to `None`.
2. `resolve_identity()` (`app/api/auth.py:238-265`) derives `Identity` from the verified bearer token
   or a signed anonymous token — **never from the request body**. `body_user_id` is read only for
   logging/compatibility and, in `legacy` mode, as the trusted identity (a separate, already-guarded
   concern — Phase 4B).
3. `_chat()` (`app/api/server.py:450-533`) calls `payload.resolved_session_id()`
   (`session_id or f"user-{user_id}"`) to get the turn's `session_id`, then
   `scoped_session(identity, session_id)` (`app/api/auth.py:268-274`, `f"{identity.key}|{session_id}"`
   for every non-legacy identity) to get the actual Redis key, passed to `run_turn()`.
4. History retrieval (`RedisMemory.get_history`) and persistence (`RedisMemory.save_message`) both key
   on that same scoped string exclusively (`app/memory/redis_memory.py`, confirmed by reading both
   methods — neither reads `user_id` or `session_id` separately).
5. `/chat/history` (`app/api/server.py:536-567`) independently re-derives `identity` from the request's
   own headers and re-applies the identical `scoped_session()` call — no separate code path, no
   separate trust boundary.

**Conclusion of the trace**: the collision the brief names is precisely and only in step 3 —
`resolved_session_id()`'s fallback. Every other step already scopes correctly by server-verified
identity. This is a same-identity, cross-conversation ambiguity, never a cross-identity leak. See
`PHASE5_SESSION_ISOLATION_INVESTIGATION.md` for the full reasoning and the frontend trace that shows
this fallback is not reached by the real, shipped caller.

## 6. Frontend Session-ID Contract Traced (required by brief §5A.C)

`web/frontend/src/sections/KundliSection/KundliChatWidget.tsx:115`:
`const sessionId = "kundli-" + chartKey;` — ALWAYS computed and ALWAYS passed to `aiCoreService.ask`/
`askStream`/`history` (`aiCoreService.ts`'s `ask`/`askStream` both require `sessionId: string`, not
optional, in their TypeScript parameter type — confirmed by reading the interface). `chartKey` is
derived purely from the five birth scalars (`App.tsx:96`, `KundliSection.tsx:1483`:
`` `${date}T${time}@${lat.toFixed(4)},${lon.toFixed(4)}` ``), **never from `user_id`**, and the widget's
own comment (`KundliChatWidget.tsx:11-14`) states this is deliberate: "generating a second kundli
starts a fresh conversation rather than continuing the previous one." No other caller of
`aiCoreService`/`/chat`/`/chat/stream` exists in `web/frontend/src` (confirmed by grep across the whole
source tree) or in `mobile/` (confirmed: zero matches for `ai-core`/`chat/stream` there). The terminal
REPL (`app/main.py`) does not go through `ChatRequest` at all (its own `--session` CLI argument, a
separate code path, confirmed by reading `app/main.py`).

## 7. Classifier and Topic-Memory Modules Re-Read in Full

`app/nodes/topic_memory.py`, `app/nodes/classifier.py` (`KEYWORDS`, `life_areas`,
`classify_unambiguous`, `_FOLLOW_UP`, `_AMBIGUOUS_MARKERS`), and the full Phase 2 benchmark
(`benchmarks/phase2_conversation_cases.py`) and unit test suite (`tests/test_conversation_
continuity.py`) were read in full before any change, to locate TSW2-004's and AMB2-008's exact root
causes with line-level precision — see `PHASE5_TOPIC_CONTINUITY_INVESTIGATION.md`.

## 8. Discrepancies From the Phase 4 Report

None. `PHASE5_REPOSITORY_BASELINE.md` confirms `ai-core`'s HEAD and every modified/untracked path are
byte-identical to the state `PHASE4_REPOSITORY_PRESERVATION.md` recorded at the end of Phase 4. No
drift occurred between the two phases.
