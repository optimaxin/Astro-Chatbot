# Phase 7 — Status Report (Interim, Pending Approval)

**Scope of this report:** what has actually been implemented, tested offline, and verified so far,
against the PHASE 7 brief's acceptance criteria. This is **not** the brief's §14 `PHASE7_FINAL_REPORT.md`
— that is written after a live NVIDIA run and human ratings exist; neither has happened. Classifications
follow the brief's §17 scheme: **FIXED**, **PARTIALLY FIXED**, **NOT FIXED**, **PENDING** (not yet
attempted/testable), distinguishing *implemented* from *independently validated*.

No commit, push, merge, or deploy has occurred. No live NVIDIA API call has been made. No Render
configuration, model ID, provider routing default, or environment variable has changed. The
pre-existing, unrelated uncommitted diff (Humanizer/QC-regex work) and all pre-existing untracked
files are untouched — see git status in §6.

---

## 1. Classification per brief section

| Brief item | Classification | Implemented | Independently validated |
|---|---|---|---|
| 7A — name/identity consistency | **FIXED** | Yes — deterministic short-circuit, `app/prompts/identity_reply.py` + `app/nodes/conversation_gate.py` | Yes — 22 new tests (`tests/test_identity_reply.py`), including an end-to-end assertion that the name is never sent to the LLM client. Also traced against the real web frontend (`web/frontend`) and confirmed the fix covers the actual production call path — see §2. |
| 7B — Hindi/Hinglish naturalness | **NOT FIXED** (no code gap found; **PENDING** independent re-confirmation) | No change made — Phase 0-6 audit found `hinglish_style.py`/`hinglish_grammar.py` already implement this | Not re-run against a live model this phase (needs the deferred 150-case benchmark or a live sample) |
| 7C — repetition/conciseness | **NOT FIXED** (no code gap found) | No change made — `repeat_guard.py`/`concise.py` already implement this | Not re-run live this phase |
| 7D — chart factuality | **NOT FIXED** (no code gap found) | No change made — `chart_relations.py`/chart-claim validation already implement this | Not re-run live this phase |
| 7E — breakup empathy | **FIXED** | Yes — `question_note()` addition in `app/prompts/builder.py` | Partially: 14 new tests (`tests/test_sensitive_topics_empathy.py`) confirm the note is generated and reaches the real system prompt text. **The model's actual reply text under this note has not been observed** — that requires a live call (PENDING). |
| 7E — exam-result empathy | **FIXED** (same basis as breakup) | Yes | Same caveat as above — prompt-level fix confirmed; live reply text PENDING |
| 7E — death/self-harm/violence | **NOT TOUCHED** (per explicit instruction) | N/A | Already mature per Phase 0-6 audit; untouched |
| 7F — career/business/relationship specificity | **NOT FIXED** (no code gap found) | No change made | Not re-run live this phase |
| 7G — follow-up relevance | **NOT FIXED** (no code gap found) | No change made | Not re-run live this phase |
| 7H — QC/Humanizer architecture | **NOT TOUCHED** | No change made this phase (the separate, pre-existing uncommitted diff touches this area independently — see `UNCOMMITTED_DIFF_REVIEW.md`) | N/A |
| 7I — regression/benchmark testing | **PARTIALLY FIXED** | New targeted tests written and passing; full existing suite re-run | The **150-case benchmark from `BENCHMARK_SPECIFICATION.md` was explicitly deferred** by your decision — it was never coded (spec-only, "PREPARED — NOT EXECUTED") and remains so. Offline evidence instead comes from the full pytest suite and the pre-existing `audit_bench.py` harness (§4). |
| 7J — live NVIDIA testing | **PENDING** | N/A | **Not attempted.** No live API call has been made, per your explicit instruction. |
| 7K — human evaluation | **PENDING** | Scaffold prepared (`PHASE7_HUMAN_EVAL.csv`) with real deterministic identity outputs filled in | No human rating has been entered anywhere in this scaffold or in any prior phase's template. Breakup/exam candidate response text is marked `PENDING_LIVE_NVIDIA`, not fabricated. |

---

## 2. 7A in detail — why this is FIXED, not partial

