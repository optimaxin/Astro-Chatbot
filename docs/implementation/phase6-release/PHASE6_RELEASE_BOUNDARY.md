# Tradeva Phase 6 — Release Boundary: File-by-File Classification

Every modified/untracked path in `ai-core`, classified per the brief's categories A–E. Diffs of every
tracked (modified) file were individually inspected (not assumed) before classification — several
files' dated internal comments (2026-11-20, 2026-11-21, 2026-12-01) directly confirm they belong to a
SEPARATE, pre-existing project (an Anthropic/Humanizer-provider A/B comparison study), not this
project's numbered Phase 0–5 work, even where a filename coincidentally contains "phase3".

## Category A — Confirmed Phase 0–5 chatbot work, approved for release

**Tracked (modified), diff inspected, confirmed single-purpose Phase 1/2/4 work:**
```
app/api/auth.py
app/api/server.py
app/evaluation/chart_claims.py
app/evaluation/chart_reasoning.py
app/nodes/classifier.py
app/nodes/qc_correction.py
app/nodes/quality_check.py
app/nodes/repeat_guard.py
app/prompts/builder.py
app/prompts/followup.py
app/prompts/roles/quality_checker.py
app/state/chatbot_state.py
app/evaluation/response_quality.py
tests/test_primary_prompt.py
tests/test_quality_gate.py
tests/test_factual_integrity.py
```

**Untracked (new), Phase 0–5 code and tests:**
```
app/nodes/topic_memory.py
app/prompts/expected_answer.py
benchmarks/phase2_conversation_cases.py
benchmarks/phase3_consolidated_eval.py
scripts/phase5_live_eval_runner.py
tests/test_app_startup.py
tests/test_auth_production_guard.py
tests/test_conversation_continuity.py
tests/test_correction_framing.py
tests/test_direct_answer_relevance.py
tests/test_phase5_session_isolation.py
tests/test_phase5_topic_continuity.py
```

## Category B — Existing changes unrelated to Phase 0–5 (NOT staged)

A separate, pre-existing Humanizer-provider (NVIDIA vs Anthropic Sonnet/Haiku) A/B comparison project.
Confirmed by reading each diff: internal comments dated 2026-11-19/20/21 and 2026-12-01 — all BEFORE
this project's own Phase 0 (2026-12-04) — and `docs/experiments/*.md`'s own text explicitly describing
"the original NVIDIA/Sonnet/Haiku comparison" using that OTHER project's own, unrelated "Phase 2/Phase
3" numbering.

**Tracked (modified) — left modified, uncommitted, untouched by this release:**
```
app/config/settings.py
app/evaluation/chart_relations.py
app/evaluation/hinglish_style.py
app/evaluation/post_rewrite.py
app/evaluation/rewrite_guard.py
app/llm/llm_factory.py
app/llm/providers/anthropic_fallback.py
app/nodes/humanize.py
benchmarks/humanizer_study.py
scripts/qc_human_eval.py
tests/conftest.py
tests/test_five_stage.py
tests/test_hinglish_style.py
```

**Untracked — left untracked, untouched:**
```
docs/experiments/
docs/human-eval/            (ALL of it, including docs/human-eval/phase3-2026-12-01/ — confirmed by
                              content inspection to be the nvidia_vs_sonnet/nvidia_vs_haiku/
                              sonnet_vs_haiku Humanizer-provider comparison, NOT this project's own
                              Phase 3 controlled evaluation, which lives entirely under
                              docs/implementation/phase3-controlled-evaluation/)
scripts/phase3_human_eval_prep.py   (the script that PRODUCES docs/human-eval/phase3-2026-12-01/;
                                      confirmed by reading its own module docstring and PACKAGE_ROOT
                                      constant)
```

## Category C — Experimental or temporary files (NOT staged)

```
.claude-flow/        (Claude-Flow tooling session cache — JSON session state, not application code
                       or project documentation)
```

## Category D — Documentation and evaluation artifacts (staged, part of Category A's release)

```
docs/audits/          (TRADEVA_COMPLETE_CHATBOT_AUDIT.md + phase0-2026-12-04/ — this project's own
                        Phase 0 baseline, dated 2026-12-04, confirmed consistent with this project)
docs/implementation/phase1-direct-answer-intelligence/   (5 files)
docs/implementation/phase2-conversational-intelligence/  (6 files)
docs/implementation/phase3-controlled-evaluation/        (12 files)
docs/implementation/phase4-targeted-remediation/         (10 files)
docs/implementation/phase5-validation/                   (24 files — EXCLUDING live_eval_raw/, see
                                                            Category E)
docs/implementation/phase6-release/                      (this phase's own audit trail, added as
                                                            staging proceeds)
```

## Category E — Sensitive/generated, must NOT be committed

```
docs/implementation/phase5-validation/live_eval_raw/analysis_detail.json
docs/implementation/phase5-validation/live_eval_raw/phase4_results.json
docs/implementation/phase5-validation/live_eval_raw/phase5_results.json
```
Raw live-evaluation request/response capture (7.4 MB total) — full real NVIDIA API response text,
token counts, latencies and request IDs per turn. Contains no secret/credential (scanned, confirmed
clean — see below) and no real user data (every case uses the synthetic Chart-Pisces/Chart-Virgo
fixtures), but it is large, generated, raw output explicitly named by the brief's own Category E
("Live evaluation outputs containing sensitive data") and is excluded on that basis — the FINDINGS
drawn from it are fully reported in the committed `PHASE5_LIVE_EVALUATION_RESULTS.md` and
`PHASE5_PHASE4_VS_PHASE5_COMPARISON.md`, which ARE staged.

## Secret/Credential Scan (performed before classification)

```
find <every Category A/D path> -iname "*.env*" -o -iname "*secret*" -o -iname "*credential*" \
  -o -iname "*apikey*" -o -iname "*.key"
grep -rlE "nvapi-|sk-ant-|AIza[0-9A-Za-z_-]{35}|-----BEGIN" <every Category A/D path>
```
Both commands returned empty. No `.env` file, credential file, or API-key-shaped string exists in any
file classified Category A or D.

## Mixed-File Determination

No tracked (modified) file was found to contain BOTH Category A and Category B content interleaved —
each of the 29 modified files is cleanly, entirely one or the other, confirmed by reading every diff in
full. No hunk-level staging was required or performed.
