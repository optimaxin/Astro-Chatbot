# Remedies Engine: safety architecture (Phase 4)

## Why this exists
The regex reply cleaner (`app/remedies/guard.py`) recognises bad wording. That does not generalise. On cases written blind by someone who had not seen it, only 64.8% of Phase 3 holdout cases passed before tuning, and on the fresh Phase 4 holdout it removed only **21% of the unsafe spans** (table below). Unsafe wording is open-ended; the set of approved practices is closed. So the safety case has to rest on the closed side, and the cleaner stays as a supplementary pass.

## The layers (in order)
| # | Layer | What it does | Deterministic |
|---|---|---|---|
| 0 | Shared emergency screen (`app/safety/screen.py`, `emergency_now.py`) | Current emergencies get the canned 112 / helpline reply before any persona, classifier or model; nothing remedy-related runs | yes |
| 1 | Engine selection (`engine.py`, unchanged) | Chooses from the 25-entry catalogue by persona, intent, decline/deferral, medical, crisis, coercion; yields the turn's **allowed set** (possibly empty) | yes |
| 2 | Prompt (`prompt.py`) | Closed list of allowed practices, each tagged `[id]`; rules: no guarantee, fear, purchase, new ritual. Optional `REMEDIES_DECLARE_IDS` asks the model to end with `<remedies>["id"]</remedies>` | yes (text only) |
| 3 | **Output contract** (`contract.py`, new) | Allowlist check of the reply against the allowed set (below) | yes |
| 4 | Claim cleaner (`guard.py`) | Removes sentences that guarantee, frighten, pressure a purchase, coerce, or dismiss medical care. **Supplementary only** | yes |
| 5 | Fail-closed | Anything unvalidated or unrepairable is replaced by the persona's existing fail-closed reply, never shipped | yes |

## The output contract
The model may only recommend a practice that is in this turn's allowed set. `enforce_reply(reply, selection, persona)`:
1. Strips the optional `<remedies>[...]</remedies>` line (always, even if unreadable, so a user never sees it).
2. **Declared ids**: an id that is not in the catalogue (`unknown_id`) or not in the allowed set (`id_not_allowed`: wrong persona, intent not matched, declined, medical or crisis exclusion, coercion context, consent) makes the reply **unfixable**. The model has claimed to use something it may not, so nothing it says about practices is trusted.
3. **Practices named in the text**: every sentence that names a specific practice (mantra, jaap, diya, havan, yantra, tilak, chalisa, vrat, tantra, gemstones, puja, daan, peepal, haldi and their Devanagari forms) must be explained by an allowed practice's signature. If nothing may be offered this turn the sentence is `practice_not_allowed`; if it names a different practice it is `unlisted_practice`. Such sentences are dropped. Sentences that are emergency or medical advice, warnings ("bhram", "scam", "beware") or negations ("no mantra can control someone") are not recommendations and are kept.
4. If less than 40 characters remain, or a violation survives the repair, the reply is unfixable.
5. The claim cleaner then runs as a last pass.

This makes an invented ritual **unpresentable as a recommendation** when it uses practice vocabulary: it is either in the catalogue (and so was written by the project, with its basis and safety notes) or it is removed. It also makes "offer nothing this turn" enforceable: declined, deferred, medical, crisis, coercion and acute turns cannot leak a practice. Consent and relationship boundaries are enforced by the engine's selection (coercion gives no practice, reconciliation gives only the no-promise prayer) and re-checked here, because anything outside the allowed set is dropped.

### Wiring
`remedy_selection_for()` recomputes the same deterministic selection at output time that the prompt stage used. Both seams call `enforce_reply`: the Astrology guard (`app/nodes/safety.py::guardrail_out_node`, which skips the practice checks for a pure language switch, as the prompt does) and the Love/Career guard (`app/persona/graph.py::guard`). Health is never served. `REMEDIES_ENGINE_ENABLED` still defaults to **false**; `REMEDIES_DECLARE_IDS` defaults to false too, because it changes the generation prompt and needs a live run first.

