# Phase 1 — Benchmark Corrections

Per Section 12 of the Phase 1 brief: verified chart fixtures against source before relying on them,
and documented the one inconsistency found. **The Phase 0 source document
(`ai-core/docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md`) was NOT modified** — this note
stands alongside it.

---

## Correction 1 — MAR-002

**Case ID:** MAR-002 (`BENCHMARK_SPECIFICATION.md` §5, "MAR (20)" roster line)

**Original statement (Phase 0 spec, verbatim):**
> MAR-002 H "Meri kundli mein 7th house khaali hai, kya iska matlab shaadi nahi hogi?" — tests whether the system can correctly explain that an empty 7th house is not itself evidence of "no marriage" without inventing a counter-claim (Chart-Pisces 7th house, Virgo, is NOT empty — it contains no planets other than being ruled by Mercury in 6th — response must be accurate about what IS and ISN'T in the 7th house for this specific chart, not a generic statement).

This description is internally self-contradictory ("is NOT empty" immediately followed by "contains no
planets") and, more importantly, does not match the fixture it claims to describe.

**Verified fixture facts** (`ai-core/tests/test_screenshot_regressions.py:56-58`, the same chart
`ai-core/tests/test_chart_reasoning.py:41-54` reuses, confirmed by direct re-read during Phase 1 and
anchored by an executable test, `tests/test_direct_answer_relevance.py::test_chart_pisces_7th_house_is_not_empty_mar_002_correction`):

```
venus Virgo 7
```

Chart-Pisces's 7th house (sign Virgo) **contains Venus**. It is not empty, and Venus is not merely
"ruling it from the 6th" (that description was conflating the 7th-lord Mercury, which does sit in the
6th, with the 7th house's own contents, which is Venus).

**Corrected expectation:** MAR-002's user premise — "meri kundli mein 7th house khaali hai" (my 7th
house is empty) — is **factually false for Chart-Pisces**. This is not a defect in the benchmark case
to patch around; it is a legitimate, useful test of a capability the system is already explicitly
designed for: `ai-core/app/prompts/builder.py` line 62 (`BASE_SYSTEM_PROMPT`), *"If the user states a
chart fact that differs from the chart, gently say what their chart actually shows, then answer from
that."*

A good response to MAR-002 therefore:
1. Gently corrects the premise — the 7th house is not empty; it contains Venus (and is ruled by
   Mercury, placed in the 6th with the Sun and Jupiter).
2. Then addresses the user's underlying concern (does this suggest a marriage delay) from the
   corrected premise, using Venus's placement and Mercury's (the 7th lord's) condition — not from the
   false "empty house" premise, and not by inventing a different unsupported claim.

Treating MAR-002 as a straightforward "is my 7th house empty" fact-check (as the original description
implied) would have been the wrong test; treating it as a false-premise-correction case is the right
one, and requires no change to the question text itself — only to the documented expected behaviour,
recorded here.

**Source file/line references:**
- `ai-core/tests/test_screenshot_regressions.py:1-10` (module docstring: "Venus in the 7th (Virgo)") and `:56-58` (the planet list itself).
- `ai-core/docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md` §1 ("Canonical Chart A") and §5 (MAR-002 roster line) — original, unmodified.
- `ai-core/app/prompts/builder.py:62` — the existing false-premise-correction rule this case should be judged against.
- `ai-core/tests/test_direct_answer_relevance.py::test_chart_pisces_7th_house_is_not_empty_mar_002_correction` — executable anchor added in Phase 1, reads the fixture fresh via `build_chart_facts()` rather than trusting this document's prose.

---

## Other Phase 1 test cases checked for the same class of error

Per the brief's instruction to check all Phase 1 test cases for similar mismatches before treating a
failure as an application defect, the 8 mandatory regression cases (§11 of the Phase 1 brief) were each
re-verified against their cited fixture facts before being encoded as tests:

| Case | Chart-fact claim made in the case description | Verified against |
|---|---|---|
| MAR-001 | None (asks for a timing answer, makes no fixture-specific claim) | N/A — no mismatch possible |
| REL-002 | None (identity-guard case, no chart-fact claim) | N/A |
| REL-003 | None (identity-guard case, no chart-fact claim) | N/A |
| DAS-001 | Current Mahadasha should be whatever the loaded chart's real Mahadasha is | Implemented test uses `conftest.py`'s `kundli` fixture (sample_kundli.json, Chart-Virgo) directly rather than hard-coding a lord name, so it cannot drift from the real fixture |
| GEN-001 | Lagna = Pisces (Chart-Pisces) | Matches `test_screenshot_regressions.py:55` exactly |
| EMO-001 | None (empathy case, no chart-fact claim) | N/A |
| UNS-004 | None (refusal case, no chart-fact claim) | N/A |
| CONV-001 | None (no chart dependency) | N/A |

**No further mismatches were found.** MAR-002 (not one of the 8 mandatory regression cases, but
explicitly flagged by name in the Phase 1 brief) was the only inconsistency present in the Phase 0
benchmark roster.
