import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { catalog } from '../src/catalog';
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
    expect(chat.body).toEqual({
      persona_id: 'love', message: 'How do I talk to my partner?', language: 'auto', birth: catalog.chatbot.sample_birth,
    });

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

  it('refuses Health (while it is switched off) and unknown personas before calling ai-core', async () => {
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
    // Love also carries the (sample, since none was entered) birth details ai-core's chart-context capability
    // reads; none of the injected identity/persona-override fields above leak through regardless.
    expect(chat.body).toEqual({ persona_id: 'love', message: 'hi', language: 'auto', birth: catalog.chatbot.sample_birth });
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

// ── Health: a controlled release (HEALTH_PERSONA_ENABLED, default off) ─────────────────────────────
describe('Health persona release switch', () => {
  const healthReply = (c: UpstreamCall) => Response.json({
    status: 'answered', persona_id: 'health', reply: 'Try a fixed bedtime.', session_token: c.body.session_token ?? 'v1.health000000000000000001.mac',
    new_session: !c.body.session_token, redirect_to: null, requires_confirmation: false, language: 'en', persisted: true,
  });
  const open = async (over: Record<string, string> = {}) => {
    const e = await makeEnv({ PLAYGROUND_TESTER_SECRET: TESTER_SECRET, HEALTH_PERSONA_ENABLED: 'true', ...over });
    const b = new Browser(e);
    await b.start('Meera');
    // Health turns need the tester's consent to the current version (see health-consent.test.ts for that gate itself).
    const consent = await b.json('/api/playground/health/consent');
    if (consent.status === 200) await b.json('/api/playground/health/consent', { body: { version: consent.data.version } });
    return b;
  };
  const listed = async (b: Browser) =>
    (await b.json('/api/playground/models')).data.personas.find((p: { id: string }) => p.id === 'health');

  it('is closed by default and when the variable is anything but "true"', async () => {
    for (const value of [undefined, '', 'false', '1', 'yes', 'TRUEISH']) {
      const b = await open({ HEALTH_PERSONA_ENABLED: value as string });
      expect((await listed(b)).available).toBe(false);
      expect((await personaChat(b, 'health', 'How can I sleep better?')).status).toBe(403);
    }
  });

  it('stays closed when persona chat itself is not configured, even with the switch on', async () => {
    const b = await open({ PLAYGROUND_TESTER_SECRET: '' });
    expect((await listed(b)).available).toBe(false);
    expect((await personaChat(b, 'health')).status).toBe(403);
  });

  it('opens Health to every tester session when switched on, without touching the other personas', async () => {
    const calls = fakeAiCore({ chat: (c) => (c.body.persona_id === 'health' ? healthReply(c) : undefined) });
    const b = await open();
    expect(await listed(b)).toMatchObject({ id: 'health', label: 'Health', tagline: 'Wellness & Education', available: true });
    const res = await personaChat(b, 'health', 'How can I sleep better?');
    expect(res.status).toBe(200);
    expect(res.data).toMatchObject({ mode: 'persona_chat', status: 'success', model_requested: 'health', provider: 'ai-core-persona' });
    expect(res.data.response).toBe('Try a fixed bedtime.');
    const chat = calls.find(isPersona)!;
    // Health never receives birth details or any profile data, only the tester's own message and language.
    expect(chat.body).toEqual({ persona_id: 'health', message: 'How can I sleep better?', language: 'auto' });
    expect((await personaChat(b, 'love')).status).toBe(200);
    expect((await personaChat(b, 'career')).status).toBe(200);
  });

  it('keeps Health conversations per session and per persona (a Love token is never reused for Health)', async () => {
    const calls = fakeAiCore({ chat: (c) => (c.body.persona_id === 'health' ? healthReply(c) : undefined) });
    const b = await open();
    await personaChat(b, 'love', 'hi');
    await personaChat(b, 'health', 'one');
    await personaChat(b, 'health', 'two');
    const chats = calls.filter(isPersona);
    expect(chats[1]!.body.session_token).toBeUndefined();                       // first Health turn starts a new session
    expect(chats[2]!.body.session_token).toBe('v1.health000000000000000001.mac'); // follow-up continues it
    const rows = await sql`select persona from playground.persona_sessions order by persona` as unknown as { persona: string }[];
    expect(rows.map((r) => r.persona)).toEqual(['health', 'love']);
  });

  it('records an emergency reply as the expected answer, not a failure', async () => {
    fakeAiCore({ chat: () => Response.json({ status: 'emergency', persona_id: 'health', reply: 'Call 112 now.', session_token: null,
      new_session: false, redirect_to: null, requires_confirmation: false, language: 'en', persisted: false }) });
    const b = await open();
    const res = await personaChat(b, 'health', 'I have severe chest pain');
    expect(res.status).toBe(200);
    expect(res.data.response).toContain('112');
    expect(res.data.status).toBe('success');
  });

  it('never leaks the tester secret or the switch name to the browser', async () => {
    const b = await open();
    const { text } = await b.json('/api/playground/models');
    expect(text).not.toContain(TESTER_SECRET);
    expect(text).not.toContain('HEALTH_PERSONA_ENABLED');
  });
});

// ── Remedies Engine metadata from ai-core (remedy_sources) and the purchase notice in the reply text ──────────────────────
describe('remedy source metadata and purchase notices', () => {
  const SOURCE = {
    remedy_id: 'kaale_til_daan', name: 'Donating black sesame (kaale til) on Saturday', kb_status: 'exact',
    source_label: 'Lal Kitab material', variants: [],
    documented_in: [{ title: 'Fasting & Pooja Remedies', file: 'Fasting & Pooja Remedies.pdf', pages: '5-6', chunk_id: 'remedies__fp__saturn_s9__001' }],
    note: "Shows where this practice is described in Tradeva's reference material. It does not show that the practice works, and no result is guaranteed.",
  };
  const NOTICE = 'Ye traditional spiritual ya astrological suggestions hain. Tradeva kisi particular result ki guarantee nahi deta.';

  it('passes valid persona remedy_sources through, drops malformed ones, and keeps the notice text as sent', async () => {
    fakeAiCore({
      chat: (c) => Response.json({
        status: 'answered', persona_id: c.body.persona_id, reply: `Baat karke dekhiye.\n\n${NOTICE}`,
        session_token: 'v1.love000000000000000001.mac', new_session: true, redirect_to: null, requires_confirmation: false,
        language: 'hinglish', persisted: true, remedy_sources: [SOURCE, { remedy_id: 'bad' }],
      }),
    });
    const res = await personaChat(tester, 'love', 'Rishte ke liye koi upay batao');
    expect(res.data.status).toBe('success');
    expect(res.data.response).toBe(`Baat karke dekhiye.\n\n${NOTICE}`);
    expect(res.data.response.split(NOTICE)).toHaveLength(2);                    // exactly once, never added again here
    expect(res.data.metadata.persona.remedy_sources).toEqual([SOURCE]);
  });

  it('gives an empty list when ai-core sends no remedy_sources', async () => {
    fakeAiCore();
    const res = await personaChat(tester, 'career', 'resume tips?');
    expect(res.data.metadata.persona.remedy_sources).toEqual([]);
  });

  it('passes Kundli chatbot remedy_sources through under ai_core', async () => {
    mockUpstream((c) => (isChatbot(c) ? Response.json(chatbotReply({ remedy_sources: [SOURCE, 'junk'] })) : undefined));
    const res = await kundliChat(tester, 'Shani ke liye upay batao');
    expect(res.data.metadata.ai_core.remedy_sources).toEqual([SOURCE]);
  });

  it('a malformed remedy_sources value never makes the persona reply unreadable', async () => {
    fakeAiCore({
      chat: (c) => Response.json({
        status: 'answered', persona_id: c.body.persona_id, reply: 'ok', session_token: 'v1.career000000000000000001.mac',
        new_session: true, redirect_to: null, requires_confirmation: false, language: 'en', persisted: true, remedy_sources: 'oops',
      }),
    });
    const res = await personaChat(tester, 'career', 'hi');
    expect(res.data.status).toBe('success');
    expect(res.data.metadata.persona.remedy_sources).toEqual([]);
  });
});
