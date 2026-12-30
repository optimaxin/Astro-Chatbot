import type { Sql } from './db';

export interface Env {
  // Cloudflare only: static assets binding. On Node (Render) Express serves the built frontend instead.
  ASSETS?: Fetcher;
  // Node only: one shared connection pool created at startup. Without it each request opens its own connection.
  SQL_POOL?: Sql;
  // Node only: size of that pool (default 5; Supabase's free pooler has a small connection budget).
  DB_POOL_MAX?: string;
  // Cloudflare Hyperdrive in front of Supabase (wrangler.jsonc "hyperdrive"). Workers verify TLS
  // certificates and Supabase's pooler uses its own CA, so a deployed Worker must go through Hyperdrive.
  HYPERDRIVE?: Hyperdrive;
  // Direct connection string: tests and local tooling only.
  DATABASE_URL?: string;
  // Secrets (wrangler secret put ...)
  SESSION_SECRET: string;
  ADMIN_PASSWORD_HASH?: string;
  AI_CORE_URL?: string;
  // Shared with ai-core's PLAYGROUND_TESTER_SECRET (>= 32 chars). Lets this server mint short-lived tester tokens for
  // the Love/Career persona API. Server-side only: never sent to the browser.
  PLAYGROUND_TESTER_SECRET?: string;
  // "true" opens the Health persona to testers. Default closed; see persona.ts healthEnabled().
  HEALTH_PERSONA_ENABLED?: string;
  // Days Health conversation text is kept before the admin clean-up may erase it. Integer 1..365, default 7.
  HEALTH_RETENTION_DAYS?: string;
  TREDEV_BACKEND_URL?: string;
  NVIDIA_API_KEY?: string;
  GEMINI_API_KEY?: string;
  OPENROUTER_API_KEY?: string;
  // Gates birthplace search, proxied through TREDEV_BACKEND_URL (no AWS key held here).
  AWS_LOCATION_ENABLED?: string;
  // Plain variables (wrangler.jsonc "vars"); every one is optional.
  PLAYGROUND_RATE_LIMIT_PER_MINUTE?: string;
  PLAYGROUND_DAILY_REQUEST_LIMIT?: string;
  PLAYGROUND_DAILY_COST_LIMIT_USD?: string;
  PLAYGROUND_MAX_PROMPT_CHARS?: string;
  PLAYGROUND_REPORT_TIMEZONE?: string;
  PLAYGROUND_LLM_TIMEOUT_SECONDS?: string;
  TESTER_SESSION_IDLE_HOURS?: string;
  TESTER_SESSION_MAX_HOURS?: string;
  ADMIN_SESSION_HOURS?: string;
}

export interface Settings {
  rateLimitPerMinute: number;
  dailyRequestLimit: number;
  dailyCostLimitUsd: number;
  maxPromptChars: number;
  reportTimezone: string;
  llmTimeoutMs: number;
  testerIdleHours: number;
  testerMaxHours: number;
  adminSessionHours: number;
  maxBodyBytes: number;
  healthRetentionDays: number;
}

function num(raw: string | undefined, fallback: number): number {
  const n = Number(raw);
  return raw !== undefined && raw.trim() !== '' && Number.isFinite(n) ? n : fallback;
}

export const DEFAULT_HEALTH_RETENTION_DAYS = 7;

/** HEALTH_RETENTION_DAYS as an integer in 1..365; anything else (unset, blank, 0, 1.5, 9999, text) falls back to 7. */
export function healthRetentionDays(raw: string | undefined): number {
  const text = (raw ?? '').trim();
  if (!/^\d{1,4}$/.test(text)) return DEFAULT_HEALTH_RETENTION_DAYS;
  const n = Number(text);
  return n >= 1 && n <= 365 ? n : DEFAULT_HEALTH_RETENTION_DAYS;
}

export function loadSettings(env: Env): Settings {
  return {
    rateLimitPerMinute: num(env.PLAYGROUND_RATE_LIMIT_PER_MINUTE, 20),
    dailyRequestLimit: num(env.PLAYGROUND_DAILY_REQUEST_LIMIT, 1000),
    dailyCostLimitUsd: num(env.PLAYGROUND_DAILY_COST_LIMIT_USD, 5),
    maxPromptChars: num(env.PLAYGROUND_MAX_PROMPT_CHARS, 20000),
    reportTimezone: env.PLAYGROUND_REPORT_TIMEZONE?.trim() || 'Asia/Kolkata',
    llmTimeoutMs: num(env.PLAYGROUND_LLM_TIMEOUT_SECONDS, 90) * 1000,
    testerIdleHours: num(env.TESTER_SESSION_IDLE_HOURS, 12),
    testerMaxHours: num(env.TESTER_SESSION_MAX_HOURS, 24),
    adminSessionHours: num(env.ADMIN_SESSION_HOURS, 12),
    maxBodyBytes: 1_000_000,
    healthRetentionDays: healthRetentionDays(env.HEALTH_RETENTION_DAYS),
  };
}
