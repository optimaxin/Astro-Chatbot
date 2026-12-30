# AI Model Playground

A public web app where testers evaluate the real **Tredev Kundli chatbot**, and compare raw AI models, after
entering only their name. Every generation is logged to Supabase Postgres with the tester, session, tokens, cost,
latency and evaluation. A password-protected admin dashboard shows tester-wise analytics and downloads Excel reports.

It runs as **one Render Free web service** (Node.js + Express) that serves the built React app and the `/api/*`
routes from the same address. Data lives in the **existing Supabase project**, in its own `playground` schema.
Infrastructure cost: **$0/month**. Nothing here needs a paid Render plan, a paid database, or any add-on.

```
Browser ──► /                 React playground (name screen first)
        ──► /admin            React admin dashboard (password)
        ──► /healthz          liveness for Render (never touches the database)
        ──► /api/health       deep check: is Supabase reachable?
        ──► /api/session      tester name → anonymous server-side session (HttpOnly cookie)
        ──► /api/playground/* tester API (needs a session)
        ──► /api/admin/*      admin API (Argon2id login, separate cookie, CSRF, audit log)
                │  Render Free web service: Express (worker/src/node) hosting the Hono API (worker/src)
                ├── pool of ≤5 connections ──► Supabase Postgres (session pooler), schema `playground`
                ├── Kundli chatbot: POST {AI_CORE_URL}/chat   (the endpoint the website uses)
                ├── Reference Kundli: POST {TREDEV_BACKEND_URL}/api/calculators/kundli-full (same calculator ai-core itself uses)
                ├── Birthplace search: GET {TREDEV_BACKEND_URL}/api/calculators/place-suggest, /place-resolve
                │     (the backend's own Amazon Location Service integration; no AWS key held here)
                └── NVIDIA · Gemini · OpenRouter (keys are server environment variables, never sent to the browser)
```

