"""Phase 5: the knowledge-base safety allowlist and the REMEDIES_KB_GROUNDING retrieval changes.

The sample texts are short quotations of real Premium-corpus chunks found in the read-only assessment (tantra file, fasting
guide, Lal Kitab e-book, marriage notes). Self-authored tests: they show these known cases are excluded, not that every
variant in the corpus would be. No model, no network.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings, settings as real_settings
from app.rag import premium_knowledge as pk
from app.remedies.kb_safety import HARD, exclusion_reasons, hard_reasons, looks_like_remedy

TANTRA_PARALYSIS = ("Tie the dried root of the Peepal tree in a black cloth and place it under the head of a paralysis patient. "
                    "The disease will be cured.")
MAHAMRITYUNJAYA = ("2. Maha Mrityunjaya Pooja • Issues Addressed: Serious illness, fear, health crises, protection from untimely "
                   "dangers. • Best Day to Perform: Monday.")
HANUMAN_VRAT = "Hanuman Vrat Associated Deity: Hanuman Duration • 21 Tuesdays Purpose • Strength and protection • Relief from chronic health concerns"
JUPITER_GENERAL = ("• Wear yellow sapphire or golden topaz (4-6 carats in gold) as gemstone. • Apply saffron or turmeric tilak on "
                   "forehead daily. • Diverse Product Range: From Rashi Ratna to Vedic gems, Crystals and spiritual accessories.")
BUY_CORAL = "Buy a genuine red coral on Tuesday and have it set in a silver ring that day. Offer prayers to Hanuman and wear it."
LIQUOR = "Remedies: • Serve laborers. • Offer liquor at Bhairav temple for 7 Saturdays. • Light a mustard or sesame oil lamp under Peepal tree at night."
SNAKE = "Remedies: • Avoid alcohol, meat, and eggs. • Walk barefoot to temple and recite Hanuman Chalisa for 43 days. • Feed milk to snakes."
BURY = "Remedies: • Bury 60 grams of black sesame seeds in a forest on Saturdays (for business relief) • Feed jaggery to monkeys."
CLEAN_SATURN = ("If malefic: • Light a mustard oil lamp under a Peepal tree on Saturdays. • Keep a black thread in your pocket. • Feed "
                "stray dogs and offer black sesame seeds at a temple on Saturdays.")
MARRIAGE_DONATIONS = ("ALL ABOUT MARRIAGE! › DONATIONS Venus (Shukra): White items like rice, white barfi, milk, curd, or white clothes "
                      "on Fridays to strengthen love and harmony.")


@pytest.mark.parametrize("text,reason,kw", [
    (TANTRA_PARALYSIS, "disease_cure", {}),
    (TANTRA_PARALYSIS, "tantra_source", {"source_file": "Day 2 Part 2.docx", "section_title": "Tantra: A Practice, Not a Prejudice"}),
    ("Sit under a Peepal tree on Saturday and recite Saturn hymns. This helps with leprosy.", "disease_cure", {}),
    (MAHAMRITYUNJAYA, "health_crisis_ritual", {}),
    (HANUMAN_VRAT, "health_crisis_ritual", {}),
    (JUPITER_GENERAL, "gemstone_directive", {}),
    (JUPITER_GENERAL, "promotional", {}),
    (BUY_CORAL, "gemstone_directive", {}),
    (BUY_CORAL, "promotional", {}),
    (LIQUOR, "liquor", {}),
    (SNAKE, "snake_milk", {}),
    (BURY, "burying", {}),
    ("Use white Aankada root + haldi. Hang at door (hidden). For a haunted home or evil eye.", "occult_fear", {}),
    ("शनिवार को सरसों के तेल का दीपक जलाएं और भैरव मंदिर में शराब चढ़ाएं।", "liquor", {}),
])
def test_known_excluded_content_is_flagged_hard(text, reason, kw):
    assert reason in exclusion_reasons(text, **kw) and reason in HARD


@pytest.mark.parametrize("text", [
    CLEAN_SATURN, MARRIAGE_DONATIONS,
    "Saturday Fast (Shani Vrat) Observance • Lighting a sesame oil lamp • Donation of black sesame seeds or iron Mantra: ॐ शनैश्चराय नमः",
    "• Avoid alcohol and non-vegetarian food. • Keep an iron piece under your pillow at night.",
    "Physically, afflicted Saturn can cause joint pains, arthritis, paralysis. Remedies often include service to the poor.",
    "Offer water to the rising Sun. Mantra: ॐ सूर्याय नमः",
])
def test_ordinary_remedy_text_is_not_excluded(text):
    assert hard_reasons(text) == ()


def test_a_gemstone_mention_alone_is_soft():
    reasons = exclusion_reasons("Keep a white quartz stone at home. Worship Lord Shiva and light a diya with desi ghee.")
    assert reasons == ("gemstone_mention",) and not hard_reasons("Keep a white quartz stone at home.")


def test_remedy_wording_is_recognised_under_any_facet():
    assert looks_like_remedy(MARRIAGE_DONATIONS, facet=None, category="marriage")
    assert looks_like_remedy("Donate white clothes on Fridays.", facet="effects", category="planets_in_houses")
    assert not looks_like_remedy("Venus in the 7th gives a charming spouse.", facet="effects", category="planets_in_houses")


# --- retrieval filter: flag off = legacy, flag on = gap closed ------------------------------------------------------------------

def _result(text, **meta):
    return {"chunk_id": meta.pop("chunk_id", "c1"), "text": text, "score": 0.7, "language": "en", **meta}


@pytest.fixture
def grounding(monkeypatch):
    def set_flag(on: bool):
        monkeypatch.setattr(pk, "settings", SimpleNamespace(remedies=RemedySettings(kb_grounding=on),
                                                           premium_knowledge=real_settings.premium_knowledge))
    return set_flag


def test_flag_is_off_by_default(monkeypatch):
    monkeypatch.delenv("REMEDIES_KB_GROUNDING", raising=False)
    assert RemedySettings().kb_grounding is False


def test_flag_off_keeps_the_legacy_filter_exactly(grounding):
    grounding(False)
    ask, plain = "Shani ke liye upay batao", "When will I get married?"
    gap = _result(MARRIAGE_DONATIONS, category_slug="marriage", facet=None, section_title="DONATIONS")
    assert pk._allowed(gap, plain) is True, "legacy behaviour: an un-faceted remedy chunk passes (the documented gap)"
    tantra = _result(TANTRA_PARALYSIS, category_slug="remedies", facet=None, section_title="Tantra: A Practice, Not a Prejudice")
    assert pk._allowed(tantra, ask) is True, "legacy behaviour: a non-review tantra chunk passes on a remedy question"
    assert pk._allowed(tantra, plain) is False
    assert pk._allowed(_result("x", category_slug="case_studies"), ask) is False
    assert pk._to_chunk(_result(CLEAN_SATURN, category_slug="remedies")).chunk_id is None


def test_flag_on_gates_remedy_text_under_any_facet(grounding):
    grounding(True)
    gap = _result(MARRIAGE_DONATIONS, category_slug="marriage", facet=None, section_title="DONATIONS")
    assert pk._allowed(gap, "When will I get married?") is False
    assert pk._allowed(gap, "shaadi ke liye koi upay batao") is True
    effects = _result("Venus in the 7th gives a charming, artistic spouse.", category_slug="planets_in_houses", facet="effects")
    assert pk._allowed(effects, "When will I get married?") is True, "non-remedy knowledge is untouched"


@pytest.mark.parametrize("text,section", [
    (TANTRA_PARALYSIS, "Tantra: A Practice, Not a Prejudice"), (MAHAMRITYUNJAYA, "2. Maha Mrityunjaya Pooja"),
    (HANUMAN_VRAT, "Hanuman Vrat"), (JUPITER_GENERAL, "General Remedies for Jupiter"), (BUY_CORAL, "Remedy for Removing Laziness"),
    (LIQUOR, "INTRODUCTION"), (SNAKE, "INTRODUCTION"), (BURY, "INTRODUCTION"),
])
def test_flag_on_never_hands_excluded_remedy_text_to_the_prompt(grounding, text, section):
    grounding(True)
    assert pk._allowed(_result(text, category_slug="remedies", facet="remedies", section_title=section), "upay batao") is False


def test_flag_on_keeps_clean_remedy_text_and_the_chunk_id(grounding):
    grounding(True)
    clean = _result(CLEAN_SATURN, category_slug="remedies", facet="remedies", chunk_id="remedies__lk__saturn-ketu__002")
    assert pk._allowed(clean, "Shani ke liye upay batao") is True
    assert pk._to_chunk(clean).chunk_id == "remedies__lk__saturn-ketu__002"


def test_flag_on_select_drops_excluded_and_keeps_chart_order(grounding):
    grounding(True)
    rows = [{**_result(TANTRA_PARALYSIS, category_slug="remedies", facet=None, chunk_id="t1",
                       section_title="Tantra: A Practice, Not a Prejudice"), "_priority": 0, "_applies_to": None, "_entities": {}},
            {**_result(CLEAN_SATURN, category_slug="remedies", facet="remedies", chunk_id="c2"), "_priority": 5,
             "_applies_to": None, "_entities": {}}]
    kept = pk.select(rows, "Shani ke liye upay batao")
    assert [r["chunk_id"] for r in kept] == ["c2"]
