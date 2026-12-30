/**
 * Health persona privacy endpoints for testers (mounted at /api/playground/health, behind the tester session):
 *
 *   GET    /consent                          current consent version + text + this session's state
 *   POST   /consent                          { version, judge_opt_in? }  accept the CURRENT version
 *   DELETE /conversations/:conversation_id   erase one Health conversation everywhere it is stored
 */
import { Hono } from 'hono';
import { deletePersonaSession, healthEnabled } from '../persona';
import type { Sql } from '../db';
import {
  consentAcceptSchema, HEALTH_CONSENT_VERSION, hasCurrentConsent, healthConsentText, type HealthConsentState,
} from '../healthConsent';
import { deletePersonaSessionRow, eraseConversation, getConsent, setConsent } from '../healthStore';
import { fail, failCode, parse, readJson, type AppEnv, type Ctx } from '../http';
import { ProviderError } from '../providers';
import * as store from '../store';

export const health = new Hono<AppEnv>();

const CONVERSATION_ID = /^[A-Za-z0-9_-]{8,64}$/;

/** Every Health turn needs current consent. Throws 403 `health_consent_required` before any ai-core call or insert. */
export async function requireHealthConsent(sql: Sql, sessionId: string): Promise<HealthConsentState> {
  const consent = await getConsent(sql, sessionId);
  if (!hasCurrentConsent(consent)) {
    throw failCode(403, 'health_consent_required',
      'Please read and accept the Health consent before using Health.', { consent_version: HEALTH_CONSENT_VERSION });
  }
  return consent;
}

const stateBody = (c: Ctx, consent: HealthConsentState) => ({
  version: HEALTH_CONSENT_VERSION,
  text: healthConsentText(c.get('settings').healthRetentionDays),
  retention_days: c.get('settings').healthRetentionDays,
  accepted: hasCurrentConsent(consent),
  accepted_version: consent.version,
  accepted_at: consent.at ? consent.at.getTime() / 1000 : null,
  judge_opt_in: hasCurrentConsent(consent) && consent.judgeOptIn,
});

health.use('/consent', async (c, next) => {
  if (!healthEnabled(c.env)) throw fail(403, 'The Health persona is not available in this playground.');
  return next();
});

health.get('/consent', async (c) => c.json(stateBody(c, await getConsent(c.get('sql'), c.get('session').id))));

health.post('/consent', async (c) => {
  const body = parse(consentAcceptSchema, await readJson(c));
  if (body.version !== HEALTH_CONSENT_VERSION) {
    throw failCode(409, 'health_consent_version_mismatch',
      'The consent text has changed. Reload and read the current version.', { consent_version: HEALTH_CONSENT_VERSION });
  }
  const sql = c.get('sql');
  await setConsent(sql, c.get('session').id, HEALTH_CONSENT_VERSION, body.judge_opt_in === true);
  return c.json(stateBody(c, await getConsent(sql, c.get('session').id)));
});

export type AiCoreDeletion = 'deleted' | 'not_found' | 'no_session' | 'failed';

health.delete('/conversations/:conversation_id', async (c) => {
  const conversationId = c.req.param('conversation_id');
  if (!CONVERSATION_ID.test(conversationId)) throw fail(422, 'conversation_id is malformed');
  const sql = c.get('sql');
  const sessionId = c.get('session').id; // ownership: every statement below is scoped to the caller's own session

  // (a) erase the text of this conversation's rows; metrics and ratings stay.
  const redacted = await eraseConversation(sql, sessionId, conversationId);

  // (b) ask ai-core to delete its copy. A failure here never undoes (a).
  const token = await store.getPersonaSessionToken(sql, sessionId, 'health', conversationId);
  let aicore: { status: AiCoreDeletion; detail?: string } = { status: 'no_session' };
  if (token) {
    try {
      const r = await deletePersonaSession(c.env, { persona: 'health', sessionId, sessionToken: token }, c.get('settings').llmTimeoutMs);
      aicore = { status: r.deleted ? 'deleted' : 'not_found' };
    } catch (err) {
      aicore = { status: 'failed', detail: err instanceof ProviderError ? err.reason : 'The AI service could not be reached.' };
    }
  }

  // (c) forget the stored session token, except after an ai-core failure: it is kept so the tester can retry.
  const keep = aicore.status === 'failed';
  const removed = keep ? 0 : await deletePersonaSessionRow(sql, sessionId, conversationId);

  return c.json({
    conversation_id: conversationId,
    complete: !keep,
    experiments: { redacted },
    persona_sessions: { deleted: removed, kept_for_retry: keep },
    aicore,
  });
});
