# Tradeva Phase 6 — Original NVIDIA Safety Incident: Investigation

## Method

Every finding below comes from reading actual commit messages, `git log`, and file diffs on
`upstream/main` and the preserved backup branch `backup/pre-rollback-pr12-2026-11-30`. No production
log, monitoring dashboard, or external incident report was available to me — per the user's own
instruction, this limitation is stated explicitly rather than guessed around.

## Timeline (from real commit timestamps, not inferred)

| When | Commit | What |
|---|---|---|
| 2026-11-19 00:43 | `dda75f2` | "Five-role model architecture, shadow Quality Checker and Humanizer..." — **this is the "different NVIDIA models for different roles" change** the user referred to: before this, Main=`nemotron-3.5-lightning-30b-a3b` for everything (confirmed in main's own `docs/nvidia-provider.md`, still showing this older config today); after it, Main=`nemotron-3.5-super-vl-120b-a12b`, Fallback=Bolt, Classifier=Bolt→Lightning, Quality Checker=Bolt (sampled), Humanizer=shadow. |
| 2026-11-19 20:37 | `def5eaf` | "Concise replies: one response policy, guarded rewrite (off by default)..." |
| 2026-11-29 (date in a code comment, not a commit) | — | Leak-guard root-cause found: the fallback model (Bolt) sometimes echoes the per-turn internal "LENGTH FOR THIS ANSWER" instruction into its own reply; the existing leak-guard (`language.leaks_prompt`) correctly detects and blocks this (deflects to "I can't share my internal instructions" rather than delivering the leaked line). Documented in `docs/nvidia-provider.md` as **"The guard is behaving correctly... It is not weakened."** This is a UX/awkwardness finding, not a guard failure. |
| 2026-11-30 01:21 | `1a36923` | "Fix chart-claim validator false positives and add Bolt rate limiting" — fixes 5 false-positive bugs, adds a rate-limit entry for Bolt (it had none, "absorbed real 429s... under load"). |
| 2026-11-30 02:53 | `a9c6840` | "Make Redis a non-fatal dependency" — adds a circuit breaker/timeout/quota-detection, because the underlying `upstash_redis` client has an unbounded HTTP timeout and nothing previously stopped a dead/quota-exhausted Redis from being hit on every call. |
| 2026-11-30 13:48 | `7c222e4` | "Five-stage NVIDIA remediation round 4, diagnostic turn-event logging, and production trial-endpoint data policy" — adds `app/safety/data_policy.py` (production trial-endpoint fail-closed gate), `app/safety/minimize.py` (PII redaction before the classifier call), `app/llm/rate_limits.py`, `app/observability/turn_events.py`. **This commit's own message discloses a KNOWN, NOT-YET-FIXED test-isolation bug**: running the full suite in one process surfaces ~40 failures in `test_safety_regression.py`/`test_safety_gate.py`/`test_integration.py`/`test_llm_streaming_e2e.py`/`test_style_detection.py`, traced to session/response-style state leaking across test files (no autouse Redis-memory reset) — "not a defect in the safety/crisis-detection logic itself," explicitly flagged as a follow-up, not hidden. |
| 2026-11-30 18:04 | `95b51a5` | **The rollback.** Its own message: *"Approved rollback per incident response: production chatbot responses from PR #12 (five-stage NVIDIA remediation / data-policy gate) were found unreliable. Restoring the known-working PR #9 snapshot... Known accepted regression: this snapshot does not include the production data-policy gate (data_policy.py, minimize.py) or the rate limiter added in PR #12. Decision to accept this gap was made explicitly and knowingly."* A full backup of the pre-rollback state was preserved at `backup/pre-rollback-pr12-2026-11-30`. |

## Answers to the Brief's Six Questions (§5)

1. **Which NVIDIA model configuration was active when the issue occurred?** The five-role config
   introduced 2026-11-19 (`dda75f2`): Main=Super-VL, Fallback=Bolt, Classifier=Bolt→Lightning,
   Quality Checker=Bolt (sampled), Humanizer=shadow — the SAME roles this project's Phase 0–5 audit
   found still active today (`PHASE5_PRE_LIVE_AUDIT.md` §2), confirming nothing has silently drifted.
2. **Which model role caused the problem?** **Not conclusively determinable from the available
   evidence.** The rollback's own message names "production chatbot responses... found unreliable" as
   the reason — a RELIABILITY finding, not a named model/role. The two remediation commits immediately
   before the rollback (`1a36923`, `a9c6840`) targeted Bolt's missing rate limit and Redis's unbounded
   timeout specifically — the most plausible reliability culprits, but the rollback commit does not
   confirm these were the root cause, only that the overall PR #12 state was judged unreliable despite
   them.
3. **Was the issue caused by the main model, fallback, classifier, quality checker or humanizer?**
   **Not stated in any available commit message.** No production log was available to this
   investigation to narrow this further — stated as a limitation, not guessed.
4. **Did the model produce unsafe content, or did the safety guard fail to detect or block it?**
   **No evidence of either was found.** The only documented guard-related finding in this window is
   the LEAK guard (`language.leaks_prompt`) correctly catching Bolt's echoed internal instruction line
   — explicitly described as the guard working, not failing. No commit message, test, or doc in this
   window describes a harmful/unsafe response reaching a user, or a safety/crisis-detection guard
   failing to fire. The emergency safety layer's own detection files (`app/safety/screen.py`,
   `danger.py`, `emergency_rules.py`, `crisis.py`) were NOT modified between the five-role change
   (11-19) and the rollback (11-30) — confirmed by their own `git log`, only 2 commits ever touch them
   (both predating 11-19).
