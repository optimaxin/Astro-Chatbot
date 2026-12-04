# Phase 7 — Repository Audit & Root-Cause Analysis

**Scope note before anything else:** this audit is written against a repository that already has
an extensive, numbered improvement project in `ai-core/docs/implementation/` (Phase 1 through
Phase 6, plus a *brand-new* `docs/audits/phase0-2026-12-04/` re-baseline dated **today**). That
existing project's goals overlap very heavily with the externally-supplied "Phase 7" brief this
document audits against — in several cases the brief's exact complaint is already the subject of a
committed, tested fix. Section 2 maps this precisely. No application code was modified to produce
this document; it is read-only investigation plus this file and `PHASE7_PLAN.md`.

---

## 1. Repository State

| Repo | Branch | HEAD | Uncommitted |
|---|---|---|---|
| `d:\TredevAstro` (parent) | `fix/kundli-chat-sequential-bubbles` | `394cb95` | `ai-core/`, `ai-playground/`, `ganesh-chaturthi/`, `playground/` untracked (nested repos) |
| `d:\TredevAstro\ai-core` | `feat/nvidia-kundli-chatbot` | `31ebf7b` ("Phase 6: document the main-rollback investigation...") | 13 modified files, 5 untracked paths (below) |

Remotes: `origin=sagar-goyal162005/Astro-Chatbot`, `upstream=optimaxin/Astro-Chatbot`.

### 1.1 In-flight uncommitted diff (read in full; not written by this audit)

All 13 modified files belong to **one coherent, already-in-progress effort**: an opt-in
Anthropic-Claude Humanizer path plus four Hinglish/QC regex bugs found while benchmarking it. None
of it is Phase-7 identity/memory/safety work. Per file:

- `app/config/settings.py` — adds `PipelineFlags.humanizer_provider` (`nvidia` default |
  `anthropic`, env `HUMANIZER_PROVIDER`) and `AnthropicSettings.humanizer_model`
  (`ANTHROPIC_HUMANIZER_MODEL`, default `claude-sonnet-5-5`). Chat/answer model stays NVIDIA-only
  either way; explicitly gated as needing human-rated benchmark evidence before going live anywhere.
- `app/llm/llm_factory.py` — new `RoleConfig.primary_provider` field; when
  `humanizer_provider=="anthropic"` and `settings.anthropic.configured`, the Humanizer role's
  `RoleConfig` is built against the Claude model instead of NVIDIA's. Missing key fails safe
  (`LLMNotConfigured` → Humanizer skipped, original reply ships).
- `app/llm/providers/anthropic_fallback.py` — Claude-5-generation compatibility fixes: `temperature`
  is no longer sent (Claude 5 rejects it, 400), and extended thinking is explicitly disabled with a
  **per-model** payload shape (`{"type":"disabled"}` for Haiku, `{"type":"between_tools"}` for
  Sonnet — confirmed live 2026-12-01, the two are not interchangeable and a wrong one 400s or burns
  the whole `max_tokens` budget on an invisible thinking block).
- `app/evaluation/chart_relations.py` — adds the Devanagari word "युक्त" (yukt) to the "same house"
  conjunction keyword list; a real benchmark case used it and only its own paraphrase was recognized.
- `app/evaluation/hinglish_style.py` — removes a 40-character proximity cap on the assumed-user-gender
  regex (`_ASSUMED_USER_GENDER`); real sentences exceeded 40 chars between "aap" and the gendered verb
  and went undetected.
- `app/evaluation/post_rewrite.py` — the Dasha-mention extractor (`_dashas`) was one-directional
  ("planet then dasha-word" only); rewritten to check both word orders, so "Antardasha Venus" and
  "Venus Antardasha" resolve to the same claim instead of the reordering reading as a new claim.
- `app/evaluation/rewrite_guard.py` — the "added certainty" guard (`_absolute`) no longer flags an
  advisory imperative next to a certainty word ("zaroor consult kijiye") as a prediction-certainty
  escalation; it only fires for real predictions, not "definitely do X" recommendations.
- `app/nodes/humanize.py` — `check_rewrite` now rejects any rewrite that introduces a gender
  assumption (`user_gender_assumptions`) that was not present in the original, **unconditionally**,
  before the scalar issue-count comparison runs (a net-improving rewrite could previously mask a new
  gender assumption).
- `benchmarks/humanizer_study.py`, `scripts/qc_human_eval.py` — plumbing for the above: a
  `--provider` flag, real per-case token/cost usage from `usage_tracker` (not an estimate), and four
  new human-rating dimensions (`conversational_flow`, `readability`, `bubble_formatting`,
  `gender_neutral`) for the Phase 3 NVIDIA/Sonnet/Haiku humanizer comparison.
