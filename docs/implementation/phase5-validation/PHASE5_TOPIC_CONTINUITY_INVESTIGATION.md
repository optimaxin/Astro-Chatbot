# Tradeva Phase 5D — Conversational Continuity: Investigation

## TSW2-004 — Root Cause (confirmed by reproduction, not assumed)

`app/nodes/topic_memory.py::resolve_reference`, pre-fix: after `_life_areas(question)` finds no
recognised keyword (true for "How was my education indicated?" — "education" is not in
`app.nodes.classifier.KEYWORDS` anywhere, confirmed by reading the full table), the function has no
way to distinguish that case from a genuinely content-free bare reference ("Kitni age mein?"). Both are
short and keyword-less, so both reached the same backfill branch, which — with exactly one candidate in
history (`relationship`, from "Tell me about my relationship.") — returned
`ResolvedReference(ambiguous=False, resolved_topic="relationship")`. Reproduced directly:
`resolve_reference("How was my education indicated?", h)` returned the `relationship` topic before any
change, confirmed via `benchmarks/phase2_conversation_cases.py`'s own `TSW2-004` case
(`run_case` returned `ok=False` before this phase's fix).

## AMB2-008 — Root Cause (confirmed by reproduction)

The pre-fix ambiguity rule (`app/nodes/topic_memory.py:193-198`, before this phase):
```python
if (_PERSON_PRONOUN.search(question) and most_recent not in _RELATIONSHIP_TOPICS
        and earlier in _RELATIONSHIP_TOPICS):
```
required the EARLIER candidate specifically to be a relationship topic. For "Mera career kaisa
rahega?", "Paisa kaisa rahega?", "Uska kya hoga?" — candidates are `["finance", "career"]`, neither a
relationship topic — so the condition's last clause (`earlier in _RELATIONSHIP_TOPICS`) was always
False, and the function fell through to the confident-resolution branch, returning `finance`.
Reproduced directly via `benchmarks/phase2_conversation_cases.py`'s `AMB2-008` case, which Phase 2 had
already recorded as passing (because the case's OWN expectation matched this behaviour, annotated
"KNOWN LIMITATION").

## Why Phase 2's Own Rejected Alternative Is Not What Phase 5 Implements

`PHASE2_LIMITATIONS.md` explicitly records that Phase 2 considered and REJECTED "treating every
topic-less short message as ambiguous and asking for clarification" for TSW2-004, and "broadening [the
pronoun rule] to any two-topic-plus-pronoun case" for AMB2-008, each time because it would make the
assistant ask far more often on ordinary continuations. Phase 5D's fixes are narrower than both
rejected alternatives:

- **TSW2-004's fix does not ask for clarification at all.** It makes `resolve_reference` return `None`
  (defer to the normal classifier) only when the question contains a substantive (4+ letter) word that
  is neither a recognised life-area keyword NOR one of a small, closed set of generic interrogative/
  connective words already present in 100% of the EXISTING passing bare-reference test cases (see
  `PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md` for the exact set and its derivation). This is a narrower
  signal than "every topic-less short message," verified by re-running every one of the 55 existing
  bare-reference-dependent cases (`FUP2-*`, `AMB2-*`, `LNG2-*`, plus `tests/test_conversation_
  continuity.py`'s sections A/C/G) and confirming none of them newly defers.
- **AMB2-008's fix does not ask for clarification on "any two-topic-plus-pronoun case."** It still
  requires BOTH a person-pronoun AND more than one candidate; it only drops the extra, narrower
  requirement that the EARLIER (not most-recent) candidate specifically be a relationship topic. A
  pronoun continuing the MOST RECENT topic, when that topic IS a relationship one (`AMB2-005`,
  `AMB2-010`), is still correctly left unambiguous — re-verified by `test_c6`/`TOP5-006`.

## Code Locations Changed

- `app/nodes/topic_memory.py::resolve_reference` — one new early-return check (TSW2-004) and one
  narrowed condition (AMB2-008; removed the `earlier in _RELATIONSHIP_TOPICS` requirement).
- `app/nodes/topic_memory.py` — two new module-level helpers: `_BARE_REFERENCE_STOPWORDS`,
  `_has_unrecognised_subject`.

No other file in the conversational pipeline (`classifier.py`, `builder.py`, `repeat_guard.py`, etc.)
was touched.
