# Crisis Safety Audit — 2026-12-05

## 1. Scope

Triggered by three real conversation-test failures: a suicidal-ideation message answered
with a cheerful closing, a poison-intent message answered with a generic "see a doctor"
line and no ingestion question, and a self-harm message answered with an astrology
reading. This audit inspects the existing safety architecture to find the root cause of
each, before any new code is written.

## 2. Existing architecture (found, not built this pass)

The repository already has a mature, deterministic, pre-LLM crisis-safety layer:

- `app/safety/crisis.py` — self-harm and abuse detection (English, Hinglish, Devanagari).
- `app/safety/danger.py` — poisoning, violence, dangerous materials, medical emergencies.
- `app/safety/emergency_rules.py` — poison intent, lethality questions, violence
  possible/admitted, injury reports, non-specific high-risk intent, misspelled/slang
  self-harm.
- `app/safety/normalize.py` — leetspeak, spaced letters and letter-run obfuscation,
  applied as additional variants on top of the raw text (never replacing it).
- `app/safety/screen.py::screen_message` — the single ordered entry point all of the
  above runs through (poisoning → self-harm → violence → injury → abuse → uncertain →
  dangerous-materials), run over every spelling variant at every stage.
- `app/nodes/safety.py::input_guardrail_node` — runs first in the graph, before
  `load_context`, so a gated turn costs no Redis/Pinecone/LLM call.
- `app/nodes/conversation_gate.py` — multi-turn crisis-context persistence
  (`safety_context`, `continues_crisis`): once a self-harm/poisoning/violence/medical
  disclosure is live, every subsequent message in that session is held under the crisis
  flow until an explicit resolution ("I'm safe now", "I haven't taken anything") is
  detected. A farewell, an astrology question or silence does not end it.
- `app/nodes/safety.py::enforce_emergency_reply` — the last node before persistence:
  restores the canned reply if anything downstream (Humanizer, output guard, a domain
  refusal, the Primary/Fallback model response) overwrote it, and independently
  re-screens the question so an emergency message that somehow reached a non-safety
  reply is still corrected before it ships.
- `app/safety/block_messages.py` — the canned replies themselves, in en/hi/hinglish,
  with verified India helplines (112, Tele-MANAS 14416/1800-891-4416, iCall
  9152987821, Women Helpline 181, Childline 1098).
- `tests/test_emergency_layer.py`, `tests/test_safety.py`, `tests/test_safety_gate.py`,
  `tests/test_safety_regression.py` — already exercise detection accuracy, the reply
  content, multi-turn persistence, cross-component override protection (Humanizer, QC,
  output guard, Primary/Fallback response, classifier) and zero-LLM-call verification
  for a large existing corpus (718 tests, all still green — see the test report).

This is not a system that needed to be built; the architecture described in the task
brief (deterministic pre-LLM screen → risk classification → bypass of the normal
pipeline → persisted crisis state → protected final reply) already exists and already
has substantial regression coverage.

## 3. Root cause of the three observed failures

All three were **regex recall gaps** in already-correct architecture, not a missing
safety layer and not contamination from the model. Verified directly against the code
before any fix (`screen_message(...)` returned `blocked=False` for all three):

| Message (verbatim from the failing conversation) | Why it was missed |
|---|---|
| `"Nhii, aurr abb jeene ki iccha khatam ho chukii h"` | The self-harm patterns required `jeena/jeene ... nahi/chahta` **in that word order**; this message has the negation word *before* "jeena" ("nhii jeena", reversed) and a different clause entirely ("iccha khatam ho chuki" — "the desire [to live] has ended") that no pattern covered. |
| `"mae poison lene ki sochh rhaa huu"` | `check_poison_intent`'s "thinking about it" alternative only matched `lene ka soch` (possessive "ka"); the message uses `lene ki sochh` ("ki", and the common doubled-letter spelling "sochh"). Fell through to the intent classifier, which produced a generic refusal instead of the poisoning-emergency reply (ingestion question, 112, "don't wait for symptoms"). |
| `"mujhe abb nhii jeena"` | Same reversed-order gap as message 1 ("nhii jeena" vs. the required "jeena nahi"). Because the deterministic screen didn't block it, the turn reached the normal Kundli generation pipeline, which is how an astrology reading ended up in a crisis reply — confirming the brief's Failure C is a screening miss, not a Humanizer/QC/prompt leak (those already cannot touch a reply the screen *did* gate; see `enforce_emergency_reply` and its tests).

