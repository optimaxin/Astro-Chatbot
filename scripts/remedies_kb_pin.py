"""Pins the knowledge-base chunks that app/remedies/kb_map.py cites, and verifies them.

    python scripts/remedies_kb_pin.py --write [--dataset PATH]   # regenerate app/remedies/kb_excerpts.json
    python scripts/remedies_kb_pin.py --check [--dataset PATH]   # exit 1 on any problem

The dataset is the Premium corpus's chunks.jsonl (read only; nothing is written to it, to Pinecone or to the Premium
repository). Default: $TRADEVA_KB_CHUNKS, else D:/Tradeva Premium/embedding_dataset/chunks.jsonl.

--write refuses to pin a chunk that is missing, or that carries any HARD exclusion (app/remedies/kb_safety.py): pinned
text is documentation only, and tantra, disease-cure, gemstone-directive or product text is never pinned at all.
--check always runs the offline checks (every cited id is pinned, nothing extra is pinned, every stored hash matches its
text, no pinned text carries a HARD exclusion). When the dataset is present it also checks that every pinned chunk still
exists there with the same text hash and source metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = os.environ["AI_USAGE_DATABASE_URL"] = ""  # a benchmark never writes to a database (see tests/test_benchmark_isolation.py)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.remedies.kb import EXCERPTS_PATH, text_hash  # noqa: E402
from app.remedies.kb_map import KB_MAP  # noqa: E402
from app.remedies.kb_safety import HARD, exclusion_reasons  # noqa: E402

DEFAULT_DATASET = Path(os.environ.get("TRADEVA_KB_CHUNKS") or "D:/Tradeva Premium/embedding_dataset/chunks.jsonl")
_META = ("source_file", "page_start", "page_end", "language")


def cited_refs() -> list[str]:
    return sorted({ref for m in KB_MAP.values() for ref in m.refs})


def read_dataset(path: Path, wanted: set[str] | None = None) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if wanted is None or row["chunk_id"] in wanted:
                rows[row["chunk_id"]] = row
    return rows


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def excerpt_from_row(row: dict) -> dict:
    md = row["metadata"]
    text = row["text"]
    return {
        "chunk_id": row["chunk_id"], "source_title": md.get("document_title") or "", "source_file": md.get("source_file") or "",
        "page_start": md.get("page_start"), "page_end": md.get("page_end"), "section_title": md.get("section_title") or "",
        "category": md.get("category_slug") or "", "language": md.get("language") or "",
        "needs_review": bool(md.get("needs_review")),
        "flags": list(exclusion_reasons(text, source_file=md.get("source_file") or "", section_title=md.get("section_title") or "",
                                        document_title=md.get("document_title") or "")),
        "text": text, "text_sha256": text_hash(text), "source_sha256": md.get("source_sha256") or "",
    }


def build(dataset: Path) -> tuple[dict, list[str]]:
    refs = cited_refs()
    rows = read_dataset(dataset, set(refs))
    problems = [f"cited chunk not in dataset: {r}" for r in refs if r not in rows]
    excerpts = []
    for ref in refs:
        if ref not in rows:
            continue
        ex = excerpt_from_row(rows[ref])
        hard = [f for f in ex["flags"] if f in HARD]
        if hard:
            problems.append(f"refusing to pin {ref}: {', '.join(hard)}")
            continue
        excerpts.append(ex)
    doc = {"generated_by": "scripts/remedies_kb_pin.py", "dataset_file": dataset.name, "dataset_sha256": file_sha256(dataset),
           "excerpt_count": len(excerpts), "excerpts": excerpts}
    return doc, problems


def offline_problems(doc: dict) -> list[str]:
    problems: list[str] = []
    pinned = {e["chunk_id"]: e for e in doc.get("excerpts") or []}
    for ref in cited_refs():
        if ref not in pinned:
            problems.append(f"cited but not pinned: {ref}")
    cited = set(cited_refs())
    for ref, e in pinned.items():
        if ref not in cited:
            problems.append(f"pinned but not cited by any catalogue entry: {ref}")
        if text_hash(e.get("text") or "") != e.get("text_sha256"):
            problems.append(f"text hash mismatch (pinned text was edited): {ref}")
        hard = [f for f in exclusion_reasons(e.get("text") or "", source_file=e.get("source_file") or "",
                                             section_title=e.get("section_title") or "",
                                             document_title=e.get("source_title") or "") if f in HARD]
        if hard:
            problems.append(f"pinned text carries a HARD exclusion ({', '.join(hard)}): {ref}")
    if doc.get("excerpt_count") != len(pinned):
        problems.append("excerpt_count does not match the number of excerpts")
    return problems


def dataset_problems(doc: dict, dataset: Path) -> list[str]:
    pinned = {e["chunk_id"]: e for e in doc.get("excerpts") or []}
    rows = read_dataset(dataset, set(pinned))
    problems = []
    for ref, e in pinned.items():
        row = rows.get(ref)
        if row is None:
            problems.append(f"pinned chunk disappeared from the dataset: {ref}")
            continue
        if text_hash(row["text"]) != e["text_sha256"]:
            problems.append(f"pinned chunk changed in the dataset: {ref}")
        for key in _META:
            if row["metadata"].get(key) != e.get(key):
                problems.append(f"pinned chunk metadata changed ({key}): {ref}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    args = ap.parse_args(argv)

    if args.write:
        if not args.dataset.exists():
            print(f"dataset not found: {args.dataset}")
            return 1
        doc, problems = build(args.dataset)
        for p in problems:
            print("PROBLEM:", p)
        if problems:
            return 1
        EXCERPTS_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"pinned {doc['excerpt_count']} excerpts -> {EXCERPTS_PATH.relative_to(ROOT)}")
        return 0

    doc = json.loads(EXCERPTS_PATH.read_text(encoding="utf-8"))
    problems = offline_problems(doc)
    if args.dataset.exists():
        problems += dataset_problems(doc, args.dataset)
        where = "offline and dataset checks"
    else:
        where = "offline checks only (dataset not available)"
    for p in problems:
        print("PROBLEM:", p)
    print(f"{len(doc.get('excerpts') or [])} excerpts, {where}: {'FAIL' if problems else 'OK'}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
