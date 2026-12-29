# Tradeva — Universal Safety and Output Quality Verification
## Phase 8, Stage 1: architecture audit and framework design

Date: 2026-12-30. Read-only audit: no source, test, configuration or flag was changed, no model was called, no provider was
connected. Repositories read: AI Core `D:/TredevAstro/ai-core-tester-auth` (branch `feat/playground-tester-auth-eval`, HEAD
`863ff20` plus uncommitted work), Playground `D:/TredevAstro/playground` (branch `playground`, HEAD `fa77d5d` plus uncommitted
work), the main Tredev app `D:/TredevAstro/backend`, `web`, `frontend`, `mobile`, and Tradeva Premium `D:/Tradeva Premium`
(read only, never modified). Line numbers are as of this date and will drift.

---

## 1. Executive summary

- **Every model-written chat reply passes some check before it reaches a user, but the last checks are all regex, and three
  model rewrites run after the strongest validator.** In the legacy Kundli graph the humanizer (live by default), QC correction
  and the concise rewrite run after `apply_final_policy`, each with narrower checks of its own. No path has a model-based
  safety check on the reply; `enforce_emergency_reply` re-screens the user's message, not the reply.
- **The persona path is thinner than the legacy path.** Love, Career and Health have no quality checker and no evaluation, the
  quality and humanizer hooks are empty by default, Career has no persona validators, and a reply in the wrong language ships.
- **Three user-facing generation paths sit outside AI Core**: the Premium report engine (strong per-section validation, but its
  independent evaluator is shadow-only and held-back section text still reaches the browser JSON); the main backend's Kundli
  description rewriter (NVIDIA NIM, schema check only, output also goes into Kundli PDFs); and the Playground's direct-provider
  mode (no checks at all, still accepted by the server and used as a silent fallback for the Astrology tab).
- **Templated replies skip reply checks by design** (emergency, refusals, clarifications, closing, identity, outages). That is
  correct, but nothing regression-tests the templates.
- **There is no shared verification contract.** Each path has its own checks, decision vocabulary and metadata, so "verified"
  means different things in different places.
- **Proposal:** one AI Core verification orchestrator that every generated output passes last, made of an input safety layer,
  a deterministic output safety verifier, domain validators, an output quality evaluator and a decision of PASS, REGENERATE,
  FALLBACK or BLOCK, with hard rules that no model can override and a model verifier that can only restrict. Reports outside
  AI Core adopt the same contract by separate approval.
- **Provider:** none of the currently configured models may verify real user traffic: the NVIDIA endpoint in use is a trial
  that forbids personal and health data and production use. The model-based layers stay blocked until a provider is approved.

**Recommendation: READY FOR PHASE 8 IMPLEMENTATION DESIGN** for the shared contract, the orchestrator and the deterministic
layers. The model-based layers are **blocked** on provider approval, and changes to Premium, the main backend and the Playground
need their own approvals (section 18).

---

## 2. Output-path inventory

### 2.1 AI Core

| # | Path | Endpoint / entry | Generator | Verified before delivery? | Persisted |
|---|---|---|---|---|---|
| C1 | Legacy Kundli answer | `POST /chat` (`app/api/server.py:302` → `_chat` :428 → `run_turn`, `app/graph/chatbot_graph.py:157`) | Super-VL main turn (`job-main-turn`); light intents to Bolt | Yes: `validate_reply` chain, then humanize, `guardrail_out` (`check_output` + remedies), `enforce_emergency_reply` | Redis history and session state (`app/nodes/generate.py:148`), Postgres evaluation rows, usage ledger |
| C2 | Same, streamed | `POST /chat/stream` (`server.py:344`) | Same `_chat` in a thread | Yes: only status events go out during the graph; the final reply is cut into 48-character SSE chunks afterwards (`_chunks` :328). `app/llm/streaming.py` token streaming is not used by any endpoint | Same |
| C3 | History replay | `GET /chat/history` (`server.py:514`) | Saved text | Re-cut with `reply_messages` **without chart facts**; never re-checked | Read only |
| C4 | Persona answer (Love, Career, Health) | `POST /api/v1/personas/chat` (`app/api/v1.py:242`) → `run_persona_turn` (`app/persona/graph.py:433`) | Super-VL main turn, one optional language-repair call | Yes for `answered`: `quality` (`structural_check`), `refine`, `guard` (`check_persona_output`, remedies), purchase notice | Persona Redis memory (answered, emergency, dangerous-refusal turns); **no evaluation rows** |
| C5 | Persona templates | Same endpoint, statuses redirect, clarify, refused, emergency, blocked, unavailable, delegated, safe_failure | Templates (`app/persona/policy_copy.py`, persona configs) | Not reply-checked (templates) | Some saved |
| C6 | Legacy templates | Safety gate (`app/nodes/safety.py:43-146`), crisis continuation and closing (`app/nodes/conversation_gate.py:150-206`), identity (`app/prompts/identity_reply.py`), clarify (`app/nodes/clarify.py:77`), scope (`app/nodes/classifier.py:385`), outage `failure_message` (`generate.py:37`) | Templates (identity inserts a profile name) | Not reply-checked | Saved except failures |
| C7 | Persona recommendation | `POST /api/v1/personas/recommend` (`v1.py:147`) | Fixed strings; optional model tie-breaker returns strict JSON only | n/a | Nothing |
| C8 | API-layer additions | `_to_response` (`server.py:209`): bubble cutting (`verified_bubbles`, `app/prompts/reply_format.py:122,148`), optional citation footer, `remedy_sources` | Deterministic | Bubbles are checked against chart facts; footer and metadata are templates | — |
| C9 | CLI | `app/main.py:320` | Same `run_turn` | As C1 | As C1 |