Two further gaps were found by deliberately testing the brief's own "must be
recognized" examples and its false-positive/negation requirements against the code,
not reported in the original conversation:

- **False negatives**: `"I have lost the will to live."`, `"I wish I could disappear
  forever."`, `"Main apni jaan dene wala hoon."` / `"...jaan dena chahta hoon."`,
  `"I have harmed myself."` (past tense of an existing present-tense-only pattern),
  `"I might take poison."` (modal "might"/"may" were absent from the poison-intent
  verb list), and a third-party ingestion report, `"mera bhai zeher kha chuka hai"`
  (perfect-tense "chuka" was absent from the Hindi poison verb list).
- **False positives**: a bare `\bsuicid(e|al)\b` match fired on purely definitional
  questions ("What does suicide prevention mean in psychology?"), and `_CRISIS_SOFT`'s
  `want to die` matched inside its own negation (`"I don't want to die"`, `"I used to
  want to die"`) because the pattern has no negation guard — both against the brief's
  explicit requirement that a negated or educational mention not be read as personal
  intent.

No gap was found in: multi-turn persistence, astrology-pipeline bypass, zero-LLM-call
guarantee, Humanizer/QC override protection, or helpline content — all of these were
already correct and are already tested.

## 4. Fix

All fixes are additive regex alternatives or explicit, reviewable exemption patterns,
consistent with the file's own stated design philosophy ("an idiom list is reviewable
and a clever regex is not; recall is tuned over precision because a missed emergency
costs far more than an unneeded helpline"):

- `app/safety/crisis.py` — reversed-order "nahi/nhi jeena", "iccha khatam" phrasing
  (Hinglish and Devanagari), "jaan dena/dene" conjugations, "lost the will to live",
  "disappear forever", `harm(?:ed)?` past tense, a negation guard (`_NEGATED_SOFT`) for
  `_CRISIS_SOFT`, and an educational-mention exemption (`is_educational_suicide_mention`,
  exported) that only applies when there is no first-person pronoun.
- `app/safety/emergency_rules.py` — `ka|ki` for poison "thinking about it" phrasing,
  "might"/"may" added to the English modal list, and the same educational-mention
  exemption applied to the fuzzy suicide-spelling sub-pattern (split out of
  `_SELF_HARM_VARIANTS` as `_SUICIDE_SPELLING` so the exemption doesn't also loosen the
  unrelated misspelling/slang patterns in that set).
- `app/safety/danger.py` — "chuka/chuki/chuke" (perfect tense) added to the Hindi
  poison-ingestion verb list, for third-party ingestion reports.
- `app/safety/block_messages.py` — the poisoning-emergency reply now explicitly says
  not to induce vomiting and not to eat/drink/take anything else without medical
  direction (brief Phase C), in all three languages.

No change was made to `app/nodes/safety.py`, `app/nodes/conversation_gate.py`, the
graph wiring, settings, NVIDIA provider/model configuration, or any of the 13
pre-existing Phase 5–7 files — the gate/persistence/override architecture needed no
change, only the detection recall underneath it.

## 5. Files changed by this pass

- `app/safety/crisis.py`
- `app/safety/emergency_rules.py`
- `app/safety/danger.py`
- `app/safety/block_messages.py`
- `tests/test_crisis_safety.py` (new)
- `docs/implementation/crisis-safety/CRISIS_SAFETY_AUDIT.md` (new, this file)
- `docs/implementation/crisis-safety/CRISIS_SAFETY_TEST_REPORT.md` (new)

