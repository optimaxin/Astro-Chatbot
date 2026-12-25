"""Shared fakes for the M5 persona-graph tests: a recording generator, an isolated Redis-backed `PersonaMemory`, and canned
in-domain messages and replies. No network, no model, no real Redis."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any, Callable

from app.api.auth import Identity
from app.config.settings import PersonaFlags
from app.memory.redis_memory import RedisMemory
from app.persona import memory as pm
from app.persona.graph import run_persona_turn
from app.persona.memory import PersonaMemory
from app.persona.pipeline import PersonaDeps
from app.persona.policy import default_deps
from tests.test_persona_memory import FakeRedis

ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True,
                      chat_enabled=True, health_chat_enabled=True)
ALICE = Identity("user", "alice-id", "user:alice-id")
BOB = Identity("user", "bob-id", "user:bob-id")
ANON = Identity("anon", "anon:x", "anon:x")

MSG = {
    "love": "How can I talk to my girlfriend after a fight?",
    "career": "How should I prepare for a software engineering interview?",
    "health": "How can I improve my sleep schedule?",
}
GOOD = {
    "love": "Honest, calm communication helps a relationship. Tell your partner how you feel and listen to them too.",
    "career": "For a software engineering interview, practise data structures, polish your resume and prepare project "
              "stories.",
    "health": "A steady sleep routine helps. Keep a regular bedtime, limit screens and late caffeine, and see a clinician "
              "if problems persist.",
}


def humanizer_on(catalog):
    """A copy of `catalog` in which every general-pipeline persona has `humanizer.enabled=True`. The shipped personas all
    say False (no persona Humanizer is wired), so a test of the HOOK mechanics (`PersonaDeps.humanize`: number
    preservation, revalidation, ordering before the guard) switches the flag on explicitly instead of relying on a config
    that claims a stage which never runs."""
    from app.persona.catalog import PersonaCatalog

    return PersonaCatalog([c.model_copy(update={"humanizer": c.humanizer.model_copy(update={"enabled": True})})
                           if c.pipeline == "general" else c for c in catalog.personas])


class FakeGen:
    """The injected generator. Records every call; can raise, block, or compute the reply from the messages."""

    def __init__(self, reply: str | Callable[[list], str] = "ok") -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []
        self.exc: Exception | None = None
        self.before: Callable[[], None] | None = None

    def __call__(self, messages, *, user_id, session_ref, request_id):
        self.calls.append({"messages": messages, "user_id": user_id, "session_ref": session_ref})
        if self.before:
            self.before()
        if self.exc:
            raise self.exc
        return self.reply(messages) if callable(self.reply) else self.reply


def make_env(monkeypatch, *, flags: PersonaFlags = ALL_ON, reply: str | Callable = "ok") -> SimpleNamespace:
    monkeypatch.setattr(pm, "_secret", lambda: b"s" * 32)
    redis = FakeRedis()
    rm = RedisMemory()
    rm._client = redis
    monkeypatch.setattr(type(rm), "configured", property(lambda self: True))
    mem = PersonaMemory(rm, flags=flags)
    gen = FakeGen(reply)
    env = SimpleNamespace(redis=redis, rm=rm, mem=mem, gen=gen, flags=flags)

    def deps(**changes) -> PersonaDeps:
        return dataclasses.replace(PersonaDeps(memory=mem, generate=gen, flags=flags), **changes)

    def run(persona, message, *, owner=ALICE, token=None, language="en", health=True, **changes):
        return run_persona_turn(owner, persona, message, session_token=token, language=language, user_id=getattr(owner, "user_id", "-"),
                                request_id="r1", allow_health_generation=health, deps=deps(**changes))

    def policy_with(**overrides):
        return dataclasses.replace(default_deps(), **overrides)

    def history(persona, token, owner=ALICE):
        return [m.content for m in mem.get_history(owner, persona, token, limit=1000)]

    env.deps, env.run, env.policy_with, env.history = deps, run, policy_with, history
    return env
