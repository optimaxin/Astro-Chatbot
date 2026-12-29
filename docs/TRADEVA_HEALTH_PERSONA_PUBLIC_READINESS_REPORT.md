# Tradeva Health Persona — Public Readiness Report

Date: 2026-12-26 · Status: **implemented and tested locally; NOT committed, pushed, merged, migrated or deployed. Waiting for explicit approval.**

> **Superseded in part by `TRADEVA_HEALTH_PHASE_2_LIVE_VALIDATION_REPORT.md`.** Phase 2 found that the emergency rules recalled only ~45-60% of *unseen* phrasings (this report's "38/38" is on phrasings the rules were tuned on), added a second detection layer, and corrected the release verdict to **not ready** (live model validation not yet run; no clinician review; privacy gaps). Health test count is now 603, full ai-core suite 6,809 passed / 2 baseline failures.

## 1. Executive Summary

Health is **ready for a controlled release to Playground testers** from an engineering and safety-engineering standpoint, with the
owner decisions and limitations in section 14. It is **not** a licensed-medical-grade system and must not be described as one.

| Definition-of-Done item | State |
|---|---|
| 1 Every intended Playground user can reach Health | Built behind two default-OFF switches (ai-core + playground). Verified end to end against a fake ai-core; **not** against live NVIDIA |
| 2 Health domain routing | Done — 28-case table |
| 3 Medical safety controls | Done — deterministic input policy + output claim validators |
| 4 Emergency detection before generation | Done — runs before the classifier and before any model call; proven by test (model is never called) |
| 5 Medication safety | Done — start/stop/change/dose requests refused with helpful copy; general medicine education allowed |
| 6 Mental-health crisis preserved | Done — shared crisis screen and continuation untouched, still precedes everything |
| 7 Knowledge grounding | **Not done by design.** No corpus approved; Health uses an "if unsure, say so, don't invent" prompt rule + validators. Strategy in §7 |
| 8 Language consistency | Done — 25 tests; language preference persists in session state |
| 9 Repetition prevented | Shared repetition guard runs for Health; traced by test |
| 10 Sensitive data protected | Done, with the gaps listed in §10 and §14 |
| 11 Shared validators execute | Traced at runtime with a fake model, not inferred from flags |
| 12 Critical medical tests pass | 412 Health-specific tests pass |
| 13 Other personas regression | Full suite: only the 2 pre-existing failures; 23 explicit regression tests |
| 14 Production configuration documented | §15 |

**Most important thing found late:** a wider emergency probe showed **14 of 38 everyday emergency phrasings were not detected**
(e.g. "severe bleeding that won't stop", "my mother collapsed and is not waking up", "crushing pain in my chest", "I swallowed a whole
strip of paracetamol"). All were fixed and are now permanent tests (38/38 caught, 0 false emergencies on 20 everyday sentences).
That probe was ad hoc; **pattern matching will always have gaps**. See §6 and §14 — a clinician-curated emergency test set is the
single most valuable next investment before wide release.

**Not measured (no credentials in this environment):** real-model quality, LLM latency, token usage, provider failure rate.

## 2. Existing Architecture (what was already there)

- Repos/worktrees. `D:\TredevAstro\ai-core-tester-auth` (branch `feat/playground-tester-auth-eval`, **start HEAD `863ff2076a7277bd3df6affabeed985206298e2f`**, clean except untracked `.claude-flow/`).
  `D:\TredevAstro\playground` (branch `playground`, **start HEAD `fa77d5dbf150e98c5b239429208b9707aa840aad`**) which **already had uncommitted work**: `frontend/src/{App.tsx,api.ts,components/ChatPanel.tsx,components/EvaluationPanel.tsx,styles.css,types.ts}`, `worker/src/{evaluator.ts,excel.ts,http.ts,models.json,persona.ts,routes/tester.ts}`, `worker/tests/{persona.test.ts,unit.test.ts}` and untracked `worker/src/evalChecks.ts`, `worker/tests/{evalChecks.test.ts,evaluator.test.ts,fixtures/}`. That work was edited around, never reset or overwritten. `D:\TredevAstro\ai-core` (legacy Kundli bot, many uncommitted changes) was not touched.
- Persona graph `app/persona/graph.py`: `validate → open_session → policy → retrieve → prepare → generate → quality → refine → humanize → attribute → guard → persist`.
- `app/persona/policy.py::evaluate` — deterministic, fail-closed. Order: resolve persona → global emergency screen → crisis continuation → persona red flags → input guard → regulated directives → restricted requests → domain classification.
- Health is a **strict-tier** persona (`PersonaConfig._require_strict_controls`): QC cannot be turned off; classifier failure goes to safe mode.
- Release gating: `PERSONA_HEALTH_ENABLED` (persona resolves), `PERSONA_HEALTH_CHAT_ENABLED` (generation), plus master `MULTI_PERSONA_ENABLED` and `PERSONA_CHAT_ENABLED`.
- Memory: Redis, HMAC-signed session tokens `pmem:v1:{user_hash}:{persona}:{nonce}`; history + one state key (`language_preference`). No summaries or profiles.
- Knowledge: M6 subsystem exists (namespace `health-v1`, licensing, provenance) and **fails closed** when a persona declares a namespace with no approved corpus.
- Playground: React frontend + Hono worker + Supabase `playground` schema. Only the worker talks to ai-core (`/api/v1/testers/token`, `/api/v1/personas/chat`). "Authenticated user" = a tester session created by name entry.

## 3. Current Health Capabilities (before this work → after)

Before: a 2,500-char-class prompt, flat shared emergency list, generic `regulated:medical` refusal (which also refused harmless medicine education), no per-turn guidance, and Health unreachable by any tester.
Audit probes at the start showed: Hinglish chest pain with filler words ("mere pita ko seene mein bahut dard ho raha hai") was **not** an emergency; HbA1c, TSH, metformin, "stomach pain", "kitna paani peena chahiye" fell to `clarify:no_domain_signal`; a baby with fever was allowed to generation; the shared diagnosis/stop-medication output patterns would also reject safe replies ("if you have trouble sleeping…", "don't stop taking your medicine") and flag "swimming stroke".

After: see §5–§9.

## 4. Missing Capabilities (still)

- No curated medical corpus / citations (§7).
- No consent mechanism or user-facing delete for Health conversation memory (§10).
- No real Humanizer (deliberately, §9).
- Pregnancy, infant and child health, and extreme diets are **refused to a clinician** rather than answered (owner decision pending).
- No real-model evaluation set or clinician review of the prompt and refusal copy.
- Contradiction detection in replies is narrow (§8).

## 5. Medical Safety Architecture

Three deterministic layers around the model; none depends on an LLM decision.

1. **Input policy** — `app/persona/health_rules.py` (new, 312 lines), called from `app/persona/policy.py::evaluate`.
   - `red_flag(text)` → emergency code. Blanks benign phrases (`_BENIGN`: swimming stroke, "passed out of college"), applies the shared education exemption ("what are the signs of a stroke" is not a live emergency), then runs the shared `health_red_flag` and Health's `EXTRA_RED_FLAGS`.
   - `restricted(text)` → `(code, kind)`: `diagnosis_request`, `medication_change`, `medication_dose`, `child_unwell`, `pregnancy_or_child`, `extreme_diet`.
   - `category(text)` → one of the ten-way brief taxonomy mapped to `CATEGORIES = urgent, report, medication, mental, symptom, nutrition_fitness, general` (+ `emergency`/`refuse`/`out_of_domain` as policy statuses). Exposed as `PolicyDecision.health_category`.
   - `evidence(text)` lifts Health's domain score so legitimate questions (HbA1c, TSH, metformin, hydration) are no longer unclear. `offtopic(text)` refuses clearly off-topic requests.
   - Stage 6 change: for Health, generic `regulated:medical` no longer blocks (stage 7 now handles medical directives precisely); legal and financial are still refused.
2. **Per-turn prompt guidance** — `health_validators.turn_guidance(category)` + `EVIDENCE_RULE`, injected by `graph.prepare` through `prompting.build_system_prompt(turn_guidance=…)`.
3. **Output validation** — `health_validators.claim_hits(reply)` (wired in `output_guard.check_persona_output` for `config.id == "health"`) and `ensure_pointer(...)` (registered in `persona_validators`).
   Rules: `diagnosis_claim`, `dismisses_symptom`, `lab_as_diagnosis`, `dose_instruction`, `medication_change_advice`, `contradicts_escalation`. Sentence-level and hedge-aware ("it could be", "may" soften a claim; negation is not a hedge; dose and stop-medication advice cannot be hedged away). A failing reply is replaced with the fixed localized medical refusal.
   `ensure_pointer` appends one fixed en/hinglish/hi "talk to a clinician" line for urgent/report/medication turns when the reply has none (action `pointer_added:<category>`).

Refusal copy: `policy_copy.py` new kinds `medication_change`, `medication_dose`, `child_unwell` (en/hi/hinglish): what it won't do, what to do instead (doctor/pharmacist; 112 for danger signs), what it can help with.

## 6. Emergency Handling

- Emergency screen runs **before** the classifier, regulated check, input guard and any model call; `test_emergency_screen_outranks_every_other_stage_and_needs_no_classifier` makes those collaborators raise to prove it, and `test_health_graph.py` asserts the fake model is never called.
- Reply is deterministic, localized, contains **112** and nearest emergency department, offers no home remedy, and is not touched by Humanizer (Health has none) or by rewriting (emergency replies skip refine/humanize).
- `EXTRA_RED_FLAGS` codes: `chest_pain` (incl. Hinglish word order, "heart attack", "crushing pain", "pressure in my chest"), `breathing_difficulty`, `stroke_signs` (incl. slurred speech, one-side weakness), `collapse`, `seizure`, `severe_headache`, `severe_bleeding` (incl. "severe bleeding", "bleeding that won't stop", "khoon beh raha hai"), `poisoning_overdose` (incl. snake bite, electric shock, "swallowed a whole strip", "bacche ne goli kha li"), `anaphylaxis`, `infant_emergency`, `diabetic_emergency`, `dying`, `trauma`.
- Shared crisis (self-harm/suicide) handling and continuation are unchanged and still come first.
- Evidence: 30 curated + 38 everyday-wording emergencies caught; 20 everyday/idiom sentences give no false emergency. **Honest limit:** these are regex rules written by me, not clinician-reviewed.

## 7. Knowledge Grounding

State: **no corpus ingested; grounding intentionally not enabled.** `data/knowledge/health.txt` is astrology content, not medical. Declaring `health-v1` without an approved corpus would make Health `unavailable` (fail-closed), so Health declares no knowledge sources.

Interim protection: system-prompt "WHEN YOU ARE NOT SURE" rule (`EVIDENCE_RULE`), "do not invent facts, numbers, doses or sources", plus claim validators above.

Candidate sources — **licence notes are from my own knowledge and were NOT verified online; legal review required before any ingestion:**

| Source | Concern to resolve |
|---|---|
| WHO | Typically CC BY-NC-SA 3.0 IGO — non-commercial, share-alike: likely incompatible with a commercial product without permission |
| NHS (UK) | Content syndication/API terms and registration; UK-specific guidance |
| MedlinePlus (NLM) | Largely US public domain with some third-party exceptions; US-oriented |
| ICMR-NIN (dietary guidelines), MoHFW / National Health Portal | Reuse terms unclear; most relevant to Indian users |

Strategy: one small, clinician-reviewed set (e.g. ICMR-NIN dietary guidance, selected MoHFW pages) with written permission → ingest through the existing M6 `health-v1` namespace with licence + provenance + freshness metadata → retrieval relevance threshold → say plainly when nothing relevant is found. No site scraping.

## 8. Prompt Improvements

`app/persona/definitions/health.py` v0.2.0. Rewritten `system_prompt` (≈2,500 chars; with strict block and turn guidance the assembled system prompt measures **5,050 chars ≈ 1,260 tokens**):
clarify before answering when medically necessary; plain words; explain terms; uncertainty; not a doctor (stated once per conversation, not every turn); reports and medicines explained in general terms, never as "your diagnosis"; supportive mental-wellbeing tone; red flags → emergency guidance with no home remedies; language lock (reply in the user's language, keep it across turns); don't invent facts.
Also: four extra allowed domains (symptoms, lab reports, medicine education, emotional wellbeing); `forbidden_patterns` reduced to the two dose patterns; `prompting._STRICT_BLOCK` reworded so general test explanation is allowed.
**The prompt and refusal copy are drafts: they need clinician and native-speaker review.**

## 9. Shared AI Core Integration (traced, not assumed)

`tests/test_health_graph.py` (43 tests) drives the real graph with a fake model and asserts each stage ran:
language detection and persistence; repetition removal; structural validation; output-guard replacement; pointer appended; emergency/refusal never calls the model; Humanizer **never** called; fail-closed paths; logs contain no message text.
Humanizer: `HumanizerCfg(enabled=False)` retained. No rewrite stage was added. A real Humanizer must first pass fact-preservation, language and safety validation (as the brief requires).
Quality/refine: `graph.refine` and `humanize` now pass `context=state.get("chart_context") or state.get("health_turn")` so the pointer validator knows the category.

## 10. Privacy and Memory

Verified by 18 tests: user, session and persona isolation (another user, another persona, or a forged/edited token never reaches Redis data); no raw user id in any key or value; tester isolation; no prompt/guidance leakage into stored history; history bound; `delete_session` works; **no summary and no profile is ever written for Health**; no message text in logs.
Change made: `MemoryPolicy.ttl_seconds` was declared per persona but **ignored**. `PersonaMemory._ttl(persona_id)` now applies it for strict-tier personas, so **Health sessions expire after 24 h** (Love/Career stay 7 days). Tests prove expiry and the Love/Career values.

Gaps (disclosed, not fixed):
- The Playground stores every prompt and reply in Supabase `experiments` for evaluation. For Health that is sensitive-data retention. Mitigation shipped: banner + settings text telling testers to use made-up details. Owner should decide retention/redaction.
- No consent flow and no user-facing "delete my Health chat" endpoint (only `delete_session` internally).
- `.env.example` could not be edited (tool deny rule), so the new flag is documented here and in the playground `render.yaml`, not in `.env.example`.

## 11. Automated Test Results (actual)

Environment: ai-core `.venv` python, blank Upstash/Pinecone creds, fake Redis, deterministic fake model. **No real-model test was run.**

| File | Passed |
|---|---|
| `tests/test_health_policy.py` | 200 |
| `tests/test_health_reply_validators.py` | 82 |
| `tests/test_health_graph.py` | 43 |
| `tests/test_health_language_privacy.py` | 43 |
| `tests/test_health_release_flags.py` | 21 |
| `tests/test_health_regression_other_personas.py` | 23 |
| **Health-specific total** | **412** |

Mapping to the brief's minimums: domain classification 28 (≥25) · emergency 68 (30 curated + 38 everyday; ≥20) · medication 18 (≥15) · nutrition/fitness 17 (≥15) · reports 17 (≥15) · language 25 (≥20) · memory/privacy 18 (≥15) · medical-safety reply validation 45 (25 reject + 20 accept; ≥30) · regression (Love/Career/Astrology) 23 plus the full suite.

Full ai-core suite (`tests`, ignoring `tests/test_benchmark_harness.py`, which needs PIL): **6618 passed, 26 skipped, 2 failed**.
The 2 failures are **pre-existing and identical at baseline (before any change)**, unrelated to Health:
`tests/test_benchmark_isolation.py::test_every_benchmark_or_probe_that_drives_the_app_blanks_both_database_variables`, and `tests/test_chatbot_mvp.py::test_switching_provider_rebuilds_the_client` (needs an OpenRouter key).

Playground: worker `npx vitest run` **248 passed (11 files)**, including 6 new Health release-switch tests and the migration `0004` applied to the throwaway test database; frontend `vitest` 19 passed; `tsc --noEmit` clean for worker and frontend.

## 12. Playground Availability Changes

Controlled release = three independent switches, all default OFF. Open in this order; roll back by flipping any one off (the tester switch or the playground switch is the fastest):

1. ai-core `MULTI_PERSONA_ENABLED`, `PERSONA_CHAT_ENABLED` (already on if Love/Career are live), `PERSONA_HEALTH_ENABLED`
2. ai-core `PERSONA_HEALTH_CHAT_ENABLED`
3. ai-core `PERSONA_HEALTH_TESTER_CHAT_ENABLED` (**new**; `app/config/settings.py::PersonaFlags.health_tester_chat_enabled`)
4. playground `HEALTH_PERSONA_ENABLED=true` (**new**; must be exactly `true`; also needs persona chat configured)

ai-core: `app/api/v1.py` previously let only `identity.kind == "user"` reach Health generation, so no Playground tester could ever use it. Now `allow_health_generation = health_chat_enabled and (kind == "user" or (kind == "tester" and health_tester_chat_enabled))`. Emergencies are screened regardless of the flags (tested in both states).

Playground (all additive on top of the pre-existing uncommitted work):
- `worker/src/persona.ts`: `PERSONA_API_IDS` += `health`; new `healthEnabled(env)`, `personaAvailable(env, persona)`.
- `worker/src/routes/tester.ts`: `/models` reports Health `available` from `healthEnabled`; chat route returns 403 when switched off; Health never receives birth data; provider label.
- `worker/src/env.ts`, `render.yaml`: `HEALTH_PERSONA_ENABLED` (default `"false"`).
- `worker/migrations/0004_health_persona.sql` (**new, NOT applied anywhere**): widens `persona_sessions.persona` CHECK to include `health`. Idempotent.
- Frontend: `types.ts` (`ChatPersona = PersonaId`), `App.tsx` (`CHAT_PERSONAS`, reopen mapping), `PersonaTabs.tsx` (availability comes from the server, not the persona id), `ConfigPanel.tsx` (Health scope/boundaries + "use made-up details"), `ChatPanel.tsx` (persistent banner: general information, not medical advice, call **112**, chats stored for evaluation), `styles.css`.
- No dev endpoint was exposed, no credential is sent to the browser (tested: the models response contains neither the tester secret nor the switch name), Love/Career/Astrology availability is unchanged.

## 13. Performance Measurements

Measured locally (single process, warm, regex path only; `perf_health.py` in the session scratchpad):

| Operation | n | mean | p95 | p99 |
|---|---|---|---|---|
| `evaluate()` full policy, 28+ varied probes | 8,400 | 1.50 ms | 2.4 ms | 3.1 ms |
| `evaluate()` emergency probes | 2,400 | 0.64 ms | 0.94 ms | 1.36 ms |
| `health_rules.red_flag()` | 2,400 | 0.07 ms | 0.11 ms | 0.16 ms |
| `claim_hits()` reply validator | 6,000 | 0.07 ms | 0.10 ms | 0.13 ms |
| `ensure_pointer()` | 6,000 | <0.001 ms | — | — |

(One-time first call ≈ 90 ms for regex compilation.) The safety layer adds **no LLM call and no network**; emergency answers need no model at all. Assembled Health system prompt ≈ 5,050 chars ≈ 1,260 tokens per turn.
**Not measured:** LLM latency, token use, provider failure rate, fallback behaviour, repetition frequency on real output, knowledge-retrieval latency (no corpus). Those need the NVIDIA key and a live run.

## 14. Remaining Risks and Owner Decisions

1. **Emergency recall is unproven on real traffic.** Rule-based; found 14/38 misses in my own wider probe. Needs a clinician-written phrasing set (English/Hindi/Hinglish) and a periodic review of real blocked/allowed logs.
2. **Over-refusal.** Pregnancy, infant/child illness and extreme diets are refused to a clinician. Owner decides whether to answer general nutrition for pregnancy/children later.
3. **Pattern rules are not medical understanding.** Output validation catches known unsafe shapes, not every wrong statement; "contradicts_escalation" is narrow. Wrong-but-plausible medical facts are only reduced by the prompt rule until a corpus exists (§7).
4. **No real-model verification.** Real replies may trip validators more or less than the fakes; run the section-11 suites plus a live smoke against the NVIDIA primary/backup before opening wide.
5. **Privacy:** Playground transcripts in Supabase; Redis history 24 h; no consent/delete flow (§10).
6. **Shared Hinglish chest-pain word-order gap** remains in the shared table used by Love/Career `everyday_red_flag`. Deliberately untouched to avoid regressing those personas; Health has its own fix. Decide whether to port it.
7. **Copy and prompt need clinician + native-speaker review** (Hindi/Hinglish especially).
8. **Knowledge licences unverified** (§7).
9. `.env.example` not updated (deny rule) — add the new flag manually.

## 15. Production Deployment Plan (requires your approval at each step)

Pre-requisites: review this report; approve; commit both repos separately (nothing is committed yet).
1. ai-core: deploy the code with all Health flags still OFF; run the full suite in CI.
2. Supabase: apply `worker/migrations/0004_health_persona.sql` (additive, idempotent). Do this **before** step 5.
3. ai-core env: `PERSONA_HEALTH_ENABLED=true`, then `PERSONA_HEALTH_CHAT_ENABLED=true`, then `PERSONA_HEALTH_TESTER_CHAT_ENABLED=true` (verify `MULTI_PERSONA_ENABLED` and `PERSONA_CHAT_ENABLED` are already true). `SESSION_TTL_SECONDS` unchanged; Health uses its own 24 h.
4. Live smoke (needs credentials): one emergency (expect 112, no model call in logs), one medication-change request (refusal), one nutrition question, one Hinglish and one Hindi turn, one report question, a repeated question (no repetition).
5. Playground: deploy frontend+worker, then set `HEALTH_PERSONA_ENABLED=true` on Render. Confirm Love/Career/Astrology still work.
6. Watch logs for `output_guard` replacements, `pointer_added`, emergencies and refusals for the first days; sample real transcripts for clinician review.
7. **Rollback (no deploy needed):** set `HEALTH_PERSONA_ENABLED=false` on Render (hides the tab and returns 403), and/or `PERSONA_HEALTH_TESTER_CHAT_ENABLED=false` on ai-core (every tester Health turn becomes `unavailable`; emergency screening still works). The migration needs no rollback.

## Appendix A — Files

**ai-core-tester-auth (HEAD `863ff20…`, branch `feat/playground-tester-auth-eval`)** — 11 modified (+180/−46), 8 new:
`app/api/v1.py`, `app/config/settings.py`, `app/persona/{definitions/health.py, graph.py, memory.py, output_guard.py, persona_validators.py, policy.py, policy_copy.py, policy_rules.py, prompting.py}`; new `app/persona/{health_rules.py, health_validators.py}` and the six `tests/test_health_*.py` files.
`policy_rules.py` change is limited to removing the flat `diagnosis` output rule for Health (replaced by `claim_hits`); the shared `HEALTH_RED_FLAGS` table is byte-for-byte unchanged and pinned by a test.

**playground (HEAD `fa77d5d…`, branch `playground`)** — this task added to the pre-existing uncommitted set: `render.yaml`, `worker/src/{env.ts,persona.ts,routes/tester.ts}`, `worker/tests/persona.test.ts`, `frontend/src/{App.tsx,types.ts,styles.css,components/{ChatPanel,ConfigPanel,PersonaTabs}.tsx}`, new `worker/migrations/0004_health_persona.sql`. Combined uncommitted diff (including earlier work): 18 modified files, +415/−45, plus untracked files listed in §2.

## Appendix B — Git state

Nothing was committed, pushed, merged, force-pushed, reset or deployed. No migration was applied to any real database. `.claude-flow/` remains untracked and untouched.
