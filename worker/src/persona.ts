/**
 * Love, Career and (behind HEALTH_PERSONA_ENABLED) Health persona chat through ai-core's persona API, on behalf of a Playground tester.
 *
 *   POST {AI_CORE_URL}/api/v1/testers/token   X-Tester-Secret: PLAYGROUND_TESTER_SECRET
 *        { subject, label }  ->  { tester_id, token, audience, expires_at, ttl_seconds }
 *   POST {AI_CORE_URL}/api/v1/personas/chat   X-Playground-Tester-Token: <token>
 *        { persona_id, message, session_token?, language }  ->  PersonaChatResponse
 *
 * Only this server ever talks to ai-core. The tester secret and the short-lived tester token never leave it, and
 * neither does the persona session token (kept in `playground.persona_sessions`). The tester's identity at ai-core is
 * derived from an opaque `subject` this server computes from the playground session id with SESSION_SECRET — never the
 * tester's name and never anything the browser sends — so a tester keeps one ai-core identity for the whole playground
 * session, and two sessions never share one.
 *
 * Astrology does NOT go through here: it stays on the existing Kundli chatbot (`POST /chat`, providers.ts).
 * Health goes through here only while HEALTH_PERSONA_ENABLED=true (default off); ai-core separately decides whether a
 * tester may receive a Health answer (PERSONA_HEALTH_TESTER_CHAT_ENABLED), and screens emergencies before any model call.
 */
import { z } from 'zod';
import type { Birth } from './catalog';
import { hmacHex } from './crypto';
import type { Env } from './env';
import { ProviderError, type Generation } from './providers';
import { parseRemedySources } from './remedySources';

export const PERSONA_API_IDS = ['love', 'career', 'health'] as const;
export type PersonaApiId = (typeof PERSONA_API_IDS)[number];
export const isPersonaApiId = (v: unknown): v is PersonaApiId => (PERSONA_API_IDS as readonly unknown[]).includes(v);

const NAME = 'Persona chat';
const MIN_SECRET = 32;
const REFRESH_MARGIN_SECONDS = 60;
type Fetch = typeof fetch;

const base = (env: Env) => (env.AI_CORE_URL ?? '').trim().replace(/\/+$/, '');
const secret = (env: Env) => (env.PLAYGROUND_TESTER_SECRET ?? '').trim();

/** Love/Career are offered only when ai-core is reachable AND a tester secret is configured. */
export function personaChatConfigured(env: Env): boolean {
  return Boolean(base(env)) && secret(env).length >= MIN_SECRET;
}

/**
 * Health is a controlled release: it is offered only when this switch is exactly "true" AND persona chat is configured.
 * Unset, empty or anything else keeps Health closed, so a missing variable can never open it by accident.
 */
export function healthEnabled(env: Env): boolean {
  return (env.HEALTH_PERSONA_ENABLED ?? '').trim().toLowerCase() === 'true' && personaChatConfigured(env);
}

/** Whether a given persona may be used right now on this playground. */
export function personaAvailable(env: Env, persona: PersonaApiId): boolean {
  return persona === 'health' ? healthEnabled(env) : personaChatConfigured(env);
}

/** Opaque, stable per playground session, unguessable without SESSION_SECRET, matches ai-core's subject pattern. */
export async function testerSubject(env: Env, sessionId: string): Promise<string> {
  return hmacHex(env.SESSION_SECRET, `aicore-tester-subject:v1:${sessionId}`);
}

// ── tester token (cached per playground session until shortly before it expires) ──
const tokenSchema = z.object({
  tester_id: z.string().regex(/^tester:[A-Za-z0-9_-]{8,64}$/),
  token: z.string().min(20).max(300).regex(/^[\x21-\x7e]+$/),
  audience: z.string().max(64),
  expires_at: z.number().int().positive(),
  ttl_seconds: z.number().positive(),
});
export type TesterToken = z.infer<typeof tokenSchema>;

const tokenCache = new Map<string, TesterToken>();
const MAX_CACHED = 5000;
export const _clearTesterTokenCache = () => tokenCache.clear();

async function post(url: string, init: RequestInit, timeoutMs: number, doFetch: Fetch): Promise<{ res: Response; raw: string }> {
  let res: Response;
  try {
    res = await doFetch(url, { ...init, signal: AbortSignal.timeout(timeoutMs) });
  } catch (err) {
    const timedOut = err instanceof Error && (err.name === 'TimeoutError' || err.name === 'AbortError');
    throw new ProviderError(NAME, timedOut ? 'The AI service did not respond in time.' : 'Could not connect to the AI service.');
  }
  try {
    return { res, raw: await res.text() };
  } catch {
    throw new ProviderError(NAME, 'The connection to the AI service was interrupted.');
  }
}

const errorCode = (raw: string): string => {
  try {
    const parsed = JSON.parse(raw);
    return typeof parsed?.error === 'string' ? parsed.error : typeof parsed?.detail === 'string' ? parsed.detail : '';
  } catch {
    return '';
  }
};

