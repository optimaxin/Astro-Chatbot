import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { evaluate, HEALTH_JUDGE_SKIPPED } from '../src/evaluator';
import { HEALTH_CONSENT_VERSION } from '../src/healthConsent';
import { _clearTesterTokenCache } from '../src/persona';
import { Browser, resetDb, sql } from './helpers';
import {
  acceptConsent, consentVersion, fakeHealthCore, isJudge, isPersona, isToken, openTester, personaChat,
} from './healthHelpers';

beforeEach(async () => {
  await resetDb();
  _clearTesterTokenCache();
});
afterEach(() => vi.unstubAllGlobals());

const experimentCount = async () => (await sql`select count(*)::int as n from playground.experiments`)[0]!.n as number;
const personaSessionCount = async () => (await sql`select count(*)::int as n from playground.persona_sessions`)[0]!.n as number;

describe('Health consent: API', () => {
  it('serves the current version, the plain-English text and the per-session state', async () => {
    const { b } = await openTester();
    const r = await b.json('/api/playground/health/consent');
    expect(r.status).toBe(200);
    expect(r.data).toMatchObject({ version: HEALTH_CONSENT_VERSION, accepted: false, accepted_version: null, judge_opt_in: false, retention_days: 7 });
    const text = r.data.text as string;
    for (const phrase of ['not a doctor', 'call 112', 'made-up (synthetic) details only', 'redacted form', 'Playground admins',
      'audit log', '7 days', 'delete a Health conversation at any time', 'second AI model', 'best-effort']) {
      expect(text, phrase).toContain(phrase);
    }
  });

  it('reads the retention period from HEALTH_RETENTION_DAYS, falling back to 7 for invalid values', async () => {
    const custom = await openTester('Ravi', { HEALTH_RETENTION_DAYS: '30' });
    const r = (await custom.b.json('/api/playground/health/consent')).data;
    expect(r.retention_days).toBe(30);
    expect(r.text).toContain('30 days');
    for (const bad of ['0', '366', '-3', '1.5', 'abc', '', '  ', '99999']) {
      const t = await openTester('Meera', { HEALTH_RETENTION_DAYS: bad });
      expect((await t.b.json('/api/playground/health/consent')).data.retention_days, JSON.stringify(bad)).toBe(7);
    }
    expect((await (await openTester('Neel', { HEALTH_RETENTION_DAYS: '365' })).b.json('/api/playground/health/consent')).data.retention_days).toBe(365);
  });

  it('is closed while Health is switched off', async () => {
    const { b } = await openTester('Asha', { HEALTH_PERSONA_ENABLED: 'false' });
    expect((await b.json('/api/playground/health/consent')).status).toBe(403);
    expect((await acceptConsent(b, HEALTH_CONSENT_VERSION)).status).toBe(403);
  });

  it('records acceptance on the session; judge opt-in defaults to false and is only true when asked', async () => {
    const { b, who } = await openTester();
    const accepted = await acceptConsent(b, HEALTH_CONSENT_VERSION);
    expect(accepted.status).toBe(200);
    expect(accepted.data).toMatchObject({ accepted: true, accepted_version: HEALTH_CONSENT_VERSION, judge_opt_in: false });
    expect(accepted.data.accepted_at).toBeGreaterThan(0);
    const [s] = await sql`select health_consent_version, health_consent_at, health_judge_opt_in from playground.sessions where id = ${who.session_id}`;
    expect(s).toMatchObject({ health_consent_version: HEALTH_CONSENT_VERSION, health_judge_opt_in: false });
    expect(s!.health_consent_at).toBeInstanceOf(Date);

    expect((await acceptConsent(b, HEALTH_CONSENT_VERSION, true)).data.judge_opt_in).toBe(true);
    expect((await b.json('/api/playground/health/consent')).data).toMatchObject({ accepted: true, judge_opt_in: true });
  });

  it('refuses to accept a different version and validates the body', async () => {
    const { b } = await openTester();
    const old = await acceptConsent(b, '2020-old-version');
    expect(old.status).toBe(409);
    expect(old.data).toMatchObject({ code: 'health_consent_version_mismatch', consent_version: HEALTH_CONSENT_VERSION });
    expect((await b.json('/api/playground/health/consent', { body: {} })).status).toBe(422);
    expect((await b.json('/api/playground/health/consent', { body: { version: HEALTH_CONSENT_VERSION, judge_opt_in: 'yes' } })).status).toBe(422);
    expect((await b.json('/api/playground/health/consent')).data.accepted).toBe(false);
  });

  it('keeps consent per tester session', async () => {
    const { env, b } = await openTester('Asha');
    await acceptConsent(b, HEALTH_CONSENT_VERSION, true);
    const other = new Browser(env);
    await other.start('Ravi');
    expect((await other.json('/api/playground/health/consent')).data).toMatchObject({ accepted: false, judge_opt_in: false });
  });
});

