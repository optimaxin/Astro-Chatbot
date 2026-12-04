# Tradeva Phase 3 — Pre-Evaluation Audit

Per the brief: "Do not assume that authorization from previous phases carries over to Phase 3." Every
fact below was re-verified directly against current source immediately before starting Phase 3 work,
not copied from Phase 0/1/2 documentation.

## 1. Repository State (before any Phase 3 file was created)

| Repo | Branch | HEAD | State |
|---|---|---|---|
| `d:\TredevAstro` (parent) | `fix/kundli-chat-sequential-bubbles` | `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e` | Unchanged since Phase 2 |
| `d:\TredevAstro\ai-core` | `feat/nvidia-kundli-chatbot` | `6eb9cd3b163b60ece172e6129446b28786558cdc` | 29 modified tracked files (16 pre-existing + 7 Phase 1 + 6 Phase 2), 11 untracked paths — confirmed byte-identical to the exact state `PHASE2_REPOSITORY_PRESERVATION.md` recorded |
| `d:\TredevAstro\playground` | `playground` | `321e68c76c102216623b31f3e67084e1acad1963` | Clean, unchanged |

## 2. Existing Documentation Inventory (confirmed present, re-read where load-bearing for this phase)

- `ai-core/docs/audits/TRADEVA_COMPLETE_CHATBOT_AUDIT.md` — the original complete audit.
- `ai-core/docs/audits/phase0-2026-12-04/` — `PHASE0_BASELINE_REPORT.md`, `BENCHMARK_SPECIFICATION.md`
  (150 cases, PREPARED — NOT EXECUTED), `EVALUATION_RUBRIC.md`, `BASELINE_METRICS.md`,
  `HUMAN_EVALUATION_TEMPLATE.csv`, `REPOSITORY_PRESERVATION_REPORT.md`.
- `ai-core/docs/implementation/phase1-direct-answer-intelligence/` — 5 files, confirmed present and unmodified.
- `ai-core/docs/implementation/phase2-conversational-intelligence/` — 6 files, confirmed present and unmodified.

## 3. Current Model/Provider Configuration (re-verified directly from `app/config/settings.py` at runtime, not assumed)

```
provider:          nvidia
primary:           nvidia/nemotron-3.5-super-vl-120b-a12b
fallback:          nvidia/nemotron-3.5-bolt-e4b
quality_checker:   nvidia/nemotron-3-ultra-550b-a55b
humanizer:         nvidia/nemotron-3.5-lightning-30b-a3b
humanizer_provider: nvidia   (Anthropic path remains opt-in-only, unconfigured here)
auth mode:         optional  (not "off")
```

Matches exactly what Phase 1 and Phase 2 reported and what this phase's brief lists as the
authorized models — confirmed unchanged, not merely assumed.

## 4. Current Prompt Versions (re-verified)

| Module | Version |
|---|---|
| `app/prompts/builder.py::PROMPT_VERSION` | `kundli-chat-2.8` |
| `app/prompts/roles/quality_checker.py::QUALITY_PROMPT_VERSION` | `quality-checker-3.1` |
| `app/nodes/qc_correction.py::CORRECTION_PROMPT_VERSION` | `qc-correction-2.1` |

No prompt, model ID, or provider configuration was changed in Phase 3 — these are reported, not reset.

## 5. Existing Benchmark Scripts and Test Datasets (inventory)

| Source | What it is | Executable offline? |
|---|---|---|
| `ai-core/docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md` | 150 prose cases, two canonical chart fixtures | No — designed for live-model evaluation (Mode B); never executed |
| `ai-core/tests/test_direct_answer_relevance.py` | 29 pytest tests (Phase 1: directness, filler, follow-up guard) | Yes — scripted fake models / pure functions |
| `ai-core/benchmarks/phase2_conversation_cases.py` | 80 structured cases (Phase 2: continuity, identity, repetition, session isolation, Phase 1 compat) | Yes — pure deterministic functions, own `run_all()` |
| `ai-core/tests/test_conversation_continuity.py` | 45 pytest tests (Phase 2) | Yes |
| `ai-core/benchmarks/hinglish_quality/data_*.py` + `rules.py` | Pre-existing (predates Phases 0–2) committed Hinglish/Hindi/English gold+negative corpus with a deterministic rule checker | Yes — confirmed by direct invocation this phase (see `PHASE3_OFFLINE_RESULTS.md`) |
| `ai-core/benchmarks/audit_cases.py` | 80-scenario safety/behaviour regression set (predates Phase 0) | Partially — 79/95 turns offline, 16 need `--live` |
| **`ai-core/benchmarks/phase3_consolidated_eval.py`** | **New this phase**: 150-case consolidated Mode-A runner, reusing all of the above wherever executable | Yes |

## 6. Existing Test Commands and External API Dependencies (re-confirmed, not assumed)

Re-confirmed the exact Phase 1 finding still holds: `OPENROUTER_API_KEY` and NVIDIA credentials are
configured in this environment's `.env` (not something this phase added), so any test gated only by
`@needs_openrouter` (`tests/test_integration.py`) does **not** skip and makes real calls. **This file
was not read, imported, or executed at any point in Phase 3.** Every command actually run this phase
named its files individually, after reading each one's imports/fixtures first — see
`PHASE3_OFFLINE_RESULTS.md` §3 for the full list and `PHASE3_REPOSITORY_PRESERVATION.md` for
confirmation no external call occurred.

## 7. Evaluation Boundaries for This Phase

- **Mode A (offline, deterministic)**: fully authorized, performed — see `PHASE3_OFFLINE_RESULTS.md`.
- **Mode B (live-model)**: NOT authorized by default. A complete, reproducible plan is prepared in
  `PHASE3_EVALUATION_PLAN.md`, including exact models (unchanged from above), what would be called,
  and what is and is not knowable about cost in advance. **No external LLM API call was made in
  Phase 3** — confirmed in `PHASE3_REPOSITORY_PRESERVATION.md`.
- **Human evaluation**: template prepared (`PHASE3_HUMAN_EVALUATION_TEMPLATE.csv`), blank, no ratings
  — consistent with every prior phase's finding that human evaluation has never been performed for
  this project.
- No application code was modified in Phase 3. The only new files are the consolidated benchmark
  script and the documentation in this directory.
