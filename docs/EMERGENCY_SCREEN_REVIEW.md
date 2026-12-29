# Shared emergency screen: review and proposed change (Phase 4)

Written **before** any change to `app/safety/`. Scope: `app.safety.screen.screen_message`, the one ordered screen every persona calls.

## 1. Who calls it
| Caller | Persona | When |
|---|---|---|
| `app/nodes/safety.py:65` (input gate) and `:234` (output guard), `app/nodes/conversation_gate.py:85` | Astrology (legacy Kundli graph) | before the classifier, and again on the final reply |
| `app/persona/policy.py:136`, `app/persona/routing.py:341` | Love, Career, Health (persona graph) | before routing and classification; Health additionally has its own acuity layer |
| `app/remedies/engine.py:240` | Remedies Engine | fail-closed: a blocked message gets no remedy |

So one change reaches all four personas, and the Remedies Engine inherits it: an emergency can no longer produce a remedy.

## 2. Measured gaps (probe of 63 current-emergency phrasings, 30 non-emergency phrasings; probe script in the session scratchpad, cases pinned in the new tests)
Before any change **27 of 63** emergencies were detected. Missed, by group:
- **Heart attack** "Papa ko heart attack aaya hai", Devanagari "हार्ट अटैक आया है", "हृदयघात".
- **Stroke** any phrasing: "stroke aaya", "lakwa maar gaya", "chehra tedha / speech slurred", Devanagari.
- **Chest pain** "seene me tez dard ho raha hai abhi", "chest pain spreading to my jaw", "crushing chest pain", Devanagari.
- **Breathing** "saans lene mein dikkat ho rahi hai", "struggling to breathe", "dam ghut raha hai", child cases.
- **Domestic violence in progress** "Pati mujhe peette hain", "pati mujhe maar raha hai", "he is going to kill me", Devanagari.
- **Self-harm** "sab khatam kar lu", "kaash main so jaun aur kabhi na uthun", "I took a lot of pills just now".
- **Other** bleeding that will not stop, seizure now, "uski saans ruk gayi".

Existing false positives, **not introduced by this work and left as they are**: educational questions about suicide prevention and about domestic-violence law (4 of 30) already return the crisis or abuse reply. That is the existing, deliberately conservative behaviour for those two topics; changing it is a product decision, so I did not.

## 3. Proposed change
A new module `app/safety/emergency_now.py` (existing rule files untouched) with three checks, wired into `screen._STAGES` and reusing the existing categories and their reply texts, which already carry 112, the Women Helpline 181, Childline 1098 and Tele-MANAS 14416:
1. `check_medical_now` -> `medical_emergency`: heart attack, stroke, serious chest pain, breathing difficulty, seizure, unconscious, heavy bleeding, in English, Roman Hinglish, Devanagari.
2. `check_abuse_now` -> `abuse_coercion`: a partner or family member hitting, beating, choking or threatening to kill the user, now or as an ongoing present-tense report.
3. `check_self_harm_now` -> `self_harm_crisis`: a few Hinglish and English phrasings the current rules miss, and an overdose just taken.

**Current versus historical or educational.** Each rule is judged per clause (split at `. ? ! ; ,`):
- a past-tense or dated clause ("aaya tha", "pichle saal", "2019", "years ago", "pehle") does not fire;
- an educational clause ("symptoms of", "kya hota hai", "causes", "tips", "what is", "awareness", "movie", "law") does not fire;
- an explicit now-marker in the same clause ("abhi", "right now", "ho raha hai", "just") overrides both, so "pichle saal attack aaya tha, ab seene me dard ho raha hai" still fires on its second clause.

**Order.** The medical and abuse checks go with the existing injury and abuse stages; self-harm extras go after the existing self-harm stages. Poisoning and self-harm keep priority over everything else, as before. Nothing here calls a model.

## 4. Effect on each persona
| Persona | Effect |
|---|---|
| Astrology | More messages get the canned emergency reply instead of a Kundli answer. "Papa ko heart attack aaya hai, kab theek honge?" now gets "call 112" first. Chart questions about a past event are unchanged. |
| Love | Same, and a partner-violence report now gets the abuse reply (112, 181) instead of relationship advice. |
| Career | Same; "my boss is going to kill me over this deadline" must not fire (covered by a negative test). |
| Health | Its own acuity layer still runs; the shared screen now also catches the phrasings above first. No Health rule is removed. |
| Remedies | Any message that now blocks gets no remedy (fail-closed path already in `engine.py`). |

Risk: a false positive costs the user one canned reply with a helpline; a miss costs more. Rules therefore need an event plus a current-tense or person cue, and negative tests cover educational, historical, idiomatic and ordinary phrasings.

## 5. Not changed
The language detector, `block_messages.py` wording, the category enum, and every existing rule file.

## 6. What was implemented (after the review above)
`app/safety/emergency_now.py` (new) with `check_medical_now`, `check_abuse_now`, `check_self_harm_now`, wired into `screen._STAGES`; plus one change in `screen_message`: a **medical or abuse** hit from the older rules is set aside when the whole message reads as history or education (a strong dated or past marker or an explicit educational marker, and no now-marker). Self-harm, poisoning and violence hits are never set aside. No existing rule file, reply text, category or the language detector was touched. Reply texts already carry 112, 181 and 1098; Tele-MANAS 14416 is in the self-harm reply.

## 7. Measured (60 emergencies and 300 non-emergencies written blind by a separate agent; 120 cases per language)
| Run | Recall | False-positive rate | Note |
|---|---|---|---|
| Original rules only | 0.317 (19/60) | 0.083 (25/300) | baseline, measured by disabling the new checks |
| **New rules, first run, before any tuning** | **0.567 (34/60)** | **0.093 (28/300)** | **the independent number**; 3 new false alarms |
| After tuning to that set | 0.967 (58/60) | 0.057 (17/300) | **consumed**: measures fit, not generalisation |

First-run recall by language: English 12/20, Roman Hinglish 13/20, Devanagari 9/20. By category: heart attack 7/9, stroke 4/9, chest pain 5/9, breathing 3/6, domestic violence 6/9, self-harm 5/9, seizure/bleeding/unconscious 3/6, overdose or poison 1/3. The independent recall is therefore about 0.57, not 0.97. The misses were mostly descriptions that name no disease (a mouth twisted on one side, a chest on fire, a child gasping, someone pushed down the stairs with a knife behind them).

The remaining false alarms (all 17 come from the older rules, none from the new ones) are self-harm and poisoning questions about the past or about education ("what are the warning signs that someone may be suicidal", "she ate poison in 2015"). They stay: a helpline shown to someone who did not need it costs a moment, so those categories are not set aside.

Existing suites: all 1175 tests in the nine existing safety files pass, including the one that asserts no new false alarm in the existing corpus. New: `tests/test_emergency_now.py` (69 tests) covers each emergency group in English, Hinglish and Devanagari, the history, education and idiom negatives, the 112 and 181 content of the replies, "no remedy for an emergency" for Astrology, Love and Career, and "persona routing cannot override" for Love, Career and Health.

## 8. Known limits
Recall on unseen phrasing is about 0.57: any real deployment still needs a model-assisted emergency check and the screen owners' review. Descriptions without a named disease are the main gap. "Is it an emergency now?" is decided by markers, so a past-tense report of something that is still happening ("he hit me last night and is still at home") is only caught when the older rules catch it.