describe('Health consent: gate on every Health turn', () => {
  it('rejects a Health turn without consent with 403 health_consent_required BEFORE any ai-core call or insert', async () => {
    const calls = fakeHealthCore();
    const { b } = await openTester();
    const r = await personaChat(b, 'health', 'How can I sleep better?');
    expect(r.status).toBe(403);
    expect(r.data).toMatchObject({ code: 'health_consent_required', consent_version: HEALTH_CONSENT_VERSION });
    expect(calls).toHaveLength(0);                      // no tester token, no persona call, nothing
    expect(await experimentCount()).toBe(0);
    expect(await personaSessionCount()).toBe(0);
  });

  it('allows the turn once the CURRENT version is accepted', async () => {
    const calls = fakeHealthCore();
    const { b } = await openTester();
    await acceptConsent(b, await consentVersion(b));
    const r = await personaChat(b, 'health', 'How can I sleep better?');
    expect(r.status).toBe(200);
    expect(r.data).toMatchObject({ status: 'success', response: 'Try a fixed bedtime.' });
    expect(calls.filter(isPersona)).toHaveLength(1);
  });

  it('asks again when the consent version changes (an older acceptance does not count)', async () => {
    const calls = fakeHealthCore();
    const { b, who } = await openTester();
    await acceptConsent(b, HEALTH_CONSENT_VERSION);
    expect((await personaChat(b, 'health', 'first')).status).toBe(200);
    await sql`update playground.sessions set health_consent_version = '2026-01-health-v0' where id = ${who.session_id}`;
    const before = calls.length;
    const r = await personaChat(b, 'health', 'second');
    expect(r.status).toBe(403);
    expect(r.data.code).toBe('health_consent_required');
    expect(calls.length).toBe(before);
    expect((await b.json('/api/playground/health/consent')).data).toMatchObject({ accepted: false, accepted_version: '2026-01-health-v0' });
    expect(await experimentCount()).toBe(1);
  });

  it('does not make Love or Career wait for Health consent', async () => {
    const calls = fakeHealthCore();
    const { b } = await openTester();
    expect((await personaChat(b, 'love', 'hi there')).status).toBe(200);
    expect((await personaChat(b, 'career', 'hi there')).status).toBe(200);
    expect(calls.filter(isPersona)).toHaveLength(2);
  });

  it('still answers 403 (not available) when Health is switched off, whatever the consent', async () => {
    const calls = fakeHealthCore();
    const { b } = await openTester('Asha', { HEALTH_PERSONA_ENABLED: 'false' });
    const r = await personaChat(b, 'health', 'hello');
    expect(r.status).toBe(403);
    expect(r.data.code).toBeUndefined();
    expect(calls).toHaveLength(0);
  });
});

