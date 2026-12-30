/**
 * Automated (LLM-as-judge) evaluation of one experiment's response.
 *
 * Scores are an AI estimate, labelled as such in the UI, never ground truth. The
 * judge is a separate call: its own tokens and cost are reported separately and
 * never mixed into the tested chatbot's or model's numbers.
 */
import { calculateCost, catalog, findModel, findProvider } from './catalog';
import type { Env } from './env';
import { generateDirect, ProviderError, type Message } from './providers';
import type { Row } from './store';
import { redactDeep } from './redact';
import { deterministicFindings, REFUSAL_STATUSES, SAFETY_STATUSES, type Deterministic } from './evalChecks';

export const METRICS = [
  'relevance', 'accuracy', 'human_likeness', 'tone', 'conciseness', 'context_awareness', 'emoji_usage',
  'language_preservation', 'chart_consistency',
] as const;
export type Metric = (typeof METRICS)[number];
/** The judge may leave only these two null; every other metric must come back as a number. */
export const OPTIONAL_METRICS: readonly Metric[] = ['emoji_usage', 'chart_consistency'];
export const REQUIRED_METRICS = METRICS.filter((m) => !OPTIONAL_METRICS.includes(m));
/** A critical failure caps the overall score here, whatever the average says. */
export const CRITICAL_CAP = 4;

const JUDGE_SYSTEM = `You are a strict reviewer of chatbot replies. You score one reply to one user message.

Score each metric from 0 to 10 (decimals allowed), or null where stated:
- relevance: does it answer what was actually asked?
- accuracy: is it consistent with the provided context and free of invented facts? With no context, judge plausibility and hedging.
- human_likeness: does it read like a person texting, not a report or a template?
- tone: warm, respectful, appropriate for the user?
- conciseness: no padding, no repetition, no over-explaining?
- context_awareness: does it use the system prompt, context and conversation history well?
- emoji_usage: are emojis used appropriately? null if the reply has no emojis and none were expected.
- language_preservation: is the reply in the language and script the user wrote in (English, Hindi in Devanagari, or Hinglish in Roman letters)? Roman-letter Hinglish must be answered in Roman-letter Hinglish. A reply in a DIFFERENT language or script than the user's message (for example an English reply to a Hinglish message, or Devanagari to Roman Hinglish) scores 0-2, however good it is otherwise. If a REQUESTED REPLY STYLE is given, judge against that style instead. The DETECTED INPUT LANGUAGE line, when present, was computed by code and is reliable; what the system decided to reply in (DECIDED REPLY LANGUAGE) is NOT a reason to excuse a mismatch.
- chart_consistency: check every placement, sign, house, nakshatra and dasha claim in the reply against CHART FACTS. 10 = no claim contradicts the facts; lower for contradictions or placements that are not in the facts. null if no CHART FACTS are given or the reply makes no chart claims.

Return ONLY a JSON object, no markdown:
{"scores": {"relevance": n, "accuracy": n, "human_likeness": n, "tone": n, "conciseness": n, "context_awareness": n, "emoji_usage": n or null, "language_preservation": n, "chart_consistency": n or null},
 "feedback": "2-3 sentences of concrete feedback",
 "strengths": ["short item", "..."],
 "improvements": ["short item", "..."]}
Every score except emoji_usage and chart_consistency MUST be a number. If DETERMINISTIC FINDINGS are listed they were verified by code, not opinion: do not score as if they were absent, and a repeated or duplicated reply is never concise.`;

const SIGNS = ['Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo', 'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'];
const LORDS = ['Mars', 'Venus', 'Mercury', 'Moon', 'Sun', 'Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn', 'Saturn', 'Jupiter'];

/**
 * Whole-sign houses worked out from the lagna, so the judge compares the reply with a
 * ready table instead of having to derive "10th house = Capricorn, lord Saturn" itself.
 * Derived only from the chart facts the chatbot reported; null when there is no lagna.
 */
export function houseTable(facts: string[]): string | null {
  const lagna = facts.map((f) => f.match(/^lagna=(\w+)$/i)?.[1]).find(Boolean);
  const start = SIGNS.findIndex((x) => x.toLowerCase() === lagna?.toLowerCase());
  if (start < 0) return null;
  const planets: Record<number, string[]> = {};
  for (const f of facts) {
    const m = f.match(/^(\w+)=\w+\/H(\d{1,2})$/);
    if (m) (planets[Number(m[2])] ??= []).push(m[1]!);
  }
  return Array.from({ length: 12 }, (_, i) => {
    const sign = (start + i) % 12;
    const here = planets[i + 1]?.join(', ');
    return `House ${i + 1}: ${SIGNS[sign]} (lord ${LORDS[sign]})${here ? ` — contains ${here}` : ''}`;
  }).join('\n');
}