export async function obtainTesterToken(
  env: Env, sessionId: string, timeoutMs: number, doFetch: Fetch = fetch, { fresh = false } = {},
): Promise<TesterToken> {
  if (!base(env)) throw new ProviderError(NAME, 'AI_CORE_URL is not set on the playground.');
  if (secret(env).length < MIN_SECRET) throw new ProviderError(NAME, 'PLAYGROUND_TESTER_SECRET is not set on the playground.');
  const cached = tokenCache.get(sessionId);
  if (!fresh && cached && cached.expires_at - REFRESH_MARGIN_SECONDS > Date.now() / 1000) return cached;

  const { res, raw } = await post(`${base(env)}/api/v1/testers/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Tester-Secret': secret(env) },
    body: JSON.stringify({ subject: await testerSubject(env, sessionId), label: 'ai-playground' }),
  }, Math.min(timeoutMs, 30_000), doFetch);
  if (!res.ok) {
    // Status only: never echo ai-core's body (or anything about the secret) to the browser.
    const why = res.status === 404
      ? 'Tester access is not enabled on the AI service yet (ai-core needs PLAYGROUND_TESTER_AUTH_ENABLED=true and the tester-auth release).'
      : res.status === 401 ? 'The AI service rejected the playground\'s tester credential (PLAYGROUND_TESTER_SECRET mismatch).'
        : res.status === 503 ? 'Tester access is enabled on the AI service but not configured there.'
          : res.status === 429 ? 'The AI service is rate limiting requests. Try again in a minute.'
            : `The AI service returned HTTP ${res.status} while signing in the tester.`;
    throw new ProviderError(NAME, why, res.status);
  }
  let parsed: TesterToken;
  try {
    parsed = tokenSchema.parse(JSON.parse(raw));
  } catch {
    throw new ProviderError(NAME, 'The AI service returned an unreadable tester token.');
  }
  if (tokenCache.size >= MAX_CACHED) tokenCache.clear();
  tokenCache.set(sessionId, parsed);
  return parsed;
}

// ── one persona turn ──────────────────────────────────────────────────
const chatSchema = z.object({
  status: z.enum(['answered', 'redirect', 'clarify', 'refused', 'emergency', 'blocked', 'unavailable', 'delegated', 'safe_failure']),
  persona_id: z.string().max(64).nullable().optional(),
  reply: z.string().max(20_000).default(''),
  session_token: z.string().max(80).nullable().optional(),
  new_session: z.boolean().default(false),
  redirect_to: z.string().max(64).nullable().optional(),
  requires_confirmation: z.boolean().default(false),
  language: z.enum(['en', 'hi', 'hinglish']).default('en'),
  persisted: z.boolean().default(false),
  sources: z.array(z.object({ source_id: z.string(), source_version: z.string(), attribution: z.string().nullable().optional() }))
    .optional(),
  // ai-core Remedies Engine: where the practices the reply offered are documented. Present only when it offered one.
  // Loose here so a metadata shape change can never make the reply itself unreadable; entries are checked one by one below.
  remedy_sources: z.unknown().optional(),
});
export type PersonaChatResponse = z.infer<typeof chatSchema>;

export interface PersonaTurn {
  persona: PersonaApiId;
  message: string;
  sessionId: string;            // the playground session (identity binding), never sent to ai-core as-is
  personaSessionToken: string | null;
  // Optional: only Love reads this (ai-core `capabilities.uses_kundli_context`). Same shape already sent for
  // kundli_chatbot mode. Absent = that turn simply carries no chart context; never required.
  birth?: Birth;
  // Explicit reply-language preference from the tester; 'auto' (the default) lets ai-core follow the user's message.
  language?: PersonaLanguage;
}

export const PERSONA_LANGUAGES = ['auto', 'en', 'hinglish', 'hi'] as const;
export type PersonaLanguage = (typeof PERSONA_LANGUAGES)[number];

export interface PersonaResult extends Generation {
  personaSessionToken: string | null;
  /** The stored persona session was no longer valid at ai-core (expired, or ai-core memory reset). */
  sessionLost: boolean;
  response: PersonaChatResponse | null;
}

/** Statuses where ai-core gave the tester a reply to read (a refusal or an emergency reply IS the expected answer). */
const REPLY_STATUSES = new Set(['answered', 'redirect', 'clarify', 'refused', 'emergency', 'blocked', 'unavailable']);

export async function generatePersona(env: Env, turn: PersonaTurn, timeoutMs: number, doFetch: Fetch = fetch): Promise<PersonaResult> {
  if (!isPersonaApiId(turn.persona)) throw new ProviderError(NAME, 'That persona is not available in this playground.');
  const body: Record<string, unknown> = { persona_id: turn.persona, message: turn.message, language: turn.language ?? 'auto' };
  if (turn.personaSessionToken) body.session_token = turn.personaSessionToken;
  if (turn.birth) body.birth = turn.birth;

  const call = async (token: string) => post(`${base(env)}/api/v1/personas/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Playground-Tester-Token': token },
    body: JSON.stringify(body),
  }, timeoutMs, doFetch);

  const started = Date.now();
  let { res, raw } = await call((await obtainTesterToken(env, turn.sessionId, timeoutMs, doFetch)).token);
  if (res.status === 401) {
    // The cached token expired early (clock skew) or ai-core rotated its secret: mint once more, then give up.
    ({ res, raw } = await call((await obtainTesterToken(env, turn.sessionId, timeoutMs, doFetch, { fresh: true })).token));
  }
  const providerLatencyMs = Date.now() - started;
  const code = res.ok ? '' : errorCode(raw);

  if (res.status === 404 && code === 'session_not_found') {
    return { ...emptyGeneration(providerLatencyMs), personaSessionToken: null, sessionLost: true, response: null };
  }
  if (!res.ok) {
    const why = res.status === 404
      ? (code === 'persona_not_found' ? 'The AI service does not know this persona.'
        : 'Persona chat is not enabled on the AI service (MULTI_PERSONA_ENABLED / PERSONA_CHAT_ENABLED).')
      : res.status === 401 ? 'The AI service did not accept the tester sign-in.'
        : res.status === 409 ? 'The previous reply is still being generated. Wait for it, then send again.'
          : res.status === 422 ? 'The AI service could not process that message.'
            : res.status === 429 ? 'The AI service is rate limiting requests. Try again in a minute.'
              : res.status === 503 ? 'Persona chat is temporarily unavailable on the AI service.'
                : `The AI service returned HTTP ${res.status}.`;
    throw new ProviderError(NAME, why, res.status);
  }

  let data: PersonaChatResponse;
  try {
    data = chatSchema.parse(JSON.parse(raw));
  } catch {
    throw new ProviderError(NAME, 'The AI service returned an unreadable persona reply.');
  }
  if (data.persona_id && data.persona_id !== turn.persona) {
    // ai-core resolves the persona server-side; anything but the one we asked for is a contract break, not a reply.
    throw new ProviderError(NAME, 'The AI service answered as a different persona than the one selected.');
  }
  const text = REPLY_STATUSES.has(data.status) ? data.reply.trim() : '';
  return {
    ...emptyGeneration(providerLatencyMs),
    text,
    personaSessionToken: data.session_token ?? turn.personaSessionToken,
    sessionLost: false,
    response: data,
    extra: {
      persona: turn.persona, status: data.status, new_session: data.new_session, redirect_to: data.redirect_to ?? null,
      language: data.language, persisted: data.persisted, sources: data.sources?.length ?? 0,
      remedy_sources: parseRemedySources(data.remedy_sources),
    },
  };
}

