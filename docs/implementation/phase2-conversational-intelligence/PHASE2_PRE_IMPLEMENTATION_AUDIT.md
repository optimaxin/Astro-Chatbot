# Phase 2 — Pre-Implementation Audit

Performed before any Phase 2 code change, by re-reading current source directly (not relying on
Phase 0/Phase 1 documentation as proof of current state), per the brief's explicit instruction.

---

## 1. Repository Inventory (before Phase 2)

| Repo | Branch | HEAD | State |
|---|---|---|---|
| `d:\TredevAstro` (parent) | `fix/kundli-chat-sequential-bubbles` | `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e` | Unchanged since Phase 1 |
| `d:\TredevAstro\ai-core` | `feat/nvidia-kundli-chatbot` | `6eb9cd3b163b60ece172e6129446b28786558cdc` | 23 modified tracked files (16 pre-existing + 7 from Phase 1), 8 untracked paths (see `PHASE1_REPOSITORY_PRESERVATION.md` for the exact Phase-1-end list) |
| `d:\TredevAstro\playground` | `playground` | `321e68c76c102216623b31f3e67084e1acad1963` | Clean |

Confirmed identical to the exact state `PHASE1_REPOSITORY_PRESERVATION.md` recorded at the end of
Phase 1 — re-verified via `git status --short` in both repos before touching any file.

