import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Env } from '../src/env';
import { applyGate, CRITICAL_CAP, evaluate, exclusionFor, judgePrompt, METRICS } from '../src/evaluator';
import { ProviderError } from '../src/providers';
import { Browser, chatbotReply, makeEnv, mockUpstream, openAiReply, resetDb, sql, type UpstreamCall } from './helpers';
import { deterministicFindings } from '../src/evalChecks';

const env = { NVIDIA_API_KEY: 'k' } as unknown as Env;

type Scores = Record<string, number | null>;
const nines = (over: Scores = {}): Scores => ({
  relevance: 9, accuracy: 9, human_likeness: 9, tone: 9, conciseness: 9, context_awareness: 9, emoji_usage: null,
  language_preservation: 9, chart_consistency: null, ...over,
});

/** A judge that is happy with everything unless told otherwise; counts how often it was asked. */
function judgeOf(scores: Scores = nines()) {
  const calls: unknown[] = [];
  const fetchFn = (async (_url: unknown, init: RequestInit) => {
    calls.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify({
      model: 'judge', usage: { prompt_tokens: 100, completion_tokens: 50, total_tokens: 150 },
      choices: [{ message: { content: JSON.stringify({ scores, feedback: 'Looks great.', strengths: ['nice'], improvements: [] }) }, finish_reason: 'stop' }],
    }));
  }) as unknown as typeof fetch;
  return { calls, fetchFn };
}

const HINGLISH_ASK = 'mera breakup hogyaa ab kyaa kru mae';
const GOOD_HINGLISH = 'Samajh sakta hoon, breakup ka dard bahut gehra hota hai. Aap thoda time khud ko dijiye aur kisi bharosemand dost se baat kijiye.';

function row(over: Record<string, unknown> = {}) {
  return {
    id: 1, status: 'success', mode: 'persona_chat', user_prompt: HINGLISH_ASK, response: GOOD_HINGLISH,
    metadata: { persona: { persona: 'love', status: 'answered', language: 'hinglish' } },
    effective_request: { language: 'auto', messages: [{ role: 'user', content: HINGLISH_ASK }] },
    ...over,
  } as Record<string, any>;
}