- `tests/conftest.py` — new autouse fixture blanks `ANTHROPIC_API_KEY` for every test so a real key
  present in `.env` (needed for the live benchmark) can never cause an accidental live network call
  during `pytest`.
- `tests/test_five_stage.py`, `tests/test_hinglish_style.py` — regression tests for every bug above.

Untracked: `docs/experiments/`, `docs/human-eval/phase3-2026-12-01/`,
`docs/implementation/phase5-validation/live_eval_raw/`, `scripts/phase3_human_eval_prep.py`,
`.claude-flow/` (tooling cache, not project content).

**Assessment:** keep this diff. It is self-contained, well-tested, and strictly additive/opt-in —
nothing in Phase 7 needs to touch these files except where noted in §2.7 (Humanizer/QC) and §2.3
(gender-neutral language is literally one of Phase 7B's requirements and this diff already lands
the strongest instance of it). It should be committed on its own, independent of Phase 7 work, since
it predates and is unrelated to the Phase 7 brief.

---

## 2. Section-by-section mapping: Phase 7 brief vs. what already exists

The project already has **Phase 0 (today, 2026-12-04) → Phase 6 (committed)** under the name
"Tradeva Conversational Intelligence Improvement Project" (`docs/audits/TRADEVA_COMPLETE_CHATBOT_AUDIT.md`,
`docs/audits/phase0-2026-12-04/`). Its scope is near-identical to this brief's. Treating the pasted
brief's "Phase 7" as a fresh, from-zero investigation would re-litigate settled work and risk
contradicting it. Mapping:

| Brief section | Already addressed by | Status |
|---|---|---|
| 7A Identity/name memory | `app/nodes/classifier.py::identity_name_note` ("Phase 2B, User Identity Preservation, 2026-12-04" — already committed, see §3) | **Partially fixed in code; root cause of the brief's exact symptom is a different layer — see §3** |
| 7B Hindi/Hinglish naturalness | `app/evaluation/hinglish_style.py`, `app/evaluation/post_rewrite.py`, Primary Prompt 2.4 (commit `fefe3df`), Hinglish benchmark suite (`docs/hinglish-quality-benchmark.md`), + in-flight diff | Mature; gaps are measurement, not mechanism (§4) |
| 7C Repetition/conciseness | `app/nodes/repeat_guard.py`, `app/nodes/concise.py` (off by default, commit `def5eaf`), `identity.py::explained_note` (already-explained-placements reminder) | Implemented; `concise_rewrite_mode` still `off` pending approval |
| 7D Chart factuality | `app/evaluation/chart_relations.py`, `chart_claims.py`, `rewrite_guard.py`, deterministic `validate_reply` pipeline, Phase 4 "chart validator" remediation (`PHASE4_CHART_VALIDATOR_*`) | Mature, heavily tested |
| 7E Sensitive topics | `app/safety/crisis.py` (self-harm), `app/safety/emergency_rules.py` (poison/violence/injury/survival, added after a 2026-11-22 safety audit), `app/safety/danger.py`, classifier domain modules (health: "never diagnose/name conditions/longevity") | Death/self-harm/violence: mature. Breakup/exam empathy wording: **not a dedicated module — see §5** |
| 7F Career/business/relationship specificity | `app/prompts/builder.py` domain modules (career, finance, health, marriage sections each carry explicit "name both sides" / "no guaranteed outcome" rules) | Implemented at the prompt layer; no code gap found, only benchmark evidence gap |
| 7G Follow-up intelligence | `app/prompts/followup.py` — full decision engine: one follow-up max, topical-intent gating, "already covered"/"same as last turn" dedup, generic-question rejection | **Already matches the brief's requirements table almost verbatim** |
| 7H QC + conditional Humanizer | `app/graph/chatbot_graph.py`, `app/nodes/quality_check.py`, `app/nodes/qc_correction.py`, `app/nodes/humanize.py`, five-role architecture (commit `dda75f2`) | Implemented; Anthropic Humanizer option exists but is **off by default everywhere**, gated on human-rated evidence (§6) |
| 7I Regression/benchmark suite | `docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md` — **150 cases, ~85% Hinglish, 20 multi-turn continuity cases including the brief's own 3 mandated conversations verbatim, written today** | Spec exists; **not yet executed** (§7) |
| 7J Live NVIDIA testing | `benchmarks/audit_cases.py` (80 scenarios/95 turns, offline+live split), historical `logs/` artifacts | Infra exists; a fresh live run against the Phase 7/Phase 0 fixtures has not been executed |
| 7K Human evaluation | `docs/audits/phase0-2026-12-04/EVALUATION_RUBRIC.md`, `HUMAN_EVALUATION_TEMPLATE.csv`, `docs/human-eval/RUBRIC.md` | Rubric/template exist; **zero filled human-rating sheets exist anywhere in the repo** (confirmed, Phase 0 report §6) — explicitly PENDING, matches `[[project_qc_first_pipeline]]` memory |
| 7L Documentation | This file + `PHASE7_PLAN.md` | In progress |