The API is a [Hono](https://hono.dev) application. Express hosts it on Node, serves `frontend/dist`, answers the health
check, caps request bodies, and sets security headers. The API code is runtime-neutral, so the previous Cloudflare Worker
entry point (`worker/src/index.ts`, `worker/wrangler.jsonc`) still works and is kept until the Render deployment has
been verified (see *Retiring the Cloudflare setup*).

## How testing works

1. **Name screen.** Opening the URL shows a welcome screen. *Start testing* stays disabled until the name is valid
   (1–80 characters, trimmed, at least one letter or number, no control characters). No email, phone or password.
2. **Anonymous session.** The server creates a session and sets a browser-session cookie (`HttpOnly`, `Secure`,
   `SameSite=Lax`, no expiry). Refreshing keeps it; closing the browser ends it, so the next visit asks again. Only a
   hash of the cookie token is stored. The tester name and session id used for logging always come from the server's
   session, never from the request. Sessions also expire server-side after 12 h idle / 24 h total.
3. **Kundli Chatbot testing.** Messages go to the same chatbot the website uses, with the tester's birth details
   (sample chart prefilled, or searched via Amazon Location Service when configured). Its own instructions, chart
   facts, knowledge retrieval, validation and memory are untouched; nothing is generated twice. The playground
   records the provider and model the chatbot reports, its token usage, cost estimate, latency, the chart facts it
   grounded on, and its citations. Direct-model testing (NVIDIA, Gemini, OpenRouter called directly) still works
   server-side but is not shown in the UI.
4. **Reference Kundli + response verification.** A tester can generate a reference chart for their birth details from
   the real Tredev calculator (`POST {TREDEV_BACKEND_URL}/api/calculators/kundli-full` — the same one ai-core itself
   calls; no second astrology engine). Each Kundli Chatbot reply is then checked against that chart: an LLM extracts
   the factual chart claims the reply makes (ascendant, planet placements, nakshatra, current dasha), and this app's
   own deterministic code — never the LLM — decides whether each one is SUPPORTED, CONTRADICTED, UNVERIFIABLE or not
   a chart fact at all, with a chart-fact consistency percentage (never shown as proof the whole reply is correct).
5. **Logged automatically.** Each generation is saved before it runs and finalised afterwards (success *or* failure),
   linked to the tester and session. The work continues and is logged even if the browser disconnects, and a retried
   request id never generates twice.

## Repository layout

```
render.yaml   Render Blueprint (free web service)
frontend/     React + Vite + TypeScript (tester UI and /admin dashboard)
worker/       The API (the folder keeps its old name because the Cloudflare config lives here too)
  src/          routes, providers, evaluator, Excel export, store (all SQL)
  src/node/     Express server (main.ts = entry point, server.ts = app)
  migrations/   SQL for the `playground` schema
  scripts/      migrate.mjs, hash-password.mjs, smoke.mjs
  tests/        tests against a real Postgres
```

## Deploy to Render Free

You need: a Render account (free), the existing Supabase project's connection string, the public URL of the deployed
ai-core, and the provider keys you want testers to use.

1. **Apply migrations.** Nothing in `render.yaml`'s build or start command runs `worker/migrations/*.sql` — a new
   migration file (e.g. `0002_reference_kundli_verification.sql`) never reaches the database on its own, it only
   exists until someone runs it. Each time a migration is added, run it against the Supabase project before (or
   right after) deploying:
   `DATABASE_URL='postgresql://…:5432/postgres' npm run migrate` prints `skip <file>.sql` for anything already applied
   and `applied <file>.sql` for anything new. It only creates objects inside the `playground` schema, never reads or
   changes any other table, and is always safe to run again.
2. **Make the admin password hash:** `npm run install:all`, then `npm run hash-password`. Keep the password somewhere
   safe; keep the printed `$argon2id$…` line for step 4.
3. **Create the service.** In Render: *New → Blueprint*, pick the GitHub repo and the **`playground`** branch. Render reads
   [render.yaml](render.yaml) (plan `free`, Node 24, health check `/healthz`).
4. **Fill in the variables** Render asks for (the checklist below). `SESSION_SECRET` is generated for you.
5. **Deploy.** The first build takes a few minutes. Render prints `https://ai-playground-xxxx.onrender.com`.
6. **Verify:** `npm run smoke -- https://<your-service>.onrender.com` (add `ADMIN_PASSWORD='…'` to include admin login).
   It checks the health endpoints, the frontend, security headers, the tester session and cookie, the model catalogue
   and the admin login, without spending any model tokens. Then try a Kundli Chatbot message and the Excel export by hand.

Later changes: push to the `playground` branch and Render redeploys. Rollback is one click in Render's *Events* tab.

### Persona testing (Astrology / Love / Career)

Testers pick a persona after onboarding (name, then birth details). Astrology is the existing Kundli chatbot
(`POST /chat`, unchanged). Love and Career call ai-core's persona API from this server only — the browser never talks to
ai-core and never sees the tester secret, the tester token or the persona session token. Health is a controlled
release, off unless `HEALTH_PERSONA_ENABLED=true` (see "Health data handling"). Each persona keeps its own conversation; switching never carries anything across.

Love and Career need, in this order:
1. ai-core deployed from the branch with tester auth (`app/api/tester_auth.py`), with `MULTI_PERSONA_ENABLED=true`,
   `PERSONA_CHAT_ENABLED=true`, `PERSONA_LOVE_ENABLED=true`, `PERSONA_CAREER_ENABLED=true`,
   `PLAYGROUND_TESTER_AUTH_ENABLED=true` and `PLAYGROUND_TESTER_SECRET=<32+ random chars>`. Keep
   `PERSONA_HEALTH_ENABLED` / `PERSONA_HEALTH_CHAT_ENABLED` off. ai-core also needs its Redis configured for persona memory.
2. `npm run migrate` here (applies `0003_persona_chat.sql`).
3. `PLAYGROUND_TESTER_SECRET` on this service, the same value as ai-core's.

Until then Love/Career show as offline, or a turn fails with a message naming the missing piece; nothing is bypassed.

### Health data handling

Health (behind `HEALTH_PERSONA_ENABLED`, default off) is the one persona where testers might type sensitive text, so it has
extra controls. They apply to Health only; Love, Career, Astrology and Direct Model behave exactly as before.

**Enabling order.** Apply `0004_health_persona.sql`, then `0005_health_privacy.sql` (`npm run migrate` applies every pending
file, in order), then set `HEALTH_PERSONA_ENABLED=true`. Until `0005` is applied keep the flag off: Health turns read and
write its columns, the other personas never do. Neither file has been applied by this change; apply them with approval.

- **Consent (versioned, blocking).** `GET/POST /api/playground/health/consent`. The version (`HEALTH_CONSENT_VERSION` in
  `worker/src/healthConsent.ts`) and the plain-English text come from the server. A tester must accept the current version
  before the first Health message; changing the version asks everyone again. Without it the server answers
  `403 {"code":"health_consent_required"}` before any ai-core call or database write. Stored on `playground.sessions`
  (`health_consent_version`, `health_consent_at`, `health_judge_opt_in`).
- **What is stored, and where.** Each Health turn is one `playground.experiments` row (prompt, reply, system prompt,
  context, request, evaluation, feedback) plus the ai-core session token in `playground.persona_sessions`. ai-core keeps its
  own copy of the conversation under its own retention.
- **Redaction before storage (best effort, not a guarantee).** `worker/src/redact.ts` masks emails, phone numbers, Aadhaar /
  ABHA / PAN style ids, runs of 9+ digits, ids after cues like "MRN" or "report no", dates of birth after cues (DOB, born on,
  janam, जन्म), URLs carrying a query string or token, and PIN codes after "pin". Lab values, blood pressure, doses and ages
  are deliberately left alone. Only the **stored copy** is redacted: ai-core receives the original message and the tester
  sees the real reply. Names, addresses and free-text identifiers cannot be reliably detected, which is why testers are told
  to use made-up details only.
- **Retention (default 7 days).** `HEALTH_RETENTION_DAYS` (integer 1-365; anything else falls back to 7). After that, an admin
  clean-up blanks the text of older Health rows and keeps ids, tokens, latency, cost, status, ratings and timestamps
  (`content_purged_at` marks them); Health `persona_sessions` idle for more than 24 h are deleted. **Nothing runs it
  automatically**: call `POST /api/admin/health/purge` (admin session + CSRF token) with `{}` for a dry run that returns
  counts, then `{"dry_run": false, "confirm": true}` to execute. Both are audited (`admin.health_purge_dry_run` /
  `admin.health_purge`, counts only). Run it on whatever schedule you choose; until you do, text is kept.
- **Tester deletion.** `DELETE /api/playground/health/conversations/:conversation_id` (the "Delete this Health conversation"
  button) blanks that conversation's rows (metrics and ratings stay; `deleted_by_user_at` is set), asks ai-core to delete the
  session (`POST /api/v1/personas/sessions/delete`) and removes the stored session token. The reply reports each place:
  `{experiments, persona_sessions, aicore}`. If ai-core fails the rows are still erased, the failure is reported, and the
  token is kept so the tester can retry. A tester can only ever delete their own session's conversation.
- **Exports and admin views.** The Excel export leaves Health rows out unless `?include_health=true` is passed, and then
  writes an `admin.health_export` audit entry. Admin listings or detail views that return Health rows write
  `admin.health_view` (ids and counts, never content). Dashboard totals still count Health rows as numbers.
- **AI judge opt-in.** The judge runs on a Health reply only if the tester ticked the optional box in the consent (default
  off), and then receives redacted text. Otherwise the evaluation shows "Skipped: Health judge not opted in".
- **Not covered.** Redaction is best effort; Supabase backups and any copy an admin already downloaded are outside these
  controls; ai-core's own retention is configured in ai-core. `worker/migrations` make no row-level-security or grant changes.

### Environment variables

| Variable | Required | Value |
|---|---|---|
| `DATABASE_URL` | yes | Supabase **session pooler** string, port 5432: `postgresql://postgres.<ref>:<password>@aws-0-ap-northeast-2.pooler.supabase.com:5432/postgres`. The transaction pooler (6543) also works. Do **not** use the direct `db.<ref>.supabase.co` host: on the free plan it is IPv6-only. |
| `SESSION_SECRET` | yes | 16+ random characters (Render generates it). Changing it signs admin out and resets client-address hashes. |
| `ADMIN_PASSWORD_HASH` | for `/admin` | Output of `npm run hash-password` (`$argon2id$…`). Unset = admin login disabled. |
| `AI_CORE_URL` | for Kundli mode | Public ai-core URL, no trailing slash. Unset = that mode is shown as unavailable. |
| `PLAYGROUND_TESTER_SECRET` | for Love / Career | The same 32+ character value as ai-core's `PLAYGROUND_TESTER_SECRET`. Server-side only; it mints short-lived tester tokens at ai-core's `POST /api/v1/testers/token`. Unset = Love and Career are shown as offline (Astrology is unaffected). Needs migration `0003_persona_chat.sql` and an ai-core deployment with tester auth (see below). |
| `HEALTH_PERSONA_ENABLED` | optional | Exactly `"true"` opens the Health persona (and needs the tester secret and AI_CORE_URL). Unset or anything else keeps it closed. Apply migrations `0004` and `0005` first. See "Health data handling". |
| `HEALTH_RETENTION_DAYS` | optional | Days Health conversation text is kept before the admin clean-up may erase it. Integer 1-365, default `7`; invalid values fall back to 7. Nothing runs the clean-up automatically. |
| `TREDEV_BACKEND_URL` | for Reference Kundli & location | Public Tredev backend URL, no trailing slash. Used for Reference Kundli (`POST /api/calculators/kundli-full` — the same calculator ai-core itself uses, never a second engine) **and** birthplace search (`GET /place-suggest`, `/place-resolve` — the backend's own existing Amazon Location Service integration; the playground holds no AWS key of its own). Unset = Reference Kundli generation returns 503 and location search is hidden. |
| `NVIDIA_API_KEY` | recommended | NVIDIA models, the AI evaluator, **and** the claim-extraction step of response verification. |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | optional | Unset = that provider's models are hidden. |
| `AWS_LOCATION_ENABLED` | optional | Must be `"true"` (and `TREDEV_BACKEND_URL` set) to turn on birthplace search. Unset = testers fall back to manual latitude/longitude/UTC-offset entry. |
| `NODE_VERSION` | set in render.yaml | `24`. Node 24 has native Argon2: admin login took ~1.3 s on a 0.1-vCPU container, against ~5 s for the JavaScript fallback on a fast PC. On Node < 24.7 the server logs a warning at startup. |
| `PLAYGROUND_RATE_LIMIT_PER_MINUTE` | optional | Generations per minute per visitor address (default 20). |
| `PLAYGROUND_DAILY_REQUEST_LIMIT` / `PLAYGROUND_DAILY_COST_LIMIT_USD` | optional | Daily caps across all testers (default 1000 requests, $5). `0` turns a cap off. When reached, generation stops for everyone until the next day. |
| `PLAYGROUND_REPORT_TIMEZONE` | optional | Time zone for daily statistics (default `Asia/Kolkata`). |
| `DB_POOL_MAX` | optional | Connections kept to Supabase (default 5, max 20). |
| `PORT` | automatic | Render sets it; the server binds `0.0.0.0:$PORT`. |

The server refuses to start if `DATABASE_URL` or `SESSION_SECRET` is missing or malformed, and says which one in the deploy
log. Missing optional keys only log a warning.

## Free-tier behaviour

- **Render Free sleeps.** After ~15 minutes without traffic the service stops; the next visit takes up to about a minute
  to start. The page handles this: slow requests show a *"Waking up the server…"* notice and are retried automatically
  (a retried chat is safe: its request id makes it idempotent). `/healthz` never waits on the database, so a slow Supabase
  does not make Render restart the service.
- **No local storage is used.** Everything persistent is in Supabase; Excel reports are built in memory and streamed.
  Anything in flight during a restart is marked failed the next time it is looked at (after 150 s), not lost silently.
- **Supabase Free pauses** a project after about a week without activity. While paused, the site stays up, `/api/health`
  reports `degraded`, and API calls answer a retryable 503; restore the project in the Supabase dashboard.
- **Database blips** (a restart, a dropped connection, too many connections) are retried once on a fresh connection;
  if the database is still unreachable the tester sees "temporarily unreachable, try again" instead of an error.
- **Limits to keep in mind** (check the current Render and Supabase pricing pages, they change): Render Free is 512 MB RAM and
  a small CPU share, with a monthly instance-hour allowance; Supabase Free is 500 MB of database and a small connection
  budget (the pool is capped at 5 for that reason). One running instance is fine; do not scale it out.
- **AI providers are not guaranteed free or always up.** Their errors, rate limits and quota failures are recorded on the
  experiment (status `failed` with the reason), never hidden.
- To avoid sleeping you would need a paid plan or an external keep-alive pinger; neither is configured here.

## Security

- Provider keys, `DATABASE_URL`, `SESSION_SECRET` and the admin hash exist only as Render environment variables; the browser
  never sees them and logs print error types and database error codes, not messages.
- Admin: Argon2id hash, `SameSite=Strict` `HttpOnly` `Secure` cookie scoped to `/api/admin`, 12 h server-side expiry, logout,
  CSRF token on every change, an audit log, and login throttling: 5 failures / 15 min per address **and** 25 / 15 min across
  all addresses (so a guesser who rotates addresses is stopped too). The right password is refused while blocked.
- Tester sessions: random cookie token, only its hash stored, server-side idle and absolute expiry, cross-origin writes refused
  (the origin is checked against the public https host Render forwards).
- Abuse control: per-address rate limit, daily request and spend caps, request bodies over 2 MB or without a length refused
  before being read, prompt length cap, security headers and a strict content security policy on pages and API.
- The client address comes from the proxy headers. If those were forged the per-address limits could be evaded, but the
  daily caps and the global admin-login ceiling do not depend on them.

## Run locally

Needs Node 22+ (24 recommended) and a Postgres to point at (a throwaway Docker one is fine).

```bash
npm run install:all
docker run -d --name pgplay -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=pgtest -p 55432:5432 postgres:16-alpine
export DATABASE_URL='postgres://postgres:postgres@localhost:55432/pgtest'
npm run migrate

# worker/.env (gitignored; never commit it) is read by `npm run dev:node`:
#   DATABASE_URL=...  SESSION_SECRET=any-long-random-string  ADMIN_PASSWORD_HASH=<npm run hash-password>
#   AI_CORE_URL=http://localhost:8000  NVIDIA_API_KEY=...
npm run build && npm start         # http://localhost:10000 (server + built frontend)
# or, for frontend hot reload: npm run dev:node  and  npm run dev:web  (http://localhost:5180)
```

Tests (providers are mocked; every database test uses real Postgres, so never point `TEST_DATABASE_URL` at a real database,
because the tests truncate the playground tables):

```bash
npm test             # 103 tests, default DB: postgres://postgres:postgres@localhost:55432/pgtest
npm run typecheck
```

They include the production Express server over real HTTP sockets: static frontend, `/healthz`, proxy headers, body limits,
work that outlives a closed browser tab, reconnecting after Supabase drops connections, a database outage, and 10 testers
at once with the Excel export checked.

## Admin dashboard (`/admin`)

- **Dashboard:** experiments, success and failure, tokens, estimated cost (per currency), latency, testers and sessions,
  average AI score and ratings, **tester-wise results**, **response-quality averages**, plus charts for daily activity,
  testing mode, models, providers, tokens, spend and failure reasons. Filter by date, tester and mode.
- **Experiments:** filter by tester, session id, provider, model, testing mode, status, date range and text; open any
  experiment for the full prompt, response, edits, evaluation, pricing snapshot and the exact request.
- **Excel reports** (*Complete, Date-filtered, Model-wise, Tester-wise, Failed requests, Session-wise, Current filters*):
  nine sheets: All Test Logs, Model Summary, Token Analysis, Cost Analysis, Daily Statistics, Failed Requests,
  Feedback & Evaluation, Session Summary, **Tester Summary**. Tester names and session ids appear in every sheet where a
  row belongs to a tester or session. User text is written as plain strings, never formulas.
- **Audit log:** logins (including failed and blocked), logouts, viewed experiments and exports.

## How the numbers are produced

- **Tokens** are what the provider (or the chatbot) reports. If none are reported they stay empty and are labelled
  unavailable; they are never guessed.
- **Cost:** direct models = tokens × the per-million price in `worker/src/models.json`, with that price saved on each
  experiment. For the Kundli Chatbot it is the chatbot's own estimate for the reply.
- **Latency** is measured by the server. **Time to first token is not available**: the chatbot validates the whole reply
  before sending it, and direct calls are not streamed, so the column stays blank rather than showing an invented number.
- **AI evaluation** is a judge model's estimate, run as a separate call whose tokens are kept apart. Chart consistency is
  checked against the chart facts the chatbot reported plus a house/lord table derived from its lagna.

## Backups and data

The database is your Supabase project, so backups follow its plan (the free plan has no point-in-time backups). For an
extra copy: `pg_dump "$DATABASE_URL" --schema=playground -Fc -f playground.dump`. To purge old test data, delete from
`playground.experiments` older than a date, then any `playground.sessions` rows no longer referenced.

## Retiring the Cloudflare setup

`worker/src/index.ts`, `worker/wrangler.jsonc` and the `wrangler` dev dependency are only for the earlier Cloudflare
deployment (`npm run deploy:cloudflare`). After the Render service passes `npm run smoke` and a manual test, delete those
three, the `hyperdrive`/`ASSETS` handling in `src/db.ts` and `src/app.ts`, and `frontend/public/_headers`. Nothing on Render
depends on them. If a Hyperdrive config or Worker was ever created in Cloudflare, delete it there too.

## Known limitations

- The AI judge is a small model and can misjudge. Treat scores as a guide, and set a stronger evaluator in
  `worker/src/models.json` if you have one.
- ai-core rate-limits per IP. All playground traffic reaches it from Render's addresses, so a very busy session could be
  throttled; such failures are recorded, not hidden.
- ai-core records playground turns in its own analytics as ordinary traffic; their session ids start with `playground-`.
- The tester name is self-declared and unverified, and is **required** (the admin reports are organised by it).
- A daily cap is checked before each request, so the request in flight when the cap is crossed still completes.
