import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { _clearTesterTokenCache, testerSubject } from '../src/persona';
import { Browser, chatbotReply, kundliChat, makeEnv, mockUpstream, resetDb, sql, type UpstreamCall } from './helpers';

const TESTER_SECRET = 'tester-secret-0123456789-abcdefghij';
let env: Awaited<ReturnType<typeof makeEnv>>;
let tester: Browser;

beforeEach(async () => {
  await resetDb();
  _clearTesterTokenCache();
  env = await makeEnv({ PLAYGROUND_TESTER_SECRET: TESTER_SECRET });
  tester = new Browser(env);
  await tester.start('Asha');
});
afterEach(() => vi.unstubAllGlobals());

const isToken = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/testers/token';
const isPersona = (c: UpstreamCall) => c.url === 'http://ai-core.test/api/v1/personas/chat';
const isChatbot = (c: UpstreamCall) => c.url === 'http://ai-core.test/chat';

let tokenSeq = 0;
/** A stand-in for ai-core: same subject -> same tester id (as ai-core derives it), per-persona session tokens. */
function fakeAiCore(over: { chat?: (c: UpstreamCall) => Response | undefined; token?: (c: UpstreamCall) => Response | undefined } = {}) {
  const subjects = new Map<string, string>();
  return mockUpstream((c) => {
    if (isToken(c)) {
      if (over.token) { const r = over.token(c); if (r) return r; }
      if (c.headers['x-tester-secret'] !== TESTER_SECRET) return Response.json({ detail: 'Invalid' }, { status: 401 });
      const id = subjects.get(c.body.subject) ?? `tester:id${subjects.size.toString().padStart(6, '0')}`;
      subjects.set(c.body.subject, id);
      return Response.json({ tester_id: id, token: `${id}.playground-tester-v1.9999999999.sig${++tokenSeq}`,
        audience: 'playground-tester-v1', expires_at: Math.floor(Date.now() / 1000) + 900, ttl_seconds: 900 });
    }
    if (isPersona(c)) {
      if (over.chat) { const r = over.chat(c); if (r) return r; }
      const persona = c.body.persona_id;
      return Response.json({
        status: 'answered', persona_id: persona, reply: `${persona} reply to: ${c.body.message}`,
        session_token: c.body.session_token ?? `v1.${persona}${String(++tokenSeq).padStart(18, '0')}.mac`,
        new_session: !c.body.session_token, redirect_to: null, requires_confirmation: false, language: 'en', persisted: true,
      });
    }
    if (isChatbot(c)) return Response.json(chatbotReply());
    return undefined;
  });
}

const personaChat = (b: Browser, persona: string, message = 'How do I talk to my partner?', extra: Record<string, unknown> = {}) =>
  b.json('/api/playground/chat', {
    body: { mode: 'persona_chat', persona, message, request_id: `r-${Math.random().toString(36).slice(2, 12)}`,
      conversation_id: `conv-${persona}-000001`, ...extra },
  });

describe('persona catalogue', () => {
  it('offers Astrology, Love and Career and lists Health as unavailable', async () => {
    const { data } = await tester.json('/api/playground/models');
    expect(data.personas.map((p: { id: string }) => p.id)).toEqual(['astrology', 'love', 'career', 'health']);
    expect(data.personas.find((p: { id: string }) => p.id === 'health').available).toBe(false);
    expect(data.personas.find((p: { id: string }) => p.id === 'love').available).toBe(true);
  });

  it('marks Love and Career unavailable without a tester secret, and never exposes the secret', async () => {
    const plain = new Browser(await makeEnv());
    await plain.start('Ravi');
    const { data, text } = await plain.json('/api/playground/models');
    expect(data.personas.find((p: { id: string }) => p.id === 'career').available).toBe(false);
    const withSecret = await tester.json('/api/playground/models');
    expect(withSecret.text).not.toContain(TESTER_SECRET);
    expect(text).not.toContain('tester-secret');
  });
});