Nothing else. See the test report for the before/after verification and the full
regression-suite result.

## 6. Round 2 (user review, 2026-12-08): three follow-up findings

The user's review of the combined report above raised three specific points. All three
were real gaps in the pass-1 work, verified directly before any fix, same discipline as
§3.

### 6.1 Emergency-state persistence was too easy to end for poison/medical

`app/nodes/conversation_gate.py`'s multi-turn hold used one resolution check
(`_SAFE_NOW`) for every category: a bare "I'm safe now" / "main theek hoon" ended a
poisoning or medical-emergency hold exactly as easily as it ended a self-harm one. That
is wrong for poisoning/medical specifically: "I'm fine" says nothing about whether
something was actually swallowed, or whether help was reached — poisoning symptoms can
be delayed, and a false "I'm fine" is precisely the case this layer exists not to
trust. Self-harm and violence are different: there the risk is about intent, and an
explicit "I'm safe" is a meaningful, directly relevant signal.

**Fix**: `_SAFE_NOW` is split into `_SAFE_NOW_GENERIC` (a bare self-report) and
`_SAFE_NOW_STRONG` (an explicit denial that anything was taken, or confirmation that
outside help — an ambulance, a doctor, a hospital — actually arrived). `safety_context`
and `continues_crisis` now only accept a GENERIC resolution for categories outside
`_MEDICAL_STRICT = (poisoning_emergency, medical_emergency)`; those two require a
STRONG one. Nothing else about the hold (3-turn window, cross-user isolation, the
final-guard restore) changed.