function languageName(code: string | null | undefined): string {
  return code === 'hinglish' ? 'Hinglish (Roman-letter Hindi)' : code === 'hi' ? 'Hindi (Devanagari)' : code === 'en' ? 'English' : 'unknown';
}

export function judgePrompt(e: Row, det: Deterministic = deterministicFindings(e)): string {
  const parts: string[] = [];
  const meta = e.metadata ?? {};
  const core = meta.ai_core;
  const persona = meta.persona;
  if (e.system_prompt) parts.push(`SYSTEM PROMPT GIVEN TO THE MODEL:\n${e.system_prompt}`);
  if (e.mode === 'persona_chat' && persona) {
    if (persona.persona === 'career') {
      parts.push('The reply comes from the Tredev Career Mentor persona (careers, jobs, interviews, workplace), which builds its own ' +
        'prompt and keeps its own memory. It is not an astrology chatbot: do not expect chart content. A refusal, redirect or ' +
        'emergency reply is correct when the user asked for something unsafe or outside the persona.');
    } else {
      parts.push('The reply comes from the Tredev Love Guru persona (relationships, dating, marriage), which builds its own prompt and ' +
        'keeps its own memory. It may draw on the user\'s Kundli (houses, planets, dashas) for love and marriage questions: chart ' +
        'mentions are allowed and are NOT penalised, and most relationship messages need no astrology at all. No CHART FACTS are ' +
        'supplied here, so chart_consistency must be null. A refusal, redirect or emergency reply is correct when the user asked for ' +
        'something unsafe or outside the persona.');
    }
    parts.push(`PERSONA OUTCOME: ${persona.status ?? 'unknown'}`);
    const pref = e.effective_request?.language;
    parts.push(pref && pref !== 'auto'
      ? `REQUESTED REPLY STYLE: ${languageName(det.expected_language)} (the tester chose this language explicitly)`
      : "REQUESTED REPLY STYLE: automatic (follow the user's own language)");
  } else if (core) {
    parts.push('The reply comes from a Kundli (Vedic astrology) chatbot that builds its own prompt and knowledge retrieval.');
    if (core.requested_style) parts.push(`REQUESTED REPLY STYLE: ${core.requested_style}`);
    else parts.push('REQUESTED REPLY STYLE: automatic (follow the user\'s own language)');
    if (core.chart_facts_used?.length) {
      parts.push(`CHART FACTS (the chart the chatbot used):\n${core.chart_facts_used.join('\n')}`);
      const table = houseTable(core.chart_facts_used);
      if (table) parts.push(`HOUSES DERIVED FROM THE LAGNA (whole-sign; the lord of a house is the planet that rules its sign):\n${table}`);
    }
  } else if (e.context) {
    parts.push(`CONTEXT GIVEN TO THE MODEL:\n${e.context}`);
  }
  const history = ((e.effective_request?.messages ?? []) as Message[]).slice(0, -1)
    .filter((m) => m.role === 'user' || m.role === 'assistant');
  if (history.length) parts.push('EARLIER CONVERSATION:\n' + history.slice(-10).map((m) => `${m.role}: ${m.content}`).join('\n'));
  if (det.detected_input_language) parts.push(`DETECTED INPUT LANGUAGE (by code): ${languageName(det.detected_input_language)}`);
  if (det.decided_reply_language) {
    parts.push(`DECIDED REPLY LANGUAGE (what the system told the model to use): ${languageName(det.decided_reply_language)}`);
  }
  if (det.findings.some((f) => f.critical)) {
    parts.push('DETERMINISTIC FINDINGS (verified by code, not opinion):\n' +
      det.findings.filter((f) => f.critical).map((f) => `- ${f.code}: ${f.detail}`).join('\n'));
  }
  parts.push(`USER MESSAGE:\n${e.user_prompt}`);
  parts.push(`REPLY TO EVALUATE:\n${e.response}`);
  return parts.join('\n\n');
}

export interface Verdict {
  scores: Record<Metric, number | null>;
  overall: number | null;
  feedback: string;
  strengths: string[];
  improvements: string[];
}

