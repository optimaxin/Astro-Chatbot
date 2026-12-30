-- Health persona privacy controls: consent, retention, user deletion, judge opt-in.
-- Additive only, `playground` schema only, no data rewrites, nothing destructive. Safe to run more than once.
--
-- *** NOT APPLIED. *** This file has not been run against any database. Apply it (with approval) BEFORE setting
-- HEALTH_PERSONA_ENABLED=true. Order: 0004_health_persona.sql, then this file, then the flag. Until it is applied,
-- keep HEALTH_PERSONA_ENABLED unset: Health turns read and write these columns. Love, Career, Astrology and Kundli
-- never touch them, so they keep working whether or not this file has been applied.
--
-- No row level security or grant changes are made here: `sessions` and `experiments` already have RLS enabled
-- (0001) and new columns inherit that.

-- Versioned consent, recorded on the tester session (a session lasts at most TESTER_SESSION_MAX_HOURS).
alter table playground.sessions add column if not exists health_consent_version text;
alter table playground.sessions add column if not exists health_consent_at      timestamptz;
-- The optional AI judge may send (redacted) Health text to a second model only when this is true. Default: off.
alter table playground.sessions add column if not exists health_judge_opt_in    boolean not null default false;

-- Which persona / conversation an experiment belongs to (written for NEW Health rows only; no backfill, historical rows
-- are untouched), plus the two erasure markers: set when the text columns were blanked by the retention clean-up
-- (content_purged_at) and, additionally, when the tester deleted the conversation themselves (deleted_by_user_at).
alter table playground.experiments add column if not exists persona            text;
alter table playground.experiments add column if not exists conversation_id    text;
alter table playground.experiments add column if not exists content_purged_at  timestamptz;
alter table playground.experiments add column if not exists deleted_by_user_at timestamptz;

-- The retention clean-up and the delete-this-conversation lookups touch only Health rows.
create index if not exists idx_pg_exp_health_retention
  on playground.experiments (created_at)
  where mode = 'persona_chat' and model_requested = 'health' and content_purged_at is null;
create index if not exists idx_pg_exp_health_conversation
  on playground.experiments (session_id, conversation_id)
  where mode = 'persona_chat' and model_requested = 'health';
