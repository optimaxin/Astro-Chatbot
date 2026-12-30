"""Benchmarks and probes must never write to a database (found 2026-11-29: earlier benchmark runs loaded ai-core/.env,
whose DATABASE_URL is the backend's Supabase database, so usage / evaluation rows may have been written there).

ai-core's usage and evaluation sinks use AI_USAGE_DATABASE_URL, falling back to DATABASE_URL. python-dotenv never
overrides a variable that already exists, so a script that sets BOTH to an empty string before any app module loads
switches the sinks off, whatever .env contains. Mocked / local tests only: nothing here connects to a database.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "a benchmark never writes to a database"

# Scripts that drive the app but are NOT benchmarks: they deliberately READ the usage database, or never reach a sink.
READ_ONLY_OR_OFFLINE = {
    "scripts/audit_traffic.py": "reads the usage database on purpose (read-only audit)",
    "scripts/usage_report.py": "reads the usage ledger / database on purpose",
    "scripts/audit_benchmark_rows.py": "read-only audit; forces a read-only session itself",
    "scripts/verify_config.py": "prints the resolved settings only: no model call, no usage or evaluation row is written",
    "scripts/ingest_knowledge.py": "writes the vector index, not the usage database",
    "scripts/eval_retrieval.py": "retrieval-only evaluation (no LLM calls, no usage rows)",
    "scripts/eval_premium_retrieval.py": "retrieval-only evaluation (no LLM calls, no usage rows)",
    "scripts/build_human_eval.py": "builds review sheets from stored results",
    "scripts/kq_concise_metrics.py": "pure metric helpers imported by the guarded benchmark",
    "scripts/kq_coverage.py": "pure metric helpers imported by the guarded benchmark",
    "benchmarks/five_stage_report.py": "offline scorer over saved results",
    "benchmarks/five_stage_score.py": "offline scorer over saved results",
    "benchmarks/five_stage_seeds.py": "static seeded cases",
    "benchmarks/five_stage_cases.py": "static scenarios",
    "benchmarks/five_stage_review_cases.py": "static scenarios",
    "benchmarks/audit_cases.py": "static cases",
}


def _scripts() -> list[Path]:
    return sorted([*(ROOT / "scripts").glob("*.py"), *(ROOT / "benchmarks").glob("*.py")])


def _imports_app(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "app":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "app" for a in node.names):
            return True
    return False


def test_every_benchmark_or_probe_that_drives_the_app_blanks_both_database_variables() -> None:
    unguarded = []
    for path in _scripts():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if rel in READ_ONLY_OR_OFFLINE or not _imports_app(ast.parse(text)):
            continue
        if MARK not in text and "os.environ[\"DATABASE_URL\"] = \"\"" not in text:
            unguarded.append(rel)
    assert not unguarded, f"add the database guard (see scripts/smoke_nvidia.py) or list the script with a reason: {unguarded}"


def test_the_guard_runs_before_the_first_app_import_in_each_guarded_script() -> None:
    late = []
    for path in _scripts():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if MARK not in text and "os.environ[\"DATABASE_URL\"] = \"\"" not in text:
            continue
        tree = ast.parse(text)
        guard_line = next((i for i, line in enumerate(text.splitlines(), 1)
                           if MARK in line or 'os.environ["DATABASE_URL"] = ""' in line), None)
        first_app = min((n.lineno for n in ast.walk(tree)
                         if (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "app")
                         or (isinstance(n, ast.Import) and any(a.name.split(".")[0] == "app" for a in n.names))), default=None)
        if first_app is not None and guard_line is not None and guard_line > first_app:
            late.append(rel)
    assert not late, f"the guard must come before the first `app` import: {late}"


def test_the_guard_really_switches_the_sinks_off_even_with_a_hostile_environment() -> None:
    """A subprocess is used because settings are read at import time. The environment is given a database URL that
    cannot be reached; the guard line from a real script must make the usage sink report 'disabled' regardless."""
    guard = next(line for line in (ROOT / "scripts" / "smoke_nvidia.py").read_text(encoding="utf-8").splitlines()
                 if MARK in line)
    code = (f"{guard}\n"
            f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
            "from app.config.settings import settings\n"
            "print('enabled=' + str(settings.usage_store.enabled))\n")
    env = {"PATH": "", "SystemRoot": "C:\\Windows", "DATABASE_URL": "postgresql://u:p@203.0.113.1:5432/x",
           "AI_USAGE_DATABASE_URL": "postgresql://u:p@203.0.113.1:5432/y"}
    out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                         timeout=60, check=False)
    assert "enabled=False" in out.stdout, out.stderr[-400:]


def test_the_pipeline_benchmark_blanks_both_variables_at_import() -> None:
    text = (ROOT / "benchmarks" / "five_stage_bench.py").read_text(encoding="utf-8")
    assert 'os.environ["DATABASE_URL"] = ""' in text and 'os.environ["AI_USAGE_DATABASE_URL"] = ""' in text


FORMERLY_UNGUARDED = ("benchmarks.phase2_conversation_cases", "benchmarks.phase3_consolidated_eval",
                      "scripts.phase5_live_eval_runner", "scripts.health_clinician_eval")


def test_importing_a_formerly_unguarded_script_leaves_both_database_variables_blank() -> None:
    """Importing must be enough: the variables are blank after import, with a hostile environment, and the usage sink
    reports disabled. Mocked / local only (a subprocess with unreachable TEST-NET addresses; nothing connects)."""
    env = {"PATH": "", "SystemRoot": "C:\\Windows", "DATABASE_URL": "postgresql://u:p@203.0.113.1:5432/x",
           "AI_USAGE_DATABASE_URL": "postgresql://u:p@203.0.113.1:5432/y"}
    for module in FORMERLY_UNGUARDED:
        code = (f"import sys; sys.path.insert(0, {str(ROOT)!r})\n"
                f"import importlib, os; importlib.import_module({module!r})\n"
                "from app.config.settings import settings\n"
                "print('db=' + repr(os.environ.get('DATABASE_URL')) + ' usage=' + repr(os.environ.get('AI_USAGE_DATABASE_URL'))"
                " + ' enabled=' + str(settings.usage_store.enabled))\n")
        out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                             timeout=120, check=False)
        assert "db='' usage='' enabled=False" in out.stdout, (module, out.stdout[-200:], out.stderr[-400:])
