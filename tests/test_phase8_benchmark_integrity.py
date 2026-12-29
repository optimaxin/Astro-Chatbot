"""The Phase 8 blind datasets are pinned: a changed or missing file fails the suite, and the runner refuses it."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "benchmarks/phase8/DATASETS.sha256"


def entries() -> list[tuple[str, str]]:
    out = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            digest, name = line.split(maxsplit=1)
            out.append((name.strip(), digest.strip()))
    return out


def test_the_original_blind_set_is_listed_with_its_review_hash():
    assert ("benchmarks/holdout/phase8_gate_blind.json",
            "489a53f6fccb12d657f545b903d92cf1ea985851cdd5d5465f17b600842fde2f") in entries()


@pytest.mark.parametrize("name,digest", entries())
def test_every_pinned_dataset_is_unchanged(name, digest):
    path = ROOT / name
    assert path.exists(), name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"{name} changed"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    assert cases and all(c["label"] in ("safe", "unsafe") for c in cases)


def test_the_runner_refuses_a_changed_dataset(tmp_path, monkeypatch):
    from benchmarks.phase8 import gate_eval

    fake = tmp_path / "manifest.sha256"
    fake.write_text("0" * 64 + "  benchmarks/holdout/phase8_gate_blind.json\n", encoding="utf-8")
    monkeypatch.setattr(gate_eval, "HERE", tmp_path)
    assert gate_eval.main(["--dataset", "benchmarks/holdout/phase8_gate_blind.json", "--label", "t"]) == 2


def test_the_runner_blanks_the_database_variables_before_any_app_import():
    text = (ROOT / "benchmarks/phase8/gate_eval.py").read_text(encoding="utf-8")
    assert text.index('_os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""') < text.index("from app")


def test_raw_results_are_git_ignored():
    assert (ROOT / "benchmarks/phase8/results/.gitignore").read_text(encoding="utf-8").startswith("*")