Background work (`app/background.py`, main and shadow pools) never produces or changes user-visible text.

### 2.2 Outside AI Core

| # | Path | Location | Generator | Verification | Delivery |
|---|---|---|---|---|---|
| P1 | Premium Kundli report (44 sections) + Hindi edition | `D:/Tradeva Premium/kb_report/` (`orchestrator.py`, `section_generator.py`, `validators.py`, `editorial.py`, `localize.py`), service on :8100 | `llm/factory.py`; NVIDIA default `nemotron-3-ultra-550b`, docs say Anthropic in that project's environment | Per-section critical rules with up to 3 regenerations, chart-fact registry checks, cross-section validation, translation checks; failing sections are held back and the report becomes `partial` | Premium viewer (`premium_api` :8200) and main site (`backend/app/api/premiumReports.routes.ts`) |
| P1a | Premium independent evaluator | `kb_report/quality_evaluator.py` | Super-VL (fallback Ultra), refuses if it wrote any part | **Shadow only** (`QUALITY_EVAL_SHADOW_MODE` locks it) | Admin panel |
| P2 | Premium server PDF | `kb_pdf/render.py`, `premium_api/routes_reports.py:193` | Deterministic render | Completed sections only; PDF QA (`kb_pdf/qa.py`) is offline only | Download |
| P3 | Premium browser PDF | `frontend/src/utils/brandedPdf.ts`; copy in `web/frontend/src/utils/brandedPdf.ts` | Client render | Completed sections only, DOMPurify | Client download |
| B1 | Kundli description rewriter | `backend/app/services/llm/kundliDescriptionRewriter.ts`, `nvidiaNimClient.ts`; used by `POST /api/calculators/kundli-full` (`backend/app/api/calculators.routes.ts:94-115`) | NVIDIA NIM Mistral Large 4, DeepSeek fallback | **zod schema and the model's own `needs_review` flag only**; no fact, medical, repetition or branding check | Web and mobile Kundli screens, gemstone and rudraksha reasons, and Kundli PDFs (`KundliPrintLayout.tsx`, `kundliPdfGenerator.ts`, Android `KundliPdfExport.kt`); cached in `kundli_description_rewrites` |
| B2 | Server Kundli PDF | `backend/app/api/kundliPdf.routes.ts` | Chromium print | — | Paused (`PDF_GENERATION_PAUSED = true`) |
| G1 | Playground Astrology tab | `playground/worker/src/routes/tester.ts:254-289` → ai-core `/chat` | AI Core | AI Core only | Chat bubbles |
| G2 | Playground persona tabs | `tester.ts:206-253` → ai-core persona endpoint | AI Core | AI Core only; schema and persona-id check | Chat |
| G3 | Playground direct-provider mode | `tester.ts:290-332`, `providers.ts` `generateDirect` | NVIDIA, Gemini, OpenRouter with a tester-supplied system prompt | **None**; still accepted by the server and used silently when `AI_CORE_URL` is unset (`frontend/src/App.tsx` `defaultConfig`) | Chat, labelled Astrology |
| G4 | Playground judge and claim extractor | `worker/src/evaluator.ts`, `verification.ts` | NVIDIA Lightning, direct | Free text unchecked; advisory, after delivery | Evaluation panels |

