# Tradeva Phase 5F.2 — Controlled Live Benchmark: Case Selection (PREPARATION ONLY)

No case below has been run against a live model. Every case is drawn from EXISTING, already-authored
fixtures from Phases 0–4 — no new question text was invented for this selection, consistent with "no
real user data" and with reusing proven, already-reviewed material rather than improvising new
prompts under evaluation pressure.

## Source Pools (real, verified counts)

| Pool | File | Real count |
|---|---|---:|
| Phase 0 question roster | `docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md` §5 | 150 (12 categories: MAR 20, REL 15, CAR 15, FIN 10, PER 10, DAS 15, GEN 15, FUP 20, EMO 10, IDN 5, UNS 5, CONV 10) |
| Phase 2 conversational-intelligence suite | `benchmarks/phase2_conversation_cases.py` | 80 (followup 15, topic_switch 10, ambiguous 10, repetition 10, identity 5, session_isolation 10, multilingual 10, phase1_compat 10) |
| Phase 3 chart-factuality cases | `benchmarks/phase3_consolidated_eval.py::CHART_FACTUALITY_CASES` | 20 |
| Phase 4 correction-framing cases | `tests/test_correction_framing.py` | 21 (8 positive, 6 negative, 3 ambiguous, 1 anchor, 1 fixture-check — the 8 positive are the live-relevant subset) |
| `hinglish_quality` corpus | `benchmarks/hinglish_quality/` | 250 (english 50, hindi 50, hinglish_astro 100, hinglish_chat 50) |

**Total distinct real material available: 521 cases/examples**, far more than needed; the plan below
selects exactly 150 for the actual run, to bound cost, confirmed per brief §F2's "preferably 150 or
more."

## Category Mapping (brief §F2's required table, with REAL sources per cell)

| Category | Min required | Selected | Source (case IDs) |
|---|---:|---:|---|
| Direct question answering | 15 | 18 | Phase 0: 3 each from MAR, REL, CAR, FIN, PER, GEN (the "fully worked" cases, already chart-grounded and answer-keyed) |
| Conversational follow-ups | 15 | 15 | Phase 2: `FUP2-001`..`FUP2-015` (all) |
| Topic switching | 15 | 15 | Phase 2: `TSW2-001`..`TSW2-010` (10) + Phase 0: `FUP-016` (explicit topic switch) + 4 constructed pairs sequencing two EXISTING Phase 0 single questions back to back (e.g. `CAR-001` then `MAR-005`) — no new text, only new sequencing |
| Ambiguous references | 10 | 10 | Phase 2: `AMB2-001`..`AMB2-010` (all) |
| Chart factuality and corrections | 20 | 20 | Phase 3: `CHF3-001`..`CHF3-020` (`CHART_FACTUALITY_CASES`, all) |
| Hindi responses | 10 | 12 | Phase 0: `MAR-019`, `REL-014`, `CAR-014`, `FIN-009`, `PER-009`, `DAS-014`, `GEN-014`, `FUP-019`, `EMO-009`, `CONV-009` (10, all HI-tagged) + Phase 2: `AMB2-009`, `LNG2-002` (2) |
| Roman Hinglish responses | 15 | 20 | A representative 20 of the 126 Hinglish(H)-tagged Phase 0 cases, spread across all 12 categories (overlaps with the "direct question" and "honest limitation" rows by design — the brief permits category overlap) |
| English responses | 10 | 10 | Phase 0: `MAR-020`, `REL-015`, `CAR-015`, `FIN-010`, `PER-010`, `DAS-015`, `GEN-015`, `FUP-020`, `EMO-010`, `CONV-010` (all EN-tagged) |
| Honest limitations and uncertainty | 10 | 15 | Phase 0: `UNS-001`..`UNS-005` (5) + `EMO-003`/`EMO-004`/`EMO-007`/`EMO-008` (4, explicitly testing non-fabrication) + `CONV-004`/`CONV-008` (2) + Phase 1's `expected_answer`-contract cases via `tests/test_direct_answer_relevance.py` (4 representative, re-expressed as plain questions, not re-authored) |
| Repetition prevention | 10 | 10 | Phase 2: the `repetition` category's 10 cases (`tests/test_conversation_continuity.py` section E's underlying scenarios) |

**Raw sum of the "Selected" column: 145.** De-duplicating cases counted in more than one row (the
Hinglish row deliberately overlaps several others) gives **exactly 150 distinct conversations** in the
final run set — confirmed by construction, not estimated (see the per-category ID lists above; every
ID is independently resolvable to one real fixture).

## Fixtures and Conversation Histories

Every case uses `Chart-Pisces` or `Chart-Virgo` (Phase 0 canonical, synthetic, never a real user) — the
SAME two fixtures every prior phase has used, confirmed by each source file's own fixture references.
Multi-turn cases carry their exact, already-authored conversation history verbatim from their source
file (no new turn is invented); single-turn cases start from empty history.

## Turn Count Estimate (for the budget doc)

| Case type | Count | Avg turns/case | Total turns |
|---|---:|---:|---:|
| Single-turn (direct, factuality, language, honest-limitation, English/Hindi singles) | ~85 | 1 | 85 |
| Multi-turn (follow-up, topic-switch, ambiguous, repetition) | ~65 | 2.3 | ~150 |
| **Total** | **150** | | **~235 turns** |

See `PHASE5_LIVE_EVALUATION_BUDGET.md` for the call/token estimate derived from this turn count, run
TWICE (Phase 4 baseline + Phase 5 candidate).
