# Tradeva Phase 5 — Known Limitations

## 1. Carried Forward, Unresolved, Unchanged This Phase

- **Entity-level reference tracking** (`PHASE2_LIMITATIONS.md` §2) — still out of scope.
- **`AUTH_MODE=off`'s unprefixed Redis key** (the legacy rollback contract) — still unchanged by
  design, re-confirmed by `test_ses5_013`.
- **Multi-part questions naming two topics in one message** — still handled by the pre-existing
  `classify_unambiguous`/`life_areas` logic, untouched.
- **The omitted-`session_id` same-user collision** — investigated fresh this phase (not merely
  re-asserted from Phase 2), confirmed STILL PRESENT and NOT fixed, for the reasons in
  `PHASE5_SESSION_ISOLATION_IMPLEMENTATION.md`. Not reachable through the real, shipped frontend
  (traced and confirmed this phase), but present for any hypothetical caller that omits `session_id`
  across more than one conversation of the same identity. A specific, approvable contract change
  (`AUTH_REQUIRE_SESSION_ID`, opt-in) is proposed, not applied.

## 2. New, Phase-5-Specific Limitations (disclosed, not hidden)

- **`_has_unrecognised_subject`'s stopword list is closed and Latin-script-only.** A genuinely bare
  reference phrased with a filler word outside the derived list (see
  `PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md` §1 for its exact derivation and scope) would be
  (incorrectly) treated as naming its own subject and deferred, rather than backfilled — the SAFE
  direction to err in (defer to the normal classifier, never silently backfill the wrong topic), but
  still a limitation: no real-world phrasing outside the existing 55-case test corpus has been
  verified either way.
- **Devanagari-script questions are entirely exempted** from the TSW2-004 fix — an unrecognised-subject
  question in Hindi script still backfills exactly as before Phase 5 (the pre-existing, Phase-2-era
  behaviour). No Devanagari equivalent of TSW2-004 exists in the test corpus to verify a fix against,
  and an untested Hindi-script stopword list was judged a worse risk than leaving this gap narrow and
  explicit. **This means TSW2-004-class errors can still occur in Hindi-script conversations.**
- **The widened AMB2-008 pronoun rule has not been checked against every possible 3+-candidate
  combination beyond `TOP5-007`'s one constructed example.** `MAX_CANDIDATES=3` bounds this, but the
  interaction of 3 distinct non-relationship topics with a pronoun has exactly one test case, not an
  exhaustive one.

## 3. Session Isolation — Explicit Status (restated from `PHASE5_SESSION_ISOLATION_TEST_RESULTS.md`)

- Cross-user leakage: **zero**, verified, unconditionally.
- Same-user cross-conversation leakage: **present only when BOTH conversations omit `session_id`** —
  confirmed by `test_ses5_005`, not reachable via the real frontend, not fixed this phase (see §1).

## 4. Behaviour Requiring Future Live or Human Evaluation (restated, still true)

- Whether `topic_memory`'s Phase 5D changes measurably improve real conversations (versus only the
  deterministic test corpus) is **NOT MEASURED** — `PHASE5_LIVE_EVALUATION_PLAN.md`/
  `PHASE5_HUMAN_EVALUATION_RUBRIC.md`/`PHASE5_HUMAN_EVALUATION_TEMPLATE.csv` are prepared, not
  executed, per the brief's explicit stop condition.
- Whether the widened AMB2-008 rule causes the assistant to ask for clarification MORE often in real
  traffic than is useful (the exact trade-off Phase 2 originally weighed and chose not to take) is
  likewise **NOT MEASURED** offline — only the deterministic test corpus's own cases were checked, and
  all still resolve without asking except the ones the brief explicitly wants to now ask.

## 5. Test-Pollution Incident (disclosed in full; see `PHASE5_SCOPE_AND_RISK_REGISTER.md`)

A raw, non-reverting class-level monkeypatch in three of this phase's own new test functions leaked
state across the full pytest session and caused 10 unrelated `test_safety_regression.py` failures when
run in combination. Found, root-caused, and fixed (switched to `monkeypatch.setattr`, which
auto-reverts) before any "all passing" claim was made in this phase's documentation. Re-verified clean
by three independent full-suite re-runs. No other file in this codebase uses the same unsafe raw
pattern inside a shared pytest session (the one other occurrence, in
`benchmarks/phase2_conversation_cases.py`'s `_run_session_isolation`, runs only via
`python -m benchmarks.phase2_conversation_cases`, a standalone process, where the leak has no session
to pollute — confirmed by reading how it is invoked).
