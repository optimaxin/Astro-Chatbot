"""Which Tradeva knowledge-base chunks document each catalogue practice, and how well.

The initial mapping is the read-only assessment of 2026-12-29 against the Premium corpus (`chunks.jsonl`, 8,967 chunks,
index `tredev-astro-knowledge` / `tradeva-astro-v1`). Every chunk id below is pinned, with its exact text and a hash, in
`app/remedies/kb_excerpts.json` (regenerate and verify with `scripts/remedies_kb_pin.py`).

Rules this file follows:
  * documentation only: a status never makes a practice offerable and never raises its `basis`;
  * `not_found` means the knowledge base was searched and has nothing for it; no reference is invented to fill the gap;
  * where sources disagree, every variant is kept as the source gives it (`source_variants`) and none is chosen;
  * notes are shown to the model, so they never repeat a wording that was withdrawn. Withdrawn for review in Phase 5,
    because no pinned source has them verbatim: the Shani mantra "Om Sham Shanaishcharaya Namah" and the Ganesh mantra
    "Om Gam Ganapataye Namah" (the sources' own wordings are kept as `variants`);
  * a chunk that documents a practice but also carries excluded content (a gemstone directive, a disease-cure ritual,
    product text) is not pinned; `source_notes` says so where it matters.
"""

from __future__ import annotations

from dataclasses import dataclass

LK = "remedies__revised_remedies_bootcamp_e_pdf_87e268__"          # Revised_Remedies Bootcamp E-Book.pdf (Lal Kitab)
LK_HI = "remedies__hindi_revised_remedies_e_boo_pdf_95b601__"      # its Hindi edition
FP = "remedies__fasting_pooja_remedies_pdf_766908__"               # Fasting & Pooja Remedies.pdf
MAR = "marriage__all_about_marriage_day_2_com_pdf_bcebef__"        # All About Marriage DAY 2 _com.pdf
S1 = "remedies__revised_session_1_remedies_b_pdf_3a2917__"         # Revised Session 1 REMEDIES BOOTCAMP Notes.pdf
KETU = "planets_in_houses__ketu_docx_c6e216__"                     # Ketu.docx
SAT = "planets_in_houses__saturn_docx_7c3d5d__"                    # Saturn.docx

_LK = "Lal Kitab material (remedies e-book; the e-book dates Lal Kitab to the early 20th century)"
_FP = "fasting and pooja guide"
_NOT_FOUND = "Not documented in the Tradeva knowledge base."


@dataclass(frozen=True)
class KbMapping:
    status: str
    refs: tuple[str, ...]
    label: str
    notes: str
    variants: tuple[tuple[str, str, str], ...] = ()