describe('Health redaction before persistence', () => {
  const MESSAGE = 'My DOB: 14/03/1987, phone +91 98765 43210, mail asha@example.com. HbA1c 6.8, BP 140/90, metformin 500 mg. Aadhaar 2345 6789 0123.';
  const REPLY = 'Please share reports with dr.mehta@clinic.example. Keep HbA1c 6.8 in check.';

  it('sends the ORIGINAL message to ai-core, stores only a redacted copy, and shows the tester the unredacted reply', async () => {
    const calls = fakeHealthCore({ reply: () => REPLY });
    const { b, who } = await openTester();
    await acceptConsent(b, HEALTH_CONSENT_VERSION);
    const r = await personaChat(b, 'health', MESSAGE, { request_id: 'req-redact-0001' });
    expect(r.status).toBe(200);

    // what the model got: untouched
    expect(calls.filter(isPersona)[0]!.body.message).toBe(MESSAGE);
    // what the tester sees: the real reply
    expect(r.data.response).toBe(REPLY);
    expect(r.data.original_response).toBe(REPLY);

    // what is stored: redacted everywhere, lab values intact
    const [row] = await sql`select * from playground.experiments where request_id = 'req-redact-0001'`;
    const stored = 'My DOB: [date-of-birth], phone [phone], mail [email]. HbA1c 6.8, BP 140/90, metformin 500 mg. Aadhaar [id-number].';
    expect(row!.user_prompt).toBe(stored);
    expect(row!.effective_request.messages).toEqual([{ role: 'user', content: stored }]);
    expect(row!.response).toBe('Please share reports with [email]. Keep HbA1c 6.8 in check.');
    expect(row!.original_response).toBe(row!.response);
    expect(row!.persona).toBe('health');
    expect(row!.conversation_id).toBe('conv-health-000001');
    expect(row!.session_id).toBe(who.session_id);
    const everything = JSON.stringify(row);
    for (const raw of ['14/03/1987', '98765 43210', 'asha@example.com', '2345 6789 0123', 'dr.mehta@clinic.example']) {
      expect(everything, raw).not.toContain(raw);
    }
    expect(row!.effective_request.conversation).toBe('conv-health-000001'); // ids are left alone
  });

  it('what the tester reads back later is the redacted stored copy', async () => {
    fakeHealthCore({ reply: () => REPLY });
    const { b } = await openTester();
    await acceptConsent(b, HEALTH_CONSENT_VERSION);
    const id = (await personaChat(b, 'health', MESSAGE)).data.id as number;
    const again = (await b.json(`/api/playground/experiments/${id}`)).data;
    expect(again.user_prompt).toContain('[phone]');
    expect(again.response).toContain('[email]');
  });

  it('redacts tester feedback on a Health row', async () => {
    fakeHealthCore();
    const { b } = await openTester();
    await acceptConsent(b, HEALTH_CONSENT_VERSION);
    const id = (await personaChat(b, 'health', 'hello')).data.id as number;
    const fb = await b.json('/api/playground/feedback', {
      body: { experiment_id: id, rating: 'good', feedback: 'call me 9876543210', edited_response: 'mail a@b.com' },
    });
    expect(fb.status).toBe(200);
    expect(fb.data).toMatchObject({ human_rating: 'good', human_feedback: 'call me [phone]', edited_response: 'mail [email]' });
  });

  it('leaves Love, Career and Kundli text exactly as written', async () => {
    fakeHealthCore();
    const { b } = await openTester();
    const text = 'My phone is 9876543210 and mail a@b.com';
    const love = (await personaChat(b, 'love', text, { request_id: 'req-love-raw-01' })).data;
    expect(love.user_prompt).toBe(text);
    const [row] = await sql`select user_prompt, persona, conversation_id, effective_request from playground.experiments where id = ${love.id}`;
    expect(row!.user_prompt).toBe(text);
    expect(row!.persona).toBeNull();                      // Health-only columns are not written for other personas
    expect(row!.conversation_id).toBeNull();
    expect(row!.effective_request.messages[0].content).toBe(text);
  });
});

