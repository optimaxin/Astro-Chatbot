# Tradeva Phase 5 — Phase 4 Comparison

| Metric | End of Phase 4 | Start of Phase 5 (before 5D) | End of Phase 5 |
|---|---:|---:|---:|
| `ai-core` HEAD | `6eb9cd3b163b60ece172e6129446b28786558cdc` | same | same (no commit) |
| Approved offline suite (29 files) | 2,241 passed, 0 failed | 2,241 passed, 0 failed | 2,271 passed, 0 failed (31 files: +2 new Phase 5 files [28 tests], +2 new tests in an existing file — see `PHASE5_COMBINED_REGRESSION_REPORT.md` for the exact file list and count) |
| Phase 2 benchmark | 79/80 (`TSW2-004` failing) | 79/80 (unchanged) | **80/80** |
| Phase 3 benchmark | 149/150 (`CHF3-020` failing, explained) | 149/150 (unchanged) | 149/150 (`CHF3-020` only; `TSW2-004` now passes) |
| Chart-validator tests | 381/381 | 381/381 | 381/381 (unchanged) |
| Authentication tests | 75/75 | 75/75 | 75/75 (unchanged) |

## What Changed Between Phase 4 and Phase 5

- `app/nodes/topic_memory.py`: two additive changes (Phase 5D) — `_has_unrecognised_subject`/
  `_BARE_REFERENCE_STOPWORDS` (new), and the widened pronoun-ambiguity condition in `resolve_reference`
  (one line narrowed from two conditions to one). Neither file was touched by Phase 4.
- `benchmarks/phase2_conversation_cases.py`: `TSW2-004` and `AMB2-008`'s case definitions updated to
  reflect the now-fixed behaviour (see `PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md`).
- `tests/test_conversation_continuity.py`: 2 new tests added (`test_c5`, `test_c6`), one existing test
  (`test_b_explicit_topic_switches_are_not_overridden`) strengthened from a weak to a strict assertion,
  one docstring (`test_c2`) corrected for accuracy.
- Two new test files: `tests/test_phase5_topic_continuity.py` (14 tests),
  `tests/test_phase5_session_isolation.py` (14 tests).
- Nothing Phase 4 touched (`app/evaluation/chart_claims.py`, `chart_reasoning.py`, `app/api/auth.py`,
  `app/api/server.py`) was modified again in Phase 5 — confirmed by `git status --short` showing no
  new diff against those four files beyond what Phase 4 already introduced (re-verified, not assumed).

## Conclusion

Phase 4's two remediations are fully intact, unmodified, and still 100% test-covered. Phase 5's own
changes are confined to the conversational-continuity module and its own tests/benchmark, with zero
overlap with Phase 4's files.