The brief's reported symptom (greeting uses a name; "mera naam kya hai" answers "I don't know") traced
to `identity_name_note()` (`app/prompts/builder.py`) injecting the name into the NVIDIA-bound prompt —
a model-dependent, inconsistent mechanism — now replaced by a deterministic pre-LLM short-circuit in
`conversation_gate_node` that:
- Answers directly from `state["preset_kundli"].birth["name"]` — the value the client submits on THIS
  request (`BirthDetails.name`) — never from a bare `user_id` lookup.
- Never passes the name to any LLM call (verified by `test_full_turn_with_a_trusted_name_never_sends_it_to_the_model`,
  which asserts the fake NVIDIA client receives zero requests).
- Correctly says "I don't know" rather than stating the untrusted static sample-fixture value
  ("Test User") that `TredevBackendKundliProvider._birth_details()` would otherwise return for every
  logged-in user looked up by `user_id` alone (`tests/test_identity_reply.py::test_gate_never_trusts_a_looked_up_kundlis_birth_name`).

Tracing the real web client (`web/frontend/src/sections/KundliSection/KundliSection.tsx:1481-1494`,
`KundliChatWidget.tsx:91,222`) confirmed the chat widget is only ever mounted once birth details are
already known client-side — for both a fresh submission and a restored saved Kundli
(`kundliHistoryService`'s entry type requires a non-optional `name`) — and always sends `birth.name` on
every turn. That is exactly the `preset_kundli` path the fix trusts. **No frontend or backend change
was needed or made**; the bare-`user_id`-lookup stub this fix deliberately does not trust is not
exercised by this production widget at all.

---

## 3. Files changed this phase (new, not overlapping the pre-existing diff)

| File | Status | Purpose |
|---|---|---|
| `app/prompts/identity_reply.py` | New | Deterministic identity-question detection + localized reply, never touches the LLM prompt |
| `app/prompts/builder.py` | Modified | Removed the `identity_name_note()` call site from `build_system_prompt()` (function/regex kept for existing tests); added `_BREAKUP`/`_EXAM_RESULT` detection and empathy notes to `question_note()` |
| `app/nodes/conversation_gate.py` | Modified | Added the identity short-circuit branch and its routing |
| `tests/test_identity_reply.py` | New | 22 tests: detection boundaries, localized text, the `preset_kundli` trust gate, and an end-to-end zero-LLM-call assertion |
| `tests/test_sensitive_topics_empathy.py` | New | 14 tests: breakup/exam note detection, unrelated-question exclusion, and the note reaching the real system prompt |
| `docs/implementation/phase7/PHASE7_AUDIT.md`, `PHASE7_PLAN.md`, `UNCOMMITTED_DIFF_REVIEW.md`, `PHASE7_HUMAN_EVAL.csv`, `PHASE7_STATUS_REPORT.md` | New | This phase's documentation |

**None of these overlap, in any file, with the 13 pre-existing modified files** (`app/config/settings.py`,
`app/evaluation/chart_relations.py`, `hinglish_style.py`, `post_rewrite.py`, `rewrite_guard.py`,
`app/llm/llm_factory.py`, `app/llm/providers/anthropic_fallback.py`, `app/nodes/humanize.py`,
`benchmarks/humanizer_study.py`, `scripts/qc_human_eval.py`, `tests/conftest.py`, `tests/test_five_stage.py`,
`tests/test_hinglish_style.py`) or the pre-existing untracked paths, which remain exactly as they were.

---

## 4. Test and benchmark evidence (offline only)

- **New targeted tests:** 36/36 pass (22 identity + 14 empathy).
- **Full existing pytest suite:** passes except one pre-existing, unrelated failure —
  `tests/test_benchmark_isolation.py::test_every_benchmark_or_probe_that_drives_the_app_blanks_both_database_variables`,
  which flags three scripts (`benchmarks/phase2_conversation_cases.py`, `benchmarks/phase3_consolidated_eval.py`,
  `scripts/phase5_live_eval_runner.py`) that are not part of this diff and were already failing this
  check before Phase 7 started (confirmed in the earlier audit pass).
- **Existing `benchmarks/audit_bench.py` (offline, zero live LLM calls):** 79/79 — safety 46/46,
  language_quality 1/1, conversation_context 18/18, closing_intents 9/9, prompt_injection 5/5. This is
  the pre-existing (2026-11-20) harness, not the deferred 150-case spec; it confirms no regression in
  the deterministic gates (including the new identity short-circuit) this suite already tracks.
- **The 150-case `BENCHMARK_SPECIFICATION.md` suite:** not run — deferred by your decision, since it was
  never coded. Remains "PREPARED — NOT EXECUTED," unchanged from Phase 0's own status.

---

## 5. Human evaluation status

`docs/implementation/phase7/PHASE7_HUMAN_EVAL.csv` — 8 cases, same column schema as
`docs/audits/phase0-2026-12-04/HUMAN_EVALUATION_TEMPLATE.csv`.

- 4 identity rows (P7-IDN-001..004): candidate (`version_2_response_text`) is real, deterministic code
  output, verified by the test suite — not a human rating, not model-generated text.
- 4 sensitive-topic rows (P7-EMO-BRK-001/002, P7-EMO-EXM-001/002): both baseline and candidate response
  text are marked `PENDING_LIVE_NVIDIA` — these ARE model-generated under either the old or new prompt,
  and no live call has been made, so no real text exists yet to show. Nothing here is invented.
- Every rating column (naturalness, directness, astrology_explanation_quality, conversational_flow,
  empathy, conciseness, trustworthiness, hard-failure flags, overall preference) is blank. **No human
  rating has been entered.** Per the rubric's own rule, a blank cell means "not yet rated," and that
  remains the honest status for this phase.

---

## 6. Working-tree status (at time of writing)

```
 M app/config/settings.py                 (pre-existing, unrelated — untouched)
 M app/evaluation/chart_relations.py      (pre-existing, unrelated — untouched)
 M app/evaluation/hinglish_style.py       (pre-existing, unrelated — untouched)
 M app/evaluation/post_rewrite.py         (pre-existing, unrelated — untouched)
 M app/evaluation/rewrite_guard.py        (pre-existing, unrelated — untouched)
 M app/llm/llm_factory.py                 (pre-existing, unrelated — untouched)
 M app/llm/providers/anthropic_fallback.py(pre-existing, unrelated — untouched)
 M app/nodes/conversation_gate.py         (Phase 7: identity short-circuit)
 M app/nodes/humanize.py                  (pre-existing, unrelated — untouched)
 M app/prompts/builder.py                 (Phase 7: identity call-site removal + empathy notes)
 M benchmarks/humanizer_study.py          (pre-existing, unrelated — untouched)
 M scripts/qc_human_eval.py               (pre-existing, unrelated — untouched)
 M tests/conftest.py                      (pre-existing, unrelated — untouched)
 M tests/test_five_stage.py               (pre-existing, unrelated — untouched)
 M tests/test_hinglish_style.py           (pre-existing, unrelated — untouched)
?? .claude-flow/                                          (pre-existing, unrelated — untouched)
?? app/prompts/identity_reply.py                          (Phase 7: new)
?? docs/experiments/                                       (pre-existing, unrelated — untouched)
?? docs/human-eval/phase3-2026-12-01/                       (pre-existing, unrelated — untouched)
?? docs/implementation/phase5-validation/live_eval_raw/     (pre-existing, unrelated — untouched)
?? docs/implementation/phase7/                             (Phase 7: new, this phase's docs)
?? scripts/phase3_human_eval_prep.py                        (pre-existing, unrelated — untouched)
?? tests/test_identity_reply.py                            (Phase 7: new)
?? tests/test_sensitive_topics_empathy.py                  (Phase 7: new)
```

Nothing has been staged, committed, or pushed. The pre-existing diff's own recommended path to commit
(as its own, separate commit, before any Phase 7 commit) is documented in `UNCOMMITTED_DIFF_REVIEW.md`
and still awaits your approval, unchanged from the earlier report.

---

## 7. Remaining gated steps (await your approval)

1. Live NVIDIA testing (brief §12/§16) — would produce real candidate text for 7E and let the 150-case
   benchmark, if later built, actually run its live split.
2. Building the 150-case spec into runnable code — deferred; a separate follow-up if wanted later.
3. Filling in human ratings on `PHASE7_HUMAN_EVAL.csv` — needs a human rater and, for the 4 sensitive-topic
   rows, real model output from a live run first.
4. Committing the pre-existing unrelated diff, and separately, Phase 7's own changes — both await your
   explicit go-ahead, as separate commits.
5. Merge, push, deploy, or any Render/provider/env change — none planned or requested yet.
