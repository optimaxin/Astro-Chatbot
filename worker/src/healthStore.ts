/**
 * SQL and storage-time redaction for the Health persona's privacy controls. Everything here touches only Health rows
 * (mode 'persona_chat', model_requested 'health') or the consent columns on `playground.sessions`, so the other
 * personas never depend on the columns added by migration 0005.
 */
import type { Sql } from './db';
import type { HealthConsentState } from './healthConsent';
import { redactDeep, redactSensitive } from './redact';
import type { PendingExperiment, Row } from './store';

/** A Health experiment, from either a stored row or a pending insert. */
export const isHealthRow = (r: { mode?: unknown; model_requested?: unknown } | null | undefined): boolean =>
  Boolean(r) && r!.mode === 'persona_chat' && r!.model_requested === 'health';

/** SQL predicate for Health experiments (columns unqualified). */
export const HEALTH_ONLY = (sql: Sql) => sql`mode = 'persona_chat' and model_requested = 'health'`;

// ── consent ───────────────────────────────────────────────────────────
export async function getConsent(sql: Sql, sessionId: string): Promise<HealthConsentState> {
  const [row] = await sql`
    select health_consent_version, health_consent_at, health_judge_opt_in
    from playground.sessions where id = ${sessionId}`;
  return {
    version: (row?.health_consent_version as string | null | undefined) ?? null,
    at: (row?.health_consent_at as Date | null | undefined) ?? null,
    judgeOptIn: Boolean(row?.health_judge_opt_in),
  };
}

export async function setConsent(sql: Sql, sessionId: string, version: string, judgeOptIn: boolean) {
  await sql`
    update playground.sessions
    set health_consent_version = ${version}, health_consent_at = now(), health_judge_opt_in = ${judgeOptIn}
    where id = ${sessionId}`;
}

// ── redaction at write time ───────────────────────────────────────────
const redactOpt = (v: string | null | undefined) => (v == null ? v : redactSensitive(v));

/**
 * The copy of a Health experiment that is stored. The ORIGINAL message is what goes to ai-core; only this copy is
 * redacted. The `conversation` id inside effective_request is an opaque id and is deliberately left as it is.
 */
export function redactPendingForStorage(p: PendingExperiment, conversationId: string): PendingExperiment & {
  persona: string; conversation_id: string;
} {
  const er = (p.effective_request ?? null) as (Record<string, unknown> & { messages?: { role: string; content: string }[] }) | null;
  return {
    ...p,
    user_prompt: redactSensitive(p.user_prompt),
    system_prompt: redactOpt(p.system_prompt) ?? null,
    context: redactOpt(p.context) ?? null,
    params: redactDeep(p.params),
    effective_request: er && {
      ...er,
      messages: Array.isArray(er.messages) ? er.messages.map((m) => ({ ...m, content: redactSensitive(m.content) })) : er.messages,
    },
    persona: 'health',
    conversation_id: conversationId,
  };
}

const FINAL_TEXT = ['response', 'original_response', 'humanized_response', 'error'] as const;

/** Redacts the text fields of a finished Health generation before it is written. Metrics are left untouched. */
export function redactFinalPatch(patch: Row): Row {
  const out: Row = { ...patch };
  for (const key of FINAL_TEXT) if (typeof out[key] === 'string') out[key] = redactSensitive(out[key]);
  if (out.metadata && typeof out.metadata === 'object') out.metadata = redactDeep(out.metadata);
  return out;
}

// ── erasure of text content (retention clean-up and user deletion share one definition) ──────────────
/**
 * `SET` fragment that blanks every text column of an experiment but keeps ids, tokens, latency, cost, status, ratings
 * and timestamps. effective_request keeps its non-text fields (mode, persona, language) and loses `messages`.
 */
export const blankContent = (sql: Sql) => sql`
  user_prompt = '', system_prompt = null, context = null,
  params = case when params is null then null else '{}'::jsonb end,
  effective_request = case when effective_request is null then null else effective_request - 'messages' end,
  response = null, original_response = null, humanized_response = null,
  evaluation = null, human_feedback = null, edited_response = null,
  content_purged_at = coalesce(content_purged_at, now())`;

/** Blanks one session's Health rows of one conversation. Returns how many rows were newly erased (a repeat finds 0). */
export async function eraseConversation(sql: Sql, sessionId: string, conversationId: string): Promise<number> {
  const rows = await sql`
    update playground.experiments set ${blankContent(sql)}, deleted_by_user_at = coalesce(deleted_by_user_at, now())
    where session_id = ${sessionId} and ${HEALTH_ONLY(sql)} and deleted_by_user_at is null
      and (conversation_id = ${conversationId} or effective_request->>'conversation' = ${conversationId})
    returning id`;
  return rows.length;
}

/** A generation that finished after its conversation was deleted must not leave text behind. */
export async function eraseIfDeleted(sql: Sql, id: number): Promise<void> {
  await sql`
    update playground.experiments set ${blankContent(sql)}
    where id = ${id} and deleted_by_user_at is not null`;
}

export async function deletePersonaSessionRow(sql: Sql, sessionId: string, conversationId: string): Promise<number> {
  const rows = await sql`
    delete from playground.persona_sessions
    where session_id = ${sessionId} and persona = 'health' and conversation_id = ${conversationId}
    returning conversation_id`;
  return rows.length;
}
