# Phase 4A — Chart Claim Validator: Implementation

## Original Issue

CHF3-020 (Phase 3): `validate_reply("Aapne socha ki 7th house khaali hai, lekin asal mein Venus
wahan hai.", Chart-Pisces)` reported a contradiction for the attributed false premise ("7th house
khaali hai"), even though the sentence is CORRECTING that premise, not asserting it (Venus genuinely
is in the 7th house in this fixture).

## Root Cause

See `PHASE4_CHART_VALIDATOR_INVESTIGATION.md`. Two gaps: (1) no attribution/correction-framing
awareness anywhere in claim extraction; (2) `house_empty_claims` specifically has no negation
awareness at all, unlike the main extractor.

## Files Modified

- `app/evaluation/chart_claims.py` — added `_ATTRIBUTION_MARKER`, `_CORRECTION_MARKER` regexes and
  `_defuse_attributed_premise(sentence) -> str`; `validate_reply`'s per-sentence loop now applies this
  transform once, before any extractor runs.
- `app/evaluation/chart_reasoning.py` — `house_empty_claims` now skips creating an emptiness claim
  when the SAME clause (already tightly bounded by the pre-existing `_clause()`) contains a negation
  word, reusing the shared `NEGATION` regex already imported from `chart_claims`.

No other file was modified for this fix.

## Exact Behaviour Change

`_defuse_attributed_premise(sentence)`: if an attribution marker ("you thought/said/assumed/believed",
"your assumption", "aapne socha/kaha/bola/maana ki", "aap keh/kah rahe hain/ho/the ki", "aapka
assumption", or the Hindi equivalents) is found, AND an explicit correction marker ("but", "however",
"although", "lekin", "asal mein", "vastav mein", or the Hindi equivalents) is found AFTER it in the
SAME sentence, the text between the attribution marker's start and the correction marker's start is
removed; everything before the attribution marker and everything from the correction marker onward is
kept, unchanged, and passed to every extractor exactly as before. If either marker is absent, the
sentence is returned completely unchanged — no sentence without BOTH markers present, in this order,
is touched at all.

`house_empty_claims`'s new check: for each `_EMPTY` match, if `NEGATION.search(sentence[lo:hi])` (the
same tightly-bounded clause already used to find the house mention) finds a negation word, the
emptiness claim is skipped entirely (treated as neutral — no claim, not flipped to the opposite claim).

## Before/After Behaviour (executed, not assumed)

| Input | Before | After |
|---|---|---|
| `"7th house khaali hai."` (flat assertion, no attribution) | Contradicted | **Contradicted (unchanged)** |
| `"Aapne socha ki 7th house khaali hai, lekin asal mein Venus 7th house mein hai."` | Contradicted (the bug) | **No contradiction; Venus-in-7th claim verified** |
| `"Nahi, 7th house khaali nahi hai."` | Contradicted (ignoring the negation) | **No claim at all (correctly neutral)** |
| `"Aapne socha ki Venus 7th house mein hai, lekin asal mein Venus 5th house mein hai."` (correction TO a wrong fact) | Contradicted | **Still contradicted — the corrected claim is still checked** |
| `"Your 7th house is empty, lekin asal mein aapka career accha hai."` (no attribution marker) | Contradicted | **Still contradicted — correctly NOT defused (no "you thought"/"aapne socha")** |

## New Tests

`tests/test_correction_framing.py` — 21 tests, all passing:
- 1 reproduction anchor (confirms a flat false "empty" assertion is still caught).
- 8 positive cases (brief §5 Step 4, items 1–8: attributed-premise-plus-correction in Hinglish,
  English, and Hindi; negated premise; emptiness-vs-occupied; planetary placement).
- 6 negative cases (brief's items 1–6): an occupied house falsely called empty, a wrong placement, an
  incorrect claim AFTER "lekin", a correct correction followed by a SEPARATE false claim, correction-
  shaped wording with NO attribution marker (must not be defused), two contradictory placements in
  separate sentences — **every one still correctly produces a contradiction**.
- 3 ambiguous cases: an attribution marker with no correction marker (conservative, unchanged,
  behaviour retained); a correction marker with no attribution marker (unaffected); each of the three
  supported correction-marker words tested individually with a real attribution.
- 1 fixture-verification test anchoring the exact Chart-Pisces facts used (Venus Virgo/7th, Mercury
  Leo/6th), matching Phase 0's canonical specification — no chart fact invented.

## Existing Tests Executed

`tests/test_factual_integrity.py`, `tests/test_chart_reasoning.py`, `tests/test_quality_gate.py`,
`tests/test_concise_rewrite.py`, `tests/test_quality_first.py`, `tests/test_five_roles.py` — **all
passing, zero regressions** (see `PHASE4_REGRESSION_RESULTS.md` for exact commands/counts).

## Confirmation: Factuality Protections Preserved

- A flat false assertion (no attribution) is still contradicted — unchanged.
- A correction TO a wrong fact is still contradicted — the fix does not "automatically trust the final
  clause."
- Correction-shaped wording with no attribution marker is NOT defused — this is not a general
  "ignore sentences with lekin/but/nahi" rule, confirmed by a dedicated negative test.
- A second, unrelated false claim in the same reply (after a valid correction) is still caught.
- No existing contradiction-severity, Quality Checker, or rewrite-guard test regressed.

## Deterministic or Model-Dependent?

Fully deterministic — pure regex/string transforms, reproducible on every run, no sampling.

## New LLM Call Introduced?

None. Both changes are pure-Python string/regex logic inside the existing, already-deterministic
validation path.

## Known Limitation of This Fix (documented, not hidden)

Depends on recognizing one of a fixed list of attribution/correction phrasings. A correction phrased
with neither an attribution marker nor a correction marker from this list (e.g., a completely
different construction) is left to the PRE-FIX conservative behaviour (still potentially vulnerable to
the same class of false contradiction) — this is the deliberately conservative trade-off the brief
asked for ("If the sentence cannot be classified confidently, retain conservative existing validation
behavior"), not an oversight. See `PHASE4_LIMITATIONS.md`.

## Interaction with the Phase 3 Consolidated Benchmark — Explicit, Honest Note

Re-running `python -m benchmarks.phase3_consolidated_eval` after this fix shows `CHF3-020` now
**failing** (148/150 instead of 149/150) — this is **not a regression**. That benchmark case's
expectation (`expect_contra=True`, written in Phase 3) intentionally matches the PRE-fix (buggy)
behaviour, as a snapshot of the bug at the time it was found. The fix makes the validator correctly
report NO contradiction for that exact input, which is the opposite of what the Phase 3 case expects —
so it now shows as a benchmark "failure" purely because the old expectation is stale relative to the
new, corrected behaviour. Per the brief's explicit instruction ("do not change benchmark expectations
simply to improve the score" / "report the separate targeted regression results instead"), the Phase 3
benchmark file was **not modified** to reflect the fix. The real, authoritative regression evidence for
this fix is `tests/test_correction_framing.py`'s 21 tests, all passing. See
`PHASE4_REGRESSION_RESULTS.md` for the full, explicit accounting of this.
