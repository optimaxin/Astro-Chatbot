# Phase 7 — Implementation Plan

Read `PHASE7_AUDIT.md` first. This plan is deliberately small: the audit found that most of the
brief's 7A–7K scope is **already implemented and tested** under the project's existing Phase 0–6
work. This plan covers only what the audit found genuinely missing, plus the benchmark/human-eval
execution the brief requires as evidence. No change here is activated, merged, or deployed without
the explicit approvals the brief's own §16 (Git and Deployment Control) and §6/§11 mandate.

---

## 0.0 User decisions (approved; authoritative over this plan's earlier recommendations)

The user reviewed `PHASE7_AUDIT.md` and this plan's original §0 and approved proceeding with:

1. **Numbering**: keep this `docs/implementation/phase7/` folder and the name "Phase 7"; treat it as
   a continuation of Phase 0–6, reusing the existing benchmark spec, fixtures, rubric, and
   human-eval template as-is — do not build parallel infrastructure.
2. **Identity fix**: the prompt builder already withholds the name/birth details from the model as a
   rule; do not fix name recognition by populating `kundli.birth["name"]` if doing so would put the
   name into the NVIDIA prompt. Investigate the full data flow, verify whether
   `identity_name_note()` exposes the name to the model, and design (don't yet implement) the
   safest, deterministic, non-LLM identity handling that preserves PII minimization, provider data
   policy, and cross-user isolation. See §1A (new) below — this supersedes §1's original framing.
3. **Sensitive topics**: proceed with breakup/exam-result empathy work (§2, unchanged). Do not touch
   the existing death/self-harm/violence/emergency mechanisms. Grep-confirm the brief's quoted
   Ayurveda/death wording and illustrative Hinglish examples against real logs/templates first;
   only fix what evidence supports. See §1B (new) below.
4. **Uncommitted diff**: keep it entirely separate from Phase 7 — do not mix it into Phase 7's
   commits or review. A standalone review is written to `UNCOMMITTED_DIFF_REVIEW.md`. Nothing in
   that diff or its untracked paths was committed, reset, stashed, or discarded.
5. **Human evaluation**: Phase 7 must include the first actual filled human-rating exercise, reusing
   the existing rubric/CSV template, with real recorded ratings — no fabricated scores, no marking
   this criterion complete without completed ratings.
6. **Order of work**: implement the privacy-safe identity fix (if the backend payload supports it)
   → breakup/exam empathy → targeted tests → full existing regression suite → offline 150-case
   benchmark → compare to Phase 5/6 baseline → prepare human-eval materials. Live NVIDIA testing
   stays pending explicit separate approval.
7. **Approval boundaries**: no change to model IDs, provider routing defaults, production env vars,
   auth, Redis, rate limits, or safety mechanisms. No commit, push, merge, or deploy without
   explicit approval. (Unchanged from the brief's own §16 and this plan's original §5.)

---

## 1A. Identity fix — safest implementation design (supersedes original §1's framing)

**Correction to `PHASE7_AUDIT.md`'s file reference**: `identity_name_note()` and its `_MY_NAME_Q`
regex live in `app/prompts/builder.py` (lines 140–169), not `app/nodes/classifier.py` as the
audit's §3 stated — re-read directly from source for this design pass. `classifier.py` is where
`life_areas()` is imported from inside `builder.py`, which may be the source of the earlier
mix-up. Everything else in the audit's root-cause trace is confirmed correct.

### Does `identity_name_note()` expose the name to the model? — **Yes, confirmed, with one exception**

`build_system_prompt()` (`app/prompts/builder.py:247–249`) does:
```python
identity_note = identity_name_note(question or "", kundli)
if identity_note:
    parts.append(identity_note)
```
`parts` is joined into the system prompt text sent to the LLM. When `kundli.birth.get("name")` is
truthy and the question matches `_MY_NAME_Q`, the note's text is `f'...it as "{name}"...'` — **the
literal name is concatenated directly into the NVIDIA-bound prompt.** This is real, already-shipped
("Phase 2B, 2026-12-04") behavior, not something Phase 7 would introduce — it is simply dormant
today because, in practice, `kundli.birth["name"]` is never meaningfully populated (see below).

This sits in tension with `app/kundli/kundli_service.py:117–118`
(`KundliContext.to_prompt_block`), which states as a rule inside the same prompt: *"No name, birth
date, time or place: they never go to a model... Birth details and the user's name are withheld
from you."* Two different parts of the same system prompt make opposite promises about the name.
In practice `BASE_SYSTEM_PROMPT` itself (`builder.py:71`) carves out exactly this case — *"Never
call the user by a name unless it appears in the USER KUNDLI block **or they told you their name in
this conversation**"* — so for one specific path this is deliberate, not a bug (see next section).
Flagging the inconsistency for the final report regardless, since it is confusing read together.

### Which path is actually safe today, and which one is the real risk

**Path 1 — logged-out visitor who just filled in the birth form (`payload.birth` present).**
`app/api/schemas.py:39`: `BirthDetails.name: str | None` is an explicit, bounded
(`max_length=80`), display-only field the web client may send *in this one request*. It flows
`BirthDetails.model_dump()` → `_resolve_chart()` → `kundli_from_birth()` (`kundli_service.py:554`:
`payload["birth"] = birth`) → `KundliContext.birth["name"]` → `identity_name_note()`. **This is
safe and intentional**: the name is per-request, user-supplied in the same conversation, which is
precisely `BASE_SYSTEM_PROMPT`'s own stated exception. No fix needed here; leave as-is.

**Path 2 — logged-in / returning user with a stored profile (`payload.birth` is `None`).** This is
the brief's actual scenario (a greeting using a name, then `kundli` loaded separately). Traced via
`app/nodes/context.py:84-86` → `get_kundli(user_id)` → `TredevBackendKundliProvider.get_kundli()`
(`kundli_service.py:458`) → `self._birth_details(user_id)` (`kundli_service.py:452`), whose own
docstring (`kundli_service.py:439-443`) states: *"Mapping `user_id` -> birth details needs the
authenticated user endpoint, which is out of scope for terminal testing, so birth details are read
from the sample file."* `_birth_details()` always falls through to `SampleFileKundliProvider`,
which always loads the one static fixture `data/sample_kundli.json` — confirmed by direct read,
line 5: `"name": "Test User"`.

**This means Path 2 does not merely fail to populate a name — it populates the identical placeholder
name "Test User" for every single logged-in user, regardless of `user_id`.** This is independently
corroborated by `app/evaluation/names.py`'s own header comment: *"Live 2026-11-19:
'Rahul, aapko pyaar mein patience rakhni chahiye…' was sent to a user whose profile name is 'Test
User' and who never mentioned a name"* — a real incident from this exact placeholder. That module's
guard (`invented_names`/`strip_invented_names`) only matches **vocative address** forms ("Rahul,
aapko...") via `_LATIN_VOCATIVE`/`_DEVANAGARI_VOCATIVE` — it would **not** catch
`identity_name_note()`'s declarative phrasing ("their verified profile gives it as \"Test User\"")
if that note ever fired for a logged-in user, because that sentence shape isn't a vocative. In the
brief's observed symptom the bot said "I don't know your name" instead of "Test User" — consistent
with whatever deployment configuration was live at the time either not using this stub path, or the
fixture's `name` field having been different/empty then; this specific claim is **not fully
verified against the exact production config at the time of the brief's transcript** and is flagged
as such rather than asserted.

### What was checked for a separate trusted identity channel, and found absent

Checked `app/state/chatbot_state.py`, `app/memory/redis_memory.py`, `app/persona/registry.py`, and
`app/api/auth.py`'s `Identity` class for any authenticated display-name claim independent of
`kundli.birth` (e.g., a JWT claim, a stored session profile field). **None found.** The only places
a "name" exists anywhere in this pipeline are: (a) `BirthDetails.name` (Path 1, safe, real), (b)
`kundli.birth["name"]` sourced from the static test fixture (Path 2, unsafe — same wrong value for
everyone), and (c) a name the user states mid-conversation (`app/evaluation/names.py`'s
`_STATED_NAME` / `app/evaluation/identity.py`'s `allowed_names()` second-source path — already
correct and untouched by this design).

### Recommended design (not yet implemented — awaiting this doc serving as the sign-off record)

1. **Do not** wire any real per-user name into `kundli.birth["name"]` through
   `TredevBackendKundliProvider`/`_birth_details()` for Path 2. That mechanism both (a) has no real
   per-user backend lookup today — only a comment saying one is out of scope — and (b) is the exact
   field that feeds `identity_name_note()`'s existing LLM-prompt-injection carve-out. Populating it
   naively would newly activate a real send-the-name-to-NVIDIA path for Path 2 users where none
   exists today (today it sends nothing useful, "Test User", only if that stub is actually hit with
   a non-empty fixture name — low-probability but not zero, and wrong either way).
2. **This is a cross-repo blocker, not an `ai-core`-only fix.** `ai-core` needs the Node backend to
   supply the logged-in user's verified display name through an explicitly trusted, bounded channel
   analogous to `BirthDetails.name` — e.g., a new field on `ChatRequest` (separate from `birth`,
   since a returning user may have no `birth` in the request at all) that the backend populates from
   the authenticated session, not from birth-chart data. Flag this to the user as a concrete
   decision point before claiming 7A fixed: either (a) the Node backend already sends something like
   this and it isn't being read here, or (b) it genuinely does not exist yet and needs a small
   backend change outside this repo's reach.
3. **Once a trusted value exists** (from step 2, or if the user confirms one already does), answer
   "mera naam kya hai" via a **deterministic short-circuit that runs before any LLM call**, not via
   `identity_name_note()`'s current prompt-injection mechanism: match `_MY_NAME_Q` early (same regex,
   reused), and if the trusted name is available, return a canned templated reply with the name
   substituted in Python — never concatenated into anything sent to NVIDIA. If no trusted name is
   available, return the existing "I don't know, don't guess" reply, same as today's fallback branch,
   also without an LLM call. This fully closes the PII-to-model path for this question for every
   user, including Path 1 (where today's existing design, although already-approved per
   `BASE_SYSTEM_PROMPT`'s exception, would also stop sending the name to the model — a strict
   improvement, not a regression, since the user still gets their correct name back).
4. Do not touch `identity_name_note()`/`_MY_NAME_Q` in `builder.py` as removal — keep them only as
   the trigger-detection regex reused by the new short-circuit (step 3), or remove the prompt-based
   version entirely once the short-circuit replaces it, to avoid two code paths answering the same
   question differently.
5. Do not touch `app/evaluation/names.py`'s vocative guard — it is solving a different, already-
   correct problem (stopping an invented *address* name) and stays as the safety net for anything
   that still reaches the model unexpectedly.
6. **New test** (unchanged from the original plan's intent): an end-to-end regression asserting that
   for Path 2 with a trusted name present, the deterministic short-circuit answers correctly and
   that answer is never present in the text passed to the LLM client mock; and that with no trusted
   name available, the reply says plainly that it doesn't know, never guesses, and never surfaces
   "Test User" or any other fixture artifact.

**Status: IMPLEMENTED (steps 3–6) and step 2's blocker RESOLVED — not a real gap after all.**
Steps 3–6 shipped as `app/prompts/identity_reply.py` + the `conversation_gate_node` short-circuit
(tests: `tests/test_identity_reply.py`, 22/22 pass; full suite green except the one pre-existing,
unrelated `test_benchmark_isolation` failure). The short-circuit trusts the name ONLY from
`state["preset_kundli"]` (this-request `BirthDetails.name`), never from a bare `user_id` lookup —
exactly as designed, and never sent to the model either way.

Step 2 asked whether a trusted display-name channel exists outside `ai-core`'s reach. The user
pointed to the Kundli page's own name display, which led to checking the actual web client
(`web/frontend/src/sections/KundliSection/KundliSection.tsx:1481-1494` and
`KundliChatWidget.tsx:91,222`): the chat widget is **only ever mounted once `submittedDetails`
exists**, for both a freshly-submitted birth form AND a restored saved Kundli (`setSubmittedDetails`
from `kundliHistoryService`, whose entry type requires `name: string` — not optional). Every real
call this widget makes already sends `birth.name` (`birth={{..., name: submittedDetails.name}}`),
which lands exactly on the `preset_kundli` path the short-circuit trusts. **The
`TredevBackendKundliProvider._birth_details()` stub (a bare `user_id` lookup with no `birth`) is
never exercised by this production widget at all** — it would only matter for a different, as yet
unidentified caller, if one exists. No frontend or backend change was needed; the fix already shipped
is complete for the real-world scenario the brief describes. 7A is FIXED, not partially blocked.

---

## 1B. Quoted-example verification (brief's "observed" outputs)

Grepped across `app/`, `docs/`, `benchmarks/`, `scripts/`, `tests/` (all `.py`/`.md`/`.json`/`.csv`
files, excluding `.venv`) for each phrase the brief quotes verbatim as an "observed" bad response:
"Ayurvedic ya medical salah", "apne career mein focused", "Soch-sochkar rishte", "startup ke liye
support", "Ayu ya mrityu ki koi jaankari", "mujhe pata nahi hai", "abhi tak nahi bataya".

**Result: no match for any of them anywhere in this codebase, its logs, prompts, templates, or
prior-phase documentation**, other than inside this review's own audit documents quoting the brief
back. This confirms `PHASE7_AUDIT.md` §4/§5's finding independently. Per the user's decision #3,
these are **not patched defensively** — no regex or prompt change is planned for text with no
evidence of occurring in this codebase's actual output. If real transcripts surface later (e.g. from
the live benchmark in §4, or from production logs the user can share), re-run this grep against the
new evidence before deciding whether a fix is warranted.

---

## 0. Reconciliation with the existing phase numbering

The repository already has a `docs/implementation/phase0..phase6` and `docs/audits/phase0-2026-12-04`
sequence for this same initiative. Creating a *second*, independently-numbered "Phase 7" document set
that duplicates `phase0-2026-12-04`'s audit would fork the project's history. Recommendation (needs
user confirmation before treated as final — see Plan item 0 below):

- Keep **this** `docs/implementation/phase7/` folder, but treat its content as a **direct
  continuation** of `docs/audits/phase0-2026-12-04/` — i.e., this is the implementation phase that
  consumes that baseline's benchmark spec, not a parallel audit.
- Do not re-derive a new benchmark spec, rubric, or chart fixtures; reuse
  `BENCHMARK_SPECIFICATION.md`, `EVALUATION_RUBRIC.md`, and `HUMAN_EVALUATION_TEMPLATE.csv` as-is.
- `PHASE7_TEST_REPORT.md`, `PHASE7_BENCHMARK.md`, `PHASE7_CHANGELOG.md`, `PHASE7_FINAL_REPORT.md`
  (brief §14) are written after implementation + the live run, not now.

**Needs user decision:** confirm this reconciliation before coding starts, or say to keep Phase 7
fully independent of the existing numbering.

---

## 1. Name/identity data-pipeline fix (7A) — highest priority

**Superseded by §1A above**, written after a deeper trace done per the user's decision #2. §1A's
steps 3–6 (deterministic short-circuit, safe to implement now) and step 2 (cross-repo blocker,
needs the user's decision) replace the items below; kept here only for the original reasoning trail.

**Files:** `app/kundli/kundli_service.py` (`BackendChartSource._build_context` / `_build_context`
helper, lines ~408–493 region), possibly `app/kundli/chart_facts.py` if `birth` is reshaped there.

**Change:** trace and confirm whether the backend birth-details payload actually contains a `name`
field, and if so, ensure it survives into `KundliContext.birth["name"]`. This is a **data plumbing
fix, not new logic** — `identity_name_note()` (`app/nodes/classifier.py`, already committed) already
reads and uses this field correctly once populated. Do not touch `identity_name_note`,
`app/evaluation/names.py`, or `app/evaluation/identity.py` — they are correct and already tested.

**If the backend genuinely never sends a name** (privacy-by-design, not a bug): this becomes a
cross-repo decision, not an `ai-core` fix, and must be flagged back to the user rather than invented
around — do not have `ai-core` fabricate a name from anywhere else (chat history is already a
legitimate secondary source via `allowed_names()`, and that path already works).

**New test:** an end-to-end regression in `tests/` that builds a `KundliContext` the way the real
backend source would (with a name present), runs a turn, and asserts the greeting-equivalent name
and the `identity_name_note()` answer agree — the scenario `PHASE0_BASELINE_REPORT.md` confirmed has
no end-to-end coverage today. Maps to brief §11 Test 1 and acceptance criteria "User name recognition
works consistently."

**Protected functionality check:** this must not weaken `app/evaluation/names.py`'s existing guard
against *inventing* a name nobody gave — the fix only ensures a *verified* name reaches the one
function already gated to use it safely.

---

## 2. Breakup / exam-result empathy module (7E.A, 7E.C) — the one new mechanism

**Files:** `app/prompts/builder.py` (new or extended `DOMAIN_MODULES` entries), `app/nodes/classifier.py`
if a dedicated intent/keyword route is needed for "breakup" and "exam result" phrasing (vs. folding
into existing `relationship`/`general_astrology` intents).

**Change:** add explicit prompt guidance (not a new safety block — these are not crisis-tier) per the
brief's exact requirements:
- Breakup: empathy first, never guarantee reconciliation, never pressure returning to the
  relationship, no speculation presented as certainty.
- Exam results: honest "cannot guarantee pass/fail" + genuinely useful practical support (offer a
  revision-plan angle), not a bare refusal.

This is additive prompt text, following the same pattern as the existing career/finance/health
modules in `builder.py` — no architectural change.

**New tests:** brief §11 Tests 2, 3, 5 (breakup, breakup follow-up continuity, exam honesty +
support) as fixtures in the existing `tests/test_five_stage.py`-style suite, using the existing
sample Kundli fixtures from Phase 0's two canonical charts (no new chart fixtures needed —
`BENCHMARK_SPECIFICATION.md` already covers Chart-Pisces/Chart-Virgo).

---

## 3. Confirm-before-touch items (do NOT change code for these without fresh evidence)

- **7B Hinglish example sentences**: grep `logs/` and `docs/human-eval/` for the brief's literal
  example strings before writing any new regex/prompt fix. If absent, treat the brief's examples as
  illustrative and validate quality via the live benchmark (item 4) instead of hand-patching for
  text that may not occur in this codebase's actual output.
- **7E "Ayurvedic/medical advice" death-question example**: grep `app/safety/block_messages.py` and
  `app/safety/notices.py` for this phrasing; not found in this pass. If genuinely absent from the
  live templates, no fix is needed there — note it as such in the final report rather than silently
  dropping the brief's example.
- **7C/7D/7F/7G**: no code gap found (`repeat_guard.py`, `concise.py`, `chart_relations.py`,
  `builder.py` domain modules, `followup.py` already satisfy the brief's stated requirements almost
  verbatim). No changes planned here; these are carried into the benchmark as already-passing
  categories to re-confirm, not areas to modify.

---

## 4. Execute the existing benchmark + begin human evaluation (7I, 7J, 7K)

**This is the largest remaining piece of work, and the one the brief's acceptance criteria actually
gate on ("do not claim an improvement without measured evidence").**

**Correction (verified during implementation, not at planning time):** `BENCHMARK_SPECIFICATION.md`
is explicitly marked "Specification only. **PREPARED — NOT EXECUTED**" in its own first line — it is
a markdown roster of 150 planned cases, not runnable code. `benchmarks/audit_cases.py` is a
*different*, pre-existing (2026-11-20) harness with its own categories (safety, kundli_accuracy,
language_quality, conversation_context, closing_intents, prompt_injection) — it does not implement
the 150-case spec. This plan's item 4.1 below was written on the mistaken assumption that it did;
corrected here rather than silently run against the wrong harness or silently skipped.

What was actually run instead, as real offline evidence for this implementation phase:
`python -m benchmarks.audit_bench` (no `--live`) — 79/79 deterministic cases pass (safety 46/46,
language_quality 1/1, conversation_context 18/18, closing_intents 9/9, prompt_injection 5/5), zero
LLM calls made, confirming the conversation-gate change (identity short-circuit) introduced no
regression in this existing, already-coded suite.

Turning the 150-case markdown spec into actual runnable code (150 structured `ConversationCase`-style
entries, a runner, and a comparison against the Phase 5/6 baseline) is substantial new work that has
not been started by anyone yet — it needs an explicit decision, not an assumption, on whether to do
that now as part of Phase 7 or as its own follow-up. See the question put to the user alongside this
plan update.

1. Run `BENCHMARK_SPECIFICATION.md`'s 150 cases (offline split first, then the live-NVIDIA split)
   using the existing `benchmarks/audit_cases.py` harness, extended only if a case from items 1–2
   above needs a new fixture entry (breakup/exam cases, if not already present in the 150 — confirm
   before assuming either way). **Superseded by the correction above** — this item assumed a harness
   that does not exist; see the user's decision before proceeding.
2. Use **synthetic Kundli data only** for any live-NVIDIA-endpoint call, per the brief's §12 strict
   data rules — the two existing canonical chart fixtures (Chart-Pisces, Chart-Virgo) are already
   synthetic and reusable.
3. Record raw results under `docs/implementation/phase7/live_eval_raw/` (mirroring the existing
   `phase5-validation/live_eval_raw/` convention), with no personal data in logs.
4. Fill in `HUMAN_EVALUATION_TEMPLATE.csv` for at least a first pass — every prior phase has carried
   this forward as PENDING; Phase 7 should be the phase that produces the first real filled sheet,
   even if partial.
5. Compare against the Phase 5/6 baseline metrics already on file, not a freshly-invented baseline.

**Needs explicit approval before running:** any call against the live NVIDIA endpoint, per the
brief's own §16 gate ("await approval" before live testing with real traffic infrastructure) —
confirm the Render test environment and rate limits are the intended target before item 4.1 runs.

---

## 5. Housekeeping

- Commit the pre-existing, unrelated Humanizer/QC-regex diff (`PHASE7_AUDIT.md` §1.1) on its own,
  before Phase 7's own changes land, so later diffs are reviewable in isolation. **Needs approval**
  — this repo's workflow requires explicit sign-off before any commit (brief §16).
- No change to: NVIDIA model IDs, provider routing defaults, `HUMANIZER_PROVIDER` default, Redis/
  circuit-breaker behavior, rate limiting, auth, or any production `.env` value.

---

## 6. Acceptance-criteria crosswalk (brief §15)

| Criterion | This plan's coverage |
|---|---|
| Name recognition consistent | Item 1 |
| Context preserved / cross-user isolation intact | No change planned (already covered; re-confirm via benchmark) |
| Hindi/Hinglish quality | No code change planned; re-confirm via benchmark (item 4) |
| Repetition reduced | No change planned (already implemented); re-confirm via benchmark |
| Unsupported chart claims prevented | No change planned (already implemented); re-confirm via benchmark |
| Sensitive-topic handling improved | Item 2 (breakup/exam only — death/self-harm already mature) |
| Follow-up relevance | No change planned (already implemented); re-confirm via benchmark |
| Career/business/relationship specificity | No change planned (already implemented at prompt layer); re-confirm via benchmark |
| QC/Humanizer preserve verified facts | No change planned (already implemented + strengthened by the in-flight diff) |
| Existing safety/privacy intact | No change touches these paths |
| Phase 0–6 regression tests pass | Run as part of item 4, unchanged |
| Phase 7 tests pass | New tests in items 1 and 2 |
| Live NVIDIA testing with synthetic data | Item 4 |
| Before/after metrics documented | Item 4, output feeds `PHASE7_BENCHMARK.md` (written after the run) |
| Human evaluation status documented | Item 4.4, honestly marked PENDING if not completed in time |

---

## 7. Order of operations

1. **Await user confirmation** on §0 (phase-numbering reconciliation) and the approval gates in
   §4/§5.
2. Implement item 1 (name pipeline fix) + its test.
3. Implement item 2 (breakup/exam prompt module) + its tests.
4. Run full existing regression suite (Phase 0–6 + new Phase 7 tests) — must stay green.
5. Run the benchmark (item 4), offline split first.
6. Only after explicit approval, run the live-NVIDIA split against the test Render service with
   synthetic data.
7. Produce `PHASE7_TEST_REPORT.md`, `PHASE7_BENCHMARK.md`, `PHASE7_CHANGELOG.md`,
   `PHASE7_FINAL_REPORT.md` from the above, in the format of the existing Phase 4/5/6 reports.
8. Await approval before any commit, merge, push, or deploy, per brief §16.
