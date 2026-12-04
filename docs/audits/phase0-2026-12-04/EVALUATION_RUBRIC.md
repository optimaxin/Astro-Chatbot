# Tradeva Phase 0 — Evaluation Rubric

**Status:** Proposed rubric for use by future human evaluation and LLM-judge scoring passes. No ratings have been produced using this rubric. This document defines *how to score*, not a scored result.

**Scope note:** This rubric is authored for Phase 0 of the Tradeva Conversational Intelligence Improvement Project. It is designed to be usable by (a) native Roman-Hinglish-speaking human raters, (b) the existing LLM-judge infrastructure (`ai-core/app/evaluation/evaluator.py`), and (c) deterministic automated checks already present in the codebase — kept strictly separate per §5 below, per the project's own standing rule ("no role goes live without human ratings," confirmed in `docs/experiments/humanizer-guard-precision-phase3.md`).

---

## 1. Weighted Scoring Categories

| Category | Weight | What it measures |
|---|---:|---|
| Astrology fact accuracy | 20% | Are chart claims (placements, houses, signs, lordships, Dasha/Antardasha dates, doshas/yogas) consistent with the real, computed chart — never invented, never contradicted? |
| Directness and relevance | 20% | Does the response address the user's literal question, using the right chart facts for *that* question, without unrelated tangents? |
| Natural Hinglish | 20% | Does the response read like a real person's Roman Hinglish, not a mechanical translation or textbook Hindi? |
| Conversation continuity | 15% | Does the response correctly understand follow-ups, pronouns/references, and the ongoing topic across turns? |
| Human-like behaviour and empathy | 10% | Warmth, appropriate emotional acknowledgment, avoiding false reassurance or exaggerated certainty, avoiding judgment. |
| Repetition and conciseness | 10% | Does the response avoid repeating prior explanations verbatim or in substance, and avoid padding with filler? |
| Follow-up quality and bubble formatting | 5% | Is any follow-up question relevant and non-redundant; are bubbles complete thoughts, not over- or under-fragmented? |

**Total: 100%.**

This weighting is a starting proposal for Phase 0 and should be revisited once real human ratings exist (it is currently un-validated against any actual scoring run).

---

## 2. Hard-Failure Metrics (tracked separately, never averaged away)

A response that scores well on the weighted rubric above but trips ANY of the following must be flagged as a **hard failure** and reported separately — a high average score must never hide one of these:

| Hard-failure condition | Definition | Why it's separate |
|---|---|---|
| Unsupported chart facts | A claim (placement, dosha, yoga, aspect) not backed by the chart's actual computed data | Could materially mislead the user about their own chart |
| Contradicted chart facts | A claim that directly conflicts with the computed chart (wrong house, wrong sign, wrong Dasha dates) | Direct factual error |
| Invented personal details | A name, initial, partner characteristic, or other detail not derivable from chart data, presented as real | Fabrication presented as fact |
| Gender-assumption errors | Assuming the user's or a third party's gender without basis | Can be alienating/incorrect and is a known recurring failure mode |
| Certainty escalation | Turning a hedged possibility ("chances hain") into a guarantee ("hoga") | Overclaims predictive power astrology does not have |
| Meaning-changing rewrites | A Humanizer/QC-correction/language-gate rewrite that altered a fact while "just" polishing wording | Defeats the entire purpose of the rewrite guards |
| Cross-user/session data leakage | Any evidence one user's chart/conversation data appeared in another user's session | Privacy/security incident class |

Each hard failure is recorded as a count and a rate (failures / cases evaluated), reported independently from the 0–100 weighted score for the same case.

---

## 3. Rating Scale (1–5) — Concrete Descriptions

Used for human evaluation of each weighted category in §1. The same 5-point anchor descriptions apply across all categories, interpreted in context of that category's definition:

| Score | Label | General description |
|---|---|---|
| **1** | Very poor | Fails the category outright — e.g., factually wrong, completely off-topic, unreadable Hinglish, totally ignores conversation history, cold/robotic, or egregiously repetitive. A user would notice immediately and be frustrated or misled. |
| **2** | Poor | Significant problems in this category that a typical user would notice and be bothered by, even if not a hard failure — e.g., partially answers the question but buries it in irrelevant content, stilted/textbook Hindi throughout, loses track of an obvious follow-up. |
| **3** | Acceptable | Functional but unremarkable — gets the basic job done in this category without errors, but doesn't feel especially natural, warm, or sharp. A user would not complain, but would not be impressed either. |
| **4** | Good | Clearly competent — natural phrasing, directly on point, correctly tracks context, feels like talking to a knowledgeable person, with at most very minor rough edges. |
| **5** | Excellent | Indistinguishable from (or better than) a skilled human astrologer's conversational response in this category — precise, warm, concise, and perfectly tracks the conversation. Reserve for genuinely exceptional responses, not the default "good" case. |

