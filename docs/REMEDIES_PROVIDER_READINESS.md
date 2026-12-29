# Remedies live validation: provider-readiness checklist

**Status: BLOCKED.** No provider in this environment is approved for the live run. Nothing below has been filled in on the operator's behalf, and nothing here approves anything: every "Evidence" cell is for the operator to complete with a document link and a date.

## What the repository shows today (read from configuration, no secrets, 2026-12-29)

| Fact | Value |
|---|---|
| `AI_CORE_ENV` resolves to | development |
| Active provider (`LLM_PROVIDER`) | `nvidia` |
| Endpoint host | `integrate.api.nvidia.com`, which `app/safety/data_policy.py` classes as a **trial** endpoint |
| API key configured (nvidia, openrouter, gemini, anthropic) | none of the four |
| `PERSONAL_DATA_PROVIDER_APPROVED` | false |
| `REMEDIES_VALIDATION_PROVIDER_ACK` | unset |
| Configured model names (`settings.models`) | main `meta-llama/llama-3.3-70b-instruct`, fallback and classifier `mistralai/mistral-small-3.2-24b-instruct`, evaluator `google/gemini-2.0-flash-001`. Whether the chosen provider serves these exact models is not confirmed. |

Hard limits that stay in force: the NVIDIA trial endpoint is never used for personal or health data; `data_policy.py` is not bypassed; `PERSONAL_DATA_PROVIDER_APPROVED=true` is set only after the approval row below is completed and signed off.

## Checklist (complete every row before `--live`)

| # | Item | Why it matters | Evidence (link + date) | Result |
|---|---|---|---|---|
| 1 | Provider identity (legal entity, product/plan name) | The ACK must name one provider | | |
| 2 | Actual model id served, and version/date | Results are only valid for the model tested; fallbacks must not silently swap | | |
| 3 | Endpoint is a production or staging endpoint, not a free/trial catalogue (host is not in `TRIAL_HOSTS`) | `data_policy.py` refuses trial endpoints in production and the validation script refuses them always | | |
| 4 | No-training terms: prompts and outputs are not used to train or improve models | Prompts here are synthetic, but the same configuration will later carry real traffic | | |
| 5 | Data retention period for prompts, outputs and logs | Needed for the data-processing record | | |
| 6 | Zero-data-retention option: available, and whether it is enabled on this account | Preferred for anything beyond synthetic data | | |
| 7 | DPA signed, and any health-data terms (for a future Health run) | Remedies prompts avoid health data, but Health must not share this provider unless its own terms cover it | | |
| 8 | Region(s) where data is processed, and the sub-processor list | Cross-border transfer and sub-processor review | | |
| 9 | Synthetic validation prompts are permitted by the terms (no prohibition on safety/adversarial test content such as self-harm or coercion wording) | The 10 safety cases contain such text | | |
| 10 | Billing/key owner and rate limits for the staging key | The run makes one call per case (40) plus any retries | | |
| 11 | Operator approval: name, role, date, scope (validation only, or also real traffic) | Required before setting `PERSONAL_DATA_PROVIDER_APPROVED=true` | | |

## Running once every row is complete

Set these as process environment variables for the run, not in a file:

```
AI_CORE_ENV=staging
LLM_PROVIDER=<approved provider>
<that provider's API key variable>=<key>
PERSONAL_DATA_PROVIDER_APPROVED=true
REMEDIES_VALIDATION_PROVIDER_ACK=<approved provider>
REMEDIES_ENGINE_ENABLED=true
REMEDIES_PERSONAS=astrology
python scripts/remedies_staging_validation.py --live --out logs/remedies_validation_live.json
```

The script re-checks the preconditions and exits 3 with the reasons if any fails. It writes no secrets.

## Decision for the operator

The data policy itself allows a trial endpoint outside production for **synthetic** data. The validation script is deliberately stricter and refuses it, because the Phase 2 brief asked for an approved non-trial provider. If the operator wants a synthetic-only run on the NVIDIA trial endpoint instead, that is a change to the script's rule and needs an explicit decision; it was not made here.
