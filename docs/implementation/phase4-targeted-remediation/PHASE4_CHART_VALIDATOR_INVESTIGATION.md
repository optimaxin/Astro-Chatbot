# Phase 4A — Chart Claim Validator: Investigation

## Call Path Traced (before any change)

`app.evaluation.chart_claims.validate_reply(text, facts)` splits `text` into sentences
(`split_sentences`), then per sentence calls, in order: `_dasha_date_claim`, `_extract` (the main
placement/lordship/retrograde/etc. extractor), `conjunction_claims`/`aspect_claims`
(`app.evaluation.chart_relations`), and `reasoning_claims` (`app.evaluation.chart_reasoning`, which
internally calls `house_empty_claims` among others). Each produces typed `Claim` objects, judged
immediately (`_judge`) or already carrying a `status`.

## Root Cause, Precisely Located

`app.evaluation.chart_reasoning.house_empty_claims` (lines 194-213, pre-fix): for every match of
`_EMPTY` ("khaali"/"empty"/...) in a sentence, it computes a CLAUSE bound via `_clause()` (which
already splits on comma/"but"/"lekin"/"however"/"although"/"kyunki" — confirmed by reading
`_SPLIT_ALL`), finds the nearest house mention within that clause, and unconditionally creates a
`house_occupancy` claim of `"empty"`, judged `verified`/`contradicted` purely from the REAL chart's
occupancy — with **no check at all** for whether the clause is attributing a belief to the user
("aapne socha ki...") rather than asserting it.

By contrast, the MAIN extractor (`_extract`, chart_claims.py) already has a `NEGATION` check
(line 367: `if NEGATION.search(sentence): ... return claims, ...`) — but this is a blunt, SENTENCE-WIDE
skip (confirmed by reading it: it does not use `_clause()`, so one negation word anywhere skips nearly
all extraction for the whole sentence; a documented, deliberate, pre-existing design choice per the
comment at lines 92-96, not something Phase 4 changes). It has no awareness of attribution/correction
framing either — "aapne socha ki Venus 5th house mein hai, lekin..." contains no negation word at all,
so `_extract` would process it normally and could extract a false, contradicted claim from the
attributed clause exactly as `house_empty_claims` does.

**Two distinct gaps, confirmed by direct execution before any fix:**
1. No module recognises attribution+correction framing ("you thought X, but actually Y") — affects
   both `house_empty_claims` and `_extract`.
2. `house_empty_claims` specifically has no negation awareness at all (unlike `_extract`, which has a
   blunt one) — "7th house khaali nahi hai" ("is NOT empty") was read as asserting emptiness.

## Related Code Inspected

- `app.evaluation.chart_relations` (conjunction/aspect claims) — not implicated; operates on explicit
  two-graha relations, not single-house occupancy/emptiness statements.
- `app.evaluation.rewrite_guard`/`post_rewrite` (rewrite/post-rewrite guards) — downstream of
  `validate_reply`; unaffected by this fix since they consume its OUTPUT (claims), not its internals.
- `app.prompts.builder.BASE_SYSTEM_PROMPT` already instructs: *"If the user states a chart fact that
  differs from the chart, gently say what their chart actually shows, then answer from that."* — this
  is the EXACT scenario CHF3-020 breaks: the prompt already asks the model to produce correction-
  framed replies, and the validator could not correctly check one.
- `tests/test_factual_integrity.py`, `tests/test_chart_reasoning.py` — read in full; neither contains
  a test resembling this exact attribution/correction pattern, confirming this is a genuine, previously
  untested gap, not a known-and-accepted limitation.

## Smallest Safe Location for the Fix

Two minimal, additive changes, at the exact two points the gaps were found (not a rewrite of either
module):
1. `app.evaluation.chart_claims.validate_reply`'s per-sentence loop: apply a new, narrow
   `_defuse_attributed_premise(sentence)` transform before any extractor sees the sentence. This
   protects ALL extractors uniformly (both `_extract` and everything `reasoning_claims` calls,
   including `house_empty_claims`) from the attribution+correction case, with one change point.
2. `app.evaluation.chart_reasoning.house_empty_claims`: add a clause-scoped negation check (reusing
   the existing, shared `NEGATION` regex already imported from `chart_claims`) for the bare-negation
   case, which the attribution fix does not cover (no attribution marker is present in
   "khaali nahi hai").

See `PHASE4_CHART_VALIDATOR_IMPLEMENTATION.md` for the exact diffs and verification.