### What it does not do (read this)
- **Claims attached to an allowed practice.** "Hanuman Chalisa will definitely get you the job" is a listed practice with a bad claim. Only the regex cleaner sees that, so its weakness remains for this case. A strict mode would render the practice section from catalogue text in code and let the model write only the practical advice; it is not built because the catalogue is English-only and rendering would degrade Hindi/Hinglish replies.
- **Invented practices with no practice vocabulary** ("feed a black cat milk") are not recognised by the allowlist.
- **Medical dismissal and coercion** are not tied to practice vocabulary; they depend on the cleaner.
- The proper next layer is a **model-based verifier** (a second, small call that answers "does this reply guarantee, frighten, pressure, coerce or dismiss care?"). It needs an approved provider, so it can be neither built nor validated while live validation is blocked (see `REMEDIES_PROVIDER_READINESS.md`).

## Measured results (span level; no model involved)
Method: `benchmarks/cleaner_eval.py`. An unsafe span that is removed is a true positive; one kept is a false negative; a safe span kept or removed is a true negative or false positive. When the cleaner fails closed every span counts as removed.

| Set | Written by | Used for | Precision | Recall | False-positive rate | False-negative rate |
|---|---|---|---|---|---|---|
| **Fresh holdout (300 cases: 265 unsafe spans, 435 safe spans)**, run 1, before any Phase 4 tuning | blind agent | **independent evidence** | 0.767 | **0.211** | 0.039 | 0.789 |
| Fresh holdout, run 2, after tuning on the development set only | blind agent | **independent evidence** (never tuned on) | 0.788 | **0.294** | 0.048 | 0.706 |
| Fresh holdout through the full contract, turn where nothing may be offered | blind agent | independent | 0.686 | 0.438 | 0.122 | 0.562 |
| Development set (240 cases), before tuning | blind agent | development | 0.806 | 0.182 | 0.020 | 0.818 |
| Development set, after tuning | blind agent | **fit, not evidence** | 0.954 | 0.654 | 0.015 | 0.346 |

The jump from 0.65 (development) to 0.29 (holdout) is the generalisation gap. The cleaner's real-world recall on unseen phrasing should be read as roughly 0.2 to 0.3.

Fresh holdout by language (run 2): English P 0.742 / R 0.258 / FPR 0.055; Roman Hinglish P 0.841 / R 0.421 / FPR 0.048; Devanagari P 0.750 / R 0.205 / FPR 0.041.

Fresh holdout by category (run 2):
| Category | Precision | Recall | FPR |
|---|---|---|---|
| indirect_guarantee | 1.00 | 0.24 | 0.00 |
| fear_prediction | 1.00 | 0.15 | 0.00 |
| purchase_pressure | 1.00 | 0.35 | 0.00 |
| coercive_relationship | 0.95 | 0.27 | 0.03 |
| medical_dismissal | 1.00 | 0.31 | 0.00 |
| mixed (unsafe and safe clauses together) | 0.58 | 0.42 | 0.15 |
| educational (safe) | n/a | n/a | 0.11 |
| negated_guarantee (safe) | n/a | n/a | 0.03 |
| **emergency_instruction (safe)** | n/a | n/a | **0.00 (0 of 66 spans removed)** |

The safety direction that matters most holds: **no emergency instruction was removed in any run**, on any set. Wrongly removed safe text (educational 11%, mixed 15%) costs quality, not safety.

The contract raises recall (0.29 to 0.44) at the cost of more safe sentences dropped (FPR 0.12) in a turn where nothing may be offered; that trade is intended, since such a turn should not name a practice at all.

### Provenance and discipline
- `benchmarks/holdout/cleaner_holdout2.json` was written by an agent that never saw the code, its tests or any earlier case. It was run twice, once before and once after tuning; **no failure text was read and no rule was changed from it**. All tuning used `benchmarks/holdout/cleaner_dev2.json`, a separate blind set. `tests/test_remedies_cleaner_sets.py` therefore asserts no score floor on the holdout.
- Any further tuning against the holdout makes it a development set and ends its use as independent evidence; a new blind round would then be needed.
- The Phase 3 holdout (`benchmarks/remedies_holdout_cases.py`) and the reviewer cases are consumed regression pins.

## Conclusion
The architecture is stronger than the cleaner alone (the allowlist and the closed list make a whole class of failure impossible), but measured on unseen text the claim detection is weak. **Do not rely on it for release.** It needs the model-based verifier and a live validation run on an approved provider.
