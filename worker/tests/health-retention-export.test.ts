import ExcelJS from 'exceljs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { healthRetentionDays } from '../src/env';
import { purgeExpiredHealth } from '../src/healthPurge';
import { Browser, makeEnv, resetDb, sql } from './helpers';
import { openTester, seedExperiment } from './healthHelpers';

beforeEach(resetDb);
afterEach(() => vi.unstubAllGlobals());

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000);
const hoursAgo = (n: number) => new Date(Date.now() - n * 3_600_000);
const rowOf = async (id: number) => (await sql`select * from playground.experiments where id = ${id}`)[0]!;
const addSession = (who: { session_id: string }, persona: string, conv: string, updated: Date) => sql`
  insert into playground.persona_sessions (session_id, persona, conversation_id, aicore_session_token, updated_at)
  values (${who.session_id}, ${persona}, ${conv}, ${'v1.' + persona + conv.replace(/\W/g, '') + '.mac'}, ${updated})`;

/** Old/recent Health rows, an old Love row, an already-erased old Health row, plus matching session tokens. */
async function seeded() {
  const t = await openTester('Asha');
  const oldHealth = await seedExperiment(t.who, { created_at: daysAgo(10) });
  const midHealth = await seedExperiment(t.who, { created_at: daysAgo(2), user_prompt: 'two days old' });
  const newHealth = await seedExperiment(t.who, { created_at: hoursAgo(1), user_prompt: 'fresh' });
  const oldLove = await seedExperiment(t.who, { created_at: daysAgo(10), model_requested: 'love', persona: null, conversation_id: null, user_prompt: 'old love' });
  const oldDirect = await seedExperiment(t.who, { created_at: daysAgo(10), mode: 'direct_provider', provider: 'gemini', model: 'gemini-2.5-flash',
    model_requested: 'gemini-2.5-flash', persona: null, conversation_id: null, user_prompt: 'old direct' });
  const erased = await seedExperiment(t.who, { created_at: daysAgo(20), user_prompt: '', response: null, content_purged_at: daysAgo(5) });
  await addSession(t.who, 'health', 'conv-health-old-1', daysAgo(2));
  await addSession(t.who, 'health', 'conv-health-new-1', hoursAgo(2));
  await addSession(t.who, 'love', 'conv-love-old-001', daysAgo(2));
  return { ...t, oldHealth, midHealth, newHealth, oldLove, oldDirect, erased };
}

describe('HEALTH_RETENTION_DAYS', () => {
  it('defaults to 7 and accepts only integers 1..365', () => {
    expect(healthRetentionDays(undefined)).toBe(7);
    expect(healthRetentionDays('1')).toBe(1);
    expect(healthRetentionDays(' 30 ')).toBe(30);
    expect(healthRetentionDays('365')).toBe(365);
    for (const bad of ['', '0', '366', '-1', '2.5', 'ten', '1e2', '0007x', '99999']) expect(healthRetentionDays(bad), bad).toBe(7);
  });
});

describe('purgeExpiredHealth', () => {
  it('is a dry run by default: it counts and changes nothing', async () => {
    const s = await seeded();
    const r = await purgeExpiredHealth(sql as never, { days: 7 });
    expect(r).toEqual({ dry_run: true, days: 7, experiments: 1, persona_sessions: 1 });
    expect((await rowOf(s.oldHealth)).user_prompt).toBe('my question');
    expect((await sql`select 1 from playground.persona_sessions`).length).toBe(3);
  });

  it('stays a dry run unless BOTH dryRun:false and confirm:true are given', async () => {
    const s = await seeded();
    for (const opts of [{ dryRun: false }, { dryRun: true, confirm: true }, { confirm: true }, { dryRun: false, confirm: false }]) {
      const r = await purgeExpiredHealth(sql as never, { days: 7, ...opts });
      expect(r.dry_run, JSON.stringify(opts)).toBe(true);
    }
    expect((await rowOf(s.oldHealth)).response).toBe('the answer');
  });

  it('executes with confirmation: blanks only old Health text, keeps metrics, ratings and timestamps', async () => {
    const s = await seeded();
    const before = await rowOf(s.oldHealth);
    const r = await purgeExpiredHealth(sql as never, { days: 7, dryRun: false, confirm: true });
    expect(r).toEqual({ dry_run: false, days: 7, experiments: 1, persona_sessions: 1 });

    const after = await rowOf(s.oldHealth);
    expect(after).toMatchObject({
      user_prompt: '', system_prompt: null, context: null, response: null, original_response: null, humanized_response: null,
      evaluation: null, human_feedback: null, edited_response: null,
    });
    expect(after.effective_request.messages).toBeUndefined();
    expect(after.effective_request).toMatchObject({ persona: 'health', language: 'auto' });
    expect(after.params).toEqual({});
    expect(after.content_purged_at).toBeInstanceOf(Date);
    expect(after.deleted_by_user_at).toBeNull();
    // kept
    for (const k of ['id', 'request_id', 'input_tokens', 'output_tokens', 'total_tokens', 'latency_ms', 'total_cost', 'currency', 'status',
      'human_rating', 'evaluation_overall', 'created_at', 'mode', 'provider', 'model', 'model_requested', 'session_id', 'tester_name', 'usage_source']) {
      expect(after[k], k).toEqual(before[k]);
    }
    expect(after.human_rating).toBe('good');
    expect(after.evaluation_overall).toBe(8);

    // untouched: newer Health rows, an old Love row, an old direct-model row
    expect((await rowOf(s.midHealth)).user_prompt).toBe('two days old');
    expect((await rowOf(s.newHealth)).user_prompt).toBe('fresh');
    expect((await rowOf(s.oldLove)).user_prompt).toBe('old love');
    expect((await rowOf(s.oldLove)).content_purged_at).toBeNull();
    expect((await rowOf(s.oldDirect)).response).toBe('the answer');

    // only the Health session token idle for more than 24h is gone
    const left = await sql`select persona, conversation_id from playground.persona_sessions order by conversation_id`;
    expect(left.map((x) => `${x.persona}:${x.conversation_id}`)).toEqual(['health:conv-health-new-1', 'love:conv-love-old-001']);

    // running it again finds nothing more
    expect(await purgeExpiredHealth(sql as never, { days: 7, dryRun: false, confirm: true })).toMatchObject({ experiments: 0, persona_sessions: 0 });
  });

  it('honours the number of days', async () => {
    const s = await seeded();
    expect((await purgeExpiredHealth(sql as never, { days: 1 })).experiments).toBe(2);   // 10 and 2 days old
    expect((await purgeExpiredHealth(sql as never, { days: 30 })).experiments).toBe(0);
    await purgeExpiredHealth(sql as never, { days: 1, dryRun: false, confirm: true });
    expect((await rowOf(s.midHealth)).user_prompt).toBe('');
    expect((await rowOf(s.newHealth)).user_prompt).toBe('fresh');
  });

  it('rejects an invalid number of days', async () => {
    for (const days of [0, -1, 366, 1.5, Number.NaN]) {
      await expect(purgeExpiredHealth(sql as never, { days })).rejects.toThrow(RangeError);
    }
  });
});