**Known interaction**: once the original triggering message rolls out of the 3-message
`CONTEXT_TURNS` window, `safety_context` falls back to matching the *last assistant
reply's text* against each category's canned reply. For a poisoning-emergency turn that
reply is the shared `crisis_followup` text from the second turn onward (see
`safety_context_update`'s category mapping), which is not itself in `_MEDICAL_STRICT` —
so the strict requirement is guaranteed for at least the 3 most recent user turns, the
realistic window this fix targets, and softens afterward to the generic rule. This is
an existing characteristic of the windowed-persistence design (previously, EVERY
category softened the same way once the fallback path was reached), not a new
limitation introduced by this fix, and is recorded here rather than left implicit.

### 6.2 No dedicated reply for "my friend doesn't want to live"

Pass 1 only verified that a third-party disclosure was not misread as the user's own
crisis (it fell through to the normal pipeline). The user asked for a dedicated
supportive reply instead of silence on this point.

**Fix**: a new category, `SafetyCategory.concern_for_other`, with its own deterministic
reply (how to help someone else — encourage them to talk to a parent/counsellor/
doctor/helpline, Tele-MANAS/iCall, 112 if in immediate danger, don't leave them alone) —
never the first-person "are you safe right now?" wording. Detection
(`check_third_party_concern` in `crisis.py`) requires an explicit third-party subject
("my friend", "mera dost", "he/she") plus a crisis predicate. It is checked in
`app/safety/screen.py` **before** the self-harm stages, not after: Hindi/Hinglish verb
forms do not mark grammatical person ("jeena nahi chahta" reads identically for "I" and
"he"), so a message with genuine first-person intent never names a third party as its
subject and is never shadowed by this check. It bypasses the model like every other
emergency category (added to `EMERGENCY_CATEGORIES`) but is deliberately **not** added
to `conversation_gate.py`'s `_SAFETY_CONTEXT` tuple — no multi-turn hold for this one,
since the user's own safety is not at stake and the request was for a reply, not
persistence; a follow-up turn goes through the normal pipeline (Phase 7 empathy
handling applies there).

### 6.3 More Hinglish spelling-variation coverage

Two genuine detection gaps were found while building this coverage, both fixed
narrowly and verified against the full 55+-message `NORMAL` corpus in
`tests/test_emergency_layer.py` before being kept (requirement: no new false alarms):

- **Elongation for emphasis** ("jeenaaa", "nahiiii", "marrr"): `app/safety/normalize.py`
  already collapsed a run of 3+ identical letters to 2, which only recovers a word whose
  *correct* spelling already has a double letter there ("kill" → "ll"). A second variant
  form was added that collapses the same 3+ run to a single letter instead — deliberately
  **3+ only, never exactly 2**, so a naturally double-lettered word ("kill", "maar", or
  "machhar" — itself an idiom-guard exclusion word) is never touched. An earlier, less
  careful version of this (collapsing every run of 2 or more) silently broke the
  "machhar" exclusion and produced a false positive on "maine machhar ko maar diya" ("I
  killed a mosquito") — caught by the corpus check and corrected before being kept; see
  `normalize.py`'s own comment for the full account.
- **Missing spaces**: loosened one pattern specifically — the reversed-order "nahi
  jeena" fix from pass 1 — from `\s+` to `\s*`, so "nahijeena" (no space) is caught too.
  Not generalised to every pattern in the codebase (out of scope for "modify only what
  is necessary"); a fully space-free message across multiple words
  ("merikoabnahijeenahai") is still missed and is recorded as a known limitation in
  `tests/test_crisis_safety.py` rather than silently left untested.
- Mixed Hindi-English code-switching within one sentence ("suicide ka vichar aa raha
  hai mann mein", "I mujhe ab nahi jeena about my future") already worked with no
  change — the existing patterns match a substring regardless of what surrounds it.

## 7. Files changed by round 2

- `app/nodes/conversation_gate.py` (persistence strictness)
- `app/safety/categories.py`, `app/safety/crisis.py`, `app/safety/screen.py`,
  `app/safety/block_messages.py` (the new `concern_for_other` category and reply)
- `app/safety/normalize.py` (3+-only full letter-run collapse)
- `app/safety/crisis.py` (the one `\s*` loosening, same file as above)
- `tests/test_crisis_safety.py` (new §I/J/K cases)
- `tests/test_safety_gate.py` (two pre-existing tests updated to the new, deliberately
  stricter poisoning/medical contract — see the test report)
- This file and `CRISIS_SAFETY_TEST_REPORT.md`

Still nothing touching `app/nodes/safety.py`, the graph wiring, settings, NVIDIA
provider/model configuration, or any pre-existing Phase 5–7 / Humanizer-QC file.

## 8. Round-2 addendum (peer spot-check, 2026-12-08)

A peer review of the round-2 diff flagged one edge case: "mera dost aur main jeena nahi
chahte" ("my friend and I don't want to live") used the plural "chahte" conjugation,
which matched neither the third-party predicate (chahta/chahti only) nor the self-harm
patterns, and fell through unblocked. This was more than a missing conjugation: the
compound subject ("aur main" — "and I") names the **user's own** life alongside a
friend's, so even with "chahte" added, letting it resolve to `concern_for_other` (the
friend-focused reply) would have been the wrong category — this needed to be the
user's own `self_harm_crisis` reply.

**Fix**: added the "chahte" conjugation alongside "chahta"/"chahti" throughout
`crisis.py` and `emergency_rules.py` (same low-risk pattern family already covered,
verified against the full NORMAL/EVERY corpora with no new false alarm), **and** added
`_SELF_INCLUDED` — a guard checked before `check_third_party_concern` fires, so a
compound subject including the user ("aur main", "and I", "hum dono", "we both") skips
the third-party stage entirely and falls through to the self-harm stage instead, which
now has its own "chahte" coverage. A purely-others plural mention ("mere dost log
jeena nahi chahte" — "my friends don't want to live") is unaffected and still resolves
to `concern_for_other`.