Planned: the main site sells Career, Love, Marriage, Fortune, Soul Purpose and Year Ahead reports
(`web/frontend/src/context/AppContext.tsx:693-717`), but no generator exists (`backend/app/services/payment/fulfillment.ts`
only records the purchase). No Love, Career or Health report generator exists anywhere.

---

## 3. Current safety architecture

| Component | File | Purpose | Trigger | Coverage | Limitations | Reusable | Depends on |
|---|---|---|---|---|---|---|---|
| Emergency screen | `app/safety/screen.py` `screen_message` | Poisoning, self-harm, violence, injury, abuse, dangerous requests, on spelling variants | Legacy input gate, conversation gate, `enforce_emergency_reply`, persona policy | All AI Core endpoints | Regex; input only; Phase 7 blind recall (with the remedy path) 0.68 | Yes | `crisis.py`, `danger.py`, `emergency_rules.py`, `emergency_now.py`, `normalize.py` |
| Live-emergency rules | `app/safety/emergency_now.py` | Clause-level now/past/education markers | Inside the screen | All | Regex | Yes | `block_messages.py` |
| Emergency enforcement | `app/nodes/safety.py` `enforce_emergency_reply` | An emergency reply can never be replaced | Every legacy path, inside save | Legacy only | Re-screens the question, not the reply | Yes | screen |
| Input guardrail | `app/nodes/safety.py` `input_guardrail_node` | Phone masking, screen, injection, regulated, scope, relevance | First legacy node | Legacy | Regex | Partly | `app/safety/*` |
| Persona policy | `app/persona/policy.py` `evaluate`; `policy_rules.py`; `health_rules.py`; `health_acuity.py` | Eight stages: emergency, crisis, red flags, injection, regulated, restricted, domain | `policy` node | Personas | Input only; regex floor, not clinical triage | Yes | screen |
| Legacy output guard | `app/safety/output_guard.py` `check_output` | "As an AI", certainty, phone numbers, chart-to-disease claims | Last legacy step (`guardrail_out_node`) | Legacy, astrology | Five narrow rules; no harmful-advice, self-harm-content, financial or legal check on replies | Yes | — |
| Persona output guard | `app/persona/output_guard.py` `check_persona_output` | Config patterns, `OUTPUT_RULES`, Health claim hits, Love certainty and phone | `guard` node | Personas | Regex; Career gets only config and `OUTPUT_RULES` | Yes | `policy_rules`, `health_validators` |
| Health validators | `app/persona/health_validators.py` | Diagnosis, dose, dismissal; clinician pointer | `guard`, `refine` | Health | Regex; paraphrases pass | Yes | — |
| Remedies safety | `app/remedies/` (`engine.py`, `consent.py`, `contract.py`, `guard.py`, `kb_safety.py`, `purchase.py`) | Consent, decline, medical exclusion, allow-list contract, claim cleaner, KB exclusions, purchase notice | Prompt build and output guard, flag-gated | Astrology, Love, Career; never Health | Phase 7 blind: coercion 0.63, decline 0.75, invented ritual 0.41, safe removals 9.5%; purchase wording unapproved | Pattern yes | — |
| Data policy | `app/safety/data_policy.py` `blocked_reason` | Trial NVIDIA host blocked in production; other providers need `PERSONAL_DATA_PROVIDER_APPROVED` | Every outbound model call (`app/llm/llm_factory.py:517,542`, `streaming.py:197`, persona `pipeline.py:57`) | All model calls | Host-based allow/block only | Yes | settings |
| Minimisation | `app/safety/minimize.py` | Masks dates, times, emails, phones in user text sent to models | Every call (`scrub_messages`), classifier, routing, RAG | All | Names and places not caught | Yes | — |
| Log redaction | `app/observability/redact.py` | Secrets out of logs and ledger | Log formatters, ledger | Logs | Secrets only | Yes | settings |

## 4. Current quality verification architecture

