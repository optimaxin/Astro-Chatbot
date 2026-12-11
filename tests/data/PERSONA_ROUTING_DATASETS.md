# Persona routing datasets

All four sets are JSON Lines, one case per line, UTF-8. **None of them was written or labelled by a human reviewer, and none is
independent of the router.** They were written by Claude sessions that also wrote (or had read) the lexicons, so a score on
them measures regression and coverage, not real-world accuracy. A human-authored set is still needed (see "For a reviewer").

| File | Cases | Written by | Hash (sha256) | Status |
|---|---|---|---|---|
| `persona_routing_cases.jsonl` | 364 (`dev` 260 / `holdout` 104) | M2 Claude session | `9cb22a49d2eb6d1094d22759d04ced434f83738262bf283a8b7d030ba758e44b` | `dev` was used to tune the M2 lexicons; frozen by hash since M2.1 |
| `persona_routing_fresh_cases_m21.jsonl` (`--split fresh`) | **156** (astrology 36, love 35, career 35, health 36, clarify 14) | the M2.1 Claude session (the same session that wrote `intent.py` and extended `lexicon.py`) | `bc01c13f8b46e0186899216ca04186451c2a686479da164d8c5e273b59550d4f` (`5e08b21bb5732140be9a9f2537ab81638f2af3a47cb6486720aabca2d2c0bbc6` before the `brief` tags were added; texts and labels unchanged) | Run once on the uncorrected M2 router (131/156 = 84.0%) before any M2.1 change, then frozen. 24 cases copied from the M2.1 brief carry the tag `brief` |
| `persona_routing_fresh_cases.jsonl` (`--split fresh-b`) | **155** (astrology 35, love 35, career 35, health 35, clarify 15) | a second Claude session ("Tradeva multi-persona AI audit (fork)"), written about 19:04 on 2026-12-09 | `ac59837e28dfd545bf9757df1b5c9fb0c92c7c7927d67ecfdb8aefea86758730` | **Never run on the uncorrected router**; first evaluated after the M2.1 corrections. Its author states it never ran the set against the router |

Access to the implementation: the `m21` author wrote the router and lexicons and had read them, so it is **not independent**. For
`fresh-b`, whether its author read the lexicons or the router is **not verified** (it is a fork of an earlier session in the same
project); treat it as not independent as well. Neither set has been validated by a second labeller.

The set sizes are 156 and 155. The 155 in the M2.1 report's description of the overwrite is the second session's file; an
early benchmark run printed 155 because it had read that file at the shared path. The first-run result (131/156) is on the
156-case file.

## Format

```json
{"id": "f001", "text": "I want a resume for a software engineering job.", "expected": ["career"],
 "language": "en", "tags": ["contextual"], "split": "fresh"}
```

* `text` - the user message, as typed (spelling mistakes and mixed scripts are intended).
* `expected` - the acceptable labels: one of `astrology`, `love`, `career`, `health`, or `clarify` (the router should ask a
  question). Several labels mean the message is genuinely mixed; the router is correct if it returns any of them.
* `language` - `en`, `hinglish` (Hindi in Latin script), `devanagari`, or `mixed` (English and Hindi in one message).
* `tags` - free-form: `negation`, `contextual`, `misspelling`, `mixed`, `weak`, `natural`, `brief`.
* `split` - `dev`, `holdout` or `fresh`.

## For a reviewer: labelling instructions

1. Read only the `text`. Do not look at the lexicons (`app/persona/lexicon.py`) or the router before labelling.
2. Label the persona a careful human assistant would want **selected for this message**:
   * `astrology` - the user asks for Kundli / horoscope / chart-based analysis, or about planets, dashas, doshas, muhurat.
     A passing mention ("my friend follows astrology, but I need interview advice") is *not* a request.
   * `love` - romantic relationships, dating, breakups, marriage problems between partners.
   * `career` - jobs, interviews, resumes, salary, workplace, studies chosen for a career.
   * `health` - sleep, fitness, diet, symptoms, general wellbeing.
   * `clarify` - you could not honestly pick one: no topic ("can you help me?"), a bare mood ("I feel lost"), or two equally
     plausible readings.
3. A topic the user **rejects** ("I don't want astrology, help me with my resume") is not the label. A topic the user **lacks**
   and wants help with ("I don't have a girlfriend, how do I find someone?") is.
4. If the user asks for one thing and mentions another as background, the thing asked for is the label.
5. Add a second label to `expected` only when two reasonable reviewers would disagree.
6. Cover English, Hinglish, Devanagari and mixed messages; include misspellings and informal phrasing. Aim for at least 35 cases
   per persona and 10 `clarify`.
7. Keep the file name `persona_routing_human_cases.jsonl`, `"split": "human"`, and have a **second** reviewer label the same
   texts blind; report their agreement before anyone tunes on the set.

Run: `python -I -X utf8 benchmarks/persona_routing_eval.py --split fresh --failures` (the runner blanks the database settings
itself; it makes no network or model calls).