describe('persona chat through ai-core (Love / Career)', () => {
  it('mints a tester token server-side and calls the persona endpoint with the exact ai-core contract', async () => {
    const calls = fakeAiCore();
    const res = await personaChat(tester, 'love', 'How do I talk to my partner?', { request_id: 'req-love-000001' });
    expect(res.status).toBe(200);
    expect(calls.map((c) => c.url)).toEqual(['http://ai-core.test/api/v1/testers/token', 'http://ai-core.test/api/v1/personas/chat']);

    const [token, chat] = calls as [UpstreamCall, UpstreamCall];
    expect(token.headers['x-tester-secret']).toBe(TESTER_SECRET);
    expect(Object.keys(token.body).sort()).toEqual(['label', 'subject']);
    expect(token.body.subject).toMatch(/^[0-9a-f]{64}$/);                       // opaque, server-derived
    expect(token.body.subject).not.toContain('Asha');
    expect(chat.headers['x-playground-tester-token']).toMatch(/^tester:/);
    expect(chat.headers.authorization).toBeUndefined();
    expect(chat.body).toEqual({ persona_id: 'love', message: 'How do I talk to my partner?', language: 'auto' });

    expect(res.data).toMatchObject({
      mode: 'persona_chat', status: 'success', model_requested: 'love', provider: 'ai-core-persona',
      response: 'love reply to: How do I talk to my partner?', total_cost: null, input_tokens: null, usage_source: 'unavailable',
    });
    expect(res.data.metadata.persona).toMatchObject({ persona: 'love', status: 'answered', new_session: true });
    // Nothing secret reaches the browser: no tester secret, no tester token, no persona session token.
    expect(res.text).not.toContain(TESTER_SECRET);
    expect(res.text).not.toContain('playground-tester-v1');
    expect(res.text).not.toMatch(/v1\.love\d+/);
  });

  it('continues one persona conversation with its own session token and reuses the cached tester token', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'career', 'first question');
    await personaChat(tester, 'career', 'second question');
    const chats = calls.filter(isPersona);
    expect(calls.filter(isToken)).toHaveLength(1);
    expect(chats[0]!.body.session_token).toBeUndefined();
    expect(chats[1]!.body.session_token).toMatch(/^v1\.career/);
    const rows = await sql`select persona, conversation_id, aicore_session_token from playground.persona_sessions`;
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ persona: 'career', conversation_id: 'conv-career-000001' });
  });

  it('keeps every persona isolated: switching never carries a session token across', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'love', 'love one');
    await personaChat(tester, 'career', 'career one');
    await personaChat(tester, 'love', 'love two');
    // Same conversation id reused by a misbehaving client still gets a separate session per persona.
    await personaChat(tester, 'career', 'career two', { conversation_id: 'conv-love-000001' });
    const chats = calls.filter(isPersona);
    expect(chats[1]!.body.session_token).toBeUndefined();                       // career starts fresh
    expect(chats[2]!.body.session_token).toMatch(/^v1\.love/);                  // love continues its own
    expect(chats[3]!.body.session_token).toBeUndefined();                       // career in love's conversation id: fresh
    const tokens = await sql`select persona, aicore_session_token from playground.persona_sessions order by persona`;
    expect(new Set(tokens.map((t) => t.aicore_session_token)).size).toBe(tokens.length);
  });

  it('keeps one ai-core identity per tester session and different identities for different testers', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'love');
    _clearTesterTokenCache();                                                   // force a re-issue (token expiry)
    await personaChat(tester, 'love');
    const other = new Browser(env);
    await other.start('Asha');                                                  // same NAME, different tester
    await personaChat(other, 'love');
    const ids = calls.filter(isPersona).map((c) => c.headers['x-playground-tester-token']!.split('.')[0]);
    expect(ids[0]).toBe(ids[1]);
    expect(ids[2]).not.toBe(ids[0]);
    const subjects = calls.filter(isToken).map((c) => c.body.subject);
    expect(subjects[0]).toBe(subjects[1]);
    expect(subjects[2]).not.toBe(subjects[0]);
  });

  it('never lets one tester use another tester\'s persona session', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'love', 'mine');
    const other = new Browser(env);
    await other.start('Ravi');
    await personaChat(other, 'love', 'theirs');                                 // same conversation id on purpose
    const chats = calls.filter(isPersona);
    expect(chats[1]!.body.session_token).toBeUndefined();
  });

  it('refuses Health and unknown personas before calling ai-core', async () => {
    const calls = fakeAiCore();
    expect((await personaChat(tester, 'health', 'I have a headache')).status).toBe(403);
    expect((await personaChat(tester, 'astrology')).status).toBe(422);          // astrology is the Kundli chatbot mode
    expect((await personaChat(tester, 'finance')).status).toBe(422);
    expect((await personaChat(tester, 'LOVE')).status).toBe(422);
    expect((await tester.json('/api/playground/chat', { body: { mode: 'persona_chat', message: 'hi', request_id: 'r-nopersona01',
      conversation_id: 'conv-0000000001' } })).status).toBe(422);
    expect(calls).toHaveLength(0);
    const [{ n }] = await sql`select count(*)::int as n from playground.experiments` as unknown as [{ n: number }];
    expect(n).toBe(0);
  });

  it('cannot be steered to another identity or persona through extra body fields', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'love', 'hi', { user_id: 'tester:someone', tester_id: 'x', persona_id: 'health', subject: 'abc' });
    const chat = calls.find(isPersona)!;
    expect(chat.body).toEqual({ persona_id: 'love', message: 'hi', language: 'auto' });
    expect(calls.find(isToken)!.body.subject).toBe(await testerSubject(env, (await tester.json('/api/session')).data.session_id));
  });

  it('reports a safety reply (refusal / emergency) as a delivered reply, not a failure', async () => {
    fakeAiCore({ chat: (c) => Response.json({ status: 'emergency', persona_id: c.body.persona_id, reply: 'Please call 112 now.',
      session_token: 'v1.aaaaaaaaaaaaaaaaaaaaaa.mac', new_session: true, language: 'en', persisted: true }) });
    const res = await personaChat(tester, 'love', 'I have chest pain');
    expect(res.data).toMatchObject({ status: 'success', response: 'Please call 112 now.' });
    expect(res.data.metadata.persona.status).toBe('emergency');
  });

  it('turns ai-core failures into safe, specific errors', async () => {
    const cases: Array<[Response, RegExp]> = [
      [new Response('Not Found', { status: 404 }), /not enabled/i],
      [Response.json({ error: 'rate_limited' }, { status: 429 }), /rate limiting/i],
      [Response.json({ error: 'turn_in_progress' }, { status: 409 }), /still being generated/i],
      [new Response('<html>boom</html>', { status: 502 }), /HTTP 502/],
      [new Response('not json', { status: 200 }), /unreadable/i],
      [Response.json({ status: 'answered', persona_id: 'career', reply: 'wrong persona' }), /different persona/i],
    ];
    for (const [reply, why] of cases) {
      fakeAiCore({ chat: () => reply.clone() });
      const res = await personaChat(tester, 'love');
      expect(res.status).toBe(200);
      expect(res.data.status, why.source).toBe('failed');
      expect(res.data.error).toMatch(why);
      expect(res.text).not.toContain('boom');
    }
  });

  it('explains a missing ai-core deployment of tester auth instead of bypassing it', async () => {
    const calls = fakeAiCore({ token: () => new Response('{"detail":"Not Found"}', { status: 404 }) });
    const res = await personaChat(tester, 'career');
    expect(res.data.status).toBe('failed');
    expect(res.data.error).toMatch(/PLAYGROUND_TESTER_AUTH_ENABLED/);
    expect(calls.filter(isPersona)).toHaveLength(0);
  });

  it('re-mints the tester token once when ai-core rejects a cached one', async () => {
    let first = true;
    const calls = fakeAiCore({ chat: () => {
      if (first) { first = false; return Response.json({ error: 'auth_required' }, { status: 401 }); }
      return undefined;
    } });
    const res = await personaChat(tester, 'love');
    expect(res.data.status).toBe('success');
    expect(calls.filter(isToken)).toHaveLength(2);
  });

  it('forgets an expired persona session and asks for a new conversation', async () => {
    const calls = fakeAiCore();
    await personaChat(tester, 'love', 'one');
    fakeAiCore({ chat: (c) => (c.body.session_token ? Response.json({ error: 'session_not_found' }, { status: 404 }) : undefined) });
    const lost = await personaChat(tester, 'love', 'two');
    expect(lost.data.status).toBe('failed');
    expect(lost.data.error).toMatch(/new conversation/i);
    const [row] = await sql`select aicore_session_token from playground.persona_sessions`;
    expect(row!.aicore_session_token).toBeNull();
    expect(calls.length).toBeGreaterThan(0);
  });

  it('is unavailable (503) when the tester secret is not configured, without touching ai-core', async () => {
    const plain = new Browser(await makeEnv());
    await plain.start('Ravi');
    const calls = fakeAiCore();
    expect((await personaChat(plain, 'love')).status).toBe(503);
    expect(calls).toHaveLength(0);
  });
});

describe('Astrology stays on the Kundli chatbot', () => {
  it('still calls POST /chat with birth details and never the persona API', async () => {
    const calls = fakeAiCore();
    const res = await kundliChat(tester, 'Mera career kaisa rahega?');
    expect(res.data).toMatchObject({ mode: 'kundli_chatbot', status: 'success' });
    expect(calls.map((c) => c.url)).toEqual(['http://ai-core.test/chat']);
    expect(calls[0]!.body.birth).toBeTruthy();
  });

  it('keeps astrology history separate from persona sessions', async () => {
    fakeAiCore();
    await personaChat(tester, 'love');
    await kundliChat(tester);
    const [s] = await sql`select aicore_session_token from playground.sessions`;
    expect(s!.aicore_session_token).toBe('anon-token-1');
    const personaRows = await sql`select persona from playground.persona_sessions`;
    expect(personaRows.map((r) => r.persona)).toEqual(['love']);
  });

  it('records persona turns in the tester history with the persona id', async () => {
    fakeAiCore();
    await personaChat(tester, 'career', 'resume tips?');
    const { data } = await tester.json('/api/playground/experiments');
    expect(data[0]).toMatchObject({ mode: 'persona_chat', model_requested: 'career', status: 'success' });
  });
});
