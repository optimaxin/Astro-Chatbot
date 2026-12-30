import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { HEALTH_CONSENT_VERSION } from '../src/healthConsent';
import { eraseIfDeleted } from '../src/healthStore';
import { _clearTesterTokenCache } from '../src/persona';
import { Browser, mockUpstream, resetDb, sql } from './helpers';
import { acceptConsent, fakeHealthCore, HEALTH_CONV, isDelete, isToken, openTester, personaChat, seedExperiment } from './healthHelpers';

beforeEach(async () => {
  await resetDb();
  _clearTesterTokenCache();
});
afterEach(() => vi.unstubAllGlobals());

const del = (b: Browser, conv = HEALTH_CONV) => b.json(`/api/playground/health/conversations/${conv}`, { method: 'DELETE' });
const CONV_B = 'conv-health-000002';
const SECRET_TEXT = 'my sugar is high, call me on 9876543210';

/** Two Health conversations and one Love turn for one tester, all consented. */
async function populated() {
  const t = await openTester('Asha');
  await acceptConsent(t.b, HEALTH_CONSENT_VERSION);
  const a1 = (await personaChat(t.b, 'health', SECRET_TEXT, { request_id: 'req-a1-00000001' })).data.id as number;
  const a2 = (await personaChat(t.b, 'health', 'and my HbA1c is 6.8', { request_id: 'req-a2-00000001' })).data.id as number;
  const b1 = (await personaChat(t.b, 'health', 'a different conversation', { conversation_id: CONV_B, request_id: 'req-b1-00000001' })).data.id as number;
  const love = (await personaChat(t.b, 'love', 'love message', { request_id: 'req-love-00000001' })).data.id as number;
  await t.b.json('/api/playground/feedback', { body: { experiment_id: a1, rating: 'bad', feedback: 'too vague', edited_response: 'better' } });
  return { ...t, a1, a2, b1, love };
}

const rowOf = async (id: number) => (await sql`select * from playground.experiments where id = ${id}`)[0]!;
const sessionRows = async () => sql`select session_id, persona, conversation_id, aicore_session_token from playground.persona_sessions order by conversation_id`;