**Recommendation carried into the plan:** do not create a parallel, independently-numbered "Phase 7"
artifact set that duplicates `docs/audits/phase0-2026-12-04/`. Treat this brief's remaining,
genuinely-open work as the next phase *after* that Phase 0 re-baseline (i.e., its "Phase 1":
implement the handful of real gaps below, then run the benchmark that spec already defines). See
`PHASE7_PLAN.md` §0 for the exact reconciliation.

---

## 3. Root cause: the "mera naam kya hai" contradiction (Problem A)

This is the brief's headline example, so it gets a dedicated trace, read directly from source.

**The greeting and the mid-conversation answer are produced by two different code paths that do not
share a source of truth for "the name":**

1. **The greeting** ("Jai Shree Krishna, Rohan Sharma!") is not generated by the LLM pipeline this
   audit traces at all — it is produced at session start (frontend/`web` or `app/api/server.py`
   session bootstrap) directly from the authenticated user's profile/display name, before any chart
   or LangGraph turn runs. This repo (`ai-core`) does not own that greeting string; it is out of
   `ai-core`'s scope. (Not independently re-verified against the frontend repo in this pass — flagged
   as unverified, not guessed; the Node `backend`/`frontend` trees are outside `ai-core`'s git repo
   and were not read in this audit. **Action for the plan**: confirm this in the frontend/backend
   repo before Phase 7 implementation claims it is fixed.)

2. **The mid-conversation answer** ("mera naam kya hai") goes through `app/nodes/classifier.py`,
   which **does** have a direct, already-committed carve-out for exactly this question:
   `identity_name_note()` (lines ~137–168), added in "Phase 2B (User Identity Preservation,
   2026-12-04)". It matches `_MY_NAME_Q` (`\bmy\s+name\b`, `mera naam`, etc.), reads
   `kundli.birth.get("name")`, and — if present — returns a QUESTION NOTE instructing the model to
   state the name plainly. If absent, it returns an explicit "say you don't know, don't guess, don't
   reuse an earlier name unless the user stated it" note.

3. **The actual root cause is one layer upstream of both of the above**: `app/prompts/builder.py`
   line 117-118 states as a hard rule, "No name, birth date, time or place: they never go to a model
   ... Birth details and the user's name are withheld from you" — this is the `KundliContext`
   serialization rule that governs what `app/kundli/kundli_service.py` puts into the chart facts
   object passed to the model. Separately, Phase 0's baseline (today) states as a **confirmed
   finding**: *"The user's own name is dropped at chart-context ingestion and never stored
   (Chart-Virgo's fixture has a name field; the pipeline does not read it)"* (`PHASE0_BASELINE_REPORT.md`
   §8). That is: in the fixtures Phase 0 just re-verified, `kundli.birth["name"]` is **not actually
   populated** by the real chart-ingestion path — `identity_name_note()`'s carve-out was built and
   tested, but the data it depends on (`kundli.birth.get("name")`) is dropped before it ever reaches
   that function in the live/production ingestion path. The function was verified against the
   `KundliContext.unavailable(...)` test fixtures, not against whatever the real
   `BackendChartSource`/`SampleFileChartSource` (`app/kundli/kundli_service.py` lines ~408–493)
   actually supplies for `birth["name"]` on a live user.

**Net root cause:** the "contradiction" is not a logic bug in the name-answering code (that code is
already correct and already tests passing) — it is a **data-pipeline gap**: the verified profile name
the greeting uses never reaches `kundli.birth["name"]`, the one field `identity_name_note()` reads.
Confirm by instrumentation/log, not re-guessed: whether `BackendChartSource._build_context` (or its
caller) actually receives and forwards a `name` field from the backend's birth-details payload.

