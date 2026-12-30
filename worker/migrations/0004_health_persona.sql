-- Health persona testing (ai-core persona API, persona id 'health'). Additive only, `playground` schema only.
-- Needed only before HEALTH_PERSONA_ENABLED=true: widens the per-conversation session table so a Health conversation's
-- ai-core session token can be stored. Love/Career rows and behaviour are unchanged. Safe to run more than once.
-- Rollback of the feature needs no SQL: unset HEALTH_PERSONA_ENABLED (existing 'health' rows are then simply unused).

alter table playground.persona_sessions drop constraint if exists persona_sessions_persona_check;
alter table playground.persona_sessions
  add constraint persona_sessions_persona_check check (persona in ('love', 'career', 'health'));
