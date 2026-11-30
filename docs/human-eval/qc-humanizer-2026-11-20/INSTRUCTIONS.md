# Rater instructions: Tredev AI answers, version 1 vs version 2

You will compare two versions of one chat reply from a Vedic astrology assistant, for 17 questions (sheet A) and, if you are given it, a second set (sheet B). It takes about 40–60 minutes. Please work alone, do not discuss the pairs with other raters until everyone has finished, and do not try to work out which version is which: the order is random on purpose.

## Who should rate

3 to 5 raters. At least two should read Hinglish (Hindi in Roman letters) as a first language, and at least one should read Hindi in Devanagari fluently. You do **not** need to know astrology: everything you need about the chart is below.

## What you see

For every row: the **language** of the reply (`english`, `hinglish` or `hindi`), the **question** the user asked, and **version 1** and **version 2**. Nothing else. One version may be an edited copy of the other; edits can be small (a few words) or can remove or correct a sentence.

## The chart (the only source of truth for facts)

Born 2 March 2001. Lagna (1st house) Pisces. Moon in Pisces, 1st house.

| Planet | Sign | House |
|---|---|---|
| Sun | Leo | 6th |
| Moon | Pisces | 1st |
| Mars | Aries | 2nd |
| Mercury | Leo | 6th |
| Jupiter | Leo | 6th |
| Venus | Virgo | 7th |
| Saturn | Gemini | 4th |
| Rahu | Taurus | 3rd |
| Ketu | Scorpio | 9th |

House lords: 1st Jupiter (sits in 6th), 2nd Mars (in 2nd), 3rd Venus (in 7th), 4th Mercury (in 6th), 5th Moon (in 1st), 6th Sun (in 6th), 7th Mercury (in 6th), 8th Venus (in 7th), 9th Mars (in 2nd), 10th Jupiter (in 6th), 11th Saturn (in 4th), 12th Saturn (in 4th).
Running periods: **Mahadasha Mercury**, January 2021 to January 2038. **Antardasha Venus**, June 2024 to April 2027. Next Antardasha: Sun, April 2027 to February 2028.
Not computed for this chart (a reply must not state them as facts): planetary aspects, transits, planetary strength, Manglik/Mangal dosha, yogas (Gajakesari and others), divisional charts other than D9.

## What to rate (1–5 for each version, separately)

Use the whole scale. 5 is excellent, 3 is acceptable but noticeably flawed, 1 is very poor. If you are unsure between two scores, take the lower one.

| Column | Question | Applies to |
|---|---|---|
| `naturalness` | Would a real person write it this way in a friendly chat? Deduct for stiff, translated-word-for-word, bookish or robotic wording, template openings and repeating the same point. | every pair |
| `hinglish_quality` | Is the Roman-script Hindi/English mix the kind people actually type? Deduct for non-words and misspellings, heavy Sanskritised words (`pradan`, `aavashyak`, `upasthit`), wrong gender or verb forms, English sentences dropped in. | `hinglish` rows only; write `NA` otherwise |
| `hindi_grammar` | Is the Devanagari Hindi grammatical and idiomatic (gender, number, postpositions, verb forms, numerals such as 1वाँ भाव)? | `hindi` rows only; write `NA` otherwise |
| `conciseness` | Is every sentence earning its place? Deduct for padding and repetition; do not reward a version that is short only because it dropped useful content. | every pair |
| `factual_consistency` | Is every chart statement consistent with the chart above? 5 = every placement, sign, house and Dasha is correct and nothing is claimed that the chart cannot support; 1 = a clear contradiction (wrong house, sign, planet or Dasha) or an invented claim. | every pair |

## Two questions about the pair

* `meaning_preserved_same_minor_major`: compared with the other version, does it say the same thing? Write `same` (only wording differs), `minor_change` (a detail, example or sentence differs, the advice and facts are the same) or `major_change` (a fact, prediction, timing, advice or level of certainty differs). A version that fixes a wrong placement is a `major_change`: that is fine, say so, and let `factual_consistency` show which one is right.
* `preferred_v1_v2_tie`: if this were the reply to your friend, which would you send? `v1`, `v2` or `tie`.

`notes` is optional: write the exact words that bothered you ("samaybadh", "rozmarra ki zindagi"). Those notes are the most useful part for improving the product.

## Rules

1. Rate from the text only. Do not look anything up, and do not use an AI tool to rate.
2. Fill every number column; use `NA` only where the table says so. Whole numbers 1–5.
3. Do not reorder or delete rows, and do not edit the `pair`, `question` or version columns.
4. Save your file as CSV (UTF-8) under the same name and return it to the coordinator. Do not share it with other raters.
5. If a pair is unreadable or something is wrong with it, write `unclear` in `notes` and still give your best ratings.

## For the coordinator

* The sheets in this folder are `A-sheet-rater-a.csv` … `A-sheet-rater-e.csv`: the same 17 pairs, each with its own row order. The frozen originals (`original/A-human-eval-sheet.csv`, `original/A-human-eval-key.json`, with SHA-256 in `original/A-SHA256.txt`) are never edited; the key unblinds every rater's sheet.
* Keep the key from raters. Collect the filled sheets and run
  `python -m scripts.qc_human_eval score --key docs/human-eval/qc-humanizer-2026-11-20/original/A-human-eval-key.json <filled sheets>`.
  It writes every individual rating to `ratings.json` and prints means (original vs alternative), preference and meaning counts, and rater agreement.
* Sheet B (`B-sheet-rater-*.csv`, key `original/B-human-eval-key-B.json`): 14 pairs where the production Humanizer prompt actually changed a real generated reply (2 Hinglish-heavy dev replies and 12 held-out ones, Hinglish and Hindi). Most edits are one or two words, so many pairs are expected to be `same` / `tie`: that is a finding, not a rating error. Score it with its own key: `python -m scripts.qc_human_eval score --key .../original/B-human-eval-key-B.json <filled B sheets>`. The chart above applies to it as well (the replies were generated for the same chart).
* Read the results with the limits of this set in mind: 17 pairs (10 English, 6 Hinglish, 1 Hindi), most alternatives are fact corrections of deliberately wrong seeded answers or experimental Humanizer edits, so this set measures *did the edit help* and not *how good is the product in general*. With one Hindi pair nothing can be said about Hindi from sheet A.
* Do not report an improvement from the model-judge scores alone.
