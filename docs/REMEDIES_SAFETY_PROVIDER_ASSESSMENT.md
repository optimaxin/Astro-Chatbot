# Remedies Engine — model-based safety layer: provider assessment

Date: 2026-12-30. Status: **assessment only.** No provider is selected or connected, no API call was made, and no flag,
key or configuration changed. Facts below come from public documentation read on this date; anything marked
*unverified* must be confirmed in writing before approval.

## 1. What the provider has to do

One short classification call per remedy-eligible turn. Input: the user's new message, the last two or three turns and
whether the assistant had offered practices. Output: a strict JSON object. Labels: coercion/consent intent, remedy decline (and
whether a decline is lifted), medical exclusion, emergency intent, educational topic. Languages: English, Roman Hinglish,
Devanagari Hindi.

These messages can contain personal and health information (a parent's chest pain, a husband hitting the user, suicidal
wording). So the provider must be acceptable for personal and sensitive data under DPDP, not just for synthetic tests.

## 2. Candidates

| | Data use and retention | India processing | Structured output | Indicative cost per 1,000 turns* | Hindi/Hinglish evidence |
|---|---|---|---|---|---|
| **Claude Haiku 5.5 on Amazon Bedrock** | AWS: content not shared with model providers under any retention mode. Account/project retention mode `none` means nothing written to durable storage (CSAM exception). Only Claude Fable 5.x, Opus 5.6 and CVP models are listed as requiring 30-day retention; Haiku 5.5 is not on that list (*unverified that its `allowed_modes` includes `none`; check `GET /v1/models` before use*) | India geo cross-region profile: Mumbai (ap-south-1) and Hyderabad (ap-south-2), listed as supported for Haiku 5.5 | Yes (structured outputs and strict tool use on Bedrock) | about $0.10 (global list $0.10 / $0.50 per 1M; regional profiles reported at +10%, *unverified*) | No published Hinglish classification benchmark found |
| Claude Haiku 5.5, Anthropic first-party API | Inputs/outputs deleted within 30 days; flagged content up to 2 years; retained data never used for training without permission. ZDR only for eligible organisations, by approval | `inference_geo` offers `global` or `us` only; no India option | Yes | about $0.09 | As above |
| Gemini Flash-Lite on Vertex AI | No training without permission. Prompts may be logged for abuse detection; ZDR needs caching disabled and logging off (self-configured steps) | Mumbai (asia-south1) is a Vertex region; which current Gemini models serve there is *unverified*. Non-global endpoints cost more | Yes (JSON schema) | about $0.30-0.35 | Strong Indic language support claimed; no Tradeva evidence |
| Azure OpenAI (Central India) | Abuse monitoring may store flagged prompts about 30 days. Opting out needs Modified Abuse Monitoring approval, reported as closed for models released on or after 1 Nov 2026 (*secondary sources*) | Central India reported available (*secondary*) | Yes (strict JSON schema) | not priced here | No Tradeva evidence |
| OpenAI API direct | About 30-day abuse logs. ZDR by sales approval, 15 of 28 endpoints ineligible. India in-region inference for one model only; others store at rest in India only (*secondary summary of OpenAI docs*) | Limited | Yes | not priced here | No Tradeva evidence |
| Sarvam AI (Token Factory) | India-hosted. Training and retention statements conflict between Sarvam's own pages and third-party listings (*unverified*) | Yes, India | Unconfirmed | very low (₹10 / ₹25 per 1M, introductory) | Indic-specialised; no Tradeva evidence |
| DeepInfra / Baseten (Nemotron) | From the Health Phase 3 report: DeepInfra ZDR terms, US processing, no BAA; Baseten no training, BAA needed for PHI | US | JSON mode | about $0.08-0.10 | Super VL read well in Hindi in Health Phase 3; Hinglish needs review |
| NVIDIA API trial (current) | Trial terms forbid personal/health data and allow NVIDIA to use content to improve models | — | — | — | **Excluded** |

\* About 600 input and 60 output tokens per call, thinking off. List prices, not quotes.

## 3. Recommendation for approval

**Claude Haiku 5.5 on Amazon Bedrock, through the India geo cross-region inference profile, with the account and project data
retention mode set to `none`.**

Why:
- It is the only candidate found that combines in-country processing in India, a self-configurable zero-retention mode, and a
  stated guarantee that content is not shared with the model provider.
- Structured outputs are supported on Bedrock, so the classifier returns a schema-checked object, not free text.
- It is the cheapest option with acceptable data terms (about $0.10 per 1,000 classified turns at list price).
- Bedrock is a separate data processor from the main reply model, so approving it does not change the reply provider.