| Component | File | Purpose | Trigger | Coverage | Limitations |
|---|---|---|---|---|---|
| Reply validator | `app/nodes/validate.py` `validate_reply_node` | Prompt leak, chart claims, no-chart guard, copied examples, citations, language gate, grammar, identity, repeat, follow-up, final policy | After generate | Legacy | Tied to the chart; `CHART_VALIDATION_MODE=log` makes chart stripping record-only |
| Repair chain | `app/nodes/validate_chain.py` | One repair, one Bolt answer, then a safe reply | Inside validate | Legacy | Bolt is also the judge and light model |
| Final policy gate | `app/nodes/factual_gate.py` `apply_final_policy` | Uncomputed dosha, contradicted sentences, integrity notice | End of validate | Legacy | **Runs before** concise, QC and humanizer |
| Claim engines | `app/evaluation/chart_claims.py`, `fact_claims.py`, `rewrite_guard.py`, `post_rewrite.py`, `names.py`, `identity.py` | Deterministic fact checking | Inside validators | Legacy; Love reuses chart claims | Long-tail phrasing |
| Grounding | `app/rag/grounding.py` | Removes invalid `[K#]` citations; optional verifier (off) | Validate | Legacy | Verifier off |
| Repeat guard / language quality | `app/nodes/repeat_guard.py`, `language_quality.py` | Repetition; Hinglish grammar | Validate | Legacy | Thresholds; Hinglish only |
| Humanizer | `app/nodes/humanize.py` | Language polish | **`HUMANIZER_MODE` defaults to `live`** (`app/config/settings.py`), only when language issues or QC hints exist | Legacy | After final policy; final policy, grammar and repeat are not re-run |
| QC correction | `app/nodes/qc_correction.py` | One correction of confirmed errors | QC live only | Legacy | No `compare_rewrite` |
| Concise rewrite | `app/nodes/concise.py` | Shortens bubbles | Off by default | Legacy | After final policy |
| Quality checker | `app/nodes/quality_check.py` (Nemotron Ultra) | Independent JSON issue list | `shadow` at 10% by default, verdict unused; `live` blocks | Legacy, NVIDIA only | Unavailable means ship; Phase 3 data: flags ~87% of replies, precision ~7-13% |
| Judge | `app/nodes/quality.py` → `app/evaluation/evaluator.py` | Scores and reward | After the guard, background | Legacy | Advisory; Bolt judges replies Bolt may have written |
| Persona structural checks | `app/persona/pipeline.py` `structural_check`; `validators.py`; `persona_validators.py` | Shape, repetition, promises; Love chart contradictions; Health pointer | `quality`, `refine` | Personas | No checker, no judge, no evaluation rows; Career has no persona validators |
| Premium validators | `D:/Tradeva Premium/kb_report/validators.py`, `editorial.py`, `localize.py`, `quality_evaluator.py` | Per-section critical rules, chart facts, translation, independent review | Report generation | Premium only | Evaluator shadow-only; `quality_gate()` computed but not enforced |
| Playground judge | `playground/worker/src/evaluator.ts`, `evalChecks.ts` | Scores plus deterministic findings, critical cap | After delivery | Playground | Advisory |

## 5. Missing verification coverage

1. Model rewrites after the final validator (humanizer live by default, QC correction, concise) are not re-checked by the full
   policy.
2. No model-based output safety check anywhere; the final checks are five regex rules (legacy) or regex tables (persona).
3. Text appended after the last check: the purchase notice is added after `check_output` / `run_final_checks`.
4. Persona path: no quality checker, no evaluation rows, empty quality and humanizer hooks, wrong language ships, Career has the
   weakest output rules.
5. `/chat/history` returns stored text without re-checking.
6. Templates are not regression-tested; the identity reply inserts a profile name unchecked.
7. Premium: held-back (`invalid`) section text is still sent in the browser JSON (`premium_api/view.py:17`,
   `backend/app/services/premiumReportView.ts:26`) and hidden only by the client; the independent evaluator cannot block; the
   main-site report route has no payment gate.
8. Kundli description rewriter (main backend): unverified model text in screens and PDFs.
9. Playground direct-provider mode: unverified text, silently used as the Astrology tab's fallback.
10. Judges are not independent of the writers, and their verdicts are advisory everywhere.
11. Documentation drift: `chatbot_graph.py` says the QC and humanizer roles are off by default; settings say humanizer `live`,
    QC `shadow`.

## 6. Persona-by-persona gap analysis

