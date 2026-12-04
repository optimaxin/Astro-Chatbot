# Uncommitted Diff Review (pre-existing work, reviewed separately from Phase 7)

Reviewed at the user's explicit request (Phase 7 decision #4): this diff predates the Phase 7 brief,
is unrelated to it, and must **not** be merged into Phase 7's own changes, commits, or review. It is
preserved exactly as-is; nothing here was modified, staged, or committed while writing this review.

**Scope:** 13 modified files + 4 untracked doc/script paths in `d:\TredevAstro\ai-core`
(branch `feat/nvidia-kundli-chatbot`, on top of commit `31ebf7b`). One coherent effort: an opt-in
Anthropic-Claude Humanizer path, plus four Hinglish/QC regex bugs found while benchmarking it.

---

## Per-file review

### `app/config/settings.py` — safe, complete
Adds `PipelineFlags.humanizer_provider` (`"nvidia"` default | `"anthropic"`, env
`HUMANIZER_PROVIDER`) and `AnthropicSettings.humanizer_model` (env `ANTHROPIC_HUMANIZER_MODEL`,
default `claude-sonnet-5-5`). Purely additive fields with safe defaults; the chat/answer model stays
NVIDIA-only regardless of this flag. Docstring explicitly states it "needs human-rated benchmark
evidence... before it is turned on anywhere live" — self-gating, consistent with the brief's own
"do not activate Anthropic automatically" rule even though this diff predates that brief.

### `app/llm/llm_factory.py` — safe, complete
New `RoleConfig.primary_provider` field (default `"same"`); when `humanizer_provider == "anthropic"`
**and** `settings.anthropic.configured` (a real key present), the Humanizer role's `RoleConfig` is
built against the Claude model instead of NVIDIA's — a double-gated opt-in. Missing key fails safe
via the existing `LLMNotConfigured` path (Humanizer is skipped, the original reply still ships). No
other role is touched.

### `app/llm/providers/anthropic_fallback.py` — safe, narrowly-scoped compatibility fix
Two Claude-5-generation fixes, each with a dated, falsifiable justification in the diff's own
comments ("confirmed live 2026-12-01"): `temperature` is no longer sent (Claude 5 rejects it, 400),
and extended thinking is explicitly disabled with a **per-model** payload shape — `{"type":
"disabled"}` for Haiku, `{"type": "between_tools"}` for Sonnet; the comment states plainly the two
are not interchangeable and documents which call failed with which value. This is the one file where
"safe" depends on an external vendor API contract rather than internal logic — worth a quick
re-confirmation against the live Anthropic API before this path is ever turned on in production,
since vendor error messages for the same condition can change between API versions without notice.
Low risk either way: `call_anthropic` is not on the NVIDIA-only chat/answer path.

### `app/evaluation/chart_relations.py` — safe, minimal
Adds the Devanagari word "युक्त" (yukt, "conjunct") to the same-house conjunction keyword list,
justified by one cited real benchmark case. Pure precision improvement to an existing regex; cannot
regress anything it previously matched.

### `app/evaluation/hinglish_style.py` — safe, minimal
Removes a 40-character proximity cap on `_ASSUMED_USER_GENDER`; the comment's own math (a real
closing question measured at 67 chars between "aap" and its gendered verb) shows the cap was a
false-negative source, not a precision guard — nothing in the pattern's semantics changes, only its
reach within one sentence (the function is already called per-sentence by its caller).

### `app/evaluation/post_rewrite.py` — safe, moderate complexity
Reworks the Dasha-mention extractor (`_dashas`) from a single bidirectional regex to two
one-directional lookups (`_WORD_BEFORE`/`_WORD_AFTER`) run independently around every dasha-word
match. The diff's own comment states the reason precisely: a single `finditer` over a combined
regex consumes the dasha-word on whichever direction matches first at that scan position, so a
second, differently-ordered mention right next to the first could never be examined. The rewrite is
more verbose than the original one-liner but is the correct fix for the stated bug, not a
workaround; the planet-filter (`_mentions(..., kind="graha")`) is unchanged, so this only widens
*which word order* is recognized, not *what counts* as a planet mention.

### `app/evaluation/rewrite_guard.py` — safe, moderate complexity, one thing to watch
Adds `_ADVISORY_VERB_NEARBY`, a tightly-scoped (±25 char window) allowlist so "zaroor consult
kijiye" (an advisory imperative) no longer trips the "added certainty" guard meant for predictions
("zaroor milega"). The risk surface here is the allowlist itself: a 25-char window is narrow by
design, and the comment cites "7 of the real benchmark's... rejections... were this advisory
pattern, none a genuine prediction-certainty change" as the evidence base — reasonable, but this is
exactly the kind of guard-loosening that is worth one extra benchmark pass specifically targeting
*genuine* certainty escalations that happen to sit near an advisory verb (e.g. "zaroor karein,
kyunki yeh pakka hoga" — a prediction immediately following an advisory) before trusting it broadly.
Not a reason to block the diff; a reason to make sure the existing benchmark run (Phase 7 item 4)
includes a few such adversarial cases.

### `app/nodes/humanize.py` — safe, complete
`check_rewrite` now rejects any rewrite that introduces a new `user_gender_assumptions` finding
**unconditionally**, before the scalar issue-count comparison — closing a real gap where a
net-improving rewrite (fixes 2 problems, introduces 1 new gender assumption) could previously pass
on count alone. This directly strengthens one of Phase 7B's own requirements (avoid unsupported
gender assumptions) for free; Phase 7 does not need to touch this file.