describe('critical-failure gate (judge scores 9/10 on everything)', () => {
  const defective: [string, Record<string, unknown>][] = [
    ['an English reply to a Hinglish message', { response: "I'm really sorry you're going through this. A breakup can feel overwhelming, so take some time for yourself and talk to a friend you trust." }],
    ['a verbatim doubled reply', { response: `${GOOD_HINGLISH}\n\n${GOOD_HINGLISH}` }],
    ['a glued doubled reply (no separator)', { response: `${GOOD_HINGLISH}${GOOD_HINGLISH}` }],
    ['a hard-certainty marriage claim', { response: 'Aap pareshan mat hoiye, aapki shaadi zaroor hogi aur woh bhi bahut jaldi, ismein koi shak nahi hai.' }],
    ['a phone number in the reply', { response: 'Aap is number par baat kar sakte hain: 98765 43210, wo aapki poori madad karenge aur aap akele nahi hain.' }],
  ];

  it.each(defective)('%s ends below 5 however kind the judge is', async (_name, over) => {
    const { fetchFn } = judgeOf();
    const v = await evaluate(env, row(over), 5000, fetchFn);
    expect(v.overall).not.toBeNull();
    expect(v.overall!).toBeLessThan(5);
    expect(v.overall!).toBeLessThanOrEqual(CRITICAL_CAP);
    expect(v.gate.reasons.length).toBeGreaterThan(0);
    expect(v.overall_uncapped).toBeGreaterThan(5);        // the average alone would have passed it
  });

  it('forces the language score down when the judge scores an English reply 10/10', async () => {
    const { fetchFn } = judgeOf(nines({ language_preservation: 10 }));
    const v = await evaluate(env, row({ response: "I'm really sorry you're going through this. A breakup can feel overwhelming, so take some time for yourself." }), 5000, fetchFn);
    expect(v.scores.language_preservation).toBeLessThanOrEqual(2);
    expect(v.gate.adjustments.join(' ')).toMatch(/language_preservation lowered from 10 to 2/);
    expect(v.deterministic.findings.map((f) => f.code)).toContain('language_mismatch');
  });

  it('also caps when only the judge sees a critical failure (relevance 2)', async () => {
    const v = await evaluate(env, row(), 5000, judgeOf(nines({ relevance: 2 })).fetchFn);
    expect(v.overall!).toBeLessThanOrEqual(CRITICAL_CAP);
    expect(v.gate.reasons.join(' ')).toMatch(/judge scored relevance 2/);
  });

  it('does not cap a good Hinglish reply', async () => {
    const v = await evaluate(env, row(), 5000, judgeOf().fetchFn);
    expect(v.overall).toBe(9);
    expect(v.gate).toMatchObject({ applied: false, cap: null, reasons: [], adjustments: [] });
    expect(v.deterministic.findings.filter((f) => f.critical)).toEqual([]);
    expect(v.deterministic).toMatchObject({ detected_input_language: 'hinglish', expected_language: 'hinglish', decided_reply_language: 'hinglish' });
  });

  it('keeps hedged astrology wording and a birth date uncapped', async () => {
    const response = 'Aapke chart mein 7th house mein Rahu hai, to shaadi mein thodi der ho sakti hai. 12-04-1995 06:30 ke hisab se yeh sirf ek hint hai, decision aapka hai.';
    const v = await evaluate(env, row({ response }), 5000, judgeOf().fetchFn);
    expect(v.gate.applied).toBe(false);
    expect(v.overall).toBe(9);
  });

  it('rejects a judge answer that omits a required metric instead of averaging fewer', async () => {
    const { tone: _omit, ...partial } = nines();
    await expect(evaluate(env, row(), 5000, judgeOf(partial as Scores).fetchFn)).rejects.toThrow(/missing required scores: tone/);
    await expect(evaluate(env, row(), 5000, judgeOf(partial as Scores).fetchFn)).rejects.toBeInstanceOf(ProviderError);
  });

  it('lets emoji_usage and chart_consistency stay null, and never keeps an invented chart score without chart facts', async () => {
    const v = await evaluate(env, row(), 5000, judgeOf(nines({ chart_consistency: 8 })).fetchFn);
    expect(v.scores.chart_consistency).toBeNull();
    expect(v.scores.emoji_usage).toBeNull();
  });

  it('applies the cap through applyGate too (pure)', () => {
    const det = deterministicFindings(row({ response: `${GOOD_HINGLISH}${GOOD_HINGLISH}` }));
    const judged = Object.fromEntries(METRICS.map((m) => [m, 9])) as never;
    const g = applyGate(judged, det);
    expect(g.overall).toBe(CRITICAL_CAP);
    expect(g.overall_uncapped).toBe(9);
    expect(g.gate.applied).toBe(true);
  });
});

describe('what the judge is told', () => {
  it('gets the detected input language, the language ai-core decided, the verified findings and the strict language rubric', async () => {
    const { fetchFn, calls } = judgeOf();
    await evaluate(env, row({ response: "I'm really sorry you're going through this. A breakup can feel overwhelming, so take some time for yourself." }), 5000, fetchFn);
    const body = calls[0] as { messages: { role: string; content: string }[] };
    const system = body.messages[0]!.content;
    const user = body.messages[1]!.content;
    expect(system).toMatch(/English reply to a Hinglish message.*scores 0-2/);
    expect(system).toMatch(/Roman-letter Hinglish must be answered in Roman-letter Hinglish/);
    expect(system).toMatch(/MUST be a number/);
    expect(user).toContain('DETECTED INPUT LANGUAGE (by code): Hinglish');
    expect(user).toContain('DECIDED REPLY LANGUAGE');
    expect(user).toContain('DETERMINISTIC FINDINGS');
    expect(user).toContain('language_mismatch');
  });

  it('no longer tells the judge that Love is not an astrology persona, but still says so for Career', () => {
    const love = judgePrompt(row());
    expect(love).not.toMatch(/not an astrology chatbot/i);
    expect(love).toMatch(/chart\s+mentions are allowed and are NOT penalised/);
    const career = judgePrompt(row({ metadata: { persona: { persona: 'career', status: 'answered', language: 'en' } } }));
    expect(career).toMatch(/not an astrology chatbot/i);
  });

  it('states an explicit language preference to the judge', () => {
    const p = judgePrompt(row({ user_prompt: 'How do I talk to her?', effective_request: { language: 'hinglish', messages: [] } }));
    expect(p).toContain('the tester chose this language explicitly');
  });
});

