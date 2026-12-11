"""M6.5: static checks over the persona knowledge path - prohibited imports, a single guarded search call, no retry inside an
exception handler, no widening of scope and no route into the legacy retrieval. These read the source (AST); they prove the
shape of the code, and the matrix in test_persona_knowledge_eval_security.py proves its behaviour."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = sorted((ROOT / "app/persona/knowledge").glob("*.py"))
PATH_FILES = [*KNOWLEDGE, ROOT / "app/persona/retrieval_stage.py"]
FORBIDDEN_ROOTS = {"requests", "httpx", "urllib", "urllib3", "aiohttp", "socket", "http", "pinecone", "openai", "anthropic",
                   "google", "boto3", "langchain", "langchain_core", "langgraph", "fastapi", "starlette", "redis",
                   "sqlalchemy", "psycopg2", "asyncpg", "subprocess"}
FORBIDDEN_APP = ("app.rag", "app.nodes", "app.graph", "app.llm", "app.memory", "app.api", "app.config", "app.safety")


def tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def imports(path: Path) -> list[str]:
    out: list[str] = []
    for node in ast.walk(tree(path)):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append(node.module or "")
    return out


@pytest.mark.parametrize("path", PATH_FILES, ids=lambda p: p.name)
def test_the_knowledge_path_imports_no_network_provider_or_store_client(path):
    # `urllib.parse` is string parsing (used to validate a source's origin URL); it opens no connection.
    bad = [m for m in imports(path) if m.split(".")[0] in FORBIDDEN_ROOTS and m != "urllib.parse"]
    assert bad == [], bad


@pytest.mark.parametrize("path", PATH_FILES, ids=lambda p: p.name)
def test_the_knowledge_path_reaches_no_legacy_retrieval_graph_provider_or_settings(path):
    bad = [m for m in imports(path) if m.startswith(FORBIDDEN_APP)]
    assert bad == [], bad


@pytest.mark.parametrize("path", PATH_FILES, ids=lambda p: p.name)
def test_the_knowledge_path_reads_no_environment_and_no_files(path):
    names = {n.attr for n in ast.walk(tree(path)) if isinstance(n, ast.Attribute)}
    calls = {n.func.id for n in ast.walk(tree(path)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not names & {"environ", "getenv", "read_text", "read_bytes"} and not calls & {"open", "exec", "eval", "__import__"}


def search_calls() -> list[tuple[str, ast.Call]]:
    found = []
    for path in sorted((ROOT / "app/persona").rglob("*.py")):
        for node in ast.walk(tree(path)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "query":
                found.append((path.name, node))
    return found


def test_there_is_exactly_one_search_call_in_the_persona_code_and_it_is_namespace_and_filter_bound():
    calls = search_calls()
    assert [name for name, _ in calls] == ["retriever.py"]
    kw = {k.arg: ast.unparse(k.value) for k in calls[0][1].keywords}
    assert kw["namespace"] == "namespace" and kw["filter"] == "persona_filter(pid)"
    assert kw["include_values"] == "False" and set(kw) == {"vector", "top_k", "namespace", "filter", "include_metadata",
                                                           "include_values"}


def test_no_search_embedding_or_retrieval_call_sits_inside_an_exception_handler():
    """A handler that searched again (even "once more, without the filter") would be a retry that can widen scope."""
    risky = {"query", "_run", "_embed", "retrieve", "_retrieve", "_interpret", "embed_query"}
    for path in (ROOT / "app/persona/knowledge/retriever.py", ROOT / "app/persona/knowledge/runtime.py",
                 ROOT / "app/persona/retrieval_stage.py"):
        for handler in (n for n in ast.walk(tree(path)) if isinstance(n, ast.ExceptHandler)):
            for node in ast.walk(handler):
                if isinstance(node, ast.Call):
                    name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                    assert name not in risky, (path.name, name, handler.lineno)


def code_strings(path: Path) -> list[str]:
    """String constants that are code, not docstrings, plus every identifier and attribute name."""
    root = tree(path)
    docs = {id(n.body[0].value) for n in ast.walk(root)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str)}
    out = [n.value for n in ast.walk(root) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
    out += [n.id for n in ast.walk(root) if isinstance(n, ast.Name)] + [n.attr for n in ast.walk(root)
                                                                        if isinstance(n, ast.Attribute)]
    return out


def test_the_only_filter_expression_is_the_mandatory_persona_filter():
    filters, eq = 0, 0
    for path in KNOWLEDGE:
        for node in ast.walk(tree(path)):
            if isinstance(node, ast.keyword) and node.arg == "filter":
                filters += 1
            if isinstance(node, ast.Constant) and node.value == "$eq":
                eq += 1
                assert path.name == "retriever.py"
    assert (filters, eq) == (1, 1)


def test_the_namespace_is_resolved_only_from_the_persona_config_and_never_a_parameter():
    retrieve = next(n for n in ast.walk(tree(ROOT / "app/persona/knowledge/retriever.py"))
                    if isinstance(n, ast.FunctionDef) and n.name == "retrieve")
    params = [a.arg for a in (*retrieve.args.args, *retrieve.args.kwonlyargs)]
    assert params == ["self", "persona", "query", "top_k"]
    runtime = next(n for n in ast.walk(tree(ROOT / "app/persona/knowledge/runtime.py"))
                   if isinstance(n, ast.FunctionDef) and n.name == "retrieve")
    assert [a.arg for a in runtime.args.args] == ["self", "persona", "query"]


@pytest.mark.parametrize("path", PATH_FILES, ids=lambda p: p.name)
def test_the_knowledge_path_never_names_the_legacy_stores_or_the_astrology_corpus(path):
    code = [c.lower() for c in code_strings(path)] + [m.lower() for m in imports(path)]
    for token in ("premium_knowledge", "data/knowledge", "pinecone_client", "legacy_astrology", "premium_kb_rag",
                  "kundli", "app.rag"):
        assert not any(token in c for c in code), (path.name, token)


def test_persona_code_outside_the_stage_never_imports_the_knowledge_package():
    offenders = []
    for path in sorted((ROOT / "app").rglob("*.py")):
        if "persona/knowledge" in path.as_posix():
            continue
        if any(m.startswith("app.persona.knowledge") for m in imports(path)):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert offenders == ["app/persona/retrieval_stage.py"]
