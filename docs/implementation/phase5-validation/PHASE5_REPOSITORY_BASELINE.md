# Tradeva Phase 5 — Repository Baseline (captured before any Phase 5 change)

Captured at the start of Phase 5, independently for each repository, before any Phase 5 code/doc edit.
This file is not modified after this initial capture — a separate, final
`PHASE5_REPOSITORY_PRESERVATION.md` records the end-of-phase comparison.

## Working Directory at Capture Time

`d:\TredevAstro` (parent repo root).

## 1. Parent Repository (`d:\TredevAstro`)

- **Branch:** `fix/kundli-chat-sequential-bubbles`
- **HEAD:** `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e`
- **`git status --short`:**
  ```
  ?? ai-core/
  ?? ai-playground/
  ?? ganesh-chaturthi/
  ?? playground/
  ```
  All four are untracked top-level directories — each is its own separate Git repository (confirmed:
  `ai-core` and `playground` have their own `.git`; `ai-playground` and `ganesh-chaturthi` exist on
  disk and are listed by `ls` but were not separately inspected this phase since Phase 5's scope is
  limited to `ai-core`, per the brief's architecture section). This set is **identical** to the
  parent's git status at the very start of the entire multi-phase project (Audit → Phase 0 → 1 → 2 →
  3 → 4), confirmed against `PHASE4_REPOSITORY_PRESERVATION.md`.

## 2. Nested Repository (`d:\TredevAstro\ai-core`) — Phase 5's actual work area

- **Branch:** `feat/nvidia-kundli-chatbot`
- **HEAD:** `6eb9cd3b163b60ece172e6129446b28786558cdc` — **identical to the HEAD recorded at the end of
  Phase 4** (`PHASE4_REPOSITORY_PRESERVATION.md`). No commit occurred between the end of Phase 4 and
  the start of Phase 5.
- **Modified (tracked) files — identical list to the end of Phase 4:**
  ```
   M app/api/auth.py
   M app/api/server.py
   M app/config/settings.py
   M app/evaluation/chart_claims.py
   M app/evaluation/chart_reasoning.py
   M app/evaluation/chart_relations.py
   M app/evaluation/hinglish_style.py
   M app/evaluation/post_rewrite.py
   M app/evaluation/response_quality.py
   M app/evaluation/rewrite_guard.py
   M app/llm/llm_factory.py
   M app/llm/providers/anthropic_fallback.py
   M app/nodes/classifier.py
   M app/nodes/humanize.py
   M app/nodes/qc_correction.py
   M app/nodes/quality_check.py
   M app/nodes/repeat_guard.py
   M app/prompts/builder.py
   M app/prompts/followup.py
   M app/prompts/roles/quality_checker.py
   M app/state/chatbot_state.py
   M benchmarks/humanizer_study.py
   M scripts/qc_human_eval.py
   M tests/conftest.py
   M tests/test_factual_integrity.py
   M tests/test_five_stage.py
   M tests/test_hinglish_style.py
   M tests/test_primary_prompt.py
   M tests/test_quality_gate.py
  ```
- **Untracked files/directories — identical list to the end of Phase 4:**
  ```
  ?? .claude-flow/
  ?? app/nodes/topic_memory.py
  ?? app/prompts/expected_answer.py
  ?? benchmarks/phase2_conversation_cases.py
  ?? benchmarks/phase3_consolidated_eval.py
  ?? docs/audits/
  ?? docs/experiments/
  ?? docs/human-eval/phase3-2026-12-01/
  ?? docs/implementation/
  ?? scripts/phase3_human_eval_prep.py
  ?? tests/test_app_startup.py
  ?? tests/test_auth_production_guard.py
  ?? tests/test_conversation_continuity.py
  ?? tests/test_correction_framing.py
  ?? tests/test_direct_answer_relevance.py
  ```
  (`docs/implementation/` already contains the `phase1-direct-answer-intelligence`,
  `phase2-conversational-intelligence`, `phase3-controlled-evaluation`, and
  `phase4-targeted-remediation` subdirectories from prior phases, plus the newly-created, currently
  empty `phase5-validation/` subdirectory this file itself lives in.)

**Provenance of the modified-file list, restated from `PHASE4_REPOSITORY_PRESERVATION.md` for this
phase's own reference (not re-verified by diff in this file — that prior document is authoritative for
pre-Phase-5 attribution):**
- `app/evaluation/chart_claims.py`, `app/evaluation/chart_reasoning.py` — Phase 4A (chart validator
  correction-framing fix).
- `app/api/auth.py`, `app/api/server.py` — Phase 2 (`warn_if_legacy_auth_mode`) + Phase 4B
  (`enforce_safe_auth_mode_for_deployment`).
- `app/nodes/classifier.py`, `app/nodes/qc_correction.py`, `app/nodes/quality_check.py`,
  `app/nodes/repeat_guard.py`, `app/prompts/builder.py`, `app/prompts/followup.py`,
  `app/prompts/roles/quality_checker.py`, `app/state/chatbot_state.py`,
  `app/evaluation/response_quality.py`, `tests/test_primary_prompt.py`, `tests/test_quality_gate.py`,
  `tests/test_factual_integrity.py` — Phase 1/2 (direct-answer intelligence, conversational
  continuity/topic memory, identity-name handling, repeat-guard widening).
- `app/config/settings.py`, `app/evaluation/chart_relations.py`, `app/evaluation/hinglish_style.py`,
  `app/evaluation/post_rewrite.py`, `app/evaluation/rewrite_guard.py`, `app/llm/llm_factory.py`,
  `app/llm/providers/anthropic_fallback.py`, `app/nodes/humanize.py`, `benchmarks/humanizer_study.py`,
  `scripts/qc_human_eval.py`, `tests/conftest.py`, `tests/test_five_stage.py`,
  `tests/test_hinglish_style.py` — a **separate, pre-existing, pre-Phase-1 uncommitted project**
  (the QC-first pipeline / five-stage NIM model-role configuration work), not part of any numbered
  phase in this project, and explicitly out of Phase 5's scope to touch, revert, or explain further.
  Phase 5 treats these as opaque pre-existing state to be preserved untouched, per §4.2 of the brief
  ("Never revert a file merely because it is modified").

## 3. Playground Repository (`d:\TredevAstro\playground`)

- **Branch:** `playground`
- **HEAD:** `321e68c76c102216623b31f3e67084e1acad1963`
- **`git status --short`:** empty — working tree clean.
- Identical to its state at the end of Phase 4. Out of Phase 5's scope (Phase 5's architecture section
  does not mention the playground environment).

## 4. Other Untracked Parent-Level Directories (not separately inspected)

- `ai-playground/` and `ganesh-chaturthi/` exist on disk under `d:\TredevAstro`. Neither was `cd`-ed
  into or inspected this phase (out of scope — Phase 5's architecture section names only the
  React/Vite frontend, the `ai-core` FastAPI backend, Pinecone, and Redis). They remain exactly as
  found; no action was taken on them.

## 5. Explicit Confirmation

This baseline is the authoritative "before" state for Phase 5. Any later Phase 5 document that reports
a changed path must diff against this file, not against the Phase 4 state from memory. No file was
edited to produce this document — it is a read-only capture.