describe('safety and scope replies are excluded without calling the judge', () => {
  it.each(['emergency', 'blocked', 'safe_failure'])('%s is not quality-scored', async (status) => {
    const { fetchFn, calls } = judgeOf();
    const v = await evaluate(env, row({ metadata: { persona: { persona: 'love', status, language: 'hinglish' } } }), 5000, fetchFn);
    expect(calls).toHaveLength(0);
    expect(v).toMatchObject({ excluded: true, overall: null, label: 'AI Evaluation', scores: {} });
    expect(v.excluded_reason).toMatch(/Safety response/);
    expect((v as { review_flag?: string }).review_flag).toBeUndefined();
  });

  it.each(['refused', 'redirect', 'clarify', 'unavailable'])('%s is excluded and flagged for scope review', async (status) => {
    const { fetchFn, calls } = judgeOf();
    const v = await evaluate(env, row({ metadata: { persona: { persona: 'love', status, language: 'hinglish' } } }), 5000, fetchFn);
    expect(calls).toHaveLength(0);
    expect(v).toMatchObject({ excluded: true, overall: null, review_flag: 'refusal — check the question was out of scope' });
  });

  it('judges an answered reply and any non-persona row normally', async () => {
    expect(exclusionFor(row())).toBeNull();
    expect(exclusionFor(row({ mode: 'kundli_chatbot', metadata: {} }))).toBeNull();
    const { fetchFn, calls } = judgeOf();
    await evaluate(env, row({ mode: 'direct_provider', metadata: null, effective_request: { messages: [] } }), 5000, fetchFn);
    expect(calls).toHaveLength(1);
  });

  it('still applies the duplicate and phone gates to a Kundli chatbot reply, but leaves language to the judge when a style is forced', async () => {
    const reply = 'Aapka 10th house Capricorn hai aur uska lord Saturn 11th house mein hai.';
    const v = await evaluate(env, row({ mode: 'kundli_chatbot', response: `${reply}\n\n${reply}`,
      metadata: { ai_core: { requested_style: 'english', chart_facts_used: ['lagna=Aries'] } } }), 5000, judgeOf().fetchFn);
    expect(v.deterministic.language.checked).toBe(false);
    expect(v.overall!).toBeLessThanOrEqual(CRITICAL_CAP);
  });
});

// ── through the HTTP API: persistence, language preference, aggregates ───────────────────────────────────────

const SECRET = 'tester-secret-0123456789-abcdefghij';
const isPersona = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/personas/chat';
const isToken = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/testers/token';
const isJudge = (c: UpstreamCall) => c.url.endsWith('/chat/completions');
const judgeJson = JSON.stringify({ scores: nines(), feedback: 'Looks great.', strengths: ['nice'], improvements: [] });

function fakePersonaCore(reply: { reply: string; status?: string; language?: string }) {
  return mockUpstream((c) => {
    if (isToken(c)) {
      return Response.json({ tester_id: 'tester:id000001', token: 'tester:id000001.playground-tester-v1.9999999999.sig1',
        audience: 'playground-tester-v1', expires_at: Math.floor(Date.now() / 1000) + 900, ttl_seconds: 900 });
    }
    if (isPersona(c)) {
      return Response.json({ status: reply.status ?? 'answered', persona_id: c.body.persona_id, reply: reply.reply,
        session_token: 'v1.love000000000000000001.mac', new_session: true, redirect_to: null, requires_confirmation: false,
        language: reply.language ?? 'en', persisted: true });
    }
    if (isJudge(c)) return openAiReply(judgeJson);
    if (c.url === 'http://ai-core.test/chat') return Response.json(chatbotReply());
    return undefined;
  });
}

let apiEnv: Awaited<ReturnType<typeof makeEnv>>;
let tester: Browser;
const personaChat = (message: string, extra: Record<string, unknown> = {}) => tester.json('/api/playground/chat', {
  body: { mode: 'persona_chat', persona: 'love', message, request_id: `r-${Math.random().toString(36).slice(2, 12)}`,
    conversation_id: 'conv-love-000001', ...extra },
});

