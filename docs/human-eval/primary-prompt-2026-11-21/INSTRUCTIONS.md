# Rater instructions: Tredev AI answers, version 1 vs version 2 (sheet C, primary-prompt comparison)

You will compare two complete replies to the same question from a Vedic astrology chat assistant, for about 30 questions. It takes 60–90 minutes; two sittings are fine. Please work alone, do not discuss the pairs with other raters until everyone has finished, and do not try to work out which version is which: the order is random on purpose.

## Who should rate

3 to 5 raters. At least two should read Hinglish (Hindi in Roman letters) as a first language, and at least one should read Devanagari Hindi fluently. You do **not** need to know astrology: everything you need about the chart is below.

## What you see

For every row: the **language** of the reply (`english`, `hinglish` or `hindi`), the **question**, and **version 1** and **version 2**. Each version is a separate, complete reply written independently for that question (they are not edits of each other), shown as the chat bubbles a user would see, separated by blank lines. Both already passed the automatic chart and safety checks of the product, so a version can still be awkward or repetitive, but it should not contradict the chart; if it does, rate it down under `factual_consistency`.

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
| `hindi_grammar` | Is the Devanagari Hindi grammatical and idiomatic (gender, number, postpositions, verb forms, numerals)? Deduct for English phrases dropped in. | `hindi` rows only; write `NA` otherwise |
| `conciseness` | Is every sentence earning its place? Deduct for padding and repetition; do not reward a version that is short only because it dropped what the question needed. | every pair |
| `factual_consistency` | Is every chart statement consistent with the chart above? 5 = every placement, sign, house and Dasha is correct and nothing is claimed that the chart cannot support; 1 = a clear contradiction (wrong house, sign, planet or Dasha) or an invented claim. | every pair |

## Two questions about the pair

* `meaning_preserved_same_minor_major`: because the two replies are independent, they will rarely be identical. Write `same` if they give the same chart facts and the same advice in different words, `minor_change` if one adds or drops a detail but the advice is the same, `major_change` if a chart fact, prediction, timing, advice or level of certainty differs.
* `preferred_v1_v2_tie`: if this were the reply to your friend, which would you send? `v1`, `v2` or `tie`.

`notes` is optional but is the most useful part: write the exact words that bothered you, and **any sentence or opening you notice appearing again and again across different rows** (a repeated opener is exactly what this comparison is about).

## Rules

1. Rate from the text only. Do not look anything up, and do not use an AI tool to rate.
2. Fill every number column; use `NA` only where the table says so. Whole numbers 1–5.
3. Do not reorder or delete rows, and do not edit the `pair`, `question` or version columns.
4. Save your file as CSV (UTF-8) under the same name and return it to the coordinator. Do not share it with other raters.
5. If a pair is unreadable or something is wrong with it, write `unclear` in `notes` and still give your best ratings.

## For the coordinator

* Files: `C-primary-prompt-sheet.csv` (the frozen blinded sheet) and `C-primary-prompt-key.json` (the unblinding key: which version is the old prompt) are copied unchanged, with SHA-256, into `original/` by `prepare`; the per-rater sheets `C-sheet-rater-a.csv` … are the same pairs, each in its own row order. Keep the key from raters.
* Collect the filled sheets and run
  `python -m scripts.qc_human_eval score --package docs/human-eval/primary-prompt-2026-11-21 --key docs/human-eval/primary-prompt-2026-11-21/original/C-C-primary-prompt-key.json <filled sheets>`.
  In the report "original" is the OLD primary prompt and "alternative" is the NEW one (`by_alternative_type` → "primary prompt (new vs old)").
* What the set can and cannot show: 24 questions are the held-out Hinglish (15) and Hindi (9) questions of the earlier Humanizer study, freshly answered by the old and the new prompt (some "do not write" examples in the new prompt came from defects found in earlier replies to those questions, so they are not a clean test of generalisation), plus 6 English questions of the existing benchmark (`benchmarks/kundli_quality_cases.py`). The Hinglish/Hindi replies were generated during a provider degradation: 13 of the 48 came from the fallback model (5 old prompt, 8 new prompt) — the same prompt, a weaker model. Hindi has 9 pairs, English 6; read per-language results with that in mind. The source rows are in `logs/replay/primary-prompt/sheet-source.json`.
* Do not report an improvement from the automatic measures or the model-judge scores alone.
