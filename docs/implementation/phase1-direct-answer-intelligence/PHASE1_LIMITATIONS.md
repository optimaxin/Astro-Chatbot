# Tradeva Phase 1 — Known Limitations

## 1. What was not implemented (deliberately out of scope, per the brief)

- Topic-continuity state across turns.
- Pronoun/reference resolution.
- The user-name ingestion fix (I-03 in the complete audit).
- A wider repeat-guard window.
- Any new chatbot personality architecture, astrology-engine change, new LLM provider, Claude Sonnet
  activation, Humanizer redesign, or consolidation of the three overlapping rewrite passes
  (language-gate/concise/humanize) the complete audit flagged as architectural duplication.
- Any frontend, message-schema, database, migration, or production-infrastructure change.

These remain exactly as the complete audit and Phase 0 baseline described them. None was touched.

## 2. What remains dependent on a future phase

- **Category C responses** (partially relevant — misses the main ask, but not via one quotable
  generic/unrelated sentence) are not reliably caught by `directness`'s quote-verified mechanism.
  Closing this would need either a looser quote requirement (raising false-positive risk on good-faith
  answers, which the brief explicitly prohibits trading away) or a structurally different mechanism —
  judged out of Phase 1's bounded scope.
- The expected-answer contract (`app/prompts/expected_answer.py`) reuses `answer_depth.is_direct_question`'s
  existing heuristic as-is. That heuristic requires either a `?` or a recognized question-form word
  (kya/kaisa/kab/...); a request phrased as a bare imperative with neither (e.g. "Meri gf ka naam
  btaa.", using "btaa" rather than the recognized "batao"/"bataiye" spellings) is classified `"open"`
  rather than `"direct"`. This does not block correct behaviour — the `"open"` hint still explicitly
  permits an honest limitation — but it is a known under-classification, documented rather than
  silently accepted as fully precise.
- Whether `directness`'s prompt wording actually achieves the right balance in practice — catching real
  Case-A-style non-answers while never flagging a genuine, honest, specific limitation (category B) —
  is a **live-model and/or human-judgment question this phase could not and did not answer**. See §3.

## 3. What could not be verified

- **No live model call was used to validate the `directness` check's real precision/recall.** Every
  test in `tests/test_direct_answer_relevance.py` uses a scripted fake Quality Checker response — it
  verifies that the deterministic verification/correction *plumbing* around a reported directness issue
  works correctly (severity capping, quote verification, correction routing, fail-safe fallback), not
  that the real `nemotron-3-ultra-550b-a55b` model, given the new prompt, will actually report the right
  things at the right rate. This is consistent with the brief's own constraint ("Do not run a test that
  can make external LLM calls") but means the core question — does this measurably reduce Case-A-style
  non-answers without new false positives — is **unanswered pending a live/human evaluation pass**,
  exactly the kind of validation the Phase 0 baseline already flagged as never having been performed for
  any prior change (QC-first, five-stage routing, Humanizer experiments) either.
- Whether the `is_good_followup`/`offers_what_was_said` mechanism in `app/prompts/followup.py` (read in
  full during Stage A, left unmodified) is, in practice, already sufficient to prevent the hard-coded
  fallback question from feeling generic in situations not covered by this Phase's added filler-based
  guard — not independently re-verified beyond reading its existing logic and tests.
- The real-world frequency of Category C vs. Category D failures in production traffic — Phase 0's
  `BASELINE_METRICS.md` has no pre-existing measurement of this, and Phase 1 did not add one (no new
  logging/metrics field was added, to keep this phase's footprint minimal; this is itself a limitation
  worth flagging for a future phase's "measure before and after" need).

## 4. Design trade-offs made explicitly

- **`relevance` left untouched, `directness` added as a new, separate, narrower check** rather than
  loosening `relevance`'s existing non-blocking cap. Rationale and the specific test that pins the old
  behaviour are both documented in `PHASE1_IMPLEMENTATION_REPORT.md` §2. Trade-off: lower risk of
  regressing an intentional, already-tested design decision, at the cost of not catching every subtle
  relevance miss `relevance` itself might have (softly) flagged.
- **Quote-verified severity for `directness`**, identical in spirit to every other check's
  verification discipline (`quote_ok` must hold before `CONFIRMED_ERROR` survives). Trade-off: a
  directness failure the checker cannot pin to one exact quoted sentence is downgraded to
  `POSSIBLE_ISSUE` and does not block — consistent with the rest of the architecture's "never trust a
  severity on its say-so" principle, but it means some real failures still ship (see §2's Category C
  note above).
- **The expected-answer contract reuses existing heuristics rather than building a new classifier**,
  per the brief's explicit instruction to avoid a duplicate intent-classification system or a new
  mandatory LLM call. Trade-off: inherits whatever precision those existing heuristics already have
  (§2's under-classification example) rather than being purpose-built for this exact use.
- **The filler-phrase regex extension is deliberately narrow** (the three reported phrases plus close
  variants) rather than an attempt at general generic-advice detection — the module's own established
  philosophy (measure, don't auto-remove, let the prompt and the model-based check do the real work)
  was preserved rather than expanded into a second enforcement mechanism.

## 5. Tests that require future live or human evaluation

- A live-model run of the Quality Checker against real (or realistically varied) Case-A/B/C/D/E style
  replies, scored by a human rater against `ai-core/docs/audits/phase0-2026-12-04/EVALUATION_RUBRIC.md`'s
  "Directness and relevance" category, to measure whether `directness` actually helps — not performed in
  Phase 1, per the no-external-API-call constraint.
- A live or replay-log-based measurement of how often `directness` fires, how often its correction
  succeeds vs. falls back to strip/safe-fallback, and whether its addition changes overall Humanizer/QC
  latency meaningfully (the correction path is already-existing infrastructure, so added latency should
  be limited to turns that actually trip the new check — not measured in this phase).
- Re-running the parts of `ai-core/benchmarks/audit_cases.py` / the Phase 0 `BENCHMARK_SPECIFICATION.md`
  cases that are explicitly marked `live=True` was out of scope for this phase (no external LLM call),
  and remains to be done in a future, explicitly-approved live evaluation phase.

## 6. Disclosure carried forward from regression testing

A broad, insufficiently-vetted `pytest tests/` run during Phase 1 regression testing caused several
pre-existing tests in `tests/test_integration.py` to execute against the real, live NVIDIA endpoint
(the `@needs_openrouter` marker they use does not skip in this environment, and the pipeline's actual
active provider is NVIDIA, not OpenRouter). This is **not** a Phase 1 code-change limitation — it is a
process error in how this phase's own testing was carried out, fully disclosed in
`PHASE1_REGRESSION_RESULTS.md` §4 and in `PHASE1_REPOSITORY_PRESERVATION.md`. It is recorded here too so
that anyone reading only this limitations file does not miss it.