KB_MAP: dict[str, KbMapping] = {
    "peepal_saturday_diya": KbMapping(
        "exact", (LK + "mars-saturn_challenges__001", LK + "saturn-ketu_challenges__002", LK_HI + "mars-saturn_challenges__001"),
        _LK,
        "The Lal Kitab material gives a sesame or mustard oil lamp under a Peepal tree on Saturdays, but only for a malefic "
        "Mars-Saturn or Saturn-Ketu combination, not as a general practice. Ghee for this is not in the source. The Bhagavad "
        "Gita 10.26 reference in the catalogue is not in the knowledge base. Overlaps oil_diya_saturday (the same Saturday oil "
        "lamp, at a Peepal tree instead of a temple or home); the engine never offers both in one reply."),
    "peepal_prayer": KbMapping(
        "partial", (LK + "jupiter_house_4_remedies__001", LK + "jupiter_house_12_remedies__001", LK + "venus-saturn_challenges__001"),
        _LK,
        "The Lal Kitab material describes caring for a Peepal tree, worshipping it or offering it water (on Saturdays, or for "
        "43 days), each for a particular placement. Quiet prayer or meditation near the tree is not stated."),
    "ghee_diya_evening": KbMapping(
        "partial", (S1 + "remedies__001", FP + "venus_s8__001", FP + "mars_s14-1__001", LK + "sun-venus-saturn_remedies__001"),
        "Session 1 remedies notes, the fasting and pooja guide, and Lal Kitab material",
        "The sources mention lighting a diya daily at sunrise and sunset, a ghee lamp with evening Lakshmi worship on "
        "Fridays, and a desi-ghee diya with Shiva worship for one combination. Placing it at the entrance is not stated."),
    "oil_diya_saturday": KbMapping(
        "exact", (FP + "saturn_s9__001", FP + "saturn_s15__001", LK + "saturn-ketu_challenges__001", LK + "saturn-rahu_challenges__001"),
        f"{_FP} and {_LK}",
        "The fasting and pooja guide lists lighting a sesame oil lamp in the Shani vrat; the Lal Kitab material has a sesame oil "
        "lamp in a temple on Saturdays and mustard oil offered to Shani Dev. The time of day is not stated. The guide gives the "
        "Shani vrat as 19 or 23 Saturdays while its general rule is 11, 16, 21 or 43 observances; the catalogue states no "
        "duration. Overlaps peepal_saturday_diya."),
    "evening_prayer_aarti": KbMapping(
        "partial", (S1 + "remedies__001", FP + "mars_s14-1__001"),
        "Session 1 remedies notes and the fasting and pooja guide",
        "Only a daily diya at sunrise and sunset and evening Lakshmi worship are documented. The word aarti does not occur "
        "in the English knowledge base outside excluded material."),
    "haldi_name_handkerchief": KbMapping(
        "not_found", (), "",
        _NOT_FOUND + " Searched in English and Hindi: no turmeric name-writing or handkerchief offering appears."),
    "turmeric_tilak": KbMapping(
        "exact", (KETU + "ketu_house_2_remedies__001", KETU + "ketu_house_3_remedies__001"),
        "planet-by-house remedy notes (Ketu)",
        "The notes give a saffron or turmeric tilak on the forehead daily, for Ketu in the 2nd house; the 3rd-house entry "
        "gives saffron only. Thursday and the Vishnu/Brihaspati link are not stated for the tilak. Jupiter.docx also lists a "
        "turmeric tilak, but that chunk also carries a gemstone directive and product text, so it is not pinned."),
    "yellow_daan_thursday": KbMapping(
        "exact", (FP + "jupiter_s7__001", FP + "jupiter_s13__001", LK + "remedies__003"),
        f"{_FP} and {_LK}",
        "The fasting and pooja guide lists donating yellow food items in the Thursday Guru vrat (Brihaspati or Vishnu); the Lal "
        "Kitab material lists turmeric, yellow sweets and books as Jupiter donations."),
    "shani_puja_saturday": KbMapping(
        "conflict", (FP + "saturn_s19__001", FP + "saturn_s9__001", FP + "saturn_s15__001", LK + "sun-mercury-saturn_remedies__001"),
        f"{_FP} and {_LK}",
        "The practice is documented: the fasting and pooja guide lists Shani pooja on Saturday. The mantra wording differs "
        "between sources and none is chosen here.",
        (("mantra", "Om Sham Shanicharaya Namah", "Lal Kitab e-book p.48"),
         ("mantra", "ॐ शनैश्चराय नमः", "fasting and pooja guide pp.5-6, 10-11"))),
    "hanuman_chalisa": KbMapping(
        "partial", (FP + "s18-14__001", LK + "sun-mars-saturn_remedies__001", LK + "rahu-ketu_challenges__001"),
        f"{_FP} and {_LK}",
        "The fasting and pooja guide lists Hanuman pooja on Tuesday or Saturday for Saturn affliction; the Lal Kitab material "
        "has the Chalisa daily for particular combinations. Tulsidas's authorship is not stated in the knowledge base. The "
        "Hanuman Vrat's claim of relief from chronic health concerns is excluded and not pinned."),
    "kaale_til_daan": KbMapping(
        "exact", (LK + "remedies__003", FP + "saturn_s9__001", MAR + "s100__001", LK + "saturn-ketu_challenges__002"),
        f"{_LK}, the {_FP} and marriage course notes",
        "The Lal Kitab material lists black sesame seeds (with mustard oil and footwear) as Saturn donations; the guide lists "
        "black sesame or iron in the Shani vrat. The sources frame this as Lal Kitab and vrat practice, not as a classical text."),
    "anna_vastra_daan": KbMapping(
        "partial", (LK + "moon-rahu_challenges__001", LK + "saturn-ketu_challenges__001", LK + "mars_house_6_remedies__001"),
        _LK,
        "Only planet-specific donations appear (white clothes, blankets on Saturdays, savoury food to the needy); a general "
        "food-and-clothing daan is not stated."),
    "seva_service": KbMapping(
        "exact", (LK + "saturn_remedies__002", LK + "significations__001"),
        _LK,
        "The Lal Kitab material describes service to the poor and to marginalised people as a remedy; the catalogue keeps it "
        "free of any planetary link."),
    "feed_birds_animals": KbMapping(
        "exact", (LK + "saturn_remedies__002", LK + "saturn-ketu_challenges__001", LK + "rahu-ketu_challenges__001"),
        _LK,
        "The Lal Kitab material gives feeding crows, stray dogs and grains to birds, linked to Saturn, Rahu or Ketu. The "
        "catalogue presents it as compassion and does not state a planet."),
    "om_namah_shivaya": KbMapping(
        "exact", (FP + "s4__001", FP + "mars_s12-5__001", LK + "sun-moon-rahu_remedies__001"),
        f"{_FP} and {_LK}",
        "Both sources give the mantra, written 'ॐ नमः शिवाय' in the guide and 'Om Namah Shivaya' in the e-book; the guide links it to "
        "the Monday fast."),
    "radha_krishna_worship": KbMapping(
        "not_found", (), "",
        _NOT_FOUND + " 'Radha' occurs only as part of the Anuradha nakshatra; Krishna appears as a Pisces deity and in a "
        "progeny vrat, not as Radha-Krishna worship for relationships."),
    "relationship_harmony_prayer": KbMapping(
        "partial", (FP + "mars_s14-1__001", MAR + "s93__001", MAR + "s94__001"),
        f"the {_FP} and marriage course notes",
        "The guide lists a Friday Lakshmi vrat and a Monday Shiva vrat for harmony between spouses; the marriage notes give a "
        "Vishnu-Lakshmi mantra. A general prayer for goodwill is not stated."),
    "written_intention_prayer": KbMapping(
        "not_found", (), "",
        _NOT_FOUND + " Sankalpa (intention) appears only as the start of a fast, not as a written intention offered in prayer."),
    "gauri_shankar_worship": KbMapping(
        "conflict", (FP + "mars_s12-5__001", FP + "mars_s14-1__001", FP + "mars_s12__001", FP + "mars_s14__001", MAR + "s102__001"),
        f"the {_FP} and marriage course notes",
        "The sources split this into two practices on different days and do not describe a combined Gauri-Shankar worship. "
        "'Gauri Shankar' appears only as a Rudraksha bead, which is a purchasable product, not a practice. No day is chosen here.",
        (("day", "Monday: Shiva (Solah Somvar vrat; Monday Shiva vrat for marital harmony)", "fasting and pooja guide pp.8-10"),
         ("day", "Tuesdays of Shravana: Parvati (Mangal Gauri vrat, for marital happiness)", "fasting and pooja guide pp.7, 9"),
         ("form", "Gauri Shankar Rudraksha (a bead, not a worship practice)", "marriage course notes p.60"))),
    "ganesh_worship": KbMapping(
        "conflict", (FP + "s18-6__001", FP + "mercury_s6__001", LK + "mercury-ketu_challenges__001", LK + "moon-mercury-jupiter_remedies__001"),
        f"the {_FP} and {_LK}",
        "The guide lists Ganesh pooja on Wednesday before new ventures, exams and important decisions. The mantra wording "
        "differs between sources and none is chosen here.",
        (("mantra", "Om Gan Ganapataye Namah", "Lal Kitab e-book pp.45, 49"),
         ("mantra", "ॐ गणपतये नमः", "fasting and pooja guide pp.4-5"))),
    "saraswati_vandana": KbMapping(
        "partial", (FP + "s18-11__001", LK + "mercury-venus_challenges__001"),
        f"the {_FP} and {_LK}",
        "The guide lists Saraswati pooja on Thursday for study problems; the e-book gives 'Om Aim Saraswatyai Namah', the same "
        "wording as the catalogue. Vasant Panchami is not in the knowledge base."),
    "interview_prayer": KbMapping(
        "not_found", (), "",
        _NOT_FOUND + " The nearest entry is Ganesh pooja before exams or new ventures (see ganesh_worship)."),
    "surya_arghya": KbMapping(
        "exact", (FP + "sun_s16__001", LK + "sun-moon-mars_remedies__001"),
        f"the {_FP} and {_LK}",
        "The guide lists offering water to the rising Sun in the Sunday Surya vrat; the e-book adds a copper vessel."),
    "books_stationery_daan": KbMapping(
        "exact", (LK + "moon-mercury-jupiter_remedies__001", LK + "remedies__003", SAT + "jupiter_positive_effects__001"),
        _LK + " and Saturn-period notes",
        "The e-book gives donating books and stationery to students on Wednesdays, for one combination, and lists books as a "
        "Jupiter donation; the Saturn notes add charitable giving to educational causes."),
    "mentoring_seva": KbMapping(
        "partial", (SAT + "jupiter_positive_effects__001",),
        "Saturn-period notes",
        "The notes list teaching others what you know as a way to strengthen Jupiter. They attribute this to 'classical "
        "texts' without naming one, so it is not presented as classical here. Jupiter.docx says the same, but that chunk also "
        "carries a gemstone directive and product text, so it is not pinned."),
}

__all__ = ["KB_MAP", "KbMapping"]
