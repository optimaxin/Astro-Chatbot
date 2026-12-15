-- Multi-persona testing (Love / Career through ai-core's persona API). Additive only, `playground` schema only.
-- Astrology keeps using mode 'kundli_chatbot' and needs nothing from this file; persona_chat turns need all of it.
-- Safe to run more than once.

-- 1. Allow persona turns to be recorded as experiments (the persona id goes in model_requested).
alter table playground.experiments drop constraint if exists experiments_mode_check;
alter table playground.experiments
  add constraint experiments_mode_check check (mode in ('kundli_chatbot', 'direct_provider', 'persona_chat'));

-- 2. ai-core's persona session token, per tester session, persona and playground conversation. Server-side only: the
-- browser never sees it. One row per conversation keeps every persona's (and every conversation's) memory separate.
create table if not exists playground.persona_sessions (
  session_id            uuid not null references playground.sessions (id),
  persona               text not null check (persona in ('love', 'career')),
  conversation_id       text not null check (char_length(conversation_id) between 8 and 64),
  aicore_session_token  text check (aicore_session_token is null or char_length(aicore_session_token) <= 80),
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  primary key (session_id, persona, conversation_id)
);
