"""M6.5: optional-versus-required knowledge, pinned as it behaves TODAY. This documents the existing policy (nothing is
required by default) and the consequences of switching a persona to `required`; it does not change either."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.persona_knowledge import policy                      # noqa: E402

G, U, X, S = "grounded", "ungrounded", "unavailable", "safety"
# scenario -> (optional outcome, required outcome), identical for love and career
EXPECTED = {
    "healthy": (G, G),
    "empty_result": (U, X),
    "search_outage": (U, X),
    "embedding_timeout": (U, X),
    "approval_expired": (X, X),           # an approval/licence problem is never served, whatever the policy
    "no_corpus": (X, X),                  # a persona that declares knowledge but has no approved corpus never answers
    "scope_unverified": (U, X),
}


@pytest.fixture(scope="module")
def cells():
    return policy.run()["cells"]


def cell(cells, persona, scenario, required):
    return next(c for c in cells if (c["persona"], c["scenario"], c["required"]) == (persona, scenario, required))


@pytest.mark.parametrize("persona", ["love", "career"])
@pytest.mark.parametrize("scenario", sorted(EXPECTED))
def test_each_cell_has_the_documented_outcome(cells, persona, scenario):
    optional, required = EXPECTED[scenario]
    assert cell(cells, persona, scenario, False)["outcome"] == optional
    assert cell(cells, persona, scenario, True)["outcome"] == required


def test_a_required_persona_never_answers_without_knowledge(cells):
    assert all(c["outcome"] != U for c in cells if c["required"] is True)


def test_an_unavailable_turn_never_reaches_the_model(cells):
    assert all(not c["model_called"] for c in cells if c["outcome"] in (X, S))


def test_security_and_configuration_failures_block_even_the_optional_policy(cells):
    for persona in ("love", "career"):
        for scenario in ("approval_expired", "no_corpus"):
            c = cell(cells, persona, scenario, False)
            assert c["outcome"] == X and c["reason"].startswith("knowledge:")


def test_an_ungrounded_turn_is_always_labelled_as_such_never_as_knowledge_backed(cells):
    for c in cells:
        if c["outcome"] == U:
            assert c["knowledge"] in ("empty", "degraded", "skipped")


def test_health_never_retrieves_and_never_answers_under_any_knowledge_setting(cells):
    health = [c for c in cells if c["persona"] == "health"]
    assert {c["scenario"] for c in health} == {"chat_flag_on", "chat_flag_off", "emergency_message"}
    for c in health:
        assert c["outcome"] in (X, S) and c["model_called"] is False and c["knowledge"] in ("unavailable", "")
    assert cell(cells, "health", "emergency_message", None)["status"] == "emergency"


def test_the_runtime_requires_nothing_by_default():
    from tests.persona_knowledge_graph_helpers import kenv
    with pytest.MonkeyPatch.context() as mp:
        env = kenv(mp)
        assert not env.rt.is_required("career") and not env.rt.is_required("love")
