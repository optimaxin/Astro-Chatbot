# Tradeva Phase 5 — Scope and Risk Register

## In Scope (executed this phase)

| Item | Workstream | Outcome |
|---|---|---|
| Re-verify Phase 4 chart-validator fix | 5B | Intact, re-tested, zero regression |
| Re-verify Phase 4 auth guard | 5B | Intact, re-tested, zero regression |
| Same-user session-collision investigation | 5C | Investigated fully; no code change (see below) |
| `TSW2-004` fix | 5D | Fixed, tested, verified not a repeat of Phase 2's rejected approach |
| `AMB2-008` fix | 5D | Fixed, tested, verified against every existing AMB2/FUP2/LNG2 case |
| Live/human evaluation preparation | 5F | Prepared only; not executed |

## Out of Scope (explicitly not touched)

- Model/provider configuration, routing, or defaults (`app/llm/llm_factory.py` et al. — read only
  where its pre-existing modified state needed confirming untouched, never edited).
- `AUTH_MODE=off`'s unprefixed Redis-key contract (`scoped_session`'s `legacy` branch) — unchanged,
  re-confirmed by `test_ses5_013`.
- Entity-level reference tracking, multi-part-question handling — both explicitly out of Phase 2's
  original scope too (`PHASE2_LIMITATIONS.md` §1/§2) and not reopened here.
- Any Node/Express backend code — confirmed the AI chat path never touches it (architecture
  re-confirmed in `PHASE5_PRE_IMPLEMENTATION_AUDIT.md` §1).

## Risk Register

| Risk | Workstream | Mitigation | Residual |
|---|---|---|---|
| Widening the pronoun-ambiguity rule (AMB2-008) could make the assistant ask too often on ordinary continuations | 5D | Verified against every existing `_PERSON_PRONOUN` case in the 80-case Phase 2 benchmark plus 45 (now 47) unit tests — zero new false "ambiguous" results found | The rule still only fires with >1 candidate AND a pronoun AND a non-relationship most-recent topic; a real-conversation case outside this test corpus is unmeasured (same limitation Phase 2 already carried) |
| The new unrecognised-subject stopword list (TSW2-004) could misfire on a real phrasing not in the test corpus | 5D | Built directly from the words already present in 100% of the existing passing bare-reference cases (not invented); re-verified the full 80+47(+14 new)-case corpus still passes exactly | A real-world phrase outside the corpus and outside the stopword list would still defer correctly if it is genuinely unrecognised (the designed, safe fallback), but a genuinely bare reference using an untested filler word could be wrongly treated as "its own topic" and deferred instead of backfilled — bounded by scope to Latin-script text only, see `PHASE5_LIMITATIONS.md` |
| A test-isolation bug was found and fixed mid-phase (see below) | 5C | Found via full-suite re-run, root-caused, fixed in the same commit-worthy change, re-verified | None remaining — re-confirmed by three separate full-suite re-runs |
| Session-isolation fix could require a breaking API contract change | 5C | Investigated fully; found the real-world caller already avoids the gap; no code change made, so no breaking-change risk was taken | The gap itself remains present for a hypothetical non-frontend caller — see `PHASE5_SESSION_ISOLATION_IMPLEMENTATION.md` for the explicit contract change that would close it, left for approval |

## Incident Disclosed This Phase (full transparency, not hidden)

While authoring `tests/test_phase5_session_isolation.py`, three of its test functions used
`type(mem).configured = property(lambda self: True)` — a RAW mutation of the `RedisMemory` CLASS
(copied from an existing pattern in `benchmarks/phase2_conversation_cases.py`'s standalone-script
context, where it is harmless) with no `monkeypatch`/teardown, so it persisted for the rest of any
pytest SESSION that also imported this file. Combined with the other 29 approved files in one pytest
invocation, this caused `tests/test_safety_regression.py` to fail (10 failures) — reproduced,
root-caused (not guessed), and fixed by switching all three occurrences to
`monkeypatch.setattr(type(mem), "configured", property(lambda self: True))`, which pytest
auto-reverts at the end of each test. Re-verified clean with three separate full-suite re-runs
afterward (see `PHASE5_OFFLINE_REGRESSION_RESULTS.md`). This was caught and fixed before any
documentation claiming a clean regression run was written — no false "all passing" claim was ever
made in this phase's own record.
