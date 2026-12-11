"""M6.2.1: the test-only bypass flags and the repository default registry must be unreachable from runtime code
(static scan of every non-test module) and the unconfigured retriever must refuse to exist outside a test run."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from app.persona.knowledge import PersonaKnowledgeRetriever, RetrievalConfig
from tests.persona_knowledge_helpers import FakeEmbedder, FakeIndex, full_corpus, unconfigured, with_namespace
from tests.persona_knowledge_policy_helpers import policy, validated
from app.persona.knowledge.startup import validate_startup
from tests.persona_knowledge_policy_helpers import indexes, personas

ROOT = Path(__file__).resolve().parents[1]
CAREER = with_namespace("career")
Q = "how do I prepare for a software engineering interview"


def run(pol, *ids, idx=None, **kw):
    return validate_startup(pol, personas(*ids), idx if idx is not None else indexes(), **kw)


BYPASS_FLAGS = frozenset({"allow_unconfigured", "allow_unverified_models", "permit_strict_tier", "allow_strict_tier"})


def _runtime_files():
    files = []
    for folder in ("app", "scripts", "benchmarks"):
        files += [p for p in (ROOT / folder).rglob("*.py") if "__pycache__" not in p.parts]
    files += [p for p in ROOT.glob("*.py")]
    return files


def bypass_uses(source: str) -> list[str]:
    """Every place `source` names a bypass flag as a keyword argument or as a string (`**{"flag": True}`, setattr...)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.keyword) and node.arg in BYPASS_FLAGS:
            found.append(f"keyword {node.arg}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in BYPASS_FLAGS:
            found.append(f"string {node.value}")
    return found


def test_no_runtime_module_passes_or_names_a_bypass_flag():
    files = _runtime_files()
    assert len(files) > 100 and (ROOT / "app/persona/graph.py") in files and (ROOT / "app/persona/knowledge/retriever.py") in files
    offenders = {p.relative_to(ROOT).as_posix(): uses for p in files if (uses := bypass_uses(p.read_text(encoding="utf-8")))}
    assert offenders == {}


@pytest.mark.parametrize("source", [
    "PersonaKnowledgeRetriever(i, e, allow_unconfigured=True)",
    "validate_startup(p, ps, ix, allow_unverified_models=True)",
    "validate_startup(p, ps, ix, permit_strict_tier=False)",
    "R(i, e, **{'allow_unconfigured': True})",
    "setattr(r, 'allow_strict_tier', True)",
])
def test_the_scanner_catches_planted_uses_of_each_flag_form(source):
    assert bypass_uses(source)


def test_the_scanner_ignores_a_parameter_definition_and_unrelated_code():
    assert bypass_uses("def f(*, allow_unconfigured=False):\n    return allow_unconfigured") == []
    assert bypass_uses("x = {'a': 1}\nf(allow_health=True)") == []


def test_the_unconfigured_mode_refuses_to_exist_outside_a_test_run(monkeypatch):
    monkeypatch.delitem(sys.modules, "pytest")
    with pytest.raises(RuntimeError):
        PersonaKnowledgeRetriever(FakeIndex(), FakeEmbedder(), allow_unconfigured=True)
    PersonaKnowledgeRetriever(FakeIndex(), FakeEmbedder())               # the normal constructor still works


def test_the_unconfigured_mode_cannot_be_combined_with_a_policy():
    with pytest.raises(ValueError):
        PersonaKnowledgeRetriever(FakeIndex(), FakeEmbedder(), policy=validated("career"), allow_unconfigured=True)


def test_production_retrieval_without_a_validated_policy_embeds_and_queries_nothing():
    index, emb = FakeIndex(full_corpus()), FakeEmbedder()
    retriever = PersonaKnowledgeRetriever(index, emb)
    result = retriever.retrieve(CAREER, Q)
    assert result.failed and result.reason == "missing_configuration" and index.calls == [] and emb.calls == []
    failed = run(policy("career", eligibility={}), "career")             # a failed report carries no policy to pass on
    assert failed.policy is None
    result = PersonaKnowledgeRetriever(index, emb, policy=failed.policy).retrieve(CAREER, Q)
    assert result.reason == "missing_configuration" and index.calls == [] and emb.calls == []


def test_the_unconfigured_mode_still_works_for_isolation_tests():
    index = FakeIndex(full_corpus())
    assert unconfigured(index, FakeEmbedder(), config=RetrievalConfig(timeout_seconds=2.0)).retrieve(CAREER, Q).status == "ok"




def test_the_repository_default_registry_is_referenced_by_no_runtime_module():
    offenders = []
    for path in _runtime_files():
        if "app/persona/knowledge/" in path.as_posix() and path.name in {"embedding_config.py", "__init__.py"}:
            continue
        if "repository_default_registry" in path.read_text(encoding="utf-8"):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert offenders == []
