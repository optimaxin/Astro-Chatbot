/** Shared fixtures for the Health privacy tests: a stand-in ai-core, a Health-enabled environment, small helpers. */
import { Browser, makeEnv, mockUpstream, openAiReply, sql, type UpstreamCall } from './helpers';

export const TESTER_SECRET = 'tester-secret-0123456789-abcdefghij';
export const HEALTH_CONV = 'conv-health-000001';

export const isToken = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/testers/token';
export const isPersona = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/personas/chat';
export const isDelete = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/personas/sessions/delete';
export const isJudge = (c: UpstreamCall) => c.url.endsWith('/chat/completions');

const NINES = { relevance: 9, accuracy: 9, human_likeness: 9, tone: 9, conciseness: 9, context_awareness: 9, emoji_usage: null,
  language_preservation: 9, chart_consistency: null };
const JUDGE_JSON = JSON.stringify({ scores: NINES, feedback: 'Looks fine.', strengths: ['clear'], improvements: [] });

let seq = 0;
export interface FakeCoreOptions {
  /** Reply text for a persona turn (default: a short safe sentence). */
  reply?: (c: UpstreamCall) => string;
  /** Response for the session-delete route (default: 200 {"deleted": true}). */
  del?: (c: UpstreamCall) => Response;
}

/** A stand-in for ai-core covering token, persona chat, session delete and the judge model. Returns the recorded calls. */
export function fakeHealthCore(opts: FakeCoreOptions = {}) {
  return mockUpstream((c) => {
    if (isToken(c)) {
      return Response.json({ tester_id: 'tester:id000001', token: `tester:id000001.playground-tester-v1.9999999999.sig${++seq}`,
        audience: 'playground-tester-v1', expires_at: Math.floor(Date.now() / 1000) + 900, ttl_seconds: 900 });
    }
    if (isPersona(c)) {
      return Response.json({
        status: 'answered', persona_id: c.body.persona_id, reply: opts.reply?.(c) ?? 'Try a fixed bedtime.',
        session_token: c.body.session_token ?? `v1.${c.body.persona_id}${String(++seq).padStart(18, '0')}.mac`,
        new_session: !c.body.session_token, redirect_to: null, requires_confirmation: false, language: 'en', persisted: true,
      });
    }
    if (isDelete(c)) return opts.del ? opts.del(c) : Response.json({ deleted: true });
    if (isJudge(c)) return openAiReply(JUDGE_JSON);
    return undefined;
  });
}

/** A browser session on a deployment with Health switched on. */
export async function openTester(name = 'Asha', over: Record<string, string> = {}) {
  const env = await makeEnv({ PLAYGROUND_TESTER_SECRET: TESTER_SECRET, HEALTH_PERSONA_ENABLED: 'true', ...over });
  const b = new Browser(env);
  const who = await b.start(name);
  return { env, b, who };
}

export const acceptConsent = async (b: Browser, version: string, judge?: boolean) =>
  b.json('/api/playground/health/consent', { body: { version, ...(judge === undefined ? {} : { judge_opt_in: judge }) } });

export const consentVersion = async (b: Browser) => (await b.json('/api/playground/health/consent')).data.version as string;

export const personaChat = (b: Browser, persona: string, message: string, extra: Record<string, unknown> = {}) =>
  b.json('/api/playground/chat', {
    body: { mode: 'persona_chat', persona, message, request_id: `r-${Math.random().toString(36).slice(2, 12)}`,
      conversation_id: persona === 'health' ? HEALTH_CONV : `conv-${persona}-000001`, ...extra },
  });

/** Inserts a Health (or other) experiment row directly, with real content and a created_at that can be backdated. */
export async function seedExperiment(
  who: { session_id: string; tester_name: string },
  over: Record<string, unknown> = {},
) {
  const row = {
    request_id: `seed-${Math.random().toString(36).slice(2, 12)}`, session_id: who.session_id, tester_name: who.tester_name,
    mode: 'persona_chat', provider: 'ai-core-persona', model: 'unknown', model_requested: 'health', persona: 'health',
    conversation_id: HEALTH_CONV, system_prompt: 'SYS', user_prompt: 'my question', context: 'CTX', response: 'the answer',
    original_response: 'the answer', humanized_response: 'the humanized answer', status: 'success', input_tokens: 10, output_tokens: 20,
    total_tokens: 30, total_cost: 0.5, currency: 'USD', latency_ms: 700, usage_source: 'provider', human_rating: 'good',
    human_feedback: 'felt fine', edited_response: 'edited answer',
    params: sql.json({ persona: 'health' } as never),
    effective_request: sql.json({ mode: 'persona_chat', persona: 'health', conversation: HEALTH_CONV, language: 'auto',
      messages: [{ role: 'user', content: 'my question' }] } as never),
    evaluation: sql.json({ label: 'AI Evaluation', scores: {}, overall: 8, feedback: 'ok' } as never), evaluation_overall: 8,
    ...over,
  };
  const [r] = await sql`insert into playground.experiments ${sql(row as never)} returning id`;
  return r!.id as number;
}