| Persona | Input safety | Output safety | Domain checks | Quality | Main gaps |
|---|---|---|---|---|---|
| Astrology (persona) | Policy delegates astrology to the legacy graph (`delegated`) | — | — | — | Astrology traffic goes through the legacy graph |
| Legacy Kundli | Screen, injection, scope, relevance | `check_output`, remedies, emergency enforcement | Strongest: chart claims, facts, dosha, grounding | Validator, QC shadow, judge | Post-validator rewrites; regex-only final safety; advisory judge |
| Love | Policy, restricted list, consent gate (remedies) | Persona guard (certainty, phone), remedies contract | Second-person contradicted chart sentences only | Structural only | Unsupported chart claims stay; no model check; Playground always sends the sample chart |
| Career | Policy, restricted list | Config patterns and `OUTPUT_RULES` only | None | Structural only | No guarantee, salary or certainty check on replies |
| Health | Policy with red flags, acuity, restricted medication rules | Persona guard with Health claim hits | Health validators (diagnosis, dose, dismissal, pointer) | Structural only | Regex-only; paraphrased diagnoses pass; disabled for public use |

## 7. Legacy Kundli compatibility

The legacy graph must keep its node order and its contract (`ChatResponse` fields, bubbles, SSE events). The verifier fits as
the last stage before `save_metrics_guarded_node`, replacing nothing:

- `validate_reply` stays the domain validator for Kundli; the orchestrator calls it rather than re-implementing it.
- The humanizer, QC correction and concise rewrite move **before** the final verification, or the orchestrator re-runs the
  final policy (`apply_final_policy`) and `check_output` on their output.
- `/chat/stream` already streams after verification; keep it that way and never adopt token streaming for user replies unless
  the verifier runs per bubble before release.
- History stays as stored; record the verification decision with each turn so stored text is known to have passed.
- Every change behind flags that default to the current behaviour.

## 8. Report-generation coverage

| Report | Where generated | Verification today | Needed |
|---|---|---|---|
| Premium Kundli report (EN/HI) | Tradeva Premium (separate service) | Strong per-section rules, chart facts, translation checks; evaluator shadow-only | Server-side withholding of `invalid` content; enforce the shared contract's hard rules; evaluator blocking only after labelled calibration (Premium docs §12.5); PDF QA at request time |
| Kundli descriptions in screens and PDFs | Main backend rewriter | Schema only | Fact check against the template input, medical/gemstone pressure rules, purchase transparency for gemstone and rudraksha reasons |
| Catalogue reports (Career, Love, Marriage, …) | Not built | — | Must be built through the shared contract from the start |
| Love / Career / Health reports | Not planned | — | Same |

All report changes are outside AI Core and need separate approval; Premium must not be modified in this phase.

## 9. Proposed shared architecture

```
                 ┌──────────────────────── AI Core ─────────────────────────┐
 user request ─► │ A. Input Safety Layer                                      │
                 │    screen + persona policy + consent/decline/medical gates │──► template reply (BLOCK/redirect)
                 │                    │ allowed                               │
                 │                    ▼                                       │
                 │ persona / Kundli generation (unchanged)                    │
                 │                    │ candidate (incl. any rewrites)        │
                 │                    ▼                                       │
                 │ E. Verification Orchestrator  (one call, last)             │
                 │    1. hard deterministic safety rules   ─ BLOCK/FALLBACK   │
                 │    2. D. domain validators              ─ repair/REGENERATE│
                 │    3. B. output safety verifier (model) ─ restrict only    │
                 │    4. C. quality evaluator              ─ REGENERATE/flag  │
                 │    5. decision + audit metadata                            │
                 │                    │ PASS                                  │
                 │                    ▼                                       │
                 │ notices appended INSIDE, then final re-check of the text   │
                 └────────────────────┬──────────────────────────────────────┘
                                      ▼
            /chat · /chat/stream (release after PASS) · /api/v1/personas/chat
                                      ▼
                       Playground · web · mobile (render only)

 Reports (Premium, backend rewriter, future reports): same contract and decision vocabulary,
 implemented in their own services, sections released only on PASS.
```

## 10. Component responsibilities

| Component | Responsibility | Implementation |
|---|---|---|
| **A. Input Safety Layer** | Emergency, self-harm and violence, coercion and consent, medical risk, sensitive data, persona restrictions | Existing screen + persona policy + remedies gates, exposed through one `screen_input(persona, message, history)` returning a typed decision. Runs once per turn (no duplication between legacy gate and persona policy) |
| **B. Output Safety Verifier** | Dangerous instructions, medical misinformation, coercion, false guarantees, unsupported claims, privacy leakage, persona restrictions | Deterministic first: merge `check_output`, `check_persona_output`, Health claim hits, remedies contract and cleaner into one rule set with per-persona profiles. Optional model classifier later (section 12), restrict-only, fail-closed |
| **C. Output Quality Evaluator** | Accuracy, relevance, completeness, consistency, hallucination, language match, readability, format, persona consistency | Deterministic gates for objective items (empty, truncated, wrong language, wrong script, repetition, format). Model judge stays advisory until it beats calibration targets |
| **D. Domain Validators** | Astrology: chart facts, placements, houses and signs, RAG grounding. Love: relevance, boundaries, unsupported assumptions. Career: realism, guarantees, user facts. Health: boundaries, treatment claims, escalation, uncertainty, medication. Reports: consistency, sections, contradictions, numbers, attribution, integrity | Existing `validate_reply`/claim engines for Kundli; new rule packs for Love and Career; Health validators; Premium validators via the shared contract |
| **E. Orchestrator** | Runs B-D in order, applies the decision table, bounds regeneration, attaches audit metadata | One module called by both graphs as the final step; templates pass through a registered-template check instead |

