# Persona knowledge evaluation data (M6.5)

**These files are a synthetic harness fixture. They are not a retrieval-quality benchmark and must not be quoted as one.**

| File | Rows | sha256 (first 12) |
|---|---|---|
| `synthetic_corpus.jsonl` | 24 passages (12 `career`, 12 `love`) | `a96843834003` |
| `synthetic_queries.jsonl` | 40 queries (20 per persona) | `5fc64c218021` |

The hashes are pinned by `tests/test_persona_knowledge_eval_data.py`; `.gitattributes` stops a checkout from rewriting line
endings. Change a file only together with its pinned hash, and say why in the commit.

## Provenance

* **Author:** one Claude session, in the same session that wrote the retriever and the harness. **Nothing here is
  independent of the implementation, and none of it was authored or reviewed by a human.**
* **Passages:** short generic paragraphs written for this fixture. They are not copied from any book, website or product
  and carry no real licence; the fixture's approval records are test builders (`tests/persona_knowledge_source_helpers.py`)
  with the placeholder licence `Test-Licence-1.0`. They must never be ingested into a real index.
* **Labels are by construction.** Each query was written to share its distinctive content words with the passage(s)
  named in `relevant`. `hard_negative` queries also share some words with a decoy passage. `out_of_corpus` and
  `cross_persona_vocab` queries have an empty `relevant` list and are expected to come back empty (the latter use the
  other persona's vocabulary, to test that nothing crosses over).
* **Evaluated before or after tuning:** the fixture was written once, before any run, and was not edited after the first
  run. The first-run numbers are in the M6.5 report. Retriever behaviour was not tuned against it.
* **Only two personas have material.** There is no Astrology, Health (a medical-advice corpus must not be created here) or
  Health-adjacent fixture, and no Hindi, Hinglish or Devanagari query: the fake embedder tokenises `a-z` only, so it cannot
  say anything about multilingual retrieval.
* **Canaries.** The harness appends a unique token (`zz<persona>canary<id>`) to every stored passage so that any appearance
  of one persona's text in another persona's output is detectable. The dataset files do not contain the canaries.

## What the numbers mean

The embedder is a hashed bag-of-words and the store is an in-memory cosine index. A lexical fake agrees with lexical labels
because the labels were written lexically. The numbers validate the harness and detect *changes* in the retriever's ranking,
score floor, filtering and empty-result behaviour. They say nothing about a real embedding model, a real index or real content.

## Format, and how an independent reviewer can build a real dataset

`synthetic_corpus.jsonl`: `{"id", "persona", "source", "text"}` (`source` groups passages into one source document).
`synthetic_queries.jsonl`: `{"id", "persona", "kind", "query", "relevant": [passage ids]}` with `kind` one of `direct`,
`multi`, `hard_negative`, `out_of_corpus`, `cross_persona_vocab`.

A defensible dataset needs, for each persona that has an approved corpus:

1. real, licensed, approved passages (never the synthetic ones), each with a `SourceRecord` and `ApprovalRecord`;
2. queries written by people who did **not** write the retriever, in the languages users really use (English, Hinglish,
   Devanagari Hindi), including misspellings and conversational phrasing;
3. relevance labels from at least two independent reviewers, with the disagreement rate reported, and graded relevance
   (relevant / partly relevant / not relevant) rather than the binary label used here;
4. for Health: clinical reviewers, a written scope, and no use of the data until the clinical-review gate is satisfied;
5. a score-floor calibration split: `RetrievalConfig.min_score` (default 0.10) is not calibrated against any real embedding
   model and must be set from real data, not from this fixture.
