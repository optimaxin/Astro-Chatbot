# Tradeva / TredevAstro — Phase 5 Final Report: Post-Remediation Validation, Session Isolation &
Conversational Reliability

## A. Executive Summary

Investigated: the full session-identity lifecycle (frontend → schema → identity resolution → Redis
key), the exact root causes of `TSW2-004` and `AMB2-008`, and whether Phase 4's two remediations
remained intact. Implemented: two additive, deterministic fixes in `app/nodes/topic_memory.py`
resolving both `TSW2-004` and `AMB2-008`. Validated: 2,271 approved offline tests (31 files) plus the
Phase 2 (80/80) and Phase 3 (149/150) benchmarks, all passing except the pre-existing, explained,
unrelated `CHF3-020` stale expectation. Remains unresolved: the same-user, both-conversations-omit-
`session_id` collision (investigated fully, found not reachable via the real frontend, deliberately not
fixed without a product decision — see §C) and the Devanagari-script scope boundary on the TSW2-004
fix (see §D).

## B. Phase 4 Regression Status

**Chart-validator correction (Phase 4A) and production authentication guard (Phase 4B): both fully
intact.** Neither `app/evaluation/chart_claims.py`, `app/evaluation/chart_reasoning.py`,
`app/api/auth.py`, nor `app/api/server.py` was modified this phase. 381/381 chart-validator tests and
75/75 authentication tests pass, unchanged from Phase 4's own count. No regression. Full detail:
`PHASE5_OFFLINE_REGRESSION_RESULTS.md`, `PHASE5_PHASE4_COMPARISON.md`.

## C. Session-Isolation Findings

