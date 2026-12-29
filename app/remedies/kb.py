"""Pinned knowledge-base excerpts: the evidence behind each catalogue practice's source metadata.

`kb_excerpts.json` holds the exact text of every chunk `kb_map.KB_MAP` cites, copied from the Premium corpus's
`chunks.jsonl` by `scripts/remedies_kb_pin.py`, with a SHA-256 of each text. It is documentation: nothing in the engine
ever puts excerpt text into a prompt. The catalogue reads it only to derive `source_pages`.

Loading never raises. A missing or unreadable file gives no excerpts (the catalogue then has no page references), and the
verification tests fail loudly instead.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.remedies.kb_map import KB_MAP
from app.remedies.schema import KB_STATUSES, Remedy

EXCERPTS_PATH = Path(__file__).with_name("kb_excerpts.json")


@dataclass(frozen=True)
class Excerpt:
    chunk_id: str
    source_title: str
    source_file: str
    page_start: int | None
    page_end: int | None
    section_title: str
    category: str
    language: str
    needs_review: bool
    flags: tuple[str, ...]
    text: str
    text_sha256: str
    source_sha256: str


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _excerpt(raw: Mapping[str, Any]) -> Excerpt:
    return Excerpt(chunk_id=str(raw["chunk_id"]), source_title=str(raw.get("source_title") or ""),
                   source_file=str(raw.get("source_file") or ""), page_start=raw.get("page_start"),
                   page_end=raw.get("page_end"), section_title=str(raw.get("section_title") or ""),
                   category=str(raw.get("category") or ""), language=str(raw.get("language") or ""),
                   needs_review=bool(raw.get("needs_review")), flags=tuple(raw.get("flags") or ()),
                   text=str(raw.get("text") or ""), text_sha256=str(raw.get("text_sha256") or ""),
                   source_sha256=str(raw.get("source_sha256") or ""))


@lru_cache(maxsize=4)
def load_excerpts(path: str | None = None) -> dict[str, Excerpt]:
    target = Path(path) if path else EXCERPTS_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return {e.chunk_id: e for e in (_excerpt(raw) for raw in data.get("excerpts") or [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _ranges(pages: Iterable[tuple[int, int]]) -> str:
    spans = sorted(set(pages))
    text = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)
    return ("p." if len(spans) == 1 and spans[0][0] == spans[0][1] else "pp.") + text


def pages_for(refs: Iterable[str], excerpts: Mapping[str, Excerpt] | None = None) -> tuple[str, ...]:
    """'<source file> pp.a-b, c' per source document, in first-cited order, from the pinned excerpts only."""
    excerpts = load_excerpts() if excerpts is None else excerpts
    by_file: dict[str, list[tuple[int, int]]] = {}
    for ref in refs:
        e = excerpts.get(ref)
        if e is None or e.page_start is None:
            continue
        by_file.setdefault(e.source_file, []).append((int(e.page_start), int(e.page_end or e.page_start)))
    return tuple(f"{name} {_ranges(pages)}" for name, pages in by_file.items())


def apply_kb(remedies: Iterable[Remedy]) -> tuple[Remedy, ...]:
    """The catalogue with its knowledge-base metadata filled in. Never changes what a practice is, who may get it or its
    `basis`; an entry without a mapping is returned unchanged."""
    out = []
    for r in remedies:
        m = KB_MAP.get(r.id)
        if m is None or m.status not in KB_STATUSES:
            out.append(r)
            continue
        out.append(dataclasses.replace(r, kb_status=m.status, kb_refs=tuple(m.refs), source_label=m.label,
                                       source_pages=pages_for(m.refs), source_notes=m.notes,
                                       source_variants=tuple(m.variants)))
    return tuple(out)


def attribution(remedy: Remedy) -> dict[str, Any]:
    """Source attribution for one practice, from metadata only (no excerpt text): for API metadata, logs and review."""
    excerpts = load_excerpts()
    return {
        "remedy_id": remedy.id, "kb_status": remedy.kb_status, "source_label": remedy.source_label,
        "source_pages": list(remedy.source_pages), "source_notes": remedy.source_notes,
        "variants": [{"aspect": a, "wording": w, "where": where} for a, w, where in remedy.source_variants],
        "chunks": [{"chunk_id": ref, "source_title": excerpts[ref].source_title, "source_file": excerpts[ref].source_file,
                    "page_start": excerpts[ref].page_start, "page_end": excerpts[ref].page_end,
                    "text_sha256": excerpts[ref].text_sha256}
                   for ref in remedy.kb_refs if ref in excerpts],
    }


_DOCUMENTED_NOTE = ("Shows where this practice is described in Tradeva's reference material. It does not show that the "
                   "practice works, and no result is guaranteed.")
_NOT_DOCUMENTED_NOTE = ("This practice is not documented in Tradeva's reference material; it is offered only as a general "
                        "devotional practice.")


def _pages(e: Excerpt) -> str | None:
    if e.page_start is None:
        return None
    end = e.page_end if e.page_end is not None else e.page_start
    return str(e.page_start) if end == e.page_start else f"{e.page_start}-{end}"


def public_sources(remedy_ids: Iterable[str], final_text: str) -> list[dict[str, Any]] | None:
    """Source metadata for the API, for the practices this turn was allowed to offer AND that the final reply actually
    mentions. None when there are none, so a reply without a remedy carries no remedy metadata at all.

    Public fields only: no excerpt text, hashes, file paths, review flags or internal notes. Pages come from the pinned
    excerpts and are null when the source has none; nothing is filled in."""
    import re

    from app.remedies.catalog import BY_ID

    excerpts = load_excerpts()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rid in remedy_ids or ():
        remedy = BY_ID.get(rid)
        if remedy is None or rid in seen or not final_text or not re.search(remedy.signature, final_text, re.I):
            continue
        seen.add(rid)
        documented = [{"title": excerpts[ref].source_title, "file": excerpts[ref].source_file, "pages": _pages(excerpts[ref]),
                       "chunk_id": ref} for ref in remedy.kb_refs if ref in excerpts]
        out.append({
            "remedy_id": rid, "name": remedy.name, "kb_status": remedy.kb_status or "not_found",
            "source_label": remedy.source_label or None, "documented_in": documented,
            "variants": [{"aspect": a, "wording": w, "where": where} for a, w, where in remedy.source_variants],
            "note": _NOT_DOCUMENTED_NOTE if remedy.kb_status in (None, "not_found") or not documented else _DOCUMENTED_NOTE,
        })
    return out or None


__all__ = ["EXCERPTS_PATH", "Excerpt", "text_hash", "load_excerpts", "pages_for", "apply_kb", "attribution", "public_sources"]
