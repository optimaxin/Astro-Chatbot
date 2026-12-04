# Tradeva Phase 2 — Conversational Continuity & Context Intelligence — Implementation Report

**Authorization:** Local application code, tests, and documentation only. No production changes, no
deployment, no new mandatory LLM call, no provider/model change. Everything below was implemented
and verified against this scope.

---

## 1. Executive Summary

Phase 2 closes four specific, re-verified gaps in conversational continuity: (A) bare references
("Kitni age mein?", "Uska naam kya hoga?") had no deterministic resolution mechanism and depended
entirely on an LLM classifier correctly reading raw history; (B) the user's own name, though already
correctly present in `KundliContext.birth`, was unconditionally withheld from every answer, including
a direct "what is my name" question; (C) the repeat-guard only ever compared a new reply to the
single immediately-preceding assistant turn, missing the same explanation resurfacing two or three
turns later; (D) a previously-flagged session-isolation concern needed re-verification rather than
either assumed-fixed or assumed-still-broken treatment.

All four were addressed with small, deterministic, reused-infrastructure changes. **No new mandatory
LLM call was introduced anywhere** — the one new model-adjacent change (`topic_memory.resolve_reference`)
*replaces* an LLM call the pipeline already makes for unresolved follow-ups, for the specific subset
it can resolve deterministically, and otherwise falls through to the exact same path as before.

## 2. Problems Confirmed (re-verified against current source, not assumed from prior reports)

1. **No reference resolution.** Confirmed: no code tracked "the current topic" or resolved a pronoun
   against history. (`PHASE2_PRE_IMPLEMENTATION_AUDIT.md` §6)
2. **Name ingestion claim was imprecise.** Confirmed the name is NOT dropped — it is present in
   `KundliContext.birth` but deliberately withheld by prompt policy, which blocks the one case
   (a direct name question) where stating it is correct. (§7)
3. **Repeat-guard window was exactly one turn.** Confirmed unchanged. (§8)
4. **Session-isolation**: two distinct findings re-verified, both conditional on non-default
   configuration or caller behaviour, neither a live default-path cross-user leak. (§4, §9)

## 3. Design Decisions

- **Reuse over rebuild**: `topic_memory.py` reuses `classifier.classify_unambiguous`/`life_areas`
  rather than building a parallel classification system, exactly as the brief required.
- **No Redis-key format change for `AUTH_MODE=off`**: an existing test
  (`tests/test_auth.py::test_off_mode_restores_the_legacy_contract`) pins the current unprefixed key
  as an intentional rollback contract. Changing it would be a silent, unauthorized breaking change
  with a real operational risk (an actual emergency rollback losing access to its own pre-existing
  history). The chosen mitigation is a loud, non-breaking startup warning instead
  (`app.api.auth.warn_if_legacy_auth_mode`).
- **No change to `resolved_session_id()`'s omitted-session_id fallback**: its current behaviour
  ("one coherent per-user conversation" for a caller that does not manage sessions) is documented,
  intentional API-contract behaviour, not reachable via the known production caller (the web widget
  always sends a real `session_id`). Changing it would alter the contract for any other caller
  relying on it — out of this phase's authorized scope ("do not make assumptions... if a fix requires
  a contract change, stop for approval"). Recorded as a limitation, not silently changed.
- **`directness`/`relevance` (Phase 1) deliberately untouched**: re-confirmed present and unmodified; Phase 2 adds conversational-context capability, not quality-gating capability.

## 4. Actual Implementation

### Phase 2D — Session isolation (done first, per the brief's priority order)
- `app/api/auth.py::warn_if_legacy_auth_mode()` (new): logs a clear operational-risk warning when
  `settings.auth.mode == "off"`. Called from `app/api/server.py::lifespan()`, right after the existing
  `check_session_secret()`.
- No Redis-key format change. `scoped_session()` is unmodified.

