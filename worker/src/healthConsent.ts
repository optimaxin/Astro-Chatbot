/**
 * Health persona: the consent version, the consent text and the rule that gates every Health turn on it.
 *
 * The version and the text live here and nowhere else; the API serves them (routes/health.ts) and the browser only
 * renders what it is given. Change the wording in a way that matters => bump HEALTH_CONSENT_VERSION, which makes every
 * tester accept again before their next Health message.
 */
import { z } from 'zod';

export const HEALTH_CONSENT_VERSION = '2026-12-health-v1';

/** Paragraphs are separated by a blank line; the first line of each is its plain-English point. */
export function healthConsentText(retentionDays: number): string {
  const days = `${retentionDays} day${retentionDays === 1 ? '' : 's'}`;
  return [
    'Health is an AI companion for general wellbeing information. It is not a doctor: it cannot diagnose, treat or prescribe, and its answers can be wrong.',
    'In an emergency call 112 (or your local emergency number) or go to the nearest emergency department. Do not wait for a reply here.',
    'Use made-up (synthetic) details only. Never type real personal health data: no real reports, medicines or conditions of yours or anyone else, and no real names, phone numbers, ID numbers or addresses.',
    'What is stored: the messages you send and the replies you get, in redacted form, plus technical figures such as timings, token counts and your ratings. Redaction masks obvious emails, phone numbers, ID numbers and similar automatically, but it is best-effort and cannot catch everything (for example names).',
    'Who can see it: Playground admins only. Every time an admin opens or exports Health conversations, the access is recorded in an audit log.',
    `Retention: the text of Health conversations is kept for ${days} and is then erased by an admin clean-up. Only counts, timings and ratings are kept afterwards.`,
    'You can delete a Health conversation at any time with "Delete this Health conversation". That erases its text from the Playground and asks the AI service to delete its copy.',
    'Optional AI judge: only if you tick the box below, the redacted text of your Health messages and replies is sent to a second AI model that scores the replies. If you leave it unticked (the default) that never happens.',
  ].join('\n\n');
}

export interface HealthConsentState {
  version: string | null;
  at: Date | null;
  judgeOptIn: boolean;
}

/** True when the tester accepted exactly the CURRENT version. An older version never counts. */
export const hasCurrentConsent = (s: HealthConsentState | null | undefined): boolean =>
  Boolean(s && s.version === HEALTH_CONSENT_VERSION && s.at);

/** The AI judge may run on Health text only with current consent AND an explicit opt-in. */
export const judgeOptedIn = (s: HealthConsentState | null | undefined): boolean => hasCurrentConsent(s) && Boolean(s?.judgeOptIn);

export const consentAcceptSchema = z.object({
  version: z.string().min(1).max(64),
  judge_opt_in: z.boolean().optional(),
});