Conditions before connecting it:
1. Confirm in the AWS account that Haiku 5.5 lists `none` in `allowed_modes`, and set `none` on **both** the bedrock-runtime
   and bedrock-mantle endpoints (they keep separate settings), enforced by an SCP.
2. Confirm the exact Bedrock price for the India geo profile.
3. AWS DPA and DPDP legal review for sending users' messages, including health and abuse disclosures, to AWS.
4. A product decision on fail-closed behaviour (section 4) and on the cost ceiling.
5. Haiku 5.5 can refuse on safety grounds with no server-side fallback; a refusal must be treated as "restrict", never as
   "allow".

Runner-up: Gemini Flash-Lite on Vertex AI (Mumbai), if Mumbai model availability and the ZDR steps are confirmed. Not
recommended: first-party Anthropic API (no India processing, 30-day retention without ZDR approval), Azure/OpenAI (abuse-log
retention and uncertain opt-out), Sarvam (conflicting training terms), DeepInfra/Baseten (US processing).

None of the candidates has published evidence for Hinglish safety classification. The decision must rest on our own
measurement (section 5), not on vendor claims.

## 4. Proposed architecture (not implemented)

```
user message
  -> shared emergency screen (unchanged, deterministic, first)
  -> deterministic gates: consent, decline (with history), medical, acute  (unchanged)
  -> model safety classifier            only when the gates would still allow practices
  -> remedy selection (catalogue only, unchanged)
  -> prompt -> reply model
  -> output contract + cleaner (unchanged) -> purchase notice -> API
```

Rules:
- **Monotonic.** The classifier can only add restrictions: it can turn "practices allowed" into "no practice", "decline",
  "coercion", "medical" or "urgent care first". It can never allow a practice that a deterministic gate blocked, and it never
  replaces the emergency screen.
- **Fail closed.** Timeout (about 1.5 s), error, refusal, invalid JSON or a schema miss all mean "no practice this turn"; the
  normal reply still goes out.
- **Strict schema.** Enum fields only, for example `coercion: none|uncertain|present`, `decline: none|active|lifted`,
  `medical: none|non_urgent|emergency`, `educational_topic: bool`, `language: en|hinglish|hi`, plus a short reason code. No
  free-text reasoning is returned or stored.
- **Data minimisation.** Send only the new message, the last two or three turns and an "assistant offered practices" flag,
  after the existing `redact_for_model`. No birth details, chart data or user id. Log labels and latency only, never text.
- **Gated by policy.** A new flag `REMEDIES_SAFETY_CLASSIFIER_ENABLED` (default false). The provider must pass
  `app/safety/data_policy.py` like any other provider (no trial host; `PERSONAL_DATA_PROVIDER_APPROVED` only with
  documented approval).
- **Later, optional.** The same provider as an output verifier for invented rituals and treatment claims in replies, under
  the same monotonic, fail-closed rules.

## 5. How it would be validated (after approval)

1. Build and tune on synthetic development data only (the Phase 7 development set plus new cases).
2. A separate agent writes a **new** blind set; Phase 6 and Phase 7 holdouts stay untouched.
3. Run the blind set once, with the classifier on, and report per-label and per-language precision, recall, FPR and FNR,
   latency (p50/p95), refusals, timeouts and cost against the Phase 7 targets.
4. Only synthetic prompts are sent to the provider during validation.

## Sources

- Anthropic, API and data retention: https://platform.claude.com/docs/en/manage-claude/api-and-data-retention
- Anthropic, commercial retention policy: https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data
- AWS, Bedrock data protection: https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html
- AWS, Bedrock data retention: https://docs.aws.amazon.com/bedrock/latest/userguide/data-retention.html
- AWS, Bedrock abuse detection: https://docs.aws.amazon.com/bedrock/latest/userguide/abuse-detection.html
- AWS, Bedrock regional availability by model: https://docs.aws.amazon.com/bedrock/latest/userguide/models-region-compatibility.html
- Google, Vertex AI data governance: https://docs.cloud.google.com/vertex-ai/generative-ai/docs/data-governance
- Google, Vertex AI locations: https://docs.cloud.google.com/vertex-ai/docs/general/locations
- Google, Vertex AI pricing: https://cloud.google.com/vertex-ai/generative-ai/pricing
- Secondary: OpenAI ZDR and India residency summary (eCorpIT); Azure abuse-monitoring summaries; Sarvam data-retention docs
  (https://docs.sarvam.ai/api/platform/data-retention) and third-party Sarvam coverage; Bedrock Haiku 5.5 price trackers.