describe('POST /api/admin/health/purge', () => {
  async function adminFor(over: Record<string, string> = {}) {
    const admin = new Browser(await makeEnv({ ...over }));
    const login = await admin.adminLogin();
    return { admin, csrf: login.data.csrf_token as string };
  }
  const post = (a: { admin: Browser; csrf: string }, body: unknown) =>
    a.admin.json('/api/admin/health/purge', { body, headers: { 'X-CSRF-Token': a.csrf } });

  it('needs an admin session and a CSRF token', async () => {
    await seeded();
    const anon = new Browser(await makeEnv());
    expect((await anon.json('/api/admin/health/purge', { body: {} })).status).toBe(401);
    const a = await adminFor();
    expect((await a.admin.json('/api/admin/health/purge', { body: {} })).status).toBe(403);
    const t = await openTester('Zed');
    expect((await t.b.json('/api/admin/health/purge', { body: {} })).status).toBe(401);   // a tester session is not an admin
  });

  it('is a dry run by default, returns counts only, and audits without any text', async () => {
    const s = await seeded();
    const a = await adminFor();
    const r = await post(a, {});
    expect(r.status).toBe(200);
    expect(r.data).toEqual({ dry_run: true, days: 7, experiments: 1, persona_sessions: 1 });
    expect((await rowOf(s.oldHealth)).user_prompt).toBe('my question');
    const logs = (await a.admin.json('/api/admin/audit-logs')).data.items as { action: string; details: Record<string, unknown> }[];
    const entry = logs.find((l) => l.action === 'admin.health_purge_dry_run');
    expect(entry?.details).toEqual({ dry_run: true, days: 7, experiments: 1, persona_sessions: 1 });
    expect(JSON.stringify(logs)).not.toContain('my question');
  });

  it('does not execute without confirm, executes with it, and audits the execution', async () => {
    const s = await seeded();
    const a = await adminFor();
    expect((await post(a, { dry_run: false })).data.dry_run).toBe(true);
    expect((await rowOf(s.oldHealth)).response).toBe('the answer');
    const done = await post(a, { dry_run: false, confirm: true });
    expect(done.data).toEqual({ dry_run: false, days: 7, experiments: 1, persona_sessions: 1 });
    expect((await rowOf(s.oldHealth)).response).toBeNull();
    const logs = (await a.admin.json('/api/admin/audit-logs')).data.items as { action: string }[];
    expect(logs.some((l) => l.action === 'admin.health_purge')).toBe(true);
    expect((await post(a, { dry_run: 'no' })).status).toBe(422);
  });

  it('uses HEALTH_RETENTION_DAYS from the environment', async () => {
    const s = await seeded();
    const a = await adminFor({ HEALTH_RETENTION_DAYS: '1' });
    expect((await post(a, {})).data).toMatchObject({ days: 1, experiments: 2 });
    await post(a, { dry_run: false, confirm: true });
    expect((await rowOf(s.midHealth)).user_prompt).toBe('');
    expect((await rowOf(s.newHealth)).user_prompt).toBe('fresh');
  });
});