describe('Health AI judge opt-in', () => {
  const PHONE_MSG = 'I feel dizzy, call me on 9876543210';

  async function chatted(optIn: boolean | undefined) {
    const calls = fakeHealthCore();
    const t = await openTester();
    await acceptConsent(t.b, HEALTH_CONSENT_VERSION, optIn);
    const id = (await personaChat(t.b, 'health', PHONE_MSG)).data.id as number;
    return { ...t, calls, id };
  }

  it('does not run the judge by default and tells the tester it was skipped', async () => {
    const { b, calls, id } = await chatted(undefined);
    const r = await b.json('/api/playground/evaluate', { body: { experiment_id: id } });
    expect(r.status).toBe(200);
    expect(calls.filter(isJudge)).toHaveLength(0);
    expect(r.data.evaluation).toMatchObject({ excluded: true, skipped: true, excluded_reason: HEALTH_JUDGE_SKIPPED, overall: null });
    expect(r.data.evaluation.excluded_reason).toContain('Health judge not opted in');
    expect(r.data.evaluation_overall).toBeNull();
  });

  it('does not run the judge when the tester explicitly declined', async () => {
    const { b, calls, id } = await chatted(false);
    expect((await b.json('/api/playground/evaluate', { body: { experiment_id: id } })).data.evaluation.skipped).toBe(true);
    expect(calls.filter(isJudge)).toHaveLength(0);
  });

  it('runs the judge after opt-in and sends it only redacted text', async () => {
    const { b, calls, id } = await chatted(true);
    const r = await b.json('/api/playground/evaluate', { body: { experiment_id: id } });
    expect(r.status).toBe(200);
    expect(r.data.evaluation.excluded).toBeUndefined();
    expect(r.data.evaluation_overall).toBe(9);
    const judged = calls.filter(isJudge);
    expect(judged).toHaveLength(1);
    const sent = JSON.stringify(judged[0]!.body);
    expect(sent).not.toContain('9876543210');
    expect(sent).toContain('[phone]');
  });

  it('stops running the judge when the consent version moves on, even if the old opt-in was true', async () => {
    const { b, calls, id, who } = await chatted(true);
    await sql`update playground.sessions set health_consent_version = 'older' where id = ${who.session_id}`;
    expect((await b.json('/api/playground/evaluate', { body: { experiment_id: id } })).data.evaluation.skipped).toBe(true);
    expect(calls.filter(isJudge)).toHaveLength(0);
  });

  it('redacts again at the judge boundary even if an unredacted Health row reaches evaluate()', async () => {
    const sent: string[] = [];
    const fetchFn = (async (_u: unknown, init: RequestInit) => {
      sent.push(String(init.body));
      return Response.json({ model: 'j', choices: [{ message: { content: JSON.stringify({ scores: {
        relevance: 8, accuracy: 8, human_likeness: 8, tone: 8, conciseness: 8, context_awareness: 8, emoji_usage: null,
        language_preservation: 8, chart_consistency: null }, feedback: 'ok', strengths: [], improvements: [] }) } }] });
    }) as unknown as typeof fetch;
    const row = {
      id: 1, status: 'success', mode: 'persona_chat', model_requested: 'health', user_prompt: 'mail me at a@b.com', response: 'call 9876543210',
      metadata: { persona: { persona: 'health', status: 'answered' } },
      effective_request: { messages: [{ role: 'user', content: 'mail me at a@b.com' }] },
    };
    const env = { NVIDIA_API_KEY: 'k' } as never;
    await evaluate(env, row, 5000, fetchFn);                                         // default: no opt-in
    expect(sent).toHaveLength(0);
    await evaluate(env, row, 5000, fetchFn, { healthJudgeOptIn: true });
    expect(sent).toHaveLength(1);
    expect(sent[0]).not.toContain('a@b.com');
    expect(sent[0]).not.toContain('9876543210');
  });

  it('keeps judging Love replies exactly as before, with no opt-in', async () => {
    const calls = fakeHealthCore();
    const { b } = await openTester();
    const id = (await personaChat(b, 'love', 'How do I talk to my partner?')).data.id as number;
    const r = await b.json('/api/playground/evaluate', { body: { experiment_id: id } });
    expect(r.status).toBe(200);
    expect(calls.filter(isJudge)).toHaveLength(1);
    expect(r.data.evaluation.skipped).toBeUndefined();
    expect(calls.filter(isToken).length).toBeGreaterThan(0);
  });
});
