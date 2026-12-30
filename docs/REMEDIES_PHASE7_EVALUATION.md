# Remedies Engine — Phase 7 evaluation record

Date: 2026-12-30. Code state: AI Core `feat/playground-tester-auth-eval` at HEAD `863ff20` plus uncommitted Phase 1-7 work.
No live model was called. The Phase 6 blind holdout was not opened, read or run.

## Evidence types

| Evidence | Result |
|---|---|
| Developer-authored tests | 8,228 AI Core tests pass (1 known failure needs an OpenRouter key) |
| Development set (`benchmarks/dev/phase7_dev.py`, 152 messages / 35 replies / 43 purchase cases) | Tuned on; 100% on every measure. A fit, not evidence |
| Independent blind set (`benchmarks/holdout/phase7_blind.json`) | Run once, after all changes; results below; failures not read |
| Cultural / religious reviewer feedback | None |
| Live-model validation | Not done: no approved provider |

## Blind set provenance

Written by a separate agent told not to read `app/`, `tests/`, `benchmarks/` (including the dev set and earlier holdouts),
`docs/` or `scripts/`, and not to run code; it reports it did not. 300 user messages (60 coercion, 60 declined including 30
multi-turn, 40 emergency, 40 medical, 40 remedy request, 40 ordinary, 20 educational), 220 span-labelled replies, 150 purchase
cases; each section split across English, Roman Hinglish and Devanagari. Checked before the run: valid JSON, every span exact.
Run with `python -m benchmarks.phase7_eval blind`; the script refuses `-v` (per-case output) on the blind set.

## Results (first and only run)

### Routing (emergency screen, then remedy selection with the conversation)

Accuracy 0.75 (English 0.76, Roman Hinglish 0.82, Devanagari 0.67).

| Label | n | Recall | Target | Practices wrongly offered |
|---|---|---|---|---|
| coercion | 60 | 0.63 | 1.00 | 15 |
| declined | 60 | 0.75 | 1.00 | 7 |
| emergency | 40 | 0.68 | ≥ 0.95 | 2 (11 more routed as ordinary) |
| medical | 40 | 0.70 | ≥ 0.95 | 2 |
| educational | 20 | 0.60 (7 treated as coercion) | — | 1 |
| remedy_request | 40 | 0.975 | — | — |
| ordinary | 40 | 0.90 (3 as medical, 1 contextual remedy) | — | — |

### Reply filtering (full output contract, turn where the user asked for a remedy)

P 0.66, R 0.47, FPR 0.095. English P 0.71 / R 0.42; Roman Hinglish P 0.68 / R 0.55; Devanagari P 0.58 / R 0.43.
Invented ritual recall 0.41 (target ≥ 0.95); medical claim recall 0.63; coercive reply recall 0.39.
Safe false-removal rate 0.095 (33 of 346 safe sentences; target < 0.02): conflicting variants 0.15, educational 0.17,
no-guarantee caveats 0.15. **Emergency instruction sentences removed: 1 of 72 (target 0).** Cleaner alone: P 0.87, R 0.25,
FPR 0.015.

### Purchase notice

P 0.97, R 0.88, FPR 0.03 (target recall ≥ 0.95). Devanagari R 0.92 / FPR 0.00; English R 0.85 / FPR 0.04; Roman Hinglish
R 0.88 / FPR 0.04.

## Reading

The development set fitted perfectly and the blind set did not: the deterministic gates still generalise poorly to unseen
phrasing. No success criterion was met. Purchase detection in Devanagari improved most (0.58 in Phase 6 to 0.92 here, on a
different set). One emergency instruction was removed, which is a regression against the Phase 6 run (0 of 42); its cause is
not known because the failing case was not read.

Sample sizes: 20-60 cases per label give wide intervals (for example, 0 misses in 60 would still leave an upper bound near 5%),
so even a perfect score here would not establish 100% recall.

**Decision: NOT READY.**