### Phase 2A — Context and reference resolution
- `app/nodes/topic_memory.py` (new): `resolve_reference(question, history) -> ResolvedReference | None`.
  - Returns `None` when: there is no history (handled by the existing cold-start `clarify` path);
    `classify_unambiguous` already decided confidently; or the question names its own topic
    (`_life_areas`, a Hinglish/general_astrology-aware superset of `classifier.life_areas` kept local
    to this module so the shared, heavily-tested function is untouched); or the question is too
    long/empty to be a bare reference (`MAX_BARE_REFERENCE_WORDS=8`).
  - Otherwise scans the bounded history's **user** messages only (never assistant text — the
    context-trust rule) for the most recent 1-2 distinct topics (`_recent_topics`). One candidate →
    resolve to it. Zero candidates → ambiguous (nothing to resolve against). Two candidates → resolve
    to the most recent UNLESS the question contains a person-pronoun (`uska`/`iska`/`his`/`her`/...)
    pointing past the most recent topic to an earlier RELATIONSHIP topic specifically — that pattern
    is treated as genuinely ambiguous and routed to clarification instead of guessed.
- `app/nodes/classifier.py::classify_intent_node`: calls `resolve_reference` first. A resolved topic
  becomes the turn's `intent` directly (method `"topic-memory"`, confidence 0.75, `is_follow_up=True`)
  — **no LLM call is made for this case**, where previously the keyword-miss would have fallen
  through to one. An ambiguous result sets `routing_decision="clarify"`, reusing the existing
  `clarify` node via the existing `route_after_classify` router — **no graph topology change**.
  Anything `resolve_reference` returns `None` for proceeds through the unmodified, original code path.
- `app/state/chatbot_state.py`: added `topic_resolution: dict[str, Any]` (declared key, `total=False`
  TypedDict — no runtime behaviour change from declaring it). Set only on a turn `topic_memory`
  touched; absent otherwise. Not persisted to Redis; consumed only within the same turn (logging/
  observability). No serialization or backward-compatibility impact.

### Phase 2B — User identity preservation
- `app/prompts/builder.py::identity_name_note(question, kundli)` (new): fires only on a narrow,
  first-person "what is my name" pattern (`_MY_NAME_Q`, deliberately excludes any third-person
  phrasing). Reads **only** `kundli.birth.get("name")` — the verified profile/submitted-birth-details
  source, never conversation text, never another user's data. States the name plainly when present;
  otherwise instructs an honest "I don't have your name" response, explicitly forbidding a guess.
  Called from `build_system_prompt()` alongside the existing `question_note()`, as an independent,
  additive prompt part.
- No schema change. No new storage. `PROMPT_VERSION` bumped to `kundli-chat-2.8`.

### Phase 2C — Multi-turn repetition prevention
- `app/nodes/repeat_guard.py`: added `RECENT_TURNS=3`, `recent_assistant_turns()`, `repeats_recent()`.
  `apply_repeat_guard` now checks the last 3 assistant turns individually against the **unchanged**
  `VERBATIM_SHARE=0.5`/`WORD_SHARE=0.9` thresholds (via the unmodified `repeats_previous` per pair) —
  widened coverage, not a looser trigger. The regeneration recheck (`still_repeats`) was likewise
  widened to check against the same window. `validation.repeat_guard` now also records `turns_back`
  for observability.

## 5. Files Modified and Created

| File | Phase | Change |
|---|---|---|
| `app/api/auth.py` | 2D | New `warn_if_legacy_auth_mode()` |
| `app/api/server.py` | 2D | Calls the new warning at startup |
| `app/nodes/topic_memory.py` | 2A | **New** |
| `app/nodes/classifier.py` | 2A | `classify_intent_node` calls `resolve_reference` first |
| `app/state/chatbot_state.py` | 2A | Declared `topic_resolution` key |
| `app/prompts/builder.py` | 2B | New `identity_name_note`, wired into `build_system_prompt`; `PROMPT_VERSION` → 2.8 |
| `app/nodes/repeat_guard.py` | 2C | Widened to a bounded 3-turn window |
| `tests/test_primary_prompt.py` | 2B | Updated the one test pinning `PROMPT_VERSION` |
| `tests/test_conversation_continuity.py` | 2F | **New**, 45 tests |
| `benchmarks/phase2_conversation_cases.py` | 2F/§9 | **New**, 80 structured cases + runner |

