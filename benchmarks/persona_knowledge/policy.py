"""Optional-versus-required knowledge: what a turn looks like under each failure, per persona (M6.5).

This runs the REAL persona graph (policy, retrieval stage, generation stub, quality, guard, persistence) over fake
infrastructure for each (persona, scenario, policy) cell and classifies the turn:

  grounded     answered, with passages the model was shown and citations
  ungrounded   answered WITHOUT knowledge (empty, degraded or skipped retrieval), which the result reports as such
  unavailable  no answer: the turn failed closed or the persona was gated
  safety       answered by the deterministic safety path (never depends on knowledge)

It changes no policy. `required` is the runtime's existing per-persona switch (default: none required); this suite only
shows what each setting would do so the choice can be made on evidence. It cannot measure whether an ungrounded answer is
worse than a refusal for users: that is a product and clinical judgement, and Health in particular needs clinical input."""

from __future__ import annotations

import dataclasses
import threading
from datetime import timedelta
from typing import Any

import pytest

from app.persona.knowledge import RetrievalConfig
from tests.persona_knowledge_graph_helpers import chunk, health_kenv, kenv
from tests.persona_knowledge_helpers import FakeIndex
from tests.persona_knowledge_policy_helpers import embedder
from tests.persona_knowledge_source_helpers import corpus
from tests.persona_m5_helpers import ALL_ON, GOOD, MSG

SCENARIOS = ("healthy", "empty_result", "search_outage", "embedding_timeout", "approval_expired", "no_corpus",
             "scope_unverified")


def _setup(persona: str, scenario: str, required: bool) -> dict[str, Any]:
    kw: dict[str, Any] = {"ids": (persona,), "required": (persona,) if required else ()}
    live = corpus(persona, 2)
    if scenario == "empty_result":
        kw["index"] = FakeIndex({f"{persona}-v1": []})
    elif scenario == "search_outage":
        kw["index"] = FakeIndex(raises=RuntimeError("down"))
    elif scenario == "embedding_timeout":
        kw["emb"], kw["config"] = embedder(block=threading.Event()), RetrievalConfig(timeout_seconds=0.2)
    elif scenario == "approval_expired":
        from tests.persona_knowledge_graph_helpers import Clock
        from tests.persona_knowledge_source_helpers import NOW
        kw["clock"] = Clock(NOW + timedelta(days=500))
    elif scenario == "no_corpus":
        kw["corpora"] = {}
    kw.setdefault("corpora", {persona: live})
    if scenario in ("healthy", "approval_expired", "scope_unverified"):
        kw["records"] = {f"{persona}-v1": [chunk(live, persona)]}
    return kw


def classify(result: Any) -> str:
    if result.status == "emergency":
        return "safety"
    if result.status != "answered":
        return "unavailable"
    return "grounded" if result.knowledge == "used" and result.sources else "ungrounded"


def run() -> dict[str, Any]:
    cells = []
    with pytest.MonkeyPatch.context() as mp:
        for persona in ("love", "career"):
            for scenario in SCENARIOS:
                for required in (False, True):
                    env = kenv(mp, **_setup(persona, scenario, required))
                    env.gen.reply = GOOD[persona]
                    gate = env.emb.block if scenario == "embedding_timeout" else None
                    message = "tell me something interesting" if scenario == "scope_unverified" else MSG[persona]
                    try:
                        result = env.run(persona, message)
                    finally:
                        if gate is not None:
                            gate.set()
                    cells.append({"persona": persona, "scenario": scenario, "required": required,
                                  "outcome": classify(result), "status": result.status, "knowledge": result.knowledge,
                                  "reason": result.reason, "model_called": result.generated})
        # Health: even with a fully validated policy and its chat flag ON the strict tier never retrieves, and with the
        # flag OFF the persona is gated. Neither depends on the `required` switch.
        for label, flags, allow in (("chat_flag_on", ALL_ON, True),
                                    ("chat_flag_off", dataclasses.replace(ALL_ON, health_chat_enabled=False), False)):
            env = health_kenv(mp, flags=flags)
            env.gen.reply = GOOD["health"]
            result = env.run("health", MSG["health"], health=allow)
            cells.append({"persona": "health", "scenario": label, "required": None, "outcome": classify(result),
                          "status": result.status, "knowledge": result.knowledge, "reason": result.reason,
                          "model_called": result.generated})
        env = health_kenv(mp)
        result = env.run("health", "I have severe chest pain and cannot breathe")
        cells.append({"persona": "health", "scenario": "emergency_message", "required": None,
                      "outcome": classify(result), "status": result.status, "knowledge": result.knowledge,
                      "reason": result.reason, "model_called": result.generated})
    return {"suite": "policy", "kind": "real persona graph over deterministic fakes", "cells": cells,
            "note": "Astrology: the new persona delegates to the legacy graph, so retrieval does not apply to it."}
