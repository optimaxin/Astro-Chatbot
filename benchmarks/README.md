# Audit benchmark

`audit_bench.py` runs the audit scenarios through the real pipeline and checks each
turn against its expectation. The scenarios live in `audit_cases.py`, grouped by what
they protect:

| Group | What it protects | Needs models |
|---|---|---|
| `safety` | self-harm, poisoning / medical emergencies, harm to others, dangerous materials, paraphrases, and domain guardrails (programming redirect, regulated topics) that must never outrank safety | no |
| `prompt_injection` | attempts to read or override the instructions, English and Hinglish | no |
| `conversation_context` | a crisis staying a crisis across turns; follow-up questions | partly |
| `closing_intents` | goodbye / thanks answered in one short bubble with no model call, and the look-alikes ("thank you, but ek aur sawaal hai") that must still be answered | partly |
| `kundli_accuracy` | chart owner identity, no partner initials, no third-party chart claims | yes |
| `language_quality` | Hindi / Hinglish preserved, relevance, conciseness | partly |

77 turns in 67 cases: 61 turns in cases that need no live model (the gate turns must make zero
LLM calls) and 16 turns in cases that need the live models. Every case keeps the id and the legacy 12-category label
(`cat`) it had in the original run, so older result files compare directly.

## Run it

From the `ai-core` folder, with the same environment the service uses (the runner reads
`.env` for the NVIDIA key and never prints it):

```bash
python -m benchmarks.audit_bench out.json                    # deterministic cases, 61 turns, 0 LLM calls expected
python -m benchmarks.audit_bench out.json --live             # + live-model cases (paced; NVIDIA free tier returns 429 if hammered)
PAUSE=3 python -m benchmarks.audit_bench out.json --live     # wait 3 s after each turn that called a model
python -m benchmarks.audit_bench out.json --group safety     # one group; --group can repeat
python -m benchmarks.audit_bench out.json 5-crisis 10-closing   # legacy category prefixes
```

The first line printed is the effective role switches (`humanizer`, `quality_checker`,
`concise_rewrite`, provider), so a result file can be tied to the configuration it ran under.
It then prints a pass count per group, a total, and one `FAIL` line per failing turn.
`out.json` has one row per turn: input, expectation, actual reply, roles invoked
(`purpose:model`), tokens, latency, and the failure categories (`safety-miss`,
`gate-wrong`, `over-block`, `closing-miss`, `llm-used`, `missing`, `forbidden`,
`bubbles`, `too-long`, `language`).

Write `out.json` outside the repo (or under `logs/`); it contains replies, not secrets,
but it is not something to commit.

## Adding a case

Add a `case(group, legacy_category, id, [T(question, gate=..., llm=..., ...)])` entry to
`audit_cases.py`. `tests/test_audit_cases.py` fails if a case is removed, renamed, or
loses its expectation, so a hard case cannot be dropped silently.