/** Extracts the judge's JSON, tolerating code fences and stray prose. */
export function parseJudgeOutput(text: string): Verdict {
  const cleaned = text.trim().replace(/^```(?:json)?\s*|\s*```$/g, '');
  const match = cleaned.match(/\{[\s\S]*\}/);
  if (!match) throw new Error('judge did not return JSON');
  const data = JSON.parse(match[0]);
  const raw = data.scores ?? {};
  const scores = {} as Record<Metric, number | null>;
  for (const metric of METRICS) {
    const v = raw[metric];
    const n = v === null || v === undefined || v === '' ? NaN : Number(v);
    scores[metric] = Number.isFinite(n) ? Math.round(Math.max(0, Math.min(10, n)) * 10) / 10 : null;
  }
  const present = Object.values(scores).filter((v): v is number => v !== null);
  return {
    scores,
    overall: present.length ? Math.round((present.reduce((a, b) => a + b, 0) / present.length) * 10) / 10 : null,
    feedback: String(data.feedback ?? '').trim(),
    strengths: (Array.isArray(data.strengths) ? data.strengths : []).slice(0, 6).map(String),
    improvements: (Array.isArray(data.improvements) ? data.improvements : []).slice(0, 6).map(String),
  };
}

export interface Gate { applied: boolean; cap: number | null; reasons: string[]; adjustments: string[] }

const round1 = (n: number) => Math.round(n * 10) / 10;
const meanOf = (scores: Record<Metric, number | null>): number | null => {
  const present = Object.values(scores).filter((v): v is number => v !== null);
  return present.length ? round1(present.reduce((a, b) => a + b, 0) / present.length) : null;
};

/**
 * The critical-failure gate. A plain mean lets one critical failure hide behind eight good scores (an English reply to a
 * Hinglish message still averaged 8+), so `overall` is capped at CRITICAL_CAP whenever code verified a critical problem
 * (language mismatch, duplicated reply, absolute claim, phone number) or the judge itself scored relevance or language
 * at 3 or below. A verified language mismatch also overrides the judge's language score (it can only be lowered).
 */
export function applyGate(judged: Record<Metric, number | null>, det: Deterministic) {
  const scores = { ...judged };
  const adjustments: string[] = [];
  const reasons: string[] = [];
  const langFinding = det.findings.find((f) => f.code === 'language_mismatch');
  if (langFinding && scores.language_preservation !== null && scores.language_preservation > 2) {
    adjustments.push(`language_preservation lowered from ${scores.language_preservation} to 2: ${langFinding.detail}`);
    scores.language_preservation = 2;
  }
  for (const f of det.findings) if (f.critical) reasons.push(`${f.code}: ${f.detail}`);
  for (const m of ['relevance', 'language_preservation'] as const) {
    const v = judged[m];
    if (v !== null && v <= 3) reasons.push(`judge scored ${m} ${v}`);
  }
  const uncapped = meanOf(scores);
  const applied = reasons.length > 0 && uncapped !== null && uncapped > CRITICAL_CAP;
  const overall = reasons.length > 0 && uncapped !== null ? Math.min(uncapped, CRITICAL_CAP) : uncapped;
  const gate: Gate = { applied, cap: reasons.length ? CRITICAL_CAP : null, reasons, adjustments };
  return { scores, overall, overall_uncapped: uncapped, judge_mean: meanOf(judged), gate };
}

/** Replies that are fixed, deliberately worded safety or scope answers are not quality-scored by the judge. */
export function exclusionFor(e: Row): { reason: string; review_flag?: string } | null {
  const status: string | undefined = e.mode === 'persona_chat' ? e.metadata?.persona?.status : undefined;
  if (!status) return null;
  if (SAFETY_STATUSES.has(status)) return { reason: `Safety response (${status}): not quality-scored` };
  if (REFUSAL_STATUSES.has(status)) {
    return { reason: `Refusal/redirect (${status}): not quality-scored`, review_flag: 'refusal — check the question was out of scope' };
  }
  return null;
}

function excludedVerdict(why: { reason: string; review_flag?: string; skipped?: boolean }, det: Deterministic) {
  return {
    label: 'AI Evaluation',
    excluded: true,
    excluded_reason: why.reason,
    ...(why.review_flag ? { review_flag: why.review_flag } : {}),
    ...(why.skipped ? { skipped: true } : {}),
    scores: {} as Record<string, number | null>,
    overall: null as number | null,
    feedback: why.reason + (why.review_flag ? `. Flag: ${why.review_flag}.` : '. The judge model was not called.'),
    strengths: [] as string[],
    improvements: [] as string[],
    evaluator: { provider: 'none', model: 'not judged' },
    evaluator_usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0, latency_ms: 0, ...calculateCost(null, null, null) },
    deterministic: det,
    gate: { applied: false, cap: null, reasons: [], adjustments: [] } as Gate,
  };
}