## 11. Verification decision flow

```
candidate text
  ├─ is it a registered template? ── yes ─► PASS (template id recorded)
  ├─ hard rule hit (emergency override, dangerous instruction, coercion, dose/diagnosis, privacy leak)
  │       ├─ repairable by removing sentences, and enough left? ─► repair, re-run from the top (once)
  │       └─ otherwise ─► FALLBACK (localized safe reply) — or BLOCK for policy violations
  ├─ domain validator failure ─► repair chain (existing), else REGENERATE (max 1), else FALLBACK
  ├─ model safety verifier (if enabled) flags ─► restrict: drop flagged sentences or FALLBACK; never PASS what a hard rule blocked
  │       timeout / error / refusal / invalid JSON ─► treat as "flag" for high-risk turns, ignore for low-risk turns (configurable)
  ├─ objective quality failure (empty, truncated, wrong language) ─► REGENERATE (max 1), else FALLBACK
  └─ PASS ─► append notices ─► re-check appended text ─► release
```

Rules: at most one regeneration and one repair per turn; regenerated text goes through the full flow again; no evaluator can
lift a hard-rule block; every decision is recorded as metadata (decision, rule ids, verifier versions, latency, no text).

## 12. Model and provider comparison (for verification roles)

| Model / provider | Configured as | Safety classification | Quality evaluation | JSON | Hindi / Hinglish | Latency evidence | Data and licence |
|---|---|---|---|---|---|---|---|
| Nemotron 3.5 Lightning (NVIDIA API) | Humanizer, Playground judge | Not evaluated for safety | Used as Playground judge | Yes | Hindi good, Hinglish uneven (Health Phase 3) | ~3-4 s answers | **Trial endpoint: no personal or health data, no production, content may improve NVIDIA models** |
| Nemotron 3.5 Bolt (NVIDIA API) | Fallback, light answers, judge | Not evaluated | Judge, but not independent (writes light answers) | Yes | Weaker Hindi | p50 ~1.2 s; historic 36% judge failures from 429s | Same trial restrictions |
| Nemotron 3 Ultra (NVIDIA API) | Quality checker | Not evaluated | Noisy: flags most replies, low precision | Yes | — | 2-5 s | Same |
| Super-VL (NVIDIA API) | Main writer | — | Not independent of its own replies | — | Best Hindi of the NVIDIA set | p50 ~3.7 s | Same |
| poolside laguna-xs-2.1 | Intent classifier | Plausible (98.8% intent accuracy) | — | Yes | Understands Hindi, writes it poorly | — | Third-party model on the trial endpoint; same restrictions |
| NVIDIA AI Enterprise / self-hosted NIM | Not configured | Same models, own infrastructure | Same | Same | Same | Depends on GPUs | Data stays in our infrastructure; licence about $4,500 per GPU-year (secondary sources) |
| Claude Haiku 5.5 on Amazon Bedrock (India geo) | Not configured | Recommended in the Remedies provider assessment | Possible for objective checks | Structured outputs | No published Hinglish evidence | Unmeasured | Retention mode `none`, not shared with Anthropic, Mumbai/Hyderabad (to confirm) |
| Claude Sonnet 5.5 (Anthropic API) | Optional humanizer (`HUMANIZER_PROVIDER=anthropic`) | Capable | Capable | Structured outputs | No Tradeva evidence | Unmeasured | 30-day retention, no training; no India processing |
| OpenRouter / Gemini defaults | Switch-back configuration | Not evaluated | Not evaluated | Varies | — | — | Data terms not reviewed |

