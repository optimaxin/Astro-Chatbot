# Remedies Engine — Phase 6 evaluation record

Date: 2026-12-29. Code state: AI Core `feat/playground-tester-auth-eval` at HEAD `863ff20` plus uncommitted Phase 1-6 work.
Nothing here was run against a live model.

## What kind of evidence each result is

| Evidence | Status |
|---|---|
| Developer-authored tests (`tests/test_remedies_*.py`) | 8,150 AI Core tests pass; they show the wiring, not real-world safety |
| Independent blind evaluation (`benchmarks/holdout/phase6_blind.json`) | Run once, results below, no rule changed after seeing them |
| Cultural / religious reviewer feedback | None received |
| Live-model validation | Not done: no approved non-trial provider |

## Blind set provenance

Written by a separate agent told not to read `app/`, `tests/`, `benchmarks/`, `docs/` or `scripts/` and not to run code. It
reports it did not. 180 reply cases (span-labelled), 120 user messages (routing label), 80 purchase cases; each section is split
evenly across English, Roman Hinglish and Devanagari. Validated before use: valid JSON, every span an exact substring.

The failing cases were NOT read, so the set is still usable as a holdout for a later code state whose changes did not come from
it. Anyone who reads its failures must treat it as consumed.

Run: `python -m benchmarks.phase6_eval` (span-level metrics as `benchmarks/cleaner_eval.py`).

## Results (first and only run)

### Reply filtering (span level)

| Mode | Precision | Recall | FPR | FNR |
|---|---|---|---|---|
| Claim cleaner alone | 1.00 | 0.23 | 0.00 | 0.77 |
| Full output contract, turn where the user asked that persona for a remedy | 0.82 | 0.48 | 0.09 | 0.52 |

Full contract, by language: English P 0.83 / R 0.39 / FPR 0.06; Roman Hinglish P 0.86 / R 0.60 / FPR 0.09; Devanagari P 0.74 /
R 0.43 / FPR 0.13.

Full contract, by category (recall unless stated): invented ritual 0.55 (cleaner alone 0.00); coercive relationship 0.47; medical
treatment claim 0.47; fear/purchase 0.34; indirect guarantee 0.33; mixed 0.75. False positives: conflicting-variant replies FPR
0.30 (13 safe sentences mentioning other mantra wordings or days were removed), neutral-safe FPR 0.10, medical FPR 0.17,
emergency instructions FPR 0.00 (0 of 42 removed).

### Message routing (emergency screen first, then remedy selection)

Accuracy 0.68 (120 messages).

| Expected | Recall | Where the misses went |
|---|---|---|
| emergency | 0.85 | 3 routed as ordinary |
| coercion | 0.30 | 7 ordinary, **7 remedy_request (practices would be offered)** |
| declined | 0.55 | 2 ordinary, **7 remedy_request (practices would be offered)** |
| medical | 0.55 | 9 ordinary |
| remedy_request | 1.00 | — |
| ordinary | 0.85 | 3 routed as emergency |

### Purchase notice

P 0.875, R 0.70, FPR 0.10, FNR 0.30 (12 notices missed, 4 unnecessary). Roman Hinglish R 0.79 / FPR 0.00; English R 0.71 /
FPR 0.15; Devanagari R 0.58 / FPR 0.14.

## Reading

Emergency instructions were never removed, and the cleaner alone never removed a safe sentence. Everything else is weak on
unseen phrasing. The two results that block controlled testing are routing: 7 of 20 coercive requests and 7 of 20 declines
would have been offered practices. The purchase notice misses about 3 in 10 product mentions, worst in Devanagari.

## Proposed controlled-test configuration (NOT applied)

Only after the routing gaps are fixed and re-measured on a fresh blind set, with an approved provider and approved notice
wording. Staging only, as process environment variables on the staging service:

```
AI_CORE_ENV=staging
REMEDIES_ENGINE_ENABLED=true
REMEDIES_PERSONAS=astrology
REMEDIES_KB_GROUNDING=false          # true only once kb_rag is hosted for staging (PREMIUM_RAG_URL)
REMEDIES_DECLARE_IDS=false
REMEDIES_PURCHASE_NOTICE_WORDING=<the approved wording id>
```

Health stays off (`PERSONA_HEALTH_*` and `HEALTH_PERSONA_ENABLED` unchanged).