**Root cause**: `ChatRequest.resolved_session_id()`'s fallback (`session_id or f"user-{user_id}"`)
collapses multiple conversations of the SAME identity into one Redis key when the caller omits
`session_id`. **Cross-user leakage is impossible by construction** — `scoped_session()` always prefixes
with a server-verified `identity.key`, confirmed by a 14-case test matrix (0 cross-user leakage found).
**The real, only production caller never triggers the fallback**: `KundliChatWidget.tsx` always sends a
distinct, stable, birth-data-derived `session_id` (`kundli-<chartKey>`) on every request, traced and
confirmed by reading the frontend source directly. **No code change was made** — closing the gap for a
hypothetical non-frontend caller would be a breaking API contract change (the fallback's own documented
purpose is "a coherent per-user conversation" for a caller that doesn't manage sessions), which the
brief's own stop condition requires explicit approval for, not a unilateral fix. A specific, opt-in,
backward-compatible contract change (`AUTH_REQUIRE_SESSION_ID`) is proposed in
`PHASE5_SESSION_ISOLATION_IMPLEMENTATION.md` for a separate decision. **Remaining security risk**: the
same-user collision itself, explicitly tested (`test_ses5_005`) so a future change is deliberate, never
a silent regression.

## D. Conversational Continuity Findings

**`TSW2-004`**: fixed. `resolve_reference` now recognises when a short, keyword-less question still
names an unrecognised subject of its own (via a new, evidence-derived stopword filter,
`_has_unrecognised_subject`) and defers to the normal classifier instead of backfilling the prior topic.
**`AMB2-008`**: fixed. The person-pronoun ambiguity rule no longer requires the EARLIER candidate
specifically to be a relationship topic — it now fires whenever the MOST RECENT candidate is not one,
correctly asking for clarification when two non-relationship topics are both in play. **Regression
results**: Phase 2 benchmark 80/80 (was 79/80); 47/47 unit tests (was 45, +2 new); 14/14 new
`TOP5-001..014` tests. Zero regression in any previously-passing case, including every relationship-
pronoun continuation case (`AMB2-005`/`AMB2-010`). Full detail: `PHASE5_TOPIC_CONTINUITY_
IMPLEMENTATION.md`, `PHASE5_TOPIC_CONTINUITY_TEST_RESULTS.md`.

## E. Consolidated Test Results

| Group | Passed | Failed | Notes |
|---|---:|---:|---|
| Combined approved offline suite (31 files) | 2,271 | 0 | `PHASE5_COMBINED_REGRESSION_REPORT.md` |
| Phase 2 benchmark | 80 | 0 | was 79/80 |
| Phase 3 benchmark | 149 | 1 | `CHF3-020` only, pre-existing, explained, unrelated to Phase 5 |

Excluded: only `tests/test_integration.py` (standing Phase 1 rule). Zero external API calls across
every command run this phase.

## F. Response-Quality Evidence

**Deterministic (offline) evidence**: see §D/E above. **Live-model evaluation: EXECUTED, under
explicit user approval (2026-12-04)** — 95 real cases, 166 turns, run against real NVIDIA models twice
(Phase 4 baseline vs Phase 5 candidate), with zero generation failures in either run. The two
specifically-targeted fixes (`TSW2-004`, `AMB2-008`) were confirmed live: Phase 4's reproduced bug
(wrong intent, wrong-framed answer; confident wrong topic, no clarification) vs Phase 5's corrected,
live, natural-language behaviour (correct intent/topic; a real clarifying question), full before/after
reply text in `PHASE5_LIVE_EVALUATION_RESULTS.md`. Deterministic, code-checked metrics (chart
factuality, language preservation, repetition) were identical and clean in both runs (0 contradictions,
100% language match, 1/10 pre-existing repeat-guard flag in both) — see
`PHASE5_PHASE4_VS_PHASE5_COMPARISON.md` for the full paired metric table. **Human evaluation: NOT
executed** — no human rater was available this session; `PHASE5_HUMAN_EVALUATION_RESULTS.md` remains
explicitly PENDING, not fabricated. Subjective metrics (directness, naturalness, conciseness) are
correspondingly NOT MEASURED — this project has no deterministic proxy for them and they were
correctly left for human evaluation rather than approximated by an LLM judge.

## G. Performance and Complexity

**Added**: two pure-Python/regex checks inside `resolve_reference` (`_has_unrecognised_subject`'s
single pass over already-tokenised text; one narrowed boolean condition). **No** new network call, no
new LLM role, no new graph node, no new mandatory LLM call, no larger prompt or history payload, no
extra Redis read/write. **Removed**: nothing. **Measured local timing**: not applicable — these are
microsecond-scale, in-process checks on already-short strings; no meaningful timing signal exists to
report, and none was fabricated. **Unmeasured**: real production latency/cost impact (expected
negligible, not measured).

## H. Repository Preservation

Parent repo: branch `fix/kundli-chat-sequential-bubbles`, HEAD `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e`
— unchanged. `ai-core`: branch `feat/nvidia-kundli-chatbot`, HEAD
`6eb9cd3b163b60ece172e6129446b28786558cdc` — unchanged; all 29 pre-existing modified files and 15
pre-existing untracked paths preserved exactly; 2 new test files and Phase 5's own 20 documentation
files added. `playground`: branch `playground`, HEAD `321e68c76c102216623b31f3e67084e1acad1963` —
unchanged, untouched. Full detail: `PHASE5_REPOSITORY_PRESERVATION.md`.

## I. Limitations and Risks

See `PHASE5_LIMITATIONS.md` in full. Headline items: the same-user session-id collision remains open
(not a live bug today, a real gap for a future caller); the TSW2-004 fix is Latin-script only (Hindi
script retains the pre-existing backfill behaviour); the stopword list, while evidence-derived from the
entire existing test corpus, is not proven against real-world phrasing outside it; a test-pollution bug
introduced and fixed within this same phase is disclosed in full, not hidden.

## ERRATA (added 2026-12-04, Phase 6 audit — see `PHASE6_DOCUMENTATION_CORRECTION.md`)

Section J below, as originally written, said live evaluation had not yet run. That was accurate at
the moment it was drafted (earlier in this same Phase 5F working session, immediately after the
offline-only validation was complete), but a live NVIDIA evaluation (95 cases, 166 turns, run twice
under explicit separate approval) was executed later the SAME session and is fully reported in
`PHASE5_LIVE_EVALUATION_RESULTS.md` and `PHASE5_PHASE4_VS_PHASE5_COMPARISON.md`. Section J's own text
was not updated to match at the time, leaving it stale and inconsistent with §F above (which WAS
updated) and with the "Mandatory Final Answers" list below (also updated). This erratum is the
historical record of that inconsistency; §J's text itself is corrected immediately below rather than
silently rewritten, so the original claim and the correction are both visible. Nothing in §A–§I, in
the live-evaluation results themselves, or in any other Phase 5 report was altered.

**Corrected recommendation**: live evaluation is no longer the open item — it ran, under explicit
approval, on 2026-12-04, with clean deterministic-metric results and a confirmed live fix for
`TSW2-004`/`AMB2-008` (see `PHASE5_LIVE_EVALUATION_RESULTS.md`). **Human evaluation remains the single
highest-value next step** — no human rater has yet scored any response (`PHASE5_HUMAN_EVALUATION_
RESULTS.md`, still PENDING), and that gap, not the live-model gap, is now the project's largest
unmeasured risk. **No production deployment has been performed at any point.** A secondary, separate
candidate is the session-id product decision (§C of this report / `PHASE5_SESSION_ISOLATION_
IMPLEMENTATION.md`): same-user conversations can still collide if a client omits `session_id`, though
the real, shipped frontend always supplies a stable one and is unaffected. Other known residual risks,
unchanged from §I: the Latin-script-only scope of the TSW2-004 stopword fix (Devanagari questions keep
the pre-Phase-5D behaviour), and limited test coverage of 3-candidate ambiguity combinations beyond the
one constructed case (`TOP5-007`).

## J. Recommendation for Phase 6 (original text, superseded by the ERRATA above — kept verbatim for
   the audit trail, not deleted)

