/**
 * Health retention clean-up. NOTHING calls this on a schedule or at startup: it runs only when an admin invokes
 * POST /api/admin/health/purge, and that route defaults to a dry run.
 *
 *   - Health experiments older than `days`: the text columns are blanked (healthStore.blankContent); ids, tokens,
 *     latency, cost, status, ratings and timestamps stay, and content_purged_at records when.
 *   - Health persona_sessions (ai-core session tokens) idle for more than 24 hours are deleted.
 *
 * Counts only: no text ever leaves this module.
 */
import type { Sql } from './db';
import { blankContent, HEALTH_ONLY } from './healthStore';

export const HEALTH_SESSION_TOKEN_TTL_HOURS = 24;

export interface PurgeOptions {
  /** Retention in days, an integer 1..365 (see healthRetentionDays in env.ts). */
  days: number;
  /** Defaults to true. */
  dryRun?: boolean;
  /** Execution needs BOTH `dryRun: false` and `confirm: true`; anything else is a dry run. */
  confirm?: boolean;
}

export interface PurgeResult {
  dry_run: boolean;
  days: number;
  /** Health experiments whose text was (or, in a dry run, would be) blanked. */
  experiments: number;
  /** Health persona_sessions rows deleted (or that would be). */
  persona_sessions: number;
}

export async function purgeExpiredHealth(sql: Sql, opts: PurgeOptions): Promise<PurgeResult> {
  const days = opts.days;
  if (!Number.isInteger(days) || days < 1 || days > 365) throw new RangeError('days must be an integer between 1 and 365');
  const execute = opts.dryRun === false && opts.confirm === true;

  const expired = (db: Sql) => db`
    ${HEALTH_ONLY(db)} and content_purged_at is null and created_at < now() - (${days}::int * interval '1 day')`;
  const staleTokens = (db: Sql) => db`
    persona = 'health' and updated_at < now() - (${HEALTH_SESSION_TOKEN_TTL_HOURS}::int * interval '1 hour')`;

  if (!execute) {
    const [e] = await sql`select count(*)::int as n from playground.experiments where ${expired(sql)}`;
    const [p] = await sql`select count(*)::int as n from playground.persona_sessions where ${staleTokens(sql)}`;
    return { dry_run: true, days, experiments: e!.n as number, persona_sessions: p!.n as number };
  }
  return sql.begin(async (tx) => {
    const t = tx as unknown as Sql;
    const blanked = await t`update playground.experiments set ${blankContent(t)} where ${expired(t)} returning id`;
    const dropped = await t`delete from playground.persona_sessions where ${staleTokens(t)} returning conversation_id`;
    return { dry_run: false, days, experiments: blanked.length, persona_sessions: dropped.length };
  });
}