5. **Was the safety checker bypassed, incorrectly configured, or ineffective?** No evidence found of
   any of these three. `quality_checker_mode=shadow` (sampled, never blocks) was ALREADY the
   documented, deliberate default before and during this window (`app/config/settings.py` comment:
   "runs in SHADOW mode by default... 10% sample, never changing a reply") — not a misconfiguration
   introduced by the model-role change.
6. **What changed between the PR #9 baseline and the implementation that caused the incident?** The
   entire five-role architecture, shadow Quality Checker/Humanizer, factual-integrity gates, Token
   Meter metering, concise-reply policy, chart-claim-validator fixes, Redis resilience, Bolt rate
   limiting, the production data-policy gate, and turn-event observability — i.e., essentially all of
   what `PHASE6_RESTORATION_AUDIT.md` restores. The rollback discarded ALL of it at once, not a single
   isolated change.
7. **Which protections must be preserved or strengthened?** Per the rollback's own "known accepted
   regression" note: `app/safety/data_policy.py` (production trial-endpoint gate) and
   `app/safety/minimize.py` (PII redaction before the classifier) are the two protections the rollback
   ITSELF names as a real, accepted loss — both are restored in this integration (confirmed present and
   wired, `PHASE6_RESTORATION_AUDIT.md` §Required). The test-isolation bug `7c222e4` already flagged
   (session/response-style state leaking across test files in a full-suite run) remains a real,
   documented, NOT-yet-fixed gap — restated here, not newly discovered, and not a content-safety issue.

## Explicit Limitation (per the user's own instruction)

**The precise technical root cause of "production responses were found unreliable" could not be
determined from the evidence available to this investigation** (git history and code; no production
logs, monitoring data, or incident report were accessible). The most specific, directly-supported
finding is that the rollback was a RELIABILITY decision (the commit's own words), not a documented
content-safety-guard failure — no evidence of unsafe content reaching a user, and no evidence of the
emergency safety layer being bypassed, was found anywhere in the available history. If the user has
access to the actual production logs or monitoring data from around 2026-11-30, re-running this
investigation against that evidence would be the way to close this gap with certainty.