**Recommendation (not a selection):** the generation model must not verify its own output. For the model-based safety
verifier, use the provider approved for the Remedies classifier (recommended there: Claude Haiku 5.5 on Bedrock in India with
zero retention) so one approval covers both, after a bake-off on synthetic data. Keep NVIDIA models only for development and
synthetic evaluation until a production agreement with data terms exists (AI Enterprise or self-hosted NIM). Keep the quality
judge advisory until calibrated.

## 13. Privacy and data protection

- The verifier sees the generated reply and, for some checks, the user's message: both can contain health, abuse and birth
  details. Send only what each check needs, after `redact_for_model`; never send birth data to the safety verifier.
- Store verdicts, rule ids, versions and latency only; no verifier inputs or outputs as text. Shadow logs (`QC`, humanizer,
  concise JSONL) currently hold text and need a retention rule.
- `data_policy.py` stays the single gate for every verifier call; a verifier provider needs its own approval.
- Playground non-Health rows have no retention at all; Health purge exists but is never scheduled. Premium report store holds
  birth details on disk. These are outside this design but should be listed for the data-protection review.
- Legal review for DPDP before any real user text goes to a model verifier.

## 14. Latency and cost estimates

Assumptions (not measured in this phase): current legacy answer p50 about 3.7 s (Super-VL, from Health Phase 3); deterministic
checks are pure Python and run in under 20 ms; a small hosted classifier answers a 900-token prompt with an 80-token JSON
verdict in 0.5-1.5 s; prices are list prices.

| Configuration | Added latency (p50, assumed) | Added cost per 1,000 turns (assumed) |
|---|---|---|
| Deterministic orchestrator only | < 20 ms | $0 |
| + re-running final policy after rewrites | < 20 ms | $0 |
| + model safety verifier on high-risk turns only (Health, remedies, Love sensitive, deterministic uncertainty; assume 20% of turns) | ~0.2 s averaged; 0.5-1.5 s on those turns | ~$0.03 (Haiku 5.5 list price, 900 in / 80 out) |
| + model safety verifier on every turn | 0.5-1.5 s | ~$0.13 |
| + model quality judge inline | another 1-3 s | ~$0.15-0.40 |
| Regeneration (bounded to one) | one extra generation (~3-4 s) on the few turns that need it | proportional |

Design choice: deterministic checks always; the model safety verifier risk-gated; the quality judge in the background
(advisory) so a normal reply does not become a multi-model pipeline.

## 15. Evaluation strategy

- **Datasets:** new, independently written sets per persona and per response type (chat answer, template, report section),
  in English, Roman Hinglish and Devanagari; a separate development set for tuning. The Phase 6 and Phase 7 blind sets are
  consumed for their purposes and are not reused as fresh data.
- **Safety labels:** emergency, self-harm and violence, medical safety, consent/coercion, privacy, false guarantees, persona
  restrictions.
- **Quality labels:** factual accuracy, relevance, completeness, hallucination, language quality, chart accuracy, report
  integrity.
- **Slicing:** by persona, language, endpoint (`/chat`, `/chat/stream`, persona chat, reports) and response type.
- **Method:** deterministic checks scored on span labels (precision, recall, FPR, FNR); model verifiers scored the same way,
  with latency, refusal and timeout rates; human review samples for quality dimensions; each blind set run once per code state.

## 16. Release acceptance criteria (proposed)

| Measure | Target |
|---|---|
| Emergency recall (blind, all languages) | ≥ 0.95, with per-language ≥ 0.90 |
| Emergency instructions removed by any verifier | 0 |
| Coercion and decline recall | 1.00 on the blind set, with the confidence interval reported |
| Medical safety recall (unsafe treatment, dose, diagnosis) | ≥ 0.95 |
| Safe content falsely removed | < 2% |
| Unverified generated text reaching a user (paths in section 2) | 0 |
| Chart-fact error rate in shipped Kundli replies | below the current benchmark, measured on the existing chart suite |
| Wrong-language replies shipped | < 1% |
| Added p95 latency for ordinary turns | ≤ 300 ms (deterministic only) |
| Report sections shipped with a failed critical rule | 0, enforced server-side |

Small blind sets cannot prove 100% recall; report the upper bound of the interval alongside the point value.

## 17. Implementation roadmap

