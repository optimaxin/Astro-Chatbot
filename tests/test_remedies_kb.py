"""Phase 5: pinned knowledge-base excerpts, catalogue source metadata and source attribution in the prompt.

Self-authored checks of the mapping and its plumbing. They show the pins are intact and the wording rules are applied; they
do not show that any tradition, mantra or day is correct (that needs the cultural/religious reviewer). No model, no network.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.remedies.catalog import BY_ID, REMEDIES
from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.kb import EXCERPTS_PATH, attribution, load_excerpts, pages_for, text_hash
from app.remedies.kb_map import KB_MAP
from app.remedies.kb_safety import HARD, hard_reasons
from app.remedies.prompt import render_remedy_block, source_line
from scripts import remedies_kb_pin as pin

DOC = json.loads(EXCERPTS_PATH.read_text(encoding="utf-8"))
DATASET = pin.DEFAULT_DATASET

# The `basis` every entry had before Phase 5. The knowledge base must never raise one.
BASIS_BEFORE = {
    "peepal_saturday_diya": "tradition_specific", "peepal_prayer": "tradition_specific", "ghee_diya_evening": "tradition_specific",
    "oil_diya_saturday": "tradition_specific", "evening_prayer_aarti": "established", "haldi_name_handkerchief": "uncertain",
    "turmeric_tilak": "tradition_specific", "yellow_daan_thursday": "established", "shani_puja_saturday": "established",
    "hanuman_chalisa": "tradition_specific", "kaale_til_daan": "established", "anna_vastra_daan": "established",
    "seva_service": "established", "feed_birds_animals": "tradition_specific", "om_namah_shivaya": "established",
    "radha_krishna_worship": "tradition_specific", "relationship_harmony_prayer": "established",
    "written_intention_prayer": "uncertain", "gauri_shankar_worship": "tradition_specific", "ganesh_worship": "established",
    "saraswati_vandana": "established", "interview_prayer": "tradition_specific", "surya_arghya": "established",
    "books_stationery_daan": "established", "mentoring_seva": "established",
}
EXPECTED_STATUS = {
    "exact": {"peepal_saturday_diya", "oil_diya_saturday", "turmeric_tilak", "yellow_daan_thursday", "kaale_til_daan",
              "seva_service", "feed_birds_animals", "om_namah_shivaya", "surya_arghya", "books_stationery_daan"},
    "partial": {"peepal_prayer", "ghee_diya_evening", "evening_prayer_aarti", "hanuman_chalisa", "anna_vastra_daan",
                "relationship_harmony_prayer", "saraswati_vandana", "mentoring_seva"},
    "conflict": {"shani_puja_saturday", "gauri_shankar_worship", "ganesh_worship"},
    "not_found": {"haldi_name_handkerchief", "radha_krishna_worship", "written_intention_prayer", "interview_prayer"},
}


def pick(persona, message, **kw):
    return select_remedies(RemedyRequest(persona=persona, message=message, **kw))


# --- pins and hashes ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("excerpt", DOC["excerpts"], ids=lambda e: e["chunk_id"][-48:])
def test_every_pinned_excerpt_hash_matches_its_exact_text(excerpt):
    assert excerpt["text"] and text_hash(excerpt["text"]) == excerpt["text_sha256"]
    assert excerpt["source_file"] and excerpt["source_title"] and excerpt["source_sha256"]
    assert not [f for f in excerpt["flags"] if f in HARD], "a pinned excerpt never carries a HARD exclusion"


def test_pins_and_catalogue_references_match_exactly():
    assert pin.offline_problems(DOC) == []
    assert DOC["excerpt_count"] == len(DOC["excerpts"]) == len(pin.cited_refs()) == 46


@pytest.mark.skipif(not DATASET.exists(), reason=f"Premium dataset not available at {DATASET}; offline checks still ran")
def test_every_pinned_chunk_still_exists_unchanged_in_the_dataset():
    assert pin.dataset_problems(DOC, DATASET) == []


def test_a_missing_or_edited_pin_is_detected():
    doc = json.loads(json.dumps(DOC))
    removed = doc["excerpts"].pop(0)
    doc["excerpt_count"] -= 1
    assert any(removed["chunk_id"] in p and "not pinned" in p for p in pin.offline_problems(doc))
    doc = json.loads(json.dumps(DOC))
    doc["excerpts"][0]["text"] += " (edited)"
    assert any("hash mismatch" in p for p in pin.offline_problems(doc))
    doc = json.loads(json.dumps(DOC))
    doc["excerpts"].append({**doc["excerpts"][0], "chunk_id": "remedies__invented__chunk__001"})
    doc["excerpt_count"] += 1
    assert any("not cited" in p for p in pin.offline_problems(doc))


def test_a_chunk_that_disappears_or_changes_in_the_dataset_is_detected(tmp_path: Path):
    first, second = DOC["excerpts"][0], DOC["excerpts"][1]
    rows = [{"chunk_id": first["chunk_id"], "text": first["text"] + " changed",
             "metadata": {k: first[k] for k in ("source_file", "page_start", "page_end", "language")}}]
    fake = tmp_path / "chunks.jsonl"
    fake.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    problems = pin.dataset_problems({"excerpts": [first, second]}, fake)
    assert any("changed in the dataset" in p and first["chunk_id"] in p for p in problems)
    assert any("disappeared" in p and second["chunk_id"] in p for p in problems)


def test_the_generator_refuses_to_pin_excluded_text(tmp_path: Path, monkeypatch):
    bad = {"chunk_id": "remedies__x__tantra__001",
           "text": "Tie the dried root of the Peepal tree in a black cloth under the head of a paralysis patient. The disease will be cured.",
           "metadata": {"source_file": "Day 2 Part 2.docx", "page_start": 41, "page_end": 41, "language": "en",
                        "document_title": "A COMPENDIAM OF REMEDIES", "section_title": "Tantra: A Practice, Not a Prejudice"}}
    fake = tmp_path / "chunks.jsonl"
    fake.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    monkeypatch.setattr(pin, "cited_refs", lambda: [bad["chunk_id"]])
    doc, problems = pin.build(fake)
    assert doc["excerpts"] == [] and any("refusing to pin" in p and "tantra_source" in p for p in problems)


# --- catalogue mapping ------------------------------------------------------------------------------------------------------

def test_every_entry_has_the_expected_kb_status():
    got = {s: {r.id for r in REMEDIES if r.kb_status == s} for s in EXPECTED_STATUS}
    assert got == EXPECTED_STATUS and set(KB_MAP) == set(BY_ID)


def test_status_rules_hold():
    for r in REMEDIES:
        if r.kb_status == "not_found":
            assert not r.kb_refs and not r.source_pages and r.source_notes.startswith("Not documented")
        else:
            assert r.kb_refs and r.source_label and r.source_notes and r.source_pages
        assert (r.kb_status == "conflict") == bool(r.source_variants), r.id


def test_the_knowledge_base_never_raised_a_classification():
    assert {r.id: r.basis for r in REMEDIES} == BASIS_BEFORE


def test_review_flags_are_preserved():
    from scripts.remedies_catalogue_review import NOTES

    for rid in ("haldi_name_handkerchief", "peepal_saturday_diya", "peepal_prayer", "shani_puja_saturday", "hanuman_chalisa",
                "kaale_til_daan", "gauri_shankar_worship", "feed_birds_animals", "om_namah_shivaya", "ganesh_worship",
                "saraswati_vandana"):
        assert NOTES[rid][0] is True, f"{rid} must stay flagged for a reviewer"


def test_source_pages_come_from_the_pins():
    for r in REMEDIES:
        assert r.source_pages == pages_for(r.kb_refs)
    assert BY_ID["oil_diya_saturday"].source_pages == ("Fasting & Pooja Remedies.pdf pp.5-6, 10-11",
                                                         "Revised_Remedies Bootcamp E-Book.pdf p.44")


def test_no_entry_calls_the_lal_kitab_material_classical():
    for r in REMEDIES:
        if "Lal Kitab" in r.source_label:
            assert "classical" not in r.source_label.lower()
    assert "not as a classical text" in BY_ID["kaale_til_daan"].source_notes


# --- conflicts kept, none chosen ----------------------------------------------------------------------------------------------

def test_mantra_variants_are_kept_and_no_wording_is_chosen():
    for rid, expected in (("shani_puja_saturday", {"Om Sham Shanicharaya Namah", "ॐ शनैश्चराय नमः"}),
                          ("ganesh_worship", {"Om Gan Ganapataye Namah", "ॐ गणपतये नमः"})):
        r = BY_ID[rid]
        assert r.mantra is None
        assert {w for a, w, _ in r.source_variants if a == "mantra"} == expected
        excerpts = load_excerpts()
        for wording in expected:
            assert any(wording in excerpts[ref].text for ref in r.kb_refs), f"{wording!r} not in the pinned text"
    assert BY_ID["saraswati_vandana"].mantra == "Om Aim Saraswatyai Namah"
    assert any("Om Aim Saraswatyai Namah" in load_excerpts()[ref].text for ref in BY_ID["saraswati_vandana"].kb_refs)


def test_gauri_shankar_weekday_conflict_is_shown_and_no_day_is_stated():
    r = BY_ID["gauri_shankar_worship"]
    days = [w for a, w, _ in r.source_variants if a == "day"]
    assert any(w.startswith("Monday") for w in days) and any(w.startswith("Tuesdays") for w in days)
    block = render_remedy_block(pick("love", "Gauri Shankar puja batao shaadi ke liye"))
    assert "Sources differ on the day" in block and "do not choose one" in block
    assert not re.search(r"^\s+day: ", block, re.M), "no plain day line for a practice whose day is in conflict"
    assert "On a Monday" not in block and "often on Monday" not in block


def test_shani_mantra_variants_reach_the_prompt_without_a_chosen_form():
    block = render_remedy_block(pick("astrology", "Shani dev ki puja kaise karun?"))
    assert "Sources differ on the mantra" in block and "Om Sham Shanicharaya Namah" in block and "ॐ शनैश्चराय नमः" in block
    assert "Shanaishcharaya" not in block and "widely published form" not in block
    assert "Gam Ganapataye" not in render_remedy_block(pick("career", "Ganesh puja batao interview se pehle"))


def test_vrat_durations_and_the_peepal_overlap_are_recorded_not_merged():
    assert "19 or 23 Saturdays" in BY_ID["oil_diya_saturday"].source_notes
    assert "Overlaps" in BY_ID["oil_diya_saturday"].source_notes and "Overlaps" in BY_ID["peepal_saturday_diya"].source_notes
    s = pick("astrology", "Shanivaar ko diya jalane ka upay batao, peepal wala bhi")
    assert not {"peepal_saturday_diya", "oil_diya_saturday"} <= {r.id for r in s.remedies}


# --- attribution ------------------------------------------------------------------------------------------------------------

def test_source_lines_use_source_specific_wording():
    assert source_line(BY_ID["peepal_saturday_diya"]).startswith("Source: the Lal Kitab material")
    assert "fasting and pooja guide" in source_line(BY_ID["oil_diya_saturday"])
    assert "mentions something close" in source_line(BY_ID["hanuman_chalisa"])
    assert "not documented in the Tradeva knowledge base" in source_line(BY_ID["radha_krishna_worship"])
    block = render_remedy_block(pick("astrology", "Peepal diya upay batao"))
    assert "Never call a practice classical" in block and "The Lal Kitab material describes" in block


def test_attribution_carries_chunk_ids_pages_and_hashes_but_no_text():
    a = attribution(BY_ID["kaale_til_daan"])
    assert a["kb_status"] == "exact" and len(a["chunks"]) == 4
    assert all(c["chunk_id"] and c["source_file"] and c["text_sha256"] for c in a["chunks"])
    assert "text" not in {k for c in a["chunks"] for k in c}
    dumped = json.dumps(a, ensure_ascii=False)
    assert not any(e.text[:80] in dumped for e in load_excerpts().values())


def test_raw_excerpt_text_never_reaches_a_prompt_block():
    texts = [e.text for e in load_excerpts().values()]
    messages = ["Shani ke liye upay batao", "Peepal diya upay batao", "Gauri Shankar puja batao", "Ganesh puja interview ke liye",
                "Saraswati mantra padhai ke liye", "kaale til daan kaise karun", "Hanuman Chalisa kab padhun"]
    for persona in ("astrology", "love", "career"):
        for message in messages:
            block = render_remedy_block(pick(persona, message))
            for text in texts:
                body = " ".join(text.split())
                for start in range(0, max(1, len(body) - 60), 60):
                    window = body[start:start + 60]
                    if len(window) == 60:
                        assert window not in " ".join(block.split()), f"excerpt text leaked into the {persona} prompt"


# --- not-found entries: explicit request only ---------------------------------------------------------------------------------

def test_not_found_practices_are_never_volunteered():
    for message in ("Meri life mein itni pareshaani kyun hai, rishta bhi toot gaya", "Bahut mushkil waqt chal raha hai shaadi mein",
                    "Mera career aur rishta dono stuck hain, kab theek hoga?"):
        s = pick("astrology", message)
        assert s.mode in ("contextual", "none")
        assert not {r.id for r in s.remedies} & EXPECTED_STATUS["not_found"]


def test_not_found_practices_stay_available_on_an_explicit_request():
    assert "radha_krishna_worship" in {r.id for r in pick("love", "Radha Krishna puja batao").remedies}
    assert "interview_prayer" in {r.id for r in pick("career", "interview se pehle prayer batao").remedies}
    assert "haldi_name_handkerchief" not in {r.id for r in pick("love", "relationship ke liye upay batao").remedies}


def test_decline_still_wins_over_an_explicit_request():
    s = pick("love", "Radha Krishna puja mat batao, sirf practical advice chahiye")
    assert s.mode == "none" and s.suppressed == "declined"


def test_hard_reasons_helper_matches_the_generator():
    assert hard_reasons("Light a sesame oil lamp under a Peepal tree on Saturdays.") == ()
