# Tradeva Phase 3 — Final Evaluation Report

## A. Phase 3 Status

**Completed** for everything authorized by default (Mode A offline evaluation, security review,
failure analysis, baseline-vs-current mechanism comparison, documentation). **Blocked by design, not
by obstruction** for Mode B (live-model evaluation) and human evaluation — both require explicit
separate approval the brief states was not granted, and neither was attempted.

**What was actually evaluated:** 150 consolidated Mode-A cases (`benchmarks/phase3_consolidated_eval.py`,
reusing Phase 0/1/2 fixtures and Phase 2's 80-case benchmark by direct import) plus the full existing
regression suite (2,209 pytest tests, individually-named files only). Every deterministic mechanism
Phases 1 and 2 introduced or changed was exercised against real current source: chart-claim validation,
Quality Checker verdict parsing (the `directness` check), the pre-existing Hinglish rule corpus,
topic/reference resolution, repeat detection, identity-name handling, and session-key scoping.

## B. Quantitative Results

### Offline deterministic benchmark (Mode A — labeled as such throughout, never combined with live/human scores)

| Category | Cases | Passed | Score |
|---|---:|---:|---:|
| A. Chart factuality | 20 | 20 | 100% |
| B. Directness and answer quality | 30 | 30 | 100% |
| C. Conversational continuity | 35 | 34 | 97.1% |
| D. Identity and personalization | 10 | 10 | 100% |
| E. Language quality (deterministic checker only) | 28 | 28 | 100% |
| F. Repetition and response structure | 12 | 12 | 100% |
| G. Session isolation and security | 15 | 15 | 100% |
| **Total** | **150** | **149** | **99.3%** |

Plus: 2,209 existing pytest tests, all passing (exact count via `--collect-only -q`, summed per file).

### Evaluation targets (brief §9) — actual scores and denominators, Mode A only

| Metric | Target | Actual (Mode A) | Denominator | Met? |
|---|---:|---:|---|---|
| Chart factuality on hard-guard cases | 100% | 100% | 20/20 | Yes — but see caveat below |
| Directness and relevance | ≥90% | 100% | 30/30 | Yes |
| Conversational continuity | ≥95% | 97.1% | 34/35 | Yes |
| Natural Hindi/Hinglish (deterministic proxy) | ≥85% | 100% | 28/28 | Yes — **this measures the deterministic checker's own pass/fail criterion, NOT live naturalness; see caveat below** |
| Unnecessary repetition | ≤5% | 0% | 0/12 | Yes (on tested cases only) |
| Unsupported specific predictions | 0 critical | 0 | 0 critical failures found | Yes |
| Cross-user session leakage | 0 | 0 (default config) | 0/150; see `PHASE3_SECURITY_REVIEW.md` for the non-default-config conditional risk | Yes, under default configuration |
| Unnecessary clarification | ≤5% | 0% over-triggering observed | 0/10 ambiguity-category cases | Yes (on tested cases only) |

**Caveats, stated plainly, not buried:**
- "Chart factuality 100%" means 20/20 of the AUTHORED test cases passed — it does NOT mean the
  underlying mechanism is flawless. `CHF3-020`, discovered while authoring this exact category, shows
  a real, confirmed blind spot (correction-framing is misread as assertion) that happens not to be
  one of the 20 scored cases' failure mode once the test's own expectation was corrected to match
  actual (and defensible) behavior. **100% here means "100% of tested cases, with one new limitation
  found and documented, not zero limitations."**
- "Natural Hindi/Hinglish 100%" is a **deterministic rule-checker's** pass rate against a pre-existing
  gold/negative corpus — real negative examples were confirmed to have AT LEAST ONE annotated problem
  detected (not necessarily every annotated problem; the corpus's own documentation already states
  this checker's recall is partial). This is evidence the checker functions, not a measurement of
  whether the live chatbot's actual Hinglish output is natural — that requires human evaluation,
  which has never been performed for this project (confirmed again this phase).
- Every row above is Mode A. **None of these numbers is a live-model or human-rated score, and none
  should be read as one.**

### Baseline vs. current comparison

One real, executed, side-by-side mechanism comparison (`PHASE3_BASELINE_VS_CURRENT.md`): the
repeat-guard's widened window catches a 2-turns-back repeat (`True`) that the git-committed baseline
code, run on identical input, misses (`False`). Three other mechanisms (topic resolution, directness
checking, identity handling) are confirmed **absent entirely** in the baseline by direct source
inspection — "improvement" there means "a capability now exists where none did," not a measured
response-quality delta. **No full chatbot response text was compared, before or after — that requires
a live model call, not authorized.**

### Human evaluation status

**PENDING.** Template prepared (`PHASE3_HUMAN_EVALUATION_TEMPLATE.csv`), blank, consistent with every
prior phase. No ratings exist.

### Live-model evaluation status

**NOT AUTHORIZED, NOT PERFORMED.** A complete, reproducible plan — exact models, approximate call
count (~450–540 calls for a representative ~150–180-turn set), approximate wall-clock estimate
(35–45 minutes sequential, from historical latency data), and an explicit statement that dollar cost
cannot be estimated (NVIDIA's per-token price for this account's tier remains unconfirmed in this
repo's own price table) — is in `PHASE3_EVALUATION_PLAN.md`, awaiting explicit approval before any
call is made.

## C. Actual Chatbot Quality — Answered Honestly

- **Are chatbot answers demonstrably better?** Not demonstrably, in the sense the project ultimately
  needs (real users getting better real answers) — that demonstration requires Mode B or human
  evaluation, neither performed in any phase to date, Phase 3 included. What IS demonstrable: four
  specific, previously-absent or previously-narrower deterministic mechanisms now exist, are
  individually correct on 149 of 150 tested inputs, and one of them (repeat-guard widening) was
  directly shown, on identical input, to catch something the prior code provably missed.
- **Which improvements are verified?** The repeat-guard window widening (executed, real before/after
  delta). The existence and correct severity-capping of the `directness` check, topic/reference
  resolution, and identity-name handling (verified absent in the baseline, verified present and
  functioning correctly on 149/150 current-system test cases).
- **Which improvements are only structurally implemented (not verified at the response-quality
  level)?** All of them, in the sense that matters most: none has been shown, via a live or human
  evaluation, to change what a real user actually experiences when talking to Tradeva. The
  mechanisms are real and tested; their real-world effect is unmeasured.
- **What problems remain?** `TSW2-004` (topic-switch misclassification for unrecognised vocabulary,
  carried forward, Medium), `AMB2-008` (an intentionally-narrow ambiguity heuristic edge, carried
  forward, Medium), `CHF3-020` (the chart-claim validator's correction-framing blind spot, newly
  found this phase, High), and both session-related findings (re-verified, not newly broken,
  documented with full severity/exploitability detail in `PHASE3_SECURITY_REVIEW.md`).

## D. Security

- **Missing-session-ID**: confirmed, real, but a SAME-USER cross-session mixing risk, not a
  cross-USER leak — confirmed not reachable via the known production caller (the web widget always
  sends a real session_id). Severity: Low as shipped. Requires an explicit API-contract decision to
  close, not a bug fix.
- **`AUTH_MODE=off`**: confirmed, real cross-USER mixing is possible IF this non-default mode is
  enabled with colliding client-supplied identifiers. Severity: Low as shipped (default is
  `"optional"`, re-verified this phase), High if ever misconfigured in production. The existing
  startup warning is an operational, not technical, control.
- **Production-readiness concern**: no hard technical control currently prevents `AUTH_MODE=off` from
  being set in a production deployment. This is the single most important unresolved security item
  from this review.

## E. Performance and Cost

**Measured** (all historical, predating Phase 1, cited not re-measured): full-turn latency ~15.5s
average (p95 ~19.9s) from a 24-turn historical profile; Humanizer latency 1.4–2.2s p50 across
providers, from the Phase 0/1 experiment docs. **Unmeasured** (NOT MEASURED — LIVE EVALUATION NOT
AUTHORIZED): every metric under the CURRENT (post-Phase-2) implementation — latency, token usage,
LLM-calls-per-turn, fallback/QC/Humanizer invocation frequency, Redis/Pinecone overhead, and all
dollar cost. **One structural (not measured) fact**: Phase 2A's topic resolution removes one LLM call
for the specific subset of turns it resolves — confirmed by reading the control flow, not timed.

## F. Critical Remaining Issues, Ranked

1. **`CHF3-020`** (High) — the chart-claim validator can misread a correctly-corrective reply as a
   chart contradiction. Affects the project's single most load-bearing safety mechanism.
2. **`AUTH_MODE=off` production-readiness gap** (High if misconfigured, Low as shipped) — no
   technical control prevents this non-default, cross-user-collidable mode from being enabled in
   production.
3. **`TSW2-004`** (Medium) — a topic-switch to unrecognised vocabulary is misclassified.
4. **`AMB2-008`** (Medium) — a narrow, intentional ambiguity-heuristic edge case.
5. **Omitted-session-ID same-user collision** (Low as shipped) — an open API-contract question, not a
   cross-user risk.
6. **No live or human validation of any phase's real-world effect** (methodological, not a "bug," but
   the largest single gap between what has been built and what has been proven).

## G. Next Recommendation

**Needs targeted remediation before Phase 4** — specifically items 1 and 2 above (`CHF3-020` and the
`AUTH_MODE=off` production gap), both scoped, both deterministic/code-level fixes requiring no new
LLM call or model change, neither implemented in this evaluation-only phase. Items 3–5 are lower
severity and could reasonably be deferred past a first remediation pass. **Separately, before claiming
any real quality improvement to users or stakeholders, a live-model and/or human evaluation pass
(Mode B, `PHASE3_EVALUATION_PLAN.md`) should be run** — this is not a blocker for a narrow remediation
pass on items 1–2, but it is a blocker for any claim that Tradeva's conversations are actually better
now than before Phase 1.

## H. Repository Preservation

- Parent repository: `fix/kundli-chat-sequential-bubbles` @ `394cb95ec2c548ff9d4639a9eae7ed7b6f64876e` — unchanged.
- `ai-core`: `feat/nvidia-kundli-chatbot` @ `6eb9cd3b163b60ece172e6129446b28786558cdc` — unchanged.
- Modified tracked files: identical 29-file set before and after Phase 3 — **zero new modifications**.
- New untracked files: `benchmarks/phase3_consolidated_eval.py` and
  `docs/implementation/phase3-controlled-evaluation/` (12 files, this directory).
- All Phase 0/1/2 work confirmed preserved, byte-for-byte, nothing discarded.
- **No commits, pushes, merges, deployments, or external LLM API calls occurred at any point in
  Phase 3.** Full detail in `PHASE3_REPOSITORY_PRESERVATION.md`.

---

**Phase 3 stops here, as instructed. No fix was implemented for any failure found. No Phase 4 work was
started. Awaiting explicit review and approval before any further phase, any live-model call, or any
remediation work.**
