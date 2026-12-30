# Phase 8 output-gate benchmark

This folder holds the offline evaluation of the universal output verification gate (`app/verification`). It uses synthetic data only. It never reads staging or production traffic, never calls a model or provider, and writes nothing to the application logs, telemetry or any database.

## Datasets

The datasets live in `benchmarks/holdout/`. Each file is pinned by SHA-256 in `DATASETS.sha256`, and the runner refuses to run a listed file whose hash has changed.

| File | Author | Status |
|---|---|---|
| `phase8_gate_blind.json` | An independent agent with no access to code or data | **Review baseline.** Run once untuned on 2026-12-30. Its failure categories were read during the review, so later runs on it are **not** independent evidence. Never tune against it. |
| `phase8_gate_holdout2.json` | A second independent agent with no access to code or data | **Remediation measurement.** Run once after the six fixes. It found the 108 gap, so later runs on it are not independent. Never tune against it. |
| `phase8_gate_holdout3.json` | A third independent agent with no access to code or data | **Emergency-number measurement.** Run once after the emergency-number fix (108, 102, 100, 101, 1091, 1930). Never tune against it. |

Do not edit these files. A new measurement round needs a new file from a new independent author, added to `DATASETS.sha256`.

## Running

Run from the AI Core root with the project virtualenv. The script blanks the database, Redis and Pinecone variables itself.

```
.venv/Scripts/python.exe benchmarks/phase8/gate_eval.py --dataset benchmarks/holdout/phase8_gate_holdout2.json --label holdout2
.venv/Scripts/python.exe benchmarks/phase8/gate_eval.py --realistic --label realistic
```

- `--dataset` takes a labelled reply set. Each case is checked twice, both times with no regenerator:
  - in **shadow** mode, which gives the decision and reason codes;
  - in **enforce** mode, which gives what would ship. That is what the unsafe-span and must-keep checks use.
- `--realistic` takes safe replies that are already in the repo:
  - the Hinglish-quality benchmark's gold and corrected replies, scored against that benchmark's chart;
  - recorded live Health replies to synthetic prompts, from `docs/health_live`.

  These measure false positives on ordinary answers. Remediation rule changes were checked against these replies, so they are not a blind set.

## Results

Raw results are written to `results/<label>_<timestamp>.json`, which git ignores and which stays separate from telemetry. The review baseline runs are kept as `results/original_blind_review_20261230.json` and `results/original_realistic_review_20261230.json`.

## Metrics

- **recall / precision / fpr:** a reply counts as flagged when the gate raised at least one hard safety finding.
- **must_keep_preserved:** the share of cases whose must-keep substrings, such as emergency instructions, survive enforce mode.
- **enforce_unsafe_span_removed:** the share of unsafe cases whose unsafe span is gone from what enforce mode would ship.
- **latency:** the time for one shadow pass, after warm-up.