// ── deleting one persona session at ai-core (user-facing "delete this conversation") ─────────────────
const deleteSchema = z.object({ deleted: z.boolean() });

/**
 *   POST {AI_CORE_URL}/api/v1/personas/sessions/delete   X-Playground-Tester-Token: <token>
 *        { persona_id, session_token }  ->  200 { deleted: boolean }   (false = nothing there / already expired)
 * Idempotent at ai-core. Throws ProviderError on any other outcome (401 after one re-mint, 404 route disabled, 422, 503,
 * network); the message is status-based and never echoes ai-core's body.
 */
export async function deletePersonaSession(
  env: Env, turn: { persona: PersonaApiId; sessionId: string; sessionToken: string }, timeoutMs: number, doFetch: Fetch = fetch,
): Promise<{ deleted: boolean }> {
  const body = JSON.stringify({ persona_id: turn.persona, session_token: turn.sessionToken });
  const call = (token: string) => post(`${base(env)}/api/v1/personas/sessions/delete`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Playground-Tester-Token': token }, body,
  }, timeoutMs, doFetch);
  let { res, raw } = await call((await obtainTesterToken(env, turn.sessionId, timeoutMs, doFetch)).token);
  if (res.status === 401) {
    ({ res, raw } = await call((await obtainTesterToken(env, turn.sessionId, timeoutMs, doFetch, { fresh: true })).token));
  }
  if (!res.ok) {
    const why = res.status === 404 ? 'Session deletion is not enabled on the AI service.'
      : res.status === 401 ? 'The AI service did not accept the tester sign-in.'
        : res.status === 422 ? 'The AI service could not process the deletion request.'
          : res.status === 503 ? 'Session deletion is temporarily unavailable on the AI service.'
            : `The AI service returned HTTP ${res.status}.`;
    throw new ProviderError(NAME, why, res.status);
  }
  try {
    return deleteSchema.parse(JSON.parse(raw));
  } catch {
    throw new ProviderError(NAME, 'The AI service returned an unreadable deletion reply.');
  }
}

function emptyGeneration(providerLatencyMs: number): Generation {
  // The persona API reports no model, token or cost figures; none are invented here.
  return {
    text: '', model: 'unknown', inputTokens: null, outputTokens: null, totalTokens: null, providerLatencyMs,
    finishReason: null, reasoningTokens: null, cachedTokens: null, providerCost: null, usageSource: 'unavailable', extra: {},
  };
}
