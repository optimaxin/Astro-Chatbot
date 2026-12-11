"""M6.1: the provenance contract, chunk validation, and the package's isolation from the legacy RAG and the app."""

from __future__ import annotations

import ast
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.persona.knowledge.provenance import PROVENANCE_FIELDS, ProvenanceError, parse_provenance
from app.persona.knowledge.validation import ChunkRejected, build_chunk
from tests.persona_knowledge_helpers import make, meta, rec, with_namespace

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "app" / "persona" / "knowledge"
Q = "how do I handle this situation"


# ══ provenance ════════════════════════════════════════════════════════
def test_a_complete_provenance_record_parses():
    prov = parse_provenance(meta("love"))
    assert prov.persona == "love" and prov.source_id == "love-doc-1" and prov.corpus_version == "1.0.0"
    assert prov.reviewed_at.year == 2026


def test_extra_metadata_keys_are_ignored_but_the_six_fields_are_mandatory():
    assert set(PROVENANCE_FIELDS) == {"persona", "source_id", "licence", "reviewed_by", "reviewed_at", "corpus_version"}
    for name in PROVENANCE_FIELDS:
        data = meta("love")
        del data[name]
        with pytest.raises(ProvenanceError):
            parse_provenance(data)


@pytest.mark.parametrize("name,value", [
    ("persona", "Love"), ("persona", "l"), ("persona", 5),
    ("source_id", ""), ("source_id", "ab"), ("source_id", "has space"), ("source_id", "tbd"), ("source_id", 9),
    ("licence", ""), ("licence", "  "), ("licence", "unknown"), ("licence", "TBD"), ("licence", "N/A"),
    ("licence", "none"), ("licence", "unlicensed"), ("licence", "x"), ("licence", "a" * 81), ("licence", "bad\x00"),
    ("licence", "---"), ("licence", 3), ("licence", None),
    ("reviewed_by", ""), ("reviewed_by", "unknown"), ("reviewed_by", "pending"), ("reviewed_by", "x"),
    ("reviewed_by", "a" * 81), ("reviewed_by", ["Dr A"]),
    ("reviewed_at", ""), ("reviewed_at", "yesterday"), ("reviewed_at", "2026-13-40"), ("reviewed_at", 20260115),
    ("reviewed_at", datetime(2026, 1, 1)), ("reviewed_at", None),
    ("corpus_version", "1"), ("corpus_version", "1.0"), ("corpus_version", "v1.0.0"), ("corpus_version", "1.0.0-rc1"),
    ("corpus_version", "1.0.0\n"), ("corpus_version", 1.0),
])
def test_missing_placeholder_and_malformed_provenance_is_rejected(name, value):
    with pytest.raises(ProvenanceError):
        parse_provenance(meta("love", **{name: value}))


def test_a_review_date_in_the_future_is_rejected_and_a_past_or_utc_stamp_is_accepted():
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    with pytest.raises(ProvenanceError):
        parse_provenance(meta("love", reviewed_at=future))
    for ok in ("2026-01-15", "2026-01-15T10:30:00Z", "2026-01-15T10:30:00+05:30", "2026-01-15T10:30:00"):
        assert parse_provenance(meta("love", reviewed_at=ok)).reviewed_at.tzinfo is not None


@pytest.mark.parametrize("bad", [None, [], "text", 5])
def test_non_mapping_metadata_is_rejected(bad):
    with pytest.raises(ProvenanceError):
        parse_provenance(bad)  # type: ignore[arg-type]


def test_the_error_names_fields_not_values():
    with pytest.raises(ProvenanceError) as err:
        parse_provenance(meta("love", licence="SECRET-VALUE-tbd", reviewed_at="not-a-date"))
    assert "SECRET-VALUE" not in str(err.value) and "reviewed_at" in str(err.value)


def test_unicode_reviewer_names_and_licences_are_accepted():
    prov = parse_provenance(meta("love", reviewed_by="डॉ. अनिता शर्मा", licence="Proprietary (Tradeva) 2026"))
    assert prov.reviewed_by.startswith("डॉ")


# ══ chunk validation ══════════════════════════════════════════════════
def test_build_chunk_accepts_only_the_active_persona():
    chunk = build_chunk("c1", 0.7, meta("career"), "career", 4000)
    assert chunk.persona_id == "career" and chunk.text.startswith("A passage")
    with pytest.raises(ChunkRejected) as err:
        build_chunk("c1", 0.7, meta("career"), "love", 4000)
    assert err.value.reason == "persona_mismatch"


@pytest.mark.parametrize("over", [
    {"text": ""}, {"text": "   "}, {"text": None}, {"text": 5}, {"text": "x" * 4001}, {"text": "bad\x00text"},
    {"text": "bell\x07"},
])
def test_unusable_chunk_text_is_rejected(over):
    with pytest.raises(ChunkRejected) as err:
        build_chunk("c1", 0.7, meta("love", **over), "love", 4000)
    assert err.value.reason == "invalid_metadata"


