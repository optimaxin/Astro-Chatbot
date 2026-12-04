# Tradeva Phase 2 — Known Limitations

## 1. Unsupported Reference Patterns

- **A message naming no recognised topic at all is incorrectly backfilled rather than deferred**
  (confirmed, `TSW2-004` in the benchmark: "How was my education indicated?" after a relationship
  discussion gets treated as a continuation of "relationship"). `topic_memory.resolve_reference`
  cannot distinguish "a bare reference to the existing topic" from "a new topic phrased in vocabulary
  the system doesn't recognise" — both look identical to it (short, no matched keyword). The current
  design accepts this risk deliberately: the alternative (treating every topic-less short message as
  ambiguous and asking for clarification) would make the assistant ask far more often, which the
  brief explicitly weighs against ("Ask for clarification only when context is genuinely ambiguous").
  Severity is bounded — this is a wrong TOPIC selection for the prompt's domain module, not a chart
  fact error; the deterministic chart-claim validator (unchanged, Phase 1 and earlier) still prevents
  any resulting answer from stating an unsupported placement.
- **`AMB2-008`-class cases**: two non-relationship topics (e.g. career, finance) with a person-pronoun
  ("uska") resolve confidently to the most recent one rather than asking, even though it is arguably
  still unclear which the user means. The ambiguity rule only fires for a person-pronoun reaching past
  a relationship topic specifically (matching the brief's own worked Example E precisely); broadening
  it to any two-topic-plus-pronoun case was considered and rejected because it would make the
  assistant ask for clarification on ordinary continuations like "aur uska progress?" far more often
  than is useful — judged a worse trade-off than the current narrower rule.
- **Multi-part questions naming two topics in one message** ("career aur marriage dono ke baare mein
  bolo") are handled by the PRE-EXISTING `classify_unambiguous`/`life_areas` multi-part logic
  (unchanged), not by `topic_memory` — `topic_memory` only activates when the message names NO topic
  at all, so this case was out of its scope by construction and was not specifically re-tested in this
  phase.

## 2. Remaining Ambiguity

- The heuristic's "relationship topic" set (`love`, `relationship`, `marriage`) is fixed and does not
  grow from conversation content — e.g. if a user discusses a specific friend by a non-pronoun
  reference repeatedly, the module has no concept of that friend as a trackable "entity," only of the
  life-area topic. Resolving references to specific named entities (not just life-area topics) was
  out of this phase's bounded scope (the brief's examples are all topic-level, not entity-level).
- `_PERSON_PRONOUN` treats "iska"/"uska" as equally person-referring, even though both can mean "its"
  in a non-person sense in some sentences. This is a deliberate, documented simplification (erring
  toward asking a clarifying question more often when uncertain, which is the safer direction per the
  brief) rather than attempting deeper grammatical disambiguation.

## 3. Context-Window Limitations

- `topic_memory` only scans the same bounded history (`HISTORY_WINDOW`, 8 messages) the rest of the
  pipeline already uses — a topic discussed further back than that window is invisible to it, exactly
  as it is invisible to every other part of the pipeline. Not changed or widened in this phase (the
  brief's constraint: "no unbounded conversation-history injection").
- The omitted-`session_id` same-user collision (`ChatRequest.resolved_session_id()`) was re-verified
  as present and unchanged — see `PHASE2_PRE_IMPLEMENTATION_AUDIT.md` §4. It was deliberately NOT
  changed, because doing so would alter an existing, documented API contract for any caller relying on
  it (a potential breaking change the brief explicitly says to stop and seek approval for rather than
  make unilaterally). **This remains open for an explicit product/API decision**: whether the
  "coherent per-user conversation by default" behaviour should be replaced with, e.g., a server-
  generated session id per connection. Not fixed in Phase 2.

## 4. Repetition-Detection Limitations

- The widened window is bounded at `RECENT_TURNS=3` — a repeat of an explanation from 4+ turns back
  is still invisible to `repeat_guard`, exactly as a single-turn window left everything beyond turn 1
  invisible before. 3 was chosen to match the brief's own worked examples (3-turn conversations) and
  to bound the cost of the regeneration path (which still makes at most one extra model call,
  unchanged); a larger window was not adopted without evidence it is needed.
- `repeats_recent` still only detects a reply that is MOSTLY one specific earlier turn (same
  thresholds as before: ≥50% verbatim content sentences or ≥90% word overlap against one single prior
  turn). A reply that stitches together small pieces of several different earlier turns (none of them
  individually crossing the threshold) is not caught by this mechanism — this is unchanged from before
  Phase 2 and was not a requirement this phase's examples called for.

## 5. Session-Security Concerns Not Resolved in This Phase

- `AUTH_MODE=off`'s unprefixed Redis key (confirmed, re-verified) remains exactly as before, by
  deliberate choice — see `PHASE2_PRE_IMPLEMENTATION_AUDIT.md` §4 and
  `PHASE2_IMPLEMENTATION_REPORT.md` §3 for the full reasoning (an existing test pins this as an
  intentional rollback contract; changing it risks breaking an actual emergency rollback). The
  mitigation implemented (`warn_if_legacy_auth_mode`) is operational (a loud startup warning), not a
  code-level closure of the gap. **This mode must never be enabled in a production deployment serving
  real, multiple users** — if a future phase needs to change this, it is a deliberate product/ops
  decision, not a bug fix, and should be scoped and approved as such.
- No change was made to how `session_id` is generated by any client (out of this phase's scope: a
  frontend/API contract change would need separate authorization, per the brief).

## 6. Features Deferred Because of Architectural Constraints

- Entity-level reference tracking (see §2) — would likely need either a small persisted "recently
  mentioned entities" structure or a model call to extract entities, both of which raise questions
  (new state field justification, or a new mandatory LLM call) outside this phase's constraints.
- A topic-switch clarifying question that NAMES the candidate topics (e.g. "Aap shaadi ke baare mein
  puch rahe hain ya career ke?") rather than the existing generic "marriage, career, money, health, or
  something else?" — would improve the ambiguous-case user experience but requires either a new
  templated message variant or passing candidates through to `app.safety.notices.clarification()`;
  judged a nice-to-have, not blocking, and deferred to keep this phase's footprint minimal.

## 7. Behaviour Requiring Future Live or Human Evaluation

- **The single most important open question**: does `topic_memory.resolve_reference`'s heuristic
  actually improve real conversations, or does its one known failure mode (§1) and its narrower edge
  cases (§1, §2) show up often enough in real traffic to outweigh the benefit? This phase's testing is
  exhaustive at the level of deterministic logic (2,209 passing pytest tests + 80 benchmark cases) but
  entirely offline — no live or human-rated evaluation of real conversational outcomes was performed,
  consistent with the brief's no-external-API-call constraint, and consistent with the Phase 0
  baseline's finding that no prior change in this project has had a completed human evaluation either.
- Whether removing the `_FOLLOW_UP`/`classify_unambiguous` LLM-call reduction (a structural, not
  measured, latency/cost improvement — see `PHASE2_IMPLEMENTATION_REPORT.md` §12) is actually
  noticeable in production traffic volume and cost — not measured in this phase.
- Whether the identity carve-out (`identity_name_note`) changes user trust/comfort in practice (e.g.,
  some users may not want to be addressed by name at all) — a product/UX question outside this
  phase's technical scope.