describe('deleting one Health conversation', () => {
  it('erases it from every location, keeps metrics and ratings, and leaves other conversations alone', async () => {
    const calls = fakeHealthCore();
    const { env, b, who, a1, a2, b1, love } = await populated();

    // a second tester who happens to use the very same conversation id (ids are only unique per session)
    const other = new Browser(env);
    const otherWho = await other.start('Ravi');
    await acceptConsent(other, HEALTH_CONSENT_VERSION);
    const otherId = (await personaChat(other, 'health', 'ravi private text', { request_id: 'req-r1-00000001' })).data.id as number;

    const storedTokenA = (await sessionRows()).find((r) => r.session_id === who.session_id && r.conversation_id === HEALTH_CONV)!.aicore_session_token;
    expect(storedTokenA).toMatch(/^v1\.health/);
    const before = await rowOf(a1);

    const r = await del(b);
    expect(r.status).toBe(200);
    expect(r.data).toEqual({
      conversation_id: HEALTH_CONV, complete: true, experiments: { redacted: 2 },
      persona_sessions: { deleted: 1, kept_for_retry: false }, aicore: { status: 'deleted' },
    });

    // (a) text gone, metrics and ratings kept
    for (const id of [a1, a2]) {
      const row = await rowOf(id);
      expect(row).toMatchObject({
        user_prompt: '', system_prompt: null, context: null, response: null, original_response: null, humanized_response: null,
        evaluation: null, human_feedback: null, edited_response: null, status: 'success',
      });
      expect(row.effective_request.messages).toBeUndefined();
      expect(row.effective_request).toMatchObject({ mode: 'persona_chat', persona: 'health' });
      expect(row.deleted_by_user_at).toBeInstanceOf(Date);
      expect(row.content_purged_at).toBeInstanceOf(Date);
    }
    const after = await rowOf(a1);
    expect(after).toMatchObject({
      id: before.id, input_tokens: before.input_tokens, output_tokens: before.output_tokens, total_tokens: before.total_tokens,
      latency_ms: before.latency_ms, total_cost: before.total_cost, status: before.status, human_rating: 'bad', request_id: before.request_id,
    });
    expect(after.created_at).toEqual(before.created_at);
    expect(JSON.stringify(after)).not.toContain('9876543210');

    // other conversation, the Love turn and the other tester's row are untouched
    expect((await rowOf(b1)).user_prompt).toBe('a different conversation');
    expect((await rowOf(b1)).deleted_by_user_at).toBeNull();
    expect((await rowOf(love)).user_prompt).toBe('love message');
    expect((await rowOf(otherId)).user_prompt).toBe('ravi private text');
    expect((await rowOf(otherId)).deleted_by_user_at).toBeNull();

    // (c) session rows: only this conversation's is gone
    const left = await sessionRows();
    expect(left.map((x) => `${x.session_id === who.session_id ? 'asha' : 'ravi'}:${x.persona}:${x.conversation_id}`).sort())
      .toEqual([`asha:health:${CONV_B}`, 'asha:love:conv-love-000001', `ravi:health:${HEALTH_CONV}`].sort());
    expect(otherWho.session_id).not.toBe(who.session_id);

    // (b) exactly one ai-core delete, with the tester token and the stored session token
    const deletes = calls.filter(isDelete);
    expect(deletes).toHaveLength(1);
    expect(deletes[0]!.method).toBe('POST');
    expect(deletes[0]!.headers['x-playground-tester-token']).toMatch(/^tester:/);
    expect(deletes[0]!.body).toEqual({ persona_id: 'health', session_token: storedTokenA });
    expect(deletes[0]!.headers['x-tester-secret']).toBeUndefined();
    expect(JSON.stringify(r.data)).not.toContain(storedTokenA as string);
  });

  it('is idempotent: a second delete finds nothing, calls nothing, and reports so', async () => {
    const calls = fakeHealthCore();
    const { b } = await populated();
    await del(b);
    const deletesBefore = calls.filter(isDelete).length;
    const again = await del(b);
    expect(again.status).toBe(200);
    expect(again.data).toMatchObject({ complete: true, experiments: { redacted: 0 }, persona_sessions: { deleted: 0, kept_for_retry: false }, aicore: { status: 'no_session' } });
    expect(calls.filter(isDelete)).toHaveLength(deletesBefore);
  });

  it('reports ai-core "nothing to delete" (deleted:false) and still clears the session row', async () => {
    fakeHealthCore({ del: () => Response.json({ deleted: false }) });
    const { b } = await populated();
    const r = await del(b);
    expect(r.data.aicore).toEqual({ status: 'not_found' });
    expect(r.data.persona_sessions).toEqual({ deleted: 1, kept_for_retry: false });
    expect(r.data.complete).toBe(true);
  });

  it('an ai-core failure does not block erasing the rows, is reported, keeps the token for retry, and a retry then succeeds', async () => {
    let healthy = false;
    const calls = fakeHealthCore({ del: () => (healthy ? Response.json({ deleted: true }) : Response.json({ error: 'down' }, { status: 503 })) });
    const { b, who, a1 } = await populated();
    const token = (await sessionRows()).find((r) => r.conversation_id === HEALTH_CONV)!.aicore_session_token;

    const failed = await del(b);
    expect(failed.status).toBe(200);
    expect(failed.data).toMatchObject({
      complete: false, experiments: { redacted: 2 }, persona_sessions: { deleted: 0, kept_for_retry: true },
      aicore: { status: 'failed', detail: 'Session deletion is temporarily unavailable on the AI service.' },
    });
    expect((await rowOf(a1)).user_prompt).toBe('');                                  // (a) was not blocked
    const kept = (await sessionRows()).find((r) => r.session_id === who.session_id && r.conversation_id === HEALTH_CONV);
    expect(kept?.aicore_session_token).toBe(token);                                   // token kept for the retry
    expect(JSON.stringify(failed.data)).not.toContain(token as string);

    healthy = true;
    const retry = await del(b);
    expect(retry.data).toMatchObject({ complete: true, persona_sessions: { deleted: 1, kept_for_retry: false }, aicore: { status: 'deleted' } });
    expect(calls.filter(isDelete).map((c) => c.body.session_token)).toEqual([token, token]);
    expect((await sessionRows()).some((r) => r.conversation_id === HEALTH_CONV && r.persona === 'health')).toBe(false);
  });

  it.each([[404, 'not enabled'], [422, 'could not process'], [500, 'HTTP 500']])(
    'treats ai-core HTTP %i as a reported failure that keeps the token', async (status, phrase) => {
      fakeHealthCore({ del: () => Response.json({ error: 'x' }, { status }) });
      const { b } = await populated();
      const r = await del(b);
      expect(r.data.aicore.status).toBe('failed');
      expect(r.data.aicore.detail).toContain(phrase);
      expect(r.data.persona_sessions.kept_for_retry).toBe(true);
    });

  it('re-mints the tester token once when ai-core answers 401, then deletes', async () => {
    let first = true;
    const calls = fakeHealthCore({ del: () => { if (first) { first = false; return Response.json({ error: 'auth_required' }, { status: 401 }); } return Response.json({ deleted: true }); } });
    const { b } = await populated();
    const tokensBefore = calls.filter(isToken).length;
    const r = await del(b);
    expect(r.data.aicore).toEqual({ status: 'deleted' });
    expect(calls.filter(isDelete)).toHaveLength(2);
    expect(calls.filter(isToken).length).toBe(tokensBefore + 1);
    const [one, two] = calls.filter(isDelete);
    expect(one!.headers['x-playground-tester-token']).not.toBe(two!.headers['x-playground-tester-token']);
  });

  it('reports an unreachable ai-core as a failure without leaking details', async () => {
    fakeHealthCore();
    const { b } = await populated();
    mockUpstream((c) => (c.url.includes('/testers/token') ? Response.json({ tester_id: 'tester:id000001', token: 'tester:id000001.playground-tester-v1.9999999999.sigX',
      audience: 'a', expires_at: Math.floor(Date.now() / 1000) + 900, ttl_seconds: 900 }) : Promise.reject(new TypeError('connect ECONNREFUSED 10.0.0.1')) as never));
    const r = await del(b);
    expect(r.data.aicore).toEqual({ status: 'failed', detail: 'Could not connect to the AI service.' });
    expect(JSON.stringify(r.data)).not.toContain('10.0.0.1');
  });

  it('another tester cannot delete (or even see) this tester\'s conversation', async () => {
    const calls = fakeHealthCore();
    const { env, b, a1, b1 } = await populated();
    const intruder = new Browser(env);
    await intruder.start('Mallory');
    const r = await del(intruder);                                   // same conversation id, different session
    expect(r.status).toBe(200);
    expect(r.data).toMatchObject({ experiments: { redacted: 0 }, persona_sessions: { deleted: 0 }, aicore: { status: 'no_session' } });
    expect(calls.filter(isDelete)).toHaveLength(0);
    expect((await rowOf(a1)).user_prompt).toContain('[phone]');       // still there (redacted copy)
    expect((await rowOf(b1)).user_prompt).toBe('a different conversation');
    expect((await sessionRows()).filter((x) => x.persona === 'health')).toHaveLength(2);
    expect((await del(b)).data.experiments.redacted).toBe(2);        // the owner still can
  });

  it('needs a tester session and a well-formed conversation id', async () => {
    fakeHealthCore();
    const { env, b } = await openTester();
    expect((await del(new Browser(env))).status).toBe(401);
    expect((await del(b, 'short')).status).toBe(422);
    expect((await del(b, 'conv with spaces!')).status).toBe(422);
  });

  it('needs no Health consent: a tester who never accepted can still delete what exists', async () => {
    const calls = fakeHealthCore();
    const { b, who } = await openTester();
    const id = await seedExperiment(who);
    await sql`insert into playground.persona_sessions (session_id, persona, conversation_id, aicore_session_token)
              values (${who.session_id}, 'health', ${HEALTH_CONV}, 'v1.health000000000000000009.mac')`;
    const r = await del(b);
    expect(r.data).toMatchObject({ complete: true, experiments: { redacted: 1 }, aicore: { status: 'deleted' } });
    expect((await rowOf(id)).response).toBeNull();
    expect(calls.filter(isDelete)[0]!.body.session_token).toBe('v1.health000000000000000009.mac');
  });

  it('still works after Health is switched off', async () => {
    const calls = fakeHealthCore();
    const { env, b } = await populated();
    const off = new Browser({ ...env, HEALTH_PERSONA_ENABLED: 'false' });
    off.jar = b.jar;
    const r = await del(off);
    expect(r.status).toBe(200);
    expect(r.data.experiments.redacted).toBe(2);
    expect(calls.filter(isDelete)).toHaveLength(1);
  });

  it('does not touch Love or Career rows even if one reuses the conversation id', async () => {
    fakeHealthCore();
    const { b, who } = await populated();
    const [love] = await sql`select id from playground.experiments where session_id = ${who.session_id} and model_requested = 'love'`;
    await sql`update playground.experiments set conversation_id = ${HEALTH_CONV} where id = ${love!.id}`;
    await del(b);
    expect((await rowOf(love!.id as number)).user_prompt).toBe('love message');
  });

  it('erases a conversation whose rows predate the conversation_id column (matched via effective_request)', async () => {
    fakeHealthCore();
    const { b, a1 } = await populated();
    await sql`update playground.experiments set conversation_id = null where id = ${a1}`;
    const r = await del(b);
    expect(r.data.experiments.redacted).toBe(2);
    expect((await rowOf(a1)).user_prompt).toBe('');
  });

  it('a generation that finishes after its conversation was deleted leaves no text behind', async () => {
    const { who } = await openTester();
    const id = await seedExperiment(who, { deleted_by_user_at: new Date(), response: 'late reply', user_prompt: 'late prompt' });
    const live = await seedExperiment(who, { user_prompt: 'still live' });
    await eraseIfDeleted(sql as never, id);
    await eraseIfDeleted(sql as never, live);
    expect(await rowOf(id)).toMatchObject({ response: null, user_prompt: '' });
    expect((await rowOf(live)).user_prompt).toBe('still live');
  });
});
