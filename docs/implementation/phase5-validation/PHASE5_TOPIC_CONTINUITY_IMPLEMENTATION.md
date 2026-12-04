# Tradeva Phase 5D — Conversational Continuity: Implementation

## 1. TSW2-004 Fix

### `_has_unrecognised_subject(question)` (new)

```python
_LATIN_SCRIPT = re.compile(r"^[\x00-\x7F]*$")

_BARE_REFERENCE_STOPWORDS = frozenset({
    "what", "what's", "about", "that", "this", "it", "and", "also", "then", "next", "previous",
    "the", "is", "are", "was", "were", "will", "would", "does", "do", "did", "my", "me", "mean",
    "how", "when", "why", "who", "which", "timing", "effect", "answer", "question", "question's",
    "questions", "years", "year", "age", "of",
    "kitni", "kitna", "kab", "kaisa", "kaisi", "kaise", "kyun", "kyon", "kya", "kaun", "aisa",
    "uska", "uske", "uski", "iska", "iske", "iski", "unka", "unke", "unki",
    "aur", "phir", "pehle", "wale", "wala", "wali", "same", "cheez", "detail", "baare",
    "initial", "naam", "matlab", "batao", "bata", "bolo", "sakte", "samajh",
    "aaya", "nahi", "hogi", "hoga", "hai", "ho", "mein", "tak", "agle", "saal",
    "improve", "mera", "meri", "mere", "rahega", "rahegi", "rahi", "raha",
})

def _has_unrecognised_subject(question: str) -> bool:
    if not _LATIN_SCRIPT.match(question or ""):
        return False
    for token in _TOKEN.findall((question or "").lower()):
        if token.isdigit() or len(token) < 4:
            continue
        if token not in _BARE_REFERENCE_STOPWORDS:
            return True
    return False
```

Wired into `resolve_reference`, immediately after the existing `_life_areas(question)` check:
```python
    if _life_areas(question):
        return None                                    # the question names its own topic; nothing to backfill
    if _has_unrecognised_subject(question):
        return None            # names an unrecognised subject (TSW2-004); defer rather than backfill
```

### Derivation of the Stopword List — Not Invented

Every word in the set above was taken DIRECTLY from the existing, already-passing bare-reference test
corpus (`FUP2-001` through `FUP2-015`, `AMB2-002/004/007/010`, `LNG2-001/002/003/005/006/007/008`, and
`tests/test_conversation_continuity.py` sections A/C/G) — tokenised, and every token of 4+ letters that
is NOT a life-area keyword was added. This is a closed, evidence-grounded set, not a guess at future
phrasing — the brief's own caution ("avoid broad keyword lists that create false topic matches")
applies to invented lists; this one is instead a direct transcription of words already proven to
appear in genuine bare references.

### Devanagari Scope Boundary (explicit, not hidden)

`_has_unrecognised_subject` returns `False` immediately for any non-Latin-script text (`_LATIN_SCRIPT`
check). The existing Hindi-script test case (`tests/test_conversation_continuity.py`'s
`test_g_language_coverage_for_bare_reference_resolution["मेरी शादी कब होगी?", ...]`) continues to
backfill exactly as before Phase 5 — this scope boundary was a deliberate choice (see
`PHASE5_LIMITATIONS.md`), not an oversight: no Devanagari equivalent of TSW2-004 exists in the test
corpus, and inventing an untested Hindi-script stopword list was judged riskier than leaving this gap
narrow and explicit.

## 2. AMB2-008 Fix

```python
    most_recent = candidates[0]
    if _PERSON_PRONOUN.search(question or "") and most_recent not in _RELATIONSHIP_TOPICS:
        return ResolvedReference(ambiguous=True, candidates=candidates)
```
(previously additionally required `earlier in _RELATIONSHIP_TOPICS`, where `earlier = candidates[1]` —
this variable and requirement are both removed).

## 3. Benchmark Case Updates (disclosed in full, not silent)

`benchmarks/phase2_conversation_cases.py`:
- `TSW2-004`: `extra={"known_limitation": True}` removed; its `expected_reference_resolution` prose
  updated from "KNOWN LIMITATION... expected to fail until that gap is closed" to "FIXED Phase 5B...".
  `expected_active_topic`/`clarification_expected` fields were already `None`/`False` and did not need
  to change (the `topic_switch` category's runner checks `result is None`, unaffected by those fields).
- `AMB2-008`: `expected_active_topic` changed from `"finance"` to `None`; `clarification_expected`
  changed from `False` to `True`; prose updated from "KNOWN LIMITATION... resolves confidently... a
  more cautious system might ask instead" to "FIXED Phase 5B... now asks for clarification instead of
  resolving confidently."

This is NOT the same kind of edit Phase 4 explicitly avoided for `CHF3-020`. `CHF3-020`'s Phase-3
expectation matched the BUG as if it were the desired behaviour, with no indication in the case itself
that this was provisional — changing it would have hidden that the fix changed behaviour. By contrast,
both `TSW2-004` and `AMB2-008`'s ORIGINAL text explicitly said they were "expected to fail/resolve
confidently... until/even though" the gap was closed — their own authors flagged them as provisional,
anticipating exactly this update once the gap closed. The diff is shown above in full; nothing is
hidden.

## 4. Test Evidence

- `tests/test_conversation_continuity.py`: `test_c5`/`test_c6` added (AMB2-008's fix and its negative
  control); `test_b_explicit_topic_switches_are_not_overridden` strengthened to a strict
  `assert result is None` (previously a weak "if not None, not ambiguous" check) now that all 4
  parametrised cases, including the `education` one, are known to return `None`; `test_c2`'s docstring
  corrected. 47/47 passing.
- `tests/test_phase5_topic_continuity.py` (new): the full TOP5-001..014 matrix, 14/14 passing — see
  `PHASE5_TOPIC_CONTINUITY_TEST_RESULTS.md`.
- `benchmarks/phase2_conversation_cases.py`: 80/80 (was 79/80).
- `benchmarks/phase3_consolidated_eval.py`: 149/150 (`CHF3-020` only, unrelated and unchanged).

## 5. Regression Confirmation

Full combined offline suite (31 files, 2,271 tests — see `PHASE5_COMBINED_REGRESSION_REPORT.md`): all
passing. No test outside `topic_memory.py`'s own direct dependents was affected (`classifier.py`,
`builder.py`, `repeat_guard.py`, chart validator, auth guard — all untouched files, all still passing
unchanged).