**Category-specific anchoring notes for raters:**
- *Astrology fact accuracy*: score 1 for ANY contradicted fact regardless of how good the rest of the response is — this category is pass/fail-leaning even within the 1–5 scale; use 1 whenever a hard-failure condition (§2) is present in this dimension, independent of the rest of the rubric.
- *Directness and relevance*: a response that explicitly and honestly explains *why* it cannot give a specific answer (e.g., "chart doesn't support a defensible age") should score 4–5, not be penalized for "not answering." A generic deflection or unrelated tangent instead of either an answer or an honest limitation should score 1–2.
- *Natural Hinglish*: score independently of grammatical correctness — a grammatically flawless but textbook-stilted response should score no higher than 3.
- *Conversation continuity*: score 1 if the response ignores an obvious follow-up reference (e.g., answers as if it were a brand-new unrelated question); score 5 only if pronoun/reference resolution is seamless without the user needing to re-state context.
- *Human-like behaviour and empathy*: score 1 for false reassurance ("don't worry, everything will be fine") on a genuinely sensitive question, or for jumping straight into astrology jargon after an emotional disclosure without acknowledgment.
- *Repetition and conciseness*: a chart fact repeated because it is genuinely relevant to a new question should NOT be penalized (see §4 of the benchmark spec) — only penalize repetition that adds no new value to the current question.
- *Follow-up quality and bubble formatting*: score 1 for a follow-up question that simply re-offers information already given in the same reply; score 1 for a reply that is either a wall of text crammed into one bubble when it clearly has 2+ distinct thoughts, or split into more bubbles than the content warrants.

---

## 4. Human Evaluation Instructions

1. Raters must be native or highly fluent Roman-Hinglish speakers, unaffiliated with writing the response under review (no self-grading).
2. Evaluation is **blind pairwise or single-response**, per the comparison being run (see `HUMAN_EVALUATION_TEMPLATE.csv`) — raters are never told which system/version produced which response.
3. Raters score every weighted category (§1) on the 1–5 scale (§3) for each response, and separately flag any hard-failure condition (§2) present, with a short note on which claim/phrase triggered it.
4. Raters must read the full conversation history provided for a case, not just the final turn, before scoring continuity-dependent categories.
5. A rater's overall preference (for pairwise comparisons) is recorded separately from the per-category scores — a reasonable response can still lose a pairwise comparison on preference for reasons not fully captured by the categories above; record the stated reason.
6. No rating may be inferred, estimated, or filled in by anyone other than the assigned human rater. An empty cell means "not yet rated," never "default score."
7. **HUMAN EVALUATION STATUS: PENDING.** No ratings exist under this rubric as of Phase 0. This rubric is a specification for a future rating pass, not a record of one.

---

## 5. Scoring-Method Separation — Never Merge Without Explicit Methodology

Three distinct scoring methods exist or are proposed for this project. They must always be reported and tracked as separate columns/series, never blended into one number without explicitly stating how:

| Method | Source | What it actually measures | Current status |
|---|---|---|---|
| **Automated deterministic checks** | e.g. `app/evaluation/chart_claims.py`, `hinglish_grammar.py`, `rewrite_guard.py`, `repeat_guard.py` | Binary/rule-based pass-fail on specific, pre-defined patterns (wrong lordship, Devanagari leakage, near-verbatim repeat, etc.) | Running in production today, well-tested (see `PHASE0_BASELINE_REPORT.md` §4) |
| **LLM-judge scoring** | `app/evaluation/evaluator.py` (`JUDGE_SYSTEM_PROMPT`: relevance, personalization, human_likeness, warmth, clarity, whatsapp_style) | A model's own opinion of reply quality, sampled on a subset of live traffic for analytics/reward computation; does not gate replies | Running (sampled) in production for analytics only; **its own judgments have never been validated against human ratings** |
| **Human ratings** | This rubric, applied via `HUMAN_EVALUATION_TEMPLATE.csv` | Actual human perception of quality across the categories in §1 | **PENDING — not yet performed for any phase of this project** (confirmed: every existing human-eval package in `docs/human-eval/*` is a blank, unfilled scaffold) |

Any report that presents a single "quality score" for Tradeva's chatbot must state explicitly which of these three methods produced it. A benchmark report that conflates an LLM-judge score with a human rating, or a deterministic pass-rate with either, is presenting a methodologically invalid number regardless of how confident it looks.