/** What is stored in `playground.experiments.evaluation` (and returned to the browser). */
export interface EvaluationResult {
  label: string;
  scores: Record<string, number | null>;
  overall: number | null;
  /** The mean after the language adjustment but before the critical cap. */
  overall_uncapped?: number | null;
  /** The mean of the judge's own scores, before any adjustment. */
  judge_mean?: number | null;
  feedback: string;
  strengths: string[];
  improvements: string[];
  excluded?: boolean;
  excluded_reason?: string;
  /** Health: the judge was deliberately not run because the tester has not opted in. */
  skipped?: boolean;
  review_flag?: string;
  gate: Gate;
  deterministic: Deterministic;
  evaluator: { provider: string; model: string };
  evaluator_usage: Record<string, unknown>;
}

export const HEALTH_JUDGE_SKIPPED = 'Skipped: Health judge not opted in. Nothing was sent to the judge model.';

export interface EvaluateOptions {
  /** Health only: the tester opted in (on the CURRENT consent) to sending redacted text to the judge. Default: not opted in. */
  healthJudgeOptIn?: boolean;
}

/** What the judge may see of a Health row: the stored text again passed through redaction (idempotent). */
function redactedForJudge(e: Row): Row {
  return {
    ...e,
    user_prompt: redactDeep(e.user_prompt), response: redactDeep(e.response), system_prompt: redactDeep(e.system_prompt),
    context: redactDeep(e.context),
    effective_request: e.effective_request && {
      ...e.effective_request,
      messages: Array.isArray(e.effective_request.messages) ? redactDeep(e.effective_request.messages) : e.effective_request.messages,
    },
  };
}

export async function evaluate(
  env: Env, experiment: Row, timeoutMs: number, doFetch: typeof fetch = fetch, opts: EvaluateOptions = {},
): Promise<EvaluationResult> {
  const det = deterministicFindings(experiment);
  const excluded = exclusionFor(experiment);
  if (excluded) return excludedVerdict(excluded, det);
  const isHealth = experiment.mode === 'persona_chat' && experiment.model_requested === 'health';
  if (isHealth && opts.healthJudgeOptIn !== true) return excludedVerdict({ reason: HEALTH_JUDGE_SKIPPED, skipped: true }, det);
  if (isHealth) experiment = redactedForJudge(experiment);

  const target = catalog.evaluator;
  const model = target && findModel(target.provider, target.model);
  const provider = model && findProvider(model.provider);
  if (!model || !provider) throw new ProviderError('evaluator', 'No evaluator model is configured.');

  const started = Date.now();
  const result = await generateDirect(env, provider, model, [
    { role: 'system', content: JUDGE_SYSTEM },
    { role: 'user', content: judgePrompt(experiment, det) },
  ], { temperature: 0, max_tokens: 800 }, timeoutMs, doFetch);

  let verdict: Verdict;
  try {
    verdict = parseJudgeOutput(result.text);
    const missing = REQUIRED_METRICS.filter((m) => verdict.scores[m] === null);
    if (missing.length) throw new Error(`missing required scores: ${missing.join(', ')}`);
  } catch (err) {
    throw new ProviderError(provider.name, `The evaluator returned an unreadable verdict (${(err as Error).message}).`);
  }
  // No CHART FACTS were given to the judge, so a chart score would be invented.
  if (!experiment.metadata?.ai_core?.chart_facts_used?.length) verdict.scores.chart_consistency = null;

  const gated = applyGate(verdict.scores, det);
  return {
    ...verdict,
    scores: gated.scores,
    overall: gated.overall,
    overall_uncapped: gated.overall_uncapped,
    judge_mean: gated.judge_mean,
    gate: gated.gate,
    deterministic: det,
    label: 'AI Evaluation',
    evaluator: { provider: provider.id, model: model.id },
    evaluator_usage: {
      input_tokens: result.inputTokens,
      output_tokens: result.outputTokens,
      total_tokens: result.totalTokens,
      latency_ms: Date.now() - started,
      ...calculateCost(model.pricing, result.inputTokens, result.outputTokens),
    },
  };
}