Phase 1 implementation and tests (`app/prompts/expected_answer.py`, the `directness` check in
`app/prompts/roles/quality_checker.py`, `app/nodes/qc_correction.py`'s directness branch,
`app/evaluation/response_quality.py`'s extended filler regex, `app/prompts/followup.py`'s filler
guard, `app/prompts/builder.py`'s honest-limitation sentence, `tests/test_direct_answer_relevance.py`)
were re-read in full and confirmed present and unmodified before Phase 2 work began.

## 2. Architecture Mapping (verified against current source)

Traced end to end (file:function cited):

1. **Frontend message** → `web/frontend/src/services/aiCoreService.ts` → `POST /chat/stream` (unchanged, out of this phase's scope).
2. **Session/user identification** → `app/api/server.py::_chat()` resolves `session_id = payload.resolved_session_id()` (`app/api/schemas.py:108-109`), then `scoped_session(identity, session_id)` (`app/api/auth.py:212-218`) before anything touches Redis.
3. **Conversation-history retrieval** → `app/nodes/context.py::load_context_node` → `app/memory/redis_memory.py::RedisMemory.get_history`/`load_turn`, bounded to `settings.redis.window` messages (confirmed 8, unchanged).
4. **LangGraph state initialization** → `app/graph/chatbot_graph.py::run_turn` builds `ChatbotState` (`app/state/chatbot_state.py`); node wiring unchanged (`START → input_guardrail → load_context → conversation_gate → classify_intent → retrieve_knowledge → build_context → generate_response → validate_reply → concise_rewrite → quality_check → humanize → guardrail_out → save_metrics`).
5. **Intent classification / follow-up detection** → `app/nodes/classifier.py::classify_intent_node`, `classify_unambiguous`, `classify`, `IntentResult.is_follow_up`.
6. **Context construction** → `app/nodes/context.py::build_context_node` → `app/prompts/builder.py::build_messages`/`build_system_prompt`.
7. **Chart-fact construction** → `app/kundli/kundli_service.py`, `app/kundli/chart_facts.py` (unchanged by this phase).
8. **Primary response generation** → `app/nodes/generate.py` (unchanged).
9. **Quality Checker** → `app/nodes/quality_check.py`, `app/prompts/roles/quality_checker.py` (Phase 1's `directness` check, confirmed intact, not modified further).
10. **Correction/rewrite stages** → `app/nodes/qc_correction.py`, `app/nodes/repeat_guard.py` (the latter is this phase's Stage E target).
11. **Final response and history persistence** → `app/nodes/generate.py::save_metrics_node` → `RedisMemory.save_turn`/`save_message` under the SAME scoped key resolved in step 2.

## 3. Current Conversation-History Format

Two Redis keys per scoped session (`app/memory/redis_memory.py:276-286`, unchanged):
`chat:{scoped_session_id}:messages` (a JSON `Message{role, content, timestamp}` LIST, capped at
`HISTORY_MAX_MESSAGES`) and `chat:{scoped_session_id}:state` (an arbitrary JSON HASH). Only the most
recent `HISTORY_WINDOW` (8) messages are ever read into a prompt (`get_history`/`load_turn`) — the
full transcript is never pasted in, confirmed unchanged from the complete audit's finding.

`app/nodes/context.py::clean_history` **already implements the Phase 2A context-trust rule**: it
strips any earlier assistant sentence that contradicts the CURRENT computed chart before anything
else (including the new `topic_memory` module) ever reads history — confirmed by re-reading its
source; **no new code was needed for this requirement, it already existed.**

## 4. Current Session-ID Behaviour (re-verified, not assumed)

- `ChatRequest.resolved_session_id()` (`app/api/schemas.py:108-109`): `self.session_id or
  f"user-{self.user_id}"` — **confirmed unchanged**. Two concurrent conversations for the SAME
  signed-in user that both omit `session_id` collapse onto the Redis key `user-{user_id}`
  (post-`scoped_session`: `user:{verified_id}|user-{user_id}`). This is a SAME-USER cross-session
  collision, never cross-USER, and the production web widget always sends a real `session_id`
  (`kundli-${chartKey}`, per the complete audit) — confirmed this fallback is not reachable via the
  known production caller. Classified: **intentional, documented API-contract behaviour** (the
  function's own comment: "a caller that does not manage sessions still gets a coherent per-user
  conversation"), not a bug. Changing its semantics would be a breaking change for any caller relying
  on it — **not changed in Phase 2**, per the brief's instruction to stop rather than make an
  unauthorized breaking change.
- `app/api/auth.py::scoped_session()` (lines 212-218): prefixes with the server-derived
  `identity.key` for every identity kind **except** `"legacy"` (`AUTH_MODE=off`), which returns the
  bare `session_id` with no prefix at all. **Confirmed still present, re-verified by direct test**
  (`tests/test_auth.py::test_off_mode_restores_the_legacy_contract` pins the exact unprefixed key as
  intentional). `AUTH_MODE` defaults to `"optional"` (`app/config/settings.py:466`), not `"off"` —
  confirmed via source, not assumed.
- **Verdict**: the previously-identified cross-user risk is real but conditional on an explicit,
  non-default, already-documented rollback configuration (`AUTH_MODE=off`) that is also an
  intentionally-tested contract. See §7 for what Phase 2D actually did about this.

## 5. Existing Follow-Up Detection (re-verified)

`app/nodes/classifier.py::classify_unambiguous` already defers to the LLM classifier (`classify()`)
for a short message with history that matches exactly one keyword and looks follow-up-shaped
(`_FOLLOW_UP` regex) — i.e., **an LLM call already happens today** for many follow-ups; Phase 2A's
job was to make this MORE reliable without adding a call, not to add a new capability from nothing.
`app/nodes/clarify.py::is_ambiguous_followup`/`route_after_load_context` already asks a clarifying
question for a bare follow-up with **no history at all** (cold start) — confirmed this does **not**
cover the case WITH history where the referenced topic is genuinely ambiguous between two recent
topics; that gap is real and is what Phase 2A's `topic_memory.resolve_reference` closes.

## 6. Existing Pronoun/Reference-Resolution Capabilities

**None existed before Phase 2.** Confirmed by reading every node in the context/classification path:
no module tracked "the current topic" as state, and no code resolved "uska"/"iska"/"that" against
conversation history deterministically — this depended entirely on the LLM classifier correctly
reading raw history text, with no structural backstop. This matches the complete audit's finding
exactly; Phase 2A's `app/nodes/topic_memory.py` is new.

## 7. User-Name Ingestion and Storage — Confirmed Different From the Prior Report

**This re-verification found the prior audit's conclusion was incomplete, not merely stale.** The
complete audit stated the user's name is "dropped at ingestion" by `kundli_service._build_context()`.
Re-reading that function now (`app/kundli/kundli_service.py:387-404`) shows:

```python
birth=payload.get("birth") or {},
```

— the ENTIRE `birth` dict is passed through unchanged, and `data/sample_kundli.json`'s `name` field
is nested **inside** `birth` (`{"birth": {"name": "Test User", "date": ..., ...}}`), confirmed by
directly reading the fixture file. So **`KundliContext.birth.get("name")` is already correctly
populated** end to end, for both the stored-profile path (`SampleFileKundliProvider`/
`TredevBackendKundliProvider`) and the logged-out birth-details path (`kundli_from_birth`, which
takes the submitted `birth` dict — including `BirthDetails.name`, `app/api/schemas.py:39` — directly).
`app/evaluation/names.py::allowed_names` already reads `kundli.birth.get("name")` today, for a
different purpose (not stripping a name the user is verifiably called, as a vocative).

**The real root cause**: the prompt (`app/kundli/chart_facts.py`, `kundli_service.py:117-118`)
explicitly instructs the model: *"Birth details (date, time, place) and the user's name are withheld
from you for privacy: never ask for, guess or state them."* This is a deliberate, blanket privacy
instruction that happens to also block the one case where stating the name IS correct and safe — a
direct, first-person "what is my name" question. **Phase 2B is a narrow prompt carve-out, not a data
pipeline fix** — the data was never missing.

## 8. Existing Repetition-Detection Behaviour

`app/nodes/repeat_guard.py::apply_repeat_guard`/`repeats_previous` (confirmed by direct re-read):
compares the new reply against **only the single immediately-preceding assistant message** — exactly
as the complete audit found, unchanged. `VERBATIM_SHARE=0.5`, `WORD_SHARE=0.9` thresholds confirmed
unchanged and not loosened by this phase (see Phase 2C below). A SEPARATE, pre-existing mechanism
(`app/evaluation/hinglish_style.py`'s `repeated_generic_advice`/`repeated_openers`/
`repeated_planet_explanations`, fed the last 2 assistant turns from `app/nodes/humanize.py`) already
checks for cross-turn STYLE repetition as part of the Humanizer pipeline — confirmed still present,
unmodified, and distinct in purpose from `repeat_guard.py`'s regenerate-or-fallback mechanism, which
is what Phase 2C's brief specifically names.

## 9. Confirmed Bugs vs. Historical Findings — Summary

| Historical finding | Status after re-verification |
|---|---|
| "Relevance is non-blocking" (complete audit) | Confirmed unchanged; already addressed by Phase 1's `directness` check, confirmed intact |
| "No topic-continuity/reference-resolution" (complete audit) | Confirmed unchanged before this phase; closed by Phase 2A |
| "User's name is dropped at ingestion" (complete audit) | **Partially incorrect** — the name is NOT dropped; it is deliberately withheld by prompt policy. Re-classified; closed differently (Phase 2B) than the original finding implied |
| "Repeat-guard only compares to one prior turn" (complete audit, re-stated in the Phase 2 brief) | Confirmed unchanged before this phase; widened by Phase 2C |
| "Omitted session_id collapses same-user sessions" (complete audit) | Confirmed unchanged; confirmed intentional/documented, not a bug — left unchanged, see §4 |
| "`AUTH_MODE=off` has no server-side session binding" (complete audit) | Confirmed unchanged; confirmed intentionally preserved as a "legacy contract" by an existing test — not silently changed; mitigated with a loud startup warning instead (Phase 2D) |

## 10. Proposed Minimal Implementation Approach (as planned before writing code)

- **2D (session security, done first per the brief's priority order)**: add `warn_if_legacy_auth_mode()`, a zero-risk startup warning. No Redis-key format change (would break the pinned legacy-contract test and risk real rollback compatibility).
- **2A (context/reference resolution)**: new `app/nodes/topic_memory.py`, a pure, deterministic module reusing `classifier.classify_unambiguous`/`life_areas`. Hooks into `classify_intent_node` (no graph topology change — `routing_decision="clarify"` already routes to the existing `clarify` node).
- **2B (identity)**: new `identity_name_note()` in `app/prompts/builder.py`, reading only `kundli.birth.get("name")`. No schema change.
- **2C (repetition)**: widen `app/nodes/repeat_guard.py` to a bounded window (`RECENT_TURNS=3`) of assistant turns, same per-pair thresholds.
- No new mandatory LLM call, no new classifier model, no database migration, anywhere in this plan.

## 11. Potential Regressions and Safety Concerns (identified before implementation, re-confirmed after)

- `classify_intent_node`'s new early-return path could, in principle, misclassify an off-topic
  bare-pronoun message as a continuation of a recent astrology topic — bounded by requiring the
  keyword path to already have failed AND the message to name no topic of its own AND be ≤8 words;
  documented as a residual risk in `PHASE2_LIMITATIONS.md`, confirmed by the benchmark's one failing
  case (`TSW2-004`).
- Widening `repeat_guard`'s comparison window could, in principle, suppress a legitimately-repeated
  chart fact more often — mitigated by keeping the exact same per-pair thresholds (a fact repeated
  among otherwise-new content never approaches 50% verbatim-sentence or 90% word overlap against any
  single prior turn); confirmed by dedicated negative-control tests (§E of
  `tests/test_conversation_continuity.py`, `benchmarks/phase2_conversation_cases.py` REP2-002..005/009).
- The identity carve-out could, in principle, be used to surface a name belonging to a different
  user — ruled out structurally: `identity_name_note` takes a `KundliContext` already resolved,
  per-request, under the existing (audited) per-user chart isolation; no new lookup or cache was added.