No other file was modified.

## 6. Context-Resolution Behaviour (summary; see §4 and `PHASE2_BENCHMARK_RESULTS.md`)

Verified against all 5 of the brief's worked examples (A–E) and the benchmark's 80 cases: 79/80 pass.
The one documented failure (`TSW2-004`) is a genuine, bounded limitation — a message naming no
recognised topic at all (e.g. "education") can be incorrectly backfilled to a recent unrelated topic
rather than correctly deferred — recorded in `PHASE2_LIMITATIONS.md`, not hidden.

## 7. Session-Isolation Changes

One new file: the startup warning (§4). No Redis-key format, API contract, or authentication logic
was changed. Both re-verified findings (same-user omitted-session-id collision; `AUTH_MODE=off`'s
unprefixed key) are documented as confirmed-but-intentional/out-of-contract-change-scope, not silently
left unaddressed — see `PHASE2_PRE_IMPLEMENTATION_AUDIT.md` §4 and `PHASE2_LIMITATIONS.md`.

## 8. Identity Handling

See §4. Verified in `tests/test_conversation_continuity.py` (D1–D5) and
`benchmarks/phase2_conversation_cases.py` (IDN2-001..005, all passing): supplied name stated; missing
name handled honestly; third-party name questions never answered as the user's own; isolation between
two different `KundliContext` objects confirmed; chart-fact validation unaffected.

## 9. Repetition Prevention

See §4. Verified: a repeat 2-3 turns back is now caught (previously invisible); a genuinely new
answer that happens to share one chart fact, a short necessary reminder, or an unrelated prior answer
are all confirmed NOT suppressed (five dedicated negative controls, all passing).

## 10. Compatibility with Phase 1

Re-confirmed via 7 explicit checks in `tests/test_conversation_continuity.py` (H1–H7) and 10 cases in
the benchmark (`P1C2-001..010`, all passing): the `directness` check still exists and can block;
`relevance` is still capped non-blocking; the honest-limitation prompt sentence is still present;
filler-phrase detection still works; the directness correction addendum is intact; QC skip-intents are
unchanged; `rewrite_guard.NEVER_ADDED` is unchanged.

## 11. Model Configuration Confirmation

Unchanged. Primary `nvidia/nemotron-3.5-super-vl-120b-a12b`, fallback `nvidia/nemotron-3.5-bolt-e4b`,
Quality Checker `nvidia/nemotron-3-ultra-550b-a55b`, Humanizer `nvidia/nemotron-3.5-lightning-30b-a3b`
by default (Anthropic path still opt-in-only and disabled everywhere) — re-confirmed by reading
`app/config/settings.py` again, not assumed from Phase 0/1 documentation. No LLM provider, model ID,
or pricing configuration was touched by any Phase 2 edit.

## 12. Performance Considerations

- `topic_memory.resolve_reference` is pure Python regex/string work on an already-loaded, already-
  bounded (≤8 messages) history — no new I/O, no new network call. For the specific subset of turns it
  resolves, it **removes** an LLM call the pipeline previously made (the classifier's LLM fallback for
  an unresolved keyword-miss), a net latency and cost improvement for those turns specifically — not
  measured quantitatively in this phase (no live run was performed, per the no-external-API-call
  constraint), so this is reported as a directional, structural fact, not a measured number.
  `identity_name_note` and the widened `repeat_guard` window add a handful of string comparisons per
  turn (microseconds), not measured precisely but understood to be negligible next to a network LLM
  call. **No latency claim beyond this qualitative statement is made**, per the brief's explicit
  instruction not to claim improvement without measurement.
- No new state field is persisted to Redis; `ChatbotState.topic_resolution` exists only within a
  turn's in-memory state, so there is no payload-size or serialization impact on what is stored.