def test_multiline_text_is_allowed():
    assert build_chunk("c1", 0.7, meta("love", text="line one\nline two\tindented"), "love", 4000).text.count("\n") == 1


@pytest.mark.parametrize("bad", [None, [], "x", 5])
def test_non_mapping_chunk_metadata_is_rejected(bad):
    with pytest.raises(ChunkRejected):
        build_chunk("c1", 0.7, bad, "love", 4000)


def test_a_missing_text_field_is_invalid_not_a_crash():
    data = meta("love")
    del data["text"]
    with pytest.raises(ChunkRejected):
        build_chunk("c1", 0.7, data, "love", 4000)


# ══ end to end through the retriever ══════════════════════════════════
@pytest.mark.parametrize("name", PROVENANCE_FIELDS)
def test_a_chunk_missing_any_provenance_field_is_never_returned(name):
    bad = rec("love", 1)
    del bad["metadata"][name]
    retriever, _, _ = make({"love-v1": [bad, rec("love", 2, 0.6)]}, honor_filter=False)
    result = retriever.retrieve(with_namespace("love"), Q)
    assert result.status == "ok" and [c.id for c in result.chunks] == ["love-2"] and result.rejected == 1


@pytest.mark.parametrize("over", [{"licence": "unknown"}, {"reviewed_by": "tbd"}, {"corpus_version": "latest"},
                                  {"reviewed_at": "someday"}, {"source_id": "x"}, {"text": ""}])
def test_a_chunk_with_malformed_metadata_is_never_returned(over):
    retriever, _, _ = make({"love-v1": [rec("love", 1, **over)]}, honor_filter=False)
    result = retriever.retrieve(with_namespace("love"), Q)
    assert result.failed and result.reason == "invalid_metadata" and result.chunks == () and result.rejected == 1


def test_a_chunk_with_no_metadata_at_all_is_rejected():
    for metadata in (None, {}, "x", []):
        retriever, _, _ = make(response={"matches": [{"id": "a", "score": 0.9, "metadata": metadata}]})
        assert retriever.retrieve(with_namespace("love"), Q).reason == "invalid_metadata"
    retriever, _, _ = make(response={"matches": [{"id": "a", "score": 0.9}]})
    assert retriever.retrieve(with_namespace("love"), Q).reason == "invalid_metadata"


def test_mixed_invalid_and_valid_chunks_return_only_the_valid_and_count_the_rest():
    corpus = {"love-v1": [rec("love", 1, 0.9), rec("career", 2, 0.8), rec("love", 3, 0.7, licence=""), rec("love", 4, 0.6)]}
    result = make(corpus, honor_filter=False)[0].retrieve(with_namespace("love"), Q)
    assert [c.id for c in result.chunks] == ["love-1", "love-4"] and result.rejected == 2


# ══ isolation from the legacy RAG and from the rest of the app ════════
FORBIDDEN = ("app.rag", "app.nodes", "app.graph", "app.memory", "app.api", "app.config", "pinecone", "upstash_redis")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
    return out


@pytest.mark.parametrize("path", sorted(PKG.glob("*.py")), ids=lambda p: p.name)
def test_the_package_imports_nothing_from_the_legacy_rag_the_graphs_settings_or_a_vector_client(path):
    offenders = [m for m in _imports(path) if m.startswith(FORBIDDEN)]
    assert offenders == []


def test_importing_the_package_does_not_load_the_legacy_retriever_or_a_vector_client():
    code = ("import sys, app.persona.knowledge; "
            "bad = [m for m in sys.modules if m.startswith(('app.rag', 'app.nodes', 'app.graph', 'app.memory', "
            "'app.api', 'app.config', 'pinecone'))]; print(bad); sys.exit(1 if bad else 0)")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_source_never_names_the_legacy_namespace_index_or_settings():
    text = "\n".join(p.read_text(encoding="utf-8") for p in PKG.glob("*.py"))
    for needle in ("settings.pinecone", "astrology-knowledge", "tredev-astro-knowledge", "retrieve_premium",
                   "_embed_query_cached", "pinecone_client"):
        assert needle not in text


# M6.4: the ONE module through which the persona graph reaches the knowledge package. Anything else importing it is a
# new trust boundary and must be argued for here.
WIRED = {"app/persona/retrieval_stage.py"}


def test_the_new_package_is_reached_only_through_the_retrieval_stage():
    """No route, node, legacy graph or setting imports it; the persona graph reaches it via `retrieval_stage` only."""
    offenders = []
    for path in (ROOT / "app").rglob("*.py"):
        if PKG in path.parents:
            continue
        if any(m.startswith("app.persona.knowledge") for m in _imports(path)):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert sorted(offenders) == sorted(WIRED)


def test_the_catalogue_still_declares_no_knowledge_namespace_for_any_new_persona():
    from app.persona.catalog import CATALOG
    for pid in ("love", "career", "health"):
        assert CATALOG.get(pid).knowledge_sources == () and CATALOG.get(pid).capabilities.uses_rag is False
    assert all(s.kind != "namespace" for s in CATALOG.get("astrology").knowledge_sources)
