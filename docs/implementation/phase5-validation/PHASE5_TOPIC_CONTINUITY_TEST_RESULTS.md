# Tradeva Phase 5D — Topic Continuity: Test Results

**Command:** `pytest tests/test_phase5_topic_continuity.py -q`
**Result: 14/14 passed, 0 failed.** No LLM call anywhere in this file.

| ID | Input history | Latest user message | Expected | Actual | Clarification appropriate? | Reason |
|---|---|---|---|---|---|---|
| TOP5-001 | "Meri shaadi kab hogi?" | "Kitni age mein?" | marriage | marriage | No | Single candidate, content-free follow-up |
| TOP5-002 | "Tell me about my relationship." | "How was my education indicated?" | Defer (None) | None | N/A (left to normal classifier) | "education" is an unrecognised subject, not a bare reference — TSW2-004 fix |
| TOP5-003 | "Mera career kaisa rahega?" | "Meri shaadi kab hogi?" | Defer (None) | None | No | Names its own topic (marriage) |
| TOP5-004 | career, finance | "Uska kya hoga?" | Ambiguous | Ambiguous, candidates={career, finance} | Yes | AMB2-008 fix: 2 non-relationship candidates + pronoun |
| TOP5-005 | "Meri girlfriend ke baare mein batao." | "Uska naam kya hoga?" | love | love | No | Single candidate |
| TOP5-006 | finance, relationship | "Uske baare mein aur batao." | relationship | relationship | No | Most-recent candidate IS a relationship topic — normal continuation |
| TOP5-007 | career, marriage, finance (3 switches) | "Uska kya hoga?" | Ambiguous | Ambiguous | Yes | Most-recent candidate (finance) is non-relationship, with >1 candidate + pronoun |
| TOP5-008 | "मेरी शादी कब होगी?" | "कितनी उम्र में?" | marriage | marriage | No | Devanagari path unchanged by Phase 5D |
| TOP5-009 | career, finance | "Aur agle 2 saal?" | finance | finance | No | No pronoun — resolves to most recent |
| TOP5-010 | "What is my Lagna?" | "And what does that mean for me?" | general_astrology | general_astrology | No | All tokens are stopwords/short; genuine bare reference |
| TOP5-011 | user: "Hii, kaise ho?"; assistant: mentions marriage/career | "Uska kya hoga?" | Ambiguous, no candidates | Ambiguous, candidates=[] | Yes | Assistant text is never authoritative (context-trust rule, unchanged) |
| TOP5-012 | marriage message pushed outside the 8-message lookback window | "Kitni age mein?" | Ambiguous, no candidates | Ambiguous, candidates=[] | Yes | Topic has scrolled out of the bounded history window |
| TOP5-013 | career, "Kab tak?", "phir se bolo" (long discussion) | "Meri shaadi kab hogi?" | Defer (None) | None | No | New topic (marriage) wins unconditionally |
| TOP5-014 | "Mera career kaisa rahega?" | "What about my studies this semester?" | Defer (None) | None | N/A (left to normal classifier) | "studies"/"semester" unrecognised — same mechanism as TOP5-002, different wording |

## Acceptance Criteria (brief §5D)

- `TSW2-004`: **Pass** (TOP5-002, and the benchmark's own `TSW2-004` case — 80/80, was 79/80).
- `AMB2-008`: **Pass** (TOP5-004, and the benchmark's own `AMB2-008` case, now asserting clarification).
- Existing Phase 2 topic-resolution tests: **100% pass** (47/47 in `test_conversation_continuity.py`,
  80/80 in the Phase 2 benchmark).
- No regression in existing relationship-pronoun tests: confirmed (`AMB2-005`, `AMB2-010`, `test_c6`/
  `TOP5-006` all still resolve without asking).
- No increase in unjustified topic inheritance: confirmed — every case that used to correctly resolve
  still does (verified against the full 80-case Phase 2 benchmark plus 47 unit tests, zero newly-failing
  case).
- No new LLM call: confirmed — `_has_unrecognised_subject` and the widened pronoun rule are both pure,
  deterministic, no I/O.
- No unnecessary clarification introduced in previously clear cases: confirmed — TOP5-001/003/005/006/
  008/009/010/013 all still resolve confidently, none newly ask.