// ── exports and admin views ────────────────────────────────────────────────────────────────────────────────────
async function workbookText(res: Response): Promise<string> {
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.load(Buffer.from(await res.arrayBuffer()) as never);
  const out: string[] = [];
  wb.eachSheet((ws) => ws.eachRow((row) => row.eachCell((cell) => { out.push(String(typeof cell.value === 'object' && cell.value ? JSON.stringify(cell.value) : cell.value)); })));
  return out.join('\n');
}

describe('admin export and views of Health rows', () => {
  async function setup() {
    const t = await openTester('Asha');
    const health = await seedExperiment(t.who, { user_prompt: 'HEALTH-SECRET-PROMPT', response: 'HEALTH-SECRET-REPLY' });
    const love = await seedExperiment(t.who, { model_requested: 'love', persona: null, conversation_id: null, user_prompt: 'LOVE-VISIBLE-PROMPT', response: 'LOVE-VISIBLE-REPLY' });
    const direct = await seedExperiment(t.who, { mode: 'direct_provider', provider: 'gemini', model: 'gemini-2.5-flash', model_requested: 'gemini-2.5-flash',
      persona: null, conversation_id: null, user_prompt: 'DIRECT-VISIBLE-PROMPT', response: 'DIRECT-VISIBLE-REPLY' });
    const admin = new Browser(await makeEnv());
    await admin.adminLogin();
    return { ...t, health, love, direct, admin };
  }
  const audits = async (admin: Browser) =>
    (await admin.json('/api/admin/audit-logs?page_size=200')).data.items as { action: string; details: any }[];

  it('excludes Health rows from the Excel export by default and keeps every other row', async () => {
    const s = await setup();
    const res = await s.admin.call('/api/admin/export/excel');
    expect(res.status).toBe(200);
    const text = await workbookText(res);
    expect(text).not.toContain('HEALTH-SECRET');
    expect(text).toContain('LOVE-VISIBLE-PROMPT');
    expect(text).toContain('DIRECT-VISIBLE-REPLY');
    expect((await audits(s.admin)).some((a) => a.action === 'admin.health_export')).toBe(false);
    const exported = (await audits(s.admin)).find((a) => a.action === 'admin.export_excel')!;
    expect(exported.details.rows).toBe(2);
  });

  it('includes Health rows only with include_health=true, and then audits it (counts only)', async () => {
    const s = await setup();
    const text = await workbookText(await s.admin.call('/api/admin/export/excel?include_health=true'));
    expect(text).toContain('HEALTH-SECRET-PROMPT');
    expect(text).toContain('LOVE-VISIBLE-PROMPT');
    const log = (await audits(s.admin)).find((a) => a.action === 'admin.health_export')!;
    expect(log.details).toEqual({ health_rows: 1, rows: 3 });
    // anything other than an explicit true keeps them out
    expect(await workbookText(await s.admin.call('/api/admin/export/excel?include_health=false'))).not.toContain('HEALTH-SECRET');
    expect(await workbookText(await s.admin.call('/api/admin/export/excel?include_health=maybe'))).not.toContain('HEALTH-SECRET');
  });

  it('audits an admin listing that returns Health rows, with ids and counts only', async () => {
    const s = await setup();
    const list = await s.admin.json('/api/admin/experiments');
    expect(list.status).toBe(200);
    const log = (await audits(s.admin)).find((a) => a.action === 'admin.health_view')!;
    expect(log.details).toEqual({ view: 'list', health_rows: 1, experiment_ids: [s.health] });
    expect(JSON.stringify(log)).not.toContain('HEALTH-SECRET');
  });

  it('audits opening one Health experiment, alongside the existing view audit', async () => {
    const s = await setup();
    expect((await s.admin.json(`/api/admin/experiments/${s.health}`)).status).toBe(200);
    const logs = await audits(s.admin);
    expect(logs.find((a) => a.action === 'admin.view_experiment')!.details).toEqual({ experiment_id: s.health });
    expect(logs.find((a) => a.action === 'admin.health_view')!.details).toEqual({ view: 'detail', experiment_id: s.health });
  });

  it('writes no Health audit entry for listings and views that contain no Health rows', async () => {
    const s = await setup();
    await s.admin.json('/api/admin/experiments?mode=direct_provider');
    await s.admin.json(`/api/admin/experiments/${s.love}`);
    await s.admin.json(`/api/admin/experiments/${s.direct}`);
    const logs = await audits(s.admin);
    expect(logs.filter((a) => a.action === 'admin.health_view')).toHaveLength(0);
    expect(logs.filter((a) => a.action === 'admin.view_experiment').map((a) => a.details.experiment_id).sort()).toEqual([s.love, s.direct].sort());
  });

  it('still reports usage totals that include Health rows (metrics only)', async () => {
    const s = await setup();
    const a = (await s.admin.json('/api/admin/analytics')).data;
    expect(a.totals.requests).toBe(3);
    expect(JSON.stringify(a)).not.toContain('HEALTH-SECRET');
  });
});