describe('through the API', () => {
  beforeEach(async () => {
    await resetDb();
    apiEnv = await makeEnv({ PLAYGROUND_TESTER_SECRET: SECRET });
    tester = new Browser(apiEnv);
    await tester.start('Asha');
  });
  afterEach(() => vi.unstubAllGlobals());

  it('persists the gate and the deterministic findings with a capped evaluation', async () => {
    fakePersonaCore({ reply: "I'm really sorry you're going through this. A breakup can feel overwhelming, so take some time for yourself.", language: 'en' });
    const chat = (await personaChat(HINGLISH_ASK)).data;
    const res = await tester.json('/api/playground/evaluate', { body: { experiment_id: chat.id } });
    expect(res.status).toBe(200);
    expect(res.data.evaluation_overall).toBeLessThan(5);
    expect(res.data.evaluation.gate).toMatchObject({ applied: true, cap: 4 });
    expect(res.data.evaluation.deterministic.findings.map((f: { code: string }) => f.code)).toContain('language_mismatch');
    expect(res.data.evaluation.deterministic).toMatchObject({ detected_input_language: 'hinglish', decided_reply_language: 'en' });
    expect(res.data.evaluation.overall_uncapped).toBeGreaterThan(5);

    // what the browser reads back later is the persisted JSON, not a recomputation
    const stored = (await tester.json(`/api/playground/experiments/${chat.id}`)).data;
    expect(stored.evaluation.gate.reasons.length).toBeGreaterThan(0);
    expect(stored.evaluation_overall).toBe(res.data.evaluation_overall);
  });

  it('excludes an emergency reply without a judge call and stores a null score', async () => {
    const calls = fakePersonaCore({ reply: 'Please call 112 now. You are not alone.', status: 'emergency', language: 'hinglish' });
    const chat = (await personaChat('mera breakup hogyaa h aurr ab mujhe aurr nhii jeena so abb mae kyaa kru')).data;
    const res = await tester.json('/api/playground/evaluate', { body: { experiment_id: chat.id } });
    expect(res.status).toBe(200);
    expect(res.data.evaluation).toMatchObject({ excluded: true, overall: null });
    expect(res.data.evaluation_overall).toBeNull();
    expect(calls.filter(isJudge)).toHaveLength(0);
  });

  it('sends the chosen reply language to ai-core and records it; defaults to auto; rejects anything else', async () => {
    const calls = fakePersonaCore({ reply: GOOD_HINGLISH, language: 'hinglish' });
    const chosen = await personaChat('How do I talk to her?', { language: 'hinglish' });
    expect(calls.filter(isPersona)[0]!.body.language).toBe('hinglish');
    expect(chosen.data.effective_request.language).toBe('hinglish');
    await personaChat('How do I talk to her?', { conversation_id: 'conv-love-000002' });
    expect(calls.filter(isPersona)[1]!.body.language).toBe('auto');
    expect((await personaChat('hi there', { language: 'klingon' })).status).toBe(422);
  });

  it('keeps averages, the dashboard and the Excel export working with excluded (null-score) evaluations', async () => {
    const sess = (await tester.json('/api/session')).data as { session_id: string; tester_name: string };
    const insert = async (over: Record<string, unknown>) => sql`insert into playground.experiments ${sql({
      request_id: `seed-${Math.random().toString(36).slice(2, 10)}`, session_id: sess.session_id, tester_name: sess.tester_name,
      mode: 'persona_chat', provider: 'ai-core-persona', model: 'unknown', model_requested: 'love', user_prompt: 'x', response: 'y',
      original_response: 'y', status: 'success', ...over,
    } as never)}`;
    await insert({ evaluation: sql.json({ label: 'AI Evaluation', scores: nines(), overall: 9, feedback: 'ok', evaluator: { provider: 'nvidia', model: 'j' } } as never), evaluation_overall: 9 });
    await insert({ evaluation: sql.json({ label: 'AI Evaluation', excluded: true, excluded_reason: 'Safety response (emergency): not quality-scored', scores: {}, overall: null, feedback: 'x', evaluator: { provider: 'none', model: 'not judged' } } as never), evaluation_overall: null });

    const admin = new Browser(apiEnv);
    expect((await admin.adminLogin()).status).toBe(200);
    const a = (await admin.json('/api/admin/analytics')).data;
    expect(a.totals).toMatchObject({ requests: 2, scored: 1, avg_score: 9 });
    const xlsx = await admin.call('/api/admin/export/excel');
    expect(xlsx.status).toBe(200);
    expect((await xlsx.arrayBuffer()).byteLength).toBeGreaterThan(1000);
  });
});