**This is marked CONFIRMED for the code logic, NOT VERIFIED for the live data flow** (would need
either a source read of the Node `backend`'s birth-details response schema, or a live/replay trace —
out of this read-only `ai-core`-only pass's reach). The plan treats closing this gap as the single
highest-priority Phase 7 implementation item.

---

## 4. 7B — Hindi/Hinglish naturalness: gap assessment

No code gap found. `hinglish_style.py` already detects: assumed gender (user and partner),
unnatural literal-translation phrasing, Sanskritized-Hindi overuse, and (per the in-flight diff)
closing-question gender slips that a 40-char proximity cap previously missed. `post_rewrite.py` +
`rewrite_guard.py` + the Humanizer already form exactly the "detect → conditionally rewrite →
re-validate" loop the brief asks for in 7H. The brief's example sentences
("Aapko apne career mein focused ho...", "Soch-sochkar...") read as **illustrative prose from the
brief itself**, not confirmed as real production output — no matching string was found in the
codebase or logs during this pass. Treat them as **representative, not verified literal transcript**,
and validate against the live benchmark (7I/7J) rather than hand-patching regexes for sentences that
may not currently occur.

## 5. 7E — Sensitive topics: the one real gap

Death/lifespan and self-harm/violence are deterministic, pre-LLM, heavily audited
(`app/safety/crisis.py`, `app/safety/emergency_rules.py`, `app/safety/danger.py`, the 2026-11-22
safety audit, Phase 4 remediation). These categories are **not** where the brief's example
responses ("Aapki Kundli se mrityu ka samay nahi pata chalta. Ayurvedic ya medical salah lein.")
would originate from today's `block_messages.py` templates — a quick read of `notices.py` /
`block_messages.py` content did not surface that exact unrelated-Ayurveda phrasing; **not
independently confirmed absent**, flagged for the plan to grep for literally before editing.

**Breakup and exam-result empathy** (brief §7E.A, §7E.C) are genuinely different: these are *not*
safety-blocked categories (a breakup is not a crisis), so they flow through the normal
domain-module prompt path (`app/prompts/builder.py` DOMAIN_MODULES), not a dedicated empathy
module. No existing module targets "show empathy, don't guarantee reconciliation" or "honest
uncertainty + practical study support" specifically. **This is the one section of the brief with no
existing mechanism at all** — it needs a new `relationship`/`exam` domain-module prompt addition
(see Plan §2).

## 6. 7H — Anthropic Humanizer activation status (explicit per brief's requirement)

Current status, read directly from `app/config/settings.py` and `.env` (values not reproduced here):
`HUMANIZER_PROVIDER` defaults to `"nvidia"`; the in-flight diff adds the `"anthropic"` option but
it requires an explicit env var AND `settings.anthropic.configured` (a real `ANTHROPIC_API_KEY`) AND,
per `app/nodes/humanize.py`'s updated docstring, `PERSONAL_DATA_PROVIDER_APPROVED` in production.
**It is not active in any deployed configuration today** and the diff's own comments state it "needs
human-rated benchmark evidence... before it is turned on anywhere live." No Phase 7 work should
change this default; §1.1 already captures its full behavior.

## 7. Test coverage inventory (existing, not newly written)

1,328 test functions / 60 files (Phase 0 baseline, re-confirmed unchanged). Strongest: chart-fact
correctness, hallucination guards, repetition detection, gender-neutrality, five-stage role
architecture. **Confirmed gap** (Phase 0 §5, independently consistent with this audit's own trace):
no dedicated test exercises the exact "greeting names user → later turn asked their own name"
scenario end-to-end (only the isolated `identity_name_note()` unit path is tested); no test exists
for breakup/exam empathy wording; no test validates the LLM-judge's (Quality Checker's) own scoring
against real human ratings (human ratings are PENDING project-wide).

---

## 8. Summary of what Phase 7 implementation genuinely needs to add

1. Verify/close the `kundli.birth["name"]` data gap (§3) — likely a one- or two-line fix in
   `app/kundli/kundli_service.py`'s context-building, or a backend payload-field confirmation — plus
   an end-to-end regression test for the exact greeting→later-turn scenario.
2. A breakup/exam-result empathy prompt module (§5) — new, not previously attempted.
3. Execute the already-written `BENCHMARK_SPECIFICATION.md` (150 cases) live against NVIDIA,
   record results into the already-prepared `HUMAN_EVALUATION_TEMPLATE.csv`, and get at least a
   first pass of human ratings filled in (closing the project-wide PENDING item every phase so far
   has carried forward).
4. Commit the already-complete, unrelated Humanizer/QC regex-fix diff (§1.1) separately first, so
   it stops showing as unrelated noise in every subsequent diff.
5. Grep/confirm (not hand-patch) whether the brief's illustrative bad sentences (§4) occur in real
   logs before writing fixes for them.

Full implementation plan: `PHASE7_PLAN.md`.