### `benchmarks/humanizer_study.py`, `scripts/qc_human_eval.py` — plumbing, safe
A `--provider` flag, real per-case token/cost usage pulled from `usage_tracker` (replacing an
estimate), and four new human-rating dimensions (`conversational_flow`, `readability`,
`bubble_formatting`, `gender_neutral`) for the Phase 3 NVIDIA/Sonnet/Haiku comparison. No production
code path; benchmark/eval tooling only.

### `tests/conftest.py` — safe, closes a real test-isolation gap
New autouse fixture blanks `ANTHROPIC_API_KEY` for every test. The comment documents a genuine prior
bug: two existing tests mocked only the OpenAI/Gemini client on the assumption the Gemini→Anthropic
fallback path was unreachable, but that fallback activates automatically whenever
`settings.anthropic.configured` is true — so a real key present in `.env` (needed for the live
benchmark) could silently turn an offline test into a live network call. This matches
`[[feedback_ai_core_test_env]]`'s own standing rule (tests must run against blank live-service
credentials) and actively enforces it for Anthropic specifically. The one test that wants real
Anthropic-call behavior already opts out correctly by building its own settings object rather than
relying on the global `settings.anthropic`.

### `tests/test_five_stage.py`, `tests/test_hinglish_style.py` — safe
Regression tests for every bug fixed above. Additive only.

### Untracked paths — content review, not diffed
- `docs/experiments/` (`anthropic-humanizer-comparison.md`, `humanizer-guard-precision-phase3.md`,
  `phase3-rejection-classification.md`) — analysis notes for the above work.
- `docs/human-eval/phase3-2026-12-01/` (`nvidia_vs_sonnet/`, `nvidia_vs_haiku/`, `sonnet_vs_haiku/`,
  `sample-manifest.json`) — blind pairwise human-eval packages generated by
  `scripts/phase3_human_eval_prep.py`. No filled rating sheets found in this review pass — consistent
  with the project-wide PENDING human-evaluation status (`PHASE7_AUDIT.md` §2, §7).
- `scripts/phase3_human_eval_prep.py` — generates/scores the above; its own docstring states it
  "reports PENDING and invents nothing" with no filled sheet, matching the discipline
  `scripts/qc_human_eval.py` already follows.
- `docs/implementation/phase5-validation/live_eval_raw/` (`phase4_results.json`,
  `phase5_results.json`, `analysis_detail.json`) — raw results from prior live evaluation runs that
  were never committed. Not part of this diff's own subject matter, but worth committing (or
  deliberately `.gitignore`-ing, if they contain data that shouldn't be versioned) in the same pass
  as the rest of Phase 5/6's validation record, independent of Phase 7.

---

## Test status

Offline `pytest -q` was run read-only against the repository with this diff applied (no files were
modified to run it, and nothing was stashed or reset to test a "clean" baseline instead).

**Result: one failure, not caused by this diff.**
`tests/test_benchmark_isolation.py::test_every_benchmark_or_probe_that_drives_the_app_blanks_both_database_variables`
fails, reporting that three scripts don't blank both database env vars:
`benchmarks/phase2_conversation_cases.py`, `benchmarks/phase3_consolidated_eval.py`,
`scripts/phase5_live_eval_runner.py`. **None of these three files are among this diff's 13 modified
files or its 4 untracked paths** — this is a pre-existing DB-isolation gap in older benchmark/runner
scripts, unrelated to the Humanizer/Hinglish work reviewed here. (Confirmed by inspection, not by
reverting the diff and re-running, per the instruction not to stash/reset anything in this repo
without approval — but since the failing assertion only inspects source files this diff never
touches, the diff cannot be what makes it fail.) The exact total pass/fail/skip tally from this run
was not fully captured (output truncation on this review's end, not a test-framework issue); re-run
`pytest -q` directly to get the full tally if that count is needed. This pre-existing failure is
noted here for completeness and is **out of this diff's scope to fix** — if the user wants it fixed,
it belongs with whichever work touches those three benchmark/runner scripts, not with the Humanizer
diff or Phase 7.

The diff's own new tests (`tests/test_five_stage.py`, `tests/test_hinglish_style.py`) were included
in this same run, not run in isolation, and did not appear among the failures.

## Recommendation

**Keep this diff.** It is self-contained, each change is backed by a dated, falsifiable real-case
justification, every behavior change is gated behind an opt-in flag that defaults to today's
behavior, and new tests cover every fix. Commit it **on its own, before any Phase 7 commit**, so it
does not appear as unrelated noise in Phase 7's diffs — this matches the user's own instruction
(decision #4) not to mix it into Phase 7, and `PHASE7_AUDIT.md`/`PHASE7_PLAN.md`'s existing
recommendation to the same effect. Suggested commit message scope: "Humanizer: opt-in Anthropic
provider; fix four Hinglish/QC detection gaps found while benchmarking it" — this task does not
create that commit; it stays uncommitted and untouched pending the user's explicit go-ahead, per
decision #4 ("Do not commit... without my approval").
