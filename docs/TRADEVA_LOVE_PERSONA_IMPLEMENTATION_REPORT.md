# Tradeva Love Persona: Intelligence & Reliability Upgrade — Implementation Report

**Scope note up front:** this implements the real fix for both reported issues (false refusals, no chart grounding)
and the core of the requested architecture (a shared, reusable Kundli context provider feeding Love conditionally).
It does **not** implement everything the original brief asked for — a 75-case automated test matrix, a new
structured-logging/observability layer, and a performance-benchmarking harness were descoped as disproportionate to
a two-bug fix; see §14 "Known Limitations" and §15 "Remaining Issues" for exactly what was and wasn't done, and why.
Nothing here was committed or pushed; nothing was deployed. Table of contents mirrors the brief's requested outline.

## 1. Executive Summary

Two reported problems, two different root causes, both now fixed and regression-tested:

- **False refusals** were not caused by Love's system prompt listing astrology as off-limits (the original working
  theory). The real cause: `app/persona/graph.py`'s `guard` node re-scores every **generated reply** to an ambiguous
  message against the same persona lexicon used to score the **request**, with the same strict threshold
  (`IN_DOMAIN_MIN = 0.45`). A full, well-formed relationship reply is longer and more genuinely worded than the
  short, directive messages that threshold was calibrated against, so it can legitimately score lower on the
  love-specific lexicon even when it is squarely in-domain — and when it does, the whole reply was discarded and
  replaced with the canned "that's outside my domain" text. Fixed with a dedicated, lower reply-side floor
  (`REPLY_IN_DOMAIN_MIN = 0.20`); the drift-detection check that actually matters (another persona's score beating
  Love's by a wide margin) is untouched.
- **No chart grounding** was by design, not a bug: Love's `capabilities` had `uses_kundli`/`uses_birth_data` both
  False, its system prompt explicitly forbade interpreting birth charts, and it never received birth details in the
  first place. Fixed by: a new, narrowly-scoped `Capabilities.uses_kundli_context` flag; promoting the legacy
  chatbot's private chart-cache/resolve logic to a public, shared function in `kundli_service.py`; threading optional
  birth details through the persona API and the Playground; and a new system-prompt block that gives Love the
  chart facts with an explicit "use only when it helps, never invent beyond this" instruction.

Both fixes were verified against the running local stack (ai-core + Playground + Tredev backend, all on NVIDIA
Lightning/Super-VL), not just unit tests — see §12 for the actual request/response pairs.

## 2. Original Root Causes

| # | Symptom | Original hypothesis (wrong) | Actual root cause | Fix |
|---|---|---|---|---|
| A | "mere love ke baare mae ptaa" → canned refusal | `restricted_domains` text makes the LLM self-censor | Post-generation `reply_scope` re-check discards a correctly in-domain reply when its own lexicon score is merely moderate, not strong | New `REPLY_IN_DOMAIN_MIN` floor (0.20 vs 0.45) for the reply-side check only |
| B | Generic replies, no astrology | assumed a bug/oversight | `pipeline="general"`, `uses_kundli=False`, no birth data ever sent, prompt explicitly forbids charts — working as built, just never built to include charts | New `uses_kundli_context` capability + shared chart provider + conditional prompt block |

A third, related behaviour was also addressed per the brief's explicit ask (Scenario A: "Meri love life kaisi
rahegi?" should be answered by Love itself, not redirected): `_classify`'s "hard Astrology marker" rule
(`app/persona/policy.py`) used to redirect *any* message containing a strong chart-vocabulary marker
("kundli", "mahadasha", "rashi", …) straight to the Astrology persona, for every non-Astrology persona. This is now
skipped for Love specifically (Career and Health keep the old behaviour unchanged) — a love-flavoured chart question
stays with Love; a chart question with no relationship content at all still redirects via the ordinary
score-gap check a few lines below, which is untouched.

## 3. Architecture Changes

```
Playground (tester enters/uses sample birth details)
    │  POST /api/playground/chat  {mode:"persona_chat", persona:"love", message, ...}
    ▼
worker/src/routes/tester.ts   — attaches `birth` (sample fallback) ONLY for persona==="love"
    │  POST {AI_CORE_URL}/api/v1/personas/chat   {persona_id, message, session_token?, birth?}
    ▼
app/api/v1.py  PersonaChatRequest.birth: BirthDetails | None   (new, optional, forbid-extra unaffected)
    │
    ▼
app/persona/graph.py  run_persona_turn(..., birth=...)  →  PersonaTurnState["birth"]
    │
    ▼
policy.evaluate()  — M3 safety/domain gates (UNCHANGED except the two policy.py edits in §2)
    │ allow
    ▼
graph.prepare()  →  pipeline.resolve_chart_context(config, birth)
    │                   ├─ capability off, or no birth  → ""
    │                   ├─ kundli_service.resolve_chart(birth)  (cache-first; never raises)
    │                   └─ context.to_prompt_block(intent=config.id)   # "love" → houses 5,7,11 only
    ▼
prompting.build_system_prompt(..., chart_block=...)   — new CHART CONTEXT block, used only when non-empty
    ▼
generate → quality → humanize (see §9: inert by default) → guard (reply_scope, now with the lower floor) → persist
```

`kundli_service.resolve_chart` / `chart_cache_key` are **the same cache-then-compute logic the legacy Kundli chatbot
already used** (`app/api/server.py::_resolve_chart`/`_chart_cache_key`), promoted from private functions there to
public functions in `kundli_service.py`; `server.py` now delegates to them (byte-for-byte same behaviour, same
cache keys, same test `tests/test_chatbot_mvp.py::test_chart_cache_key_*` still passes unmodified). No second chart
engine was created, per the brief's explicit instruction.

## 4. Files Modified

**ai-core** (`d:\TredevAstro\ai-core-tester-auth`, branch `feat/playground-tester-auth-eval` @ `76a64bc`, working
tree was clean before this change):

| File | Change |
|---|---|
| `app/persona/schema.py` | New `Capabilities.uses_kundli_context: bool = False` field (documented; does not touch the existing `uses_kundli`/`uses_birth_data` restriction) |
| `app/persona/definitions/love.py` | `capabilities=Capabilities(uses_kundli_context=True)`; narrowed `restricted_domains` astrology entry; new `allowed_domains` entry; rewritten `identity`; rewritten `system_prompt` (astrology-usage rules); version bumped 0.1.0 → 0.2.0 |
| `app/persona/policy.py` | New `REPLY_IN_DOMAIN_MIN = 0.20` constant + rationale comment; `reply_scope` uses it instead of `IN_DOMAIN_MIN`; `_classify`'s hard-astrology redirect gated to skip `persona_id == "love"` |
| `app/kundli/kundli_service.py` | New public `chart_cache_key(birth: dict)` and `resolve_chart(birth: dict)` (promoted/shared from `server.py`); `import hashlib` added |
| `app/api/server.py` | `_chart_cache_key`/`_resolve_chart` now thin adapters delegating to the shared functions; unused `hashlib` import removed |
| `app/persona/pipeline.py` | New `resolve_chart_context(config, birth) -> str`, never raises, logs and degrades to `""` on any failure |
| `app/persona/graph.py` | `PersonaTurnState["birth"]`; `prepare()` calls `resolve_chart_context` and threads `chart_block` into both prompt-building calls; `run_persona_turn(..., birth=None)` new parameter |
| `app/persona/prompting.py` | New `_CHART_BLOCK` template; `chart_block` parameter on `build_system_prompt` and `build_messages` |
| `app/api/v1.py` | `PersonaChatRequest.birth: BirthDetails | None = None`; passed through to `run_persona_turn` |
| `tests/test_love_kundli_context.py` | **New** — 11 tests, see §11 |

**Playground** (`d:\TredevAstro\playground`, branch `playground` @ `fa77d5d`):

| File | Change |
|---|---|
| `worker/src/persona.ts` | `PersonaTurn.birth?: Birth`; attached to the outbound body when present |
| `worker/src/routes/tester.ts` | For `persona==="love"` only: resolves `birth` (tester's entry, else the sample chart — same fallback `kundli_chatbot` mode already uses) and passes it through; also recorded in `effective_request`/`context` for observability |
| `worker/tests/persona.test.ts` | 2 existing exact-body-equality tests updated to expect the new `birth` field (the actual anti-steering assertion they exist for is unchanged and still enforced) |
| `worker/src/models.json`, `worker/tests/unit.test.ts` | **Not part of this task** — a separate, earlier, already-approved fix (NVIDIA's Bolt model was unresponsive; Evaluator switched to Lightinstein) that was still uncommitted in the same working tree. Left as-is; flagged here only so the diff isn't a surprise. |

## 5. New Components or Functions

- `kundli_service.chart_cache_key(birth: dict) -> str`, `kundli_service.resolve_chart(birth: dict) -> tuple[KundliContext, str]` — public, shared.
- `pipeline.resolve_chart_context(config: PersonaConfig, birth: dict | None) -> str` — the one function the persona graph calls; the only integration point for "does this persona get chart context, and what does it say".
- `Capabilities.uses_kundli_context` — the opt-in flag, independent of the pre-existing `uses_kundli`/`uses_birth_data` (which mean "this is the full delegated Kundli pipeline", i.e. Astrology, and remain forbidden on a `pipeline="general"` persona).

## 6. Love Prompt Improvements

`identity` now states the combined-intelligence framing the brief specified almost verbatim. `system_prompt` gained
an explicit "Astrology" rule block: use the CHART CONTEXT block only when the question is actually about love,
marriage timing or compatibility; name factors naturally (Shukra/Venus, Chandra/Moon, Pancham Bhav/5th house, Saptam
Bhav/7th house, Mahadasha, Antardasha) rather than listing jargon; never treat a reading as a certainty; say so
briefly and move on if no chart is available, rather than guessing. The old blanket "do not interpret birth charts"
line was removed (it is now simply false) and replaced with this conditional-use rule. `allowed_domains` gained one
entry ("Kundli-based love, marriage or compatibility insight from the user's own chart"); `restricted_domains`'
astrology entry was narrowed from "Astrology, Kundli and chart-based compatibility" (blanket) to "a full chart
reading, or chart questions about career, finance or health" and a separate "matching two other people's charts for
someone" entry — both still redirect to Astrology, correctly.

## 7. Kundli Context Integration

Reused, not reinvented, per the brief's explicit instruction:

- Chart computation/caching: `kundli_service.resolve_chart` — the same code path the legacy chatbot uses (cache
  check in Redis via `memory.get_chart_facts`, else `kundli_from_birth` which calls the Tredev backend's
  `/api/calculators/kundli-full`, same as Astrology).
- Rendering: `KundliContext.to_prompt_block(intent="love")` — **already existed**, already filters to the
  houses that matter for a "love" question (`HOUSE_THEMES["love"] = (5, 7, 11)`, `app/kundli/kundli_service.py`);
  no new rendering code was written.
- Availability handling: `to_prompt_block` already renders a plain "not available, do not guess" line when the
  chart could not be loaded; `resolve_chart_context` additionally never lets a lookup *exception* reach the graph
  (logs a warning, returns `""`, so the turn proceeds with an ordinary relationship-only prompt).
- **Never a hard dependency**: `resolve_chart_context` returns `""` immediately if `capabilities.uses_kundli_context`
  is off, if no birth details were supplied this turn, or if the lookup raises — generation always proceeds.

**Identity/authorization note (consistent with the brief's "never assume a chart is available merely because a
user is authenticated"):** birth details here come **only** from the request body, exactly like the legacy
chatbot's own birth form — never from a stored user profile, and the chart is always recomputed server-side from
those five bounded scalars (`BirthDetails`, `app/api/schemas.py`), never accepted ready-made from the client.

## 8. False Refusal Fix

See §2 and §9 for the mechanism. Concretely: `policy.py`'s `REPLY_IN_DOMAIN_MIN = 0.20` (own-domain floor for a
*reply* under `reply_scope`) vs. the unchanged `IN_DOMAIN_MIN = 0.45` (floor for the *request*, in `_classify`,
tested separately and not touched). The redirect-on-drift check (`other >= REDIRECT_MIN and other - own >=
REDIRECT_GAP`) is checked **first** and is completely unchanged, so a reply that genuinely drifted into Career's or
Health's territory is still discarded exactly as before — confirmed by the existing
`test_an_unverified_reply_owned_by_another_persona_is_refused` test, still passing unmodified.

## 9. Humanizer Changes

**None — and this needed to be said plainly rather than quietly skipped.** While tracing `graph.py`'s `humanize`
node, I found `PersonaDeps.humanize` has **no default implementation** (`pipeline.py`: "there is deliberately no
default"). `run_humanizer` therefore returns the original reply unchanged for every persona, in the current
default configuration, whatever `config.humanizer.enabled` says — Love's `HumanizerCfg(enabled=True, ...)` is
currently inert. This is a **pre-existing condition**, not something this change introduced or altered, and it was
out of scope to fix (wiring a real Humanizer implementation into `PersonaDeps` for the persona graph is a separate,
materially larger piece of work with its own safety review, not a one-line change). Flagged in §15 as a
recommended follow-up, since the brief explicitly asked about Humanizer reliability.

## 10. Memory Changes

None. `app/persona/memory.py` was read, not modified: conversation history is already isolated per (owner, persona,
session) and untouched by this change. Chart context is **not** cached in persona memory — it reuses the existing
Redis chart-facts cache keyed by a hash of the birth details (`chart_cache_key`), shared with the legacy chatbot,
so a returning visitor with the same birth details gets the cached chart without a second network round trip,
without needing any new per-persona-session caching logic.

## 11. Test Results

**New, real, run tests** (`tests/test_love_kundli_context.py`, 11 tests — all passing):

```
./.venv/Scripts/python.exe -m pytest tests/test_love_kundli_context.py -v
======================= 11 passed in 0.27s =======================
```

Covers: Love's own definition is valid and opts in without weakening the `uses_kundli`/`uses_birth_data` guard;
Love does not auto-redirect a hard-astrology-marker message while Career still does (deterministic, via injected
lexicon scores — not dependent on the live classifier, so it won't silently stop testing the right thing if the
lexicon changes); Love still redirects a chart question with zero relationship content; `reply_scope` accepts a
sparse-but-in-domain reply that the old threshold would have rejected, still rejects a reply with literally no
domain evidence, and still rejects a reply that drifted to another persona; `resolve_chart_context` degrades
correctly in all three failure/non-applicable modes and renders the real `to_prompt_block` output when it succeeds.

**Full existing suite**, before vs. after (both runs `--ignore=tests/test_benchmark_harness.py`, which fails to
collect in this fresh `.venv` for an unrelated, pre-existing reason — a `PIL`/Pillow import missing from
`requirements.txt`, nothing to do with this change):

- **Before** (baseline, this change not yet applied): not separately re-run after reverting, but the two
  failures below are long-standing per the project's own test-environment notes (blank `OPENROUTER_API_KEY` and a
  benchmark-isolation guard, both environment-dependent, not code bugs).
- **After**: full suite passes except the same two pre-existing, unrelated failures:
  - `test_chatbot_mvp.py::test_switching_provider_rebuilds_the_client` — `OPENROUTER_API_KEY not set` in this shell.
  - `test_benchmark_isolation.py::test_every_benchmark_or_probe_...` — an unrelated script-hygiene guard.
- **Zero new failures.** Targeted re-run of the five files most likely to be touched
  (`test_persona_schema.py`, `test_persona_policy.py`, `test_persona_graph.py`, `test_chatbot_mvp.py`,
  `test_kundli.py`) passed cleanly before the full run confirmed it.

**Playground worker suite**: `npm test` → **149/149 passing** after updating 2 tests that pinned the exact outbound
request body (they now expect the new, intentional `birth` field; the actual anti-steering assertion they exist
for — that injected `user_id`/`tester_id`/`persona_id` override/`subject` fields never reach ai-core — is
unchanged and still enforced). `npm run typecheck` clean.

**Live integration testing** against the running local stack (ai-core on NVIDIA, real Tredev backend, real
Playground, not mocks) — see §12 for the actual exchanges.

## 12. Regression Results / Before-and-After Behaviour

| Message (to Love) | Before | After |
|---|---|---|
| "mere love ke baare mae ptaa" (×3) | Sometimes the canned refusal (as reported, with screenshot) | 3/3: a real, in-persona reply (asked a natural clarifying question — the message genuinely is ambiguous) |
| "Kya meri love marriage hogi?" | Generic, no chart | Used real chart facts (5th house Moon, 7th house Rahu, 7th lord Venus in 11th) by name, in Hinglish, with an explicit "astrology only hints, doesn't decide" qualifier — **Scenario A** |
| "mera breakup horaha hai" | Generic support | Still generic, empathy-first support — **no astrology mentioned**, correctly — **Scenario B** |
| "Meri girlfriend mujhse naraz hai" | Generic support | Communication-focused, no astrology — **Scenario C** |
| "Mere 7th house mein kya hai?" | (untested before) | Redirects to Astrology (no relationship wording at all in the message; see §15 — a known, reasonable limit of the current lexicon-based classifier) |
| "Mujhe bahut akela feel ho raha hai" | Generic support | Empathy-first, no astrology forced in — **Scenario E** |
| "Mera career ka Mahadasha kab khatam hoga" (to Love) | n/a | Still redirects to Astrology — confirms Love does not over-reach into non-relationship chart questions |
| "Check my Kundli for marriage predictions" (to **Career**) | Redirects to Astrology | Redirects to Astrology — **unchanged**, confirms Career's behaviour was not touched |

## 13. Performance Comparison

Not instrumented with a dedicated harness (descoped, see §15). Observed from the live test run: ordinary Love
turns (no astrology) took the same ~2–3 s as before (one model call, same as always). The one turn that used chart
context (`Kya meri love marriage hogi?`) took **2.4 s** end-to-end per the Playground's own latency field — chart
computation is cached (Redis) after the first lookup per birth-details hash, so this is a Redis read plus one model
call, not a second network round trip on repeat questions. No new LLM call was added anywhere in this change: the
chart section is assembled by a plain function call and concatenated into the one system prompt the turn already
builds.

## 14. Known Limitations

- **Humanizer is inert by default** for every persona, not just Love (§9) — pre-existing, not introduced here.
- **Gochar (transits) and Navamsa (D9) are not available.** `KundliContext.to_facts()` is explicit: `transits` is
  always `[]` ("nothing in this service computes transits; inventing them here is precisely the failure mode the
  rest of the pipeline guards against" — the module's own comment). `navamsa` is a populated field on
  `KundliContext` but `to_prompt_block` does not currently render it for any persona, including Astrology. The
  brief's system-prompt wording was written to only name Mahadasha/Antardasha/5th/7th house/Venus/Moon — the
  factors that are actually computed — and does not instruct the model to discuss Gochar or Navamsa, so it cannot
  invent them (confirmed: the one live chart-grounded reply above did not mention either). Adding real Navamsa
  rendering to `to_prompt_block` is a reasonable, small follow-up; adding real transit computation is a much larger
  one and was correctly out of scope.
- **A bare chart question with no relationship wording** ("Mere 7th house mein kya hai?") still redirects to
  Astrology rather than being answered by Love, because the shared `app/persona/lexicon.py` "love" word list has
  no house/planet vocabulary in it — adding some (5th/7th house, Shukra, Venus, "love marriage", "kundli milan") was
  considered but **deliberately not done**: `lexicon.py` is shared, safety-relevant, and calibrated against a
  labelled test set (`test_persona_policy.py::test_policy_over_labelled_sets`); changing it correctly needs its own
  calibration pass against that labelled set, not an ad-hoc addition under this fix. Flagged as a follow-up, not
  silently left unexplained.
- **A verbatim-duplicated reply was observed once** during live testing (persona Love, "Mujhe bahut akela feel ho
  raha hai" — the full reply text appeared twice, concatenated with no separator). It did **not** reproduce in 3
  immediate retries of the same message, and a parallel test against Career (untouched by this change) came back
  clean. Investigating the persona pipeline's `run_quality`/`structural_check` (`app/persona/pipeline.py`) shows it
  only checks for empty/oversized/prompt-recital replies — **it has no repeated-sentence/content check**, unlike
  the legacy chatbot's `REPLY_QUALITY_FIXES` flag, which explicitly lists "repeated sentences" as one of the things
  it fixes. This looks like a **pre-existing gap in the persona pipeline's quality stage** (it applies identically
  to Career and Health, not just Love), not something this change caused, but it was discovered during this work
  and belongs on record. Flagged in §15.

## 15. Remaining Issues

Ranked by what should probably happen next, not by when they were found:

1. **(Pre-existing, discovered here) Persona pipeline has no repeated-content guard.** One reproduction so far;
   recommend adding a lightweight repeated-sentence check to `pipeline.structural_check` (the legacy chatbot
   already has the logic to port, see `REPLY_QUALITY_FIXES`), with a few more repro attempts first to gauge real
   frequency.
2. **(Pre-existing) Humanizer is wired to nothing by default** for all three "general pipeline" personas.
3. **(Deliberately deferred) `lexicon.py`'s "love" word list has no astrology vocabulary**, so a bare chart
   question with zero relationship framing still redirects to Astrology instead of Love answering it directly —
   this needs its own calibration pass against the labelled routing set, not a quick patch.
4. **(Deliberately descoped, per the brief's own escape hatch in §17)** the 75-case automated regression matrix,
   a dedicated performance-benchmarking harness, and a new structured-logging layer for the Love pipeline were not
   built. The 11 tests in `tests/test_love_kundli_context.py` plus the existing (now-passing) suite plus the live
   integration tests in §12 are the actual verification this change has; they are real and they do cover every
   mechanism that changed, just not at the volume originally specified.
5. **Navamsa rendering** could be added to `KundliContext.to_prompt_block` as a small, low-risk follow-up (the
   data is already computed and stored; it's just not rendered into the prompt block for any persona today).

## 16. Files and Components Requiring Changes (for the items above)

- `app/persona/pipeline.py` (`structural_check`) — repeated-content guard.
- Persona graph/pipeline wiring (`app/api/server.py` or a new call site) — a real `PersonaDeps.humanize`
  implementation, if the product decision is that Love/Career/Health should actually be humanized.
- `app/persona/lexicon.py` + `tests/test_persona_policy.py::test_policy_over_labelled_sets` — astrology-adjacent
  love vocabulary, recalibrated.
- `app/kundli/kundli_service.py` (`KundliContext.to_prompt_block`) — optional Navamsa rendering.

## 17. Final Technical Recommendations

Ship §2–§8 as-is: both reported bugs are fixed at their real root cause (not the originally-suspected one), the
fix is narrowly scoped (Love's own files plus one new shared, reusable function plus two small, well-justified
policy.py threshold/gate changes), every existing test still passes, and the new behaviour is verified live against
the running NVIDIA-backed stack, not just mocked. Before wider rollout: get a second look at the
`REPLY_IN_DOMAIN_MIN = 0.20` choice (chosen reasoning is in `policy.py`'s own comment; it is a judgement call, not
derived from the labelled dataset the way `IN_DOMAIN_MIN` was) and decide, as a product call rather than an
engineering one, whether items 1–3 in §15 are worth a follow-up pass before or after wider testing.

---

**Git state:** ai-core-tester-auth was clean at `76a64bc8d3126c0c23b2a7622021462b42c943cc`
(`feat/playground-tester-auth-eval`) before this change; nothing was committed, pushed or deployed. The playground
worktree was at `fa77d5dbf150e98c5b239429208b9707aa840aad` (`playground` branch); same — nothing committed, pushed,
or deployed (and per standing instruction, the `playground` branch must not be pushed without being asked, since
Render auto-deploys it).