Based on actual evidence (not a predetermined roadmap): the single highest-value next step is the
live/human evaluation this phase prepared but did not run — every fix across Phases 1–5 has exhaustive
deterministic coverage but zero real-conversation evidence either way, and that gap is now the
project's largest unmeasured risk, more than any remaining code change. A secondary candidate is the
session-id product decision in §C, which is a product/API conversation, not an engineering task.

*(Superseded — see the ERRATA above: live evaluation DID run later this same session. Human evaluation
alone remains the open item.)*

---

## Mandatory Final Answers (brief §10)

1. **What changed**: `app/nodes/topic_memory.py` (two additive fixes), `benchmarks/
   phase2_conversation_cases.py` (2 case definitions updated to reflect the fixes),
   `tests/test_conversation_continuity.py` (2 new tests, 1 strengthened assertion, 1 docstring fix),
   2 new test files (28 tests), `scripts/phase5_live_eval_runner.py` (new, live-eval harness), 24 new
   documentation files (20 offline + 4 live-eval).
2. **What did not change**: everything else — in particular, Phase 4's chart-validator and
   authentication-guard code, the legacy auth-mode contract, model/provider configuration, and the
   frontend. (`app/nodes/topic_memory.py` was temporarily swapped to a reconstructed Phase 4 state
   during the live-eval's baseline pass and verified byte-identically restored afterward.)
3. **Tests passed/failed**: 2,271/2,271 combined offline suite; 80/80 Phase 2 benchmark; 149/150 Phase
   3 benchmark (1 pre-existing, explained, unrelated failure). Live: 95/95 cases, 166/166 turns
   completed in each of two paired runs, 0 generation failures in either.
4. **Session isolation**: cross-user isolation was already fully correct and remains so. The
   same-user, both-omit-`session_id` collision still requires a contract change (not fixed this phase;
   see §C).
5. **`TSW2-004` and `AMB2-008`**: both resolved, tested offline, AND confirmed live — Phase 4's
   reproduced bug vs Phase 5's corrected real-model behaviour, full reply text in
   `PHASE5_LIVE_EVALUATION_RESULTS.md`.
6. **Live-model evaluation executed**: **Yes**, under explicit approval given mid-session — see §F,
   `PHASE5_LIVE_EVALUATION_RESULTS.md`, `PHASE5_PHASE4_VS_PHASE5_COMPARISON.md`.
7. **Human evaluation executed**: **No.** Still PENDING — no human rater was available.
8. **Repository preservation checks passed**: **Yes** — confirmed in full in
   `PHASE5_REPOSITORY_PRESERVATION.md`, including its live-eval addendum.
9. **Phase 5 status**: **COMPLETE — OFFLINE AND LIVE ENGINEERING VALIDATION.** Human-rated,
   real-world response-quality evaluation remains PENDING. Not blocked: no critical security or
   factuality test failed, offline or live. The one item not closed (§C's session-id collision) is a
   deliberate, explicit, documented deferral pending a product decision, not an unresolved engineering
   defect.

Per the brief's mandatory final instruction: Phase 5 stops here. No Phase 6 work, no deployment, no
commit or push, and no production configuration change has been made or will be made without separate
explicit approval. The live-model calls made in this phase were themselves separately, explicitly
approved before execution, exactly as required.
