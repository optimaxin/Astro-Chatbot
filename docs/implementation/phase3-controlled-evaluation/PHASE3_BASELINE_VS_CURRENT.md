# Tradeva Phase 3 — Baseline vs. Current Implementation

## What "Baseline" Means Here, and Why

**No Phase 1 or Phase 2 change was ever committed** — every edit across both phases exists only in
the current uncommitted working tree. This means `ai-core`'s git `HEAD` (`6eb9cd3b163b60ece172e6129446b28786558cdc`)
is not an arbitrary "old commit" guessed at — it is **exactly** the state of every file Phase 1/2
touched immediately before either phase began, verified two ways:
1. None of the files Phase 1/2 modified for their NEW mechanisms (`app/nodes/repeat_guard.py`,
   `app/nodes/classifier.py`, `app/nodes/topic_memory.py` [new], `app/prompts/roles/quality_checker.py`,
   `app/prompts/builder.py`, `app/nodes/qc_correction.py`, `app/evaluation/response_quality.py`,
   `app/prompts/followup.py`, `app/api/auth.py`, `app/state/chatbot_state.py`) appear in the list of
   16 files that already had OTHER, pre-existing uncommitted changes before Phase 1 started (recorded
   in `PHASE1_REPOSITORY_PRESERVATION.md`). So for these specific files, `git show HEAD:<path>` is
   identical to their state before Phase 1 — confirmed by direct extraction this phase, not assumed.
2. Directly confirmed by grep on the extracted baseline files: zero occurrences of `"directness"` in
   the baseline `quality_checker.py`, zero occurrences of `"topic_memory"`/`"resolve_reference"` in the
   baseline `classifier.py`, zero occurrences of `"identity_name_note"` in the baseline `builder.py`,
   and the baseline `builder.py::PROMPT_VERSION` reads exactly `"kundli-chat-2.6"` — matching what
   Phase 1's own implementation report recorded as the value immediately before its first edit.

**What this baseline is NOT**: a baseline of actual chatbot response TEXT. Generating a real response
— before or after — requires a live call to the primary model, which is not authorized in Phase 3.
Every comparison below is therefore at the **mechanism level** (does this deterministic function exist,
and what does it do, given the same input) — real, executed, verified, but not a comparison of two
full conversational answers.

## Mechanism-Level Comparisons (executed this phase, not assumed)

### Repeat-guard window (Phase 2C)

**Executed** (`git show HEAD:app/nodes/repeat_guard.py` loaded as a standalone module and called
directly, side by side with the current module, on identical input — reproducible, not a transcript):

```
turn_minus_2 = "Your 7th lord Mercury sits in the 6th house with the Sun and Jupiter."
turn_minus_1 = "Love marriage looks more likely than arranged, going by Venus placement."
new_reply    = turn_minus_2   # repeats the turn 2 BACK, not the immediately previous one

BASELINE (git HEAD) repeats_previous(new_reply, turn_minus_1)         -> False  (misses it)
CURRENT  repeats_recent(new_reply, [turn_minus_1, turn_minus_2])       -> True   (catches it)
```

**Verdict: a real, verified, mechanism-level improvement.** The exact pattern Phase 2C targeted is
caught by the current code and was not caught by the baseline code, on identical input, executed
directly rather than inferred.

### Reference/topic resolution (Phase 2A)

Baseline `app/nodes/classifier.py` contains **no** `topic_memory` import, no `resolve_reference` call,
and no mechanism of any kind for resolving "Kitni age mein?"-style bare references (confirmed by
direct grep on the extracted baseline file: zero matches). Such a message in the baseline system
would fall straight through to `classify()` — either the keyword path (which cannot match a topic-less
message by construction) or the LLM classifier, entirely dependent on that model correctly reading raw
history text, **with no deterministic verification of its answer either way**. The current system
resolves the same class of message deterministically for the cases
`PHASE3_OFFLINE_RESULTS.md` shows (34/35 in category C), without a model call for the resolved subset.
**Verdict: a new capability, not present in the baseline at all — "improvement" here means "a
mechanism now exists where none did," confirmed by absence-of-code in the baseline, not measured as a
response-quality delta** (that would require Mode B).

### Directness checking (Phase 1)

Baseline `app/prompts/roles/quality_checker.py` has no `"directness"` check in its `CHECKS`/
`MAX_SEVERITY` tables (confirmed: zero matches on the extracted baseline file). A reply that
substitutes generic filler for a direct answer had no mechanism capable of blocking or correcting it
in the baseline system — only the pre-existing, always-non-blocking `relevance` check could even
comment on it. The current system's `directness` check can reach `CONFIRMED_ERROR` and trigger a
bounded correction (`PHASE3_OFFLINE_RESULTS.md` category B, 30/30). **Verdict: a new blocking capability
where none existed, confirmed by absence in the baseline source.**

### Identity-name handling (Phase 2B)

Baseline `app/prompts/builder.py` has no `identity_name_note` function and no carve-out of any kind in
`BASE_SYSTEM_PROMPT`'s "never state the user's name" instruction (confirmed: zero matches). Every
"what is my name" question in the baseline system would receive the same blanket withholding
instruction regardless of whether a verified name was available. The current system states the name
when `kundli.birth.get("name")` is present (`PHASE3_OFFLINE_RESULTS.md` category D, 10/10).
**Verdict: a new, narrow capability, confirmed by absence in the baseline.**

## Full Conversation Response Table (brief §4's required fields)

The brief's table asks for `Baseline output` / `Current output` per test case. **Honestly: these two
columns cannot be filled with real text for any case that requires generating an actual chatbot
response**, because that requires a live call to the primary model, not authorized in Phase 3. Rather
than fabricate or reconstruct plausible-looking text for either column (explicitly forbidden — "Do not
fabricate baseline responses or reconstruct them as though they were actually generated"), this
document reports, per the brief's own fallback instruction ("if historical baseline execution is not
technically possible, document the limitation"):

| Test ID | Category | Baseline output | Current output | Result |
|---|---|---|---|---|
| (all cases requiring generated response text) | — | NOT AVAILABLE — requires a live model call (Mode B), not authorized this phase | NOT AVAILABLE — same reason | Not evaluable in Mode A |

For the subset of cases that evaluate a **deterministic verdict** rather than generated text (every
case in `PHASE3_OFFLINE_RESULTS.md`'s 150-case run), the "baseline output" / "current output" columns
are meaningfully filled by the mechanism comparisons above, and by the concrete `TSW2-004`/`AMB2-008`/
`CHF3-020` entries in `PHASE3_FAILURE_ANALYSIS.md` (each giving the exact current verdict; baseline
verdict is "no mechanism" wherever the relevant code did not exist, as established above).

## Summary

| Mechanism | Existed in baseline? | Verified this phase | Live-response comparison performed? |
|---|---|---|---|
| Repeat-guard (3-turn window) | Partial (1-turn only) | Yes — real side-by-side execution | No (Mode B required) |
| Reference/topic resolution | No | Yes — confirmed absent by source inspection | No |
| Directness checking | No | Yes — confirmed absent by source inspection | No |
| Identity-name carve-out | No | Yes — confirmed absent by source inspection | No |

**Honest conclusion**: Phases 1 and 2 verifiably added real, previously-absent deterministic
mechanisms, and one of them (the repeat-guard widening) was directly demonstrated, on identical
input, to catch a case the baseline code provably misses. Whether these mechanisms translate into
users actually experiencing better conversations — the question the whole project exists to answer —
remains unverified without Mode B or a human evaluation pass, neither performed in Phase 3.