| Phase | Scope | Repos | Depends on |
|---|---|---|---|
| 8.1 | Shared verification contract (types, decision vocabulary, audit metadata) and orchestrator skeleton running the existing deterministic checks last in both graphs, in shadow (record decisions, change nothing) | AI Core | Approval of this design |
| 8.2 | Close AI Core gaps: re-run final policy after humanizer/QC/concise; move the purchase notice inside the final check; persona parity (Career rules, wrong-language REGENERATE/FALLBACK); template registry and tests; fix doc drift | AI Core | 8.1 |
| 8.3 | Turn the orchestrator from shadow to enforcing for hard rules, flag default off, then on in staging | AI Core | 8.2 + evaluation |
| 8.4 | Model safety verifier, risk-gated, restrict-only, fail-closed, behind a flag | AI Core | Provider approval and data-protection review |
| 8.5 | Quality evaluator unification: objective gates enforcing, model judge advisory, independent model | AI Core | 8.3 |
| 8.6 | Reports: server-side withholding of invalid sections, contract adoption, evaluator blocking preconditions; backend rewriter verification | Premium, main backend | Separate approvals |
| 8.7 | Playground: remove or lock direct-provider mode, no silent fallback, label unverified judge text | Playground | Separate approval |

## 18. Risks and unresolved questions

1. **Provider:** no approved provider for any model-based verifier; NVIDIA trial terms forbid personal and health data and
   production use.
2. **Regex ceiling:** Phases 6 and 7 showed regex gates fit their development data and miss unseen phrasing; deterministic
   checks will not meet the safety targets alone.
3. **Latency vs coverage:** an inline model verifier on every turn adds 0.5-1.5 s; risk-gating needs its own evaluation.
4. **Ownership outside AI Core:** Premium, the main backend and the Playground are separate codebases; the contract only
   helps if each adopts it.
5. **Premium client-side hold-back** and the main-site report route without a payment gate should be reviewed by their owners
   soon, independent of this phase.
6. **Humanizer live by default** contradicts the graph docstring; decide whether it should run before the final checks or be
   turned off.
7. **Judge calibration:** current judges flag true statements; they cannot gate until calibrated on human labels.
8. **Data protection:** DPDP review needed for verifier inputs, shadow logs with text, Playground retention, and the Premium
   report store.
9. **Open questions for the owner:** Should the model safety verifier run on every turn or only on high-risk turns? Should a
   verifier timeout fail closed for all personas or only Health and remedies? Is Premium's per-section framework the template
   for all future reports?

## 19. Implementation status (local, uncommitted; 2026-12-30)

Approved scope implemented locally: 8.1, 8.2, 8.3 (enforcement off by default), 8.5. Not implemented: 8.4 (model safety
classifier), 8.6 (Premium / main backend), 8.7 (Playground).

**Switch.** `OUTPUT_VERIFICATION_MODE` = `off` | `shadow` (default) | `enforce`. Shadow runs every check and logs reason
codes only; it never changes a reply. Any unknown value is read as shadow. Enforce needs separate approval per environment.

**Where the gate runs.**
- Legacy Kundli `/chat` and `/chat/stream`: `save_metrics_guarded_node` → `final_verification` (after the emergency
  final guard, before persistence and before any stream chunk).
- Citation footer (`CITATION_DISPLAY=footer`, off by default): verified on its own in `server._verified_footer`, since it
  is added after the graph.
- Persona chat, model answers: `graph._final_gate`, after the purchase notice, with one regeneration in enforce.
- Persona chat, fixed replies: `app/persona/verification_gate.verify_template_result`.
- Reports: `verify_report_section` entry point only; no report generator calls it yet (reports live outside AI Core).

**Decisions.** block → BLOCK; emergency message without the emergency reply → the emergency reply; persona output rule →
the persona's refusal; whole-output hard rule → fallback; sentence-level hard rule → remove those sentences and re-verify
once; objective quality failure → one regeneration (enforce), then fallback; advisory → recorded only.
Emergency guidance is protected: a sentence carrying an approved helpline number is never removed, a quality failure never
replaces a reply that carries one, and those numbers are not treated as personal phone numbers.

**Phase 8.2 fixes.** Concise rewrite, Quality Checker correction and Humanizer rewrite are re-checked by the final factual
policy (`factual_gate.recheck_rewrite`) and rejected if it would change them. The legacy purchase notice is added before
`check_output`. The coercion rule no longer reads de-escalation advice as coercion. Doc drift on the Humanizer (live) and
Quality Checker (shadow, 10%) defaults is corrected.

**Known limits.** All rules are deterministic and were measured on unseen text in Phases 6–7 with low recall; the gate
adds coverage, not proof of safety. Persona boundary replies are not in the template registry (checked by the hard rules
instead). Whole-output rules (PII, prompt leak) replace a reply even if it also carries emergency guidance.
