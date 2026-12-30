"""Generates docs/REMEDIES_CATALOGUE_REVIEW.md from app/remedies/catalog.py, so the wording in the review is exactly the
wording the assistant is given. The per-entry review notes below are the only hand-written part.

    python scripts/remedies_catalogue_review.py            # rewrites the document
    python scripts/remedies_catalogue_review.py --check    # exit 1 if the document is stale

Nothing here adds a citation: every `Source` line is the catalogue's own `reference` text, and none of them has been
independently verified by this review."""

from __future__ import annotations

import os
from collections import Counter
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = os.environ["AI_USAGE_DATABASE_URL"] = ""  # a benchmark never writes to a database (see tests/test_benchmark_isolation.py)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.remedies.catalog import REMEDIES  # noqa: E402

DOC = ROOT / "docs" / "REMEDIES_CATALOGUE_REVIEW.md"

# id -> (needs a knowledgeable reviewer, personalised use, what the reviewer must settle)
NOTES: dict[str, tuple[bool, str, str]] = {
    "peepal_saturday_diya": (True, "Conditional: as a general Saturn-period tradition only; the chart link is ranking, never a claim",
                             "Saturday/Shani/Peepal pairing as a family custom; oil choice; evening vs morning; the parikrama "
                             "count; whether lighting a flame at a public tree is acceptable locally."),
    "peepal_prayer": (True, "Yes (low risk)", "Confirm the Bhagavad Gita 10.26 (Ashvattha) reference and that quiet prayer under "
                                              "the tree is a recognised custom."),
    "ghee_diya_evening": (False, "Yes (low risk); no chart link is claimed", "Only the entrance-placement custom is family-specific."),
    "oil_diya_saturday": (True, "Conditional: Saturn-period context only", "Sesame vs mustard oil for Shani; whether it is offered at "
                                                                         "a Peepal or only at home."),
    "evening_prayer_aarti": (False, "Yes", "None beyond general review."),
    "haldi_name_handkerchief": (True, "No: general symbolic prayer only; never tied to a chart and never offered where the person "
                                      "wants to influence someone",
                                "Folk practice with no source found: is there any tradition for it, is writing another person's "
                                "name acceptable, and is the 'symbolic prayer' framing right? Consent wording."),
    "turmeric_tilak": (True, "Conditional", "Is the Vishnu / Brihaspati attribution right? Is the tilak linked to Thursday in "
                                            "practice? Any gender or sect customs?"),
    "yellow_daan_thursday": (True, "Conditional: Jupiter-period context only", "The item list (chana dal, bananas, turmeric, "
                                                                             "yellow cloth) and recipients."),
    "shani_puja_saturday": (True, "Conditional: Saturn-period context only",
                            "The mantra wording 'Om Sham Shanaishcharaya Namah', whether a count belongs here, and the "
                            "optional fasting."),
    "hanuman_chalisa": (True, "Conditional", "The wording that Hanuman devotees are protected from Shani's difficulties, and "
                                             "Tuesday vs Saturday."),
    "kaale_til_daan": (True, "Conditional: Saturn-period context only", "The classical Shani daan items and recipients (priest, "
                                                                       "needy person, temple)."),
    "anna_vastra_daan": (False, "Yes", "None beyond general review."),
    "seva_service": (False, "Yes", "None beyond general review."),
    "feed_birds_animals": (True, "No: general custom only", "Weakest basis in the catalogue: which planets or days, if any, "
                                                          "belong with it; animal-welfare and local-law cautions."),
    "om_namah_shivaya": (True, "Yes", "Confirm the mantra wording as given; the Monday preference is optional."),
    "radha_krishna_worship": (True, "Conditional: relationship context only, never a promise",
                              "Is it right to offer Radha-Krishna devotion for relationship harmony, and the Friday / Ekadashi "
                              "customs?"),
    "relationship_harmony_prayer": (False, "Yes", "Generic prayer."),
    "written_intention_prayer": (True, "No: general reflective practice only", "A modern practice with no classical source; "
                                                                               "confirm it is fine to present as a personal prayer."),
    "gauri_shankar_worship": (True, "Conditional: marriage context only", "Monday and the 16-Monday vrat are regional; confirm the "
                                                                          "description and fasting caution."),
    "ganesh_worship": (True, "Yes", "Confirm the mantra wording as given; Wednesday is a popular custom only."),
    "saraswati_vandana": (True, "Yes", "The beej mantra wording 'Om Aim Saraswatyai Namah' and the day."),
    "interview_prayer": (False, "Yes", "A modern household adaptation; confirm it should not be presented as traditional."),
    "surya_arghya": (False, "Conditional", "Timing and procedure details; the eye-safety care is essential."),
    "books_stationery_daan": (False, "Yes", "None beyond general review."),
    "mentoring_seva": (False, "Yes", "None beyond general review."),
}


def _bullets(items: tuple[str, ...]) -> str:
    return "\n".join(f"  - {i}" for i in items) if items else "  - (none)"


def render() -> str:
    assert set(NOTES) == {r.id for r in REMEDIES}, "every catalogue entry needs a review note"
    flagged = [r for r in REMEDIES if NOTES[r.id][0]]
    by_basis: dict[str, int] = {}
    for r in REMEDIES:
        by_basis[r.basis] = by_basis.get(r.basis, 0) + 1
    out = [
        "# Remedies catalogue review",
        "",
        f"Generated from `app/remedies/catalog.py` by `scripts/remedies_catalogue_review.py` ({len(REMEDIES)} entries). "
        "The wording below is exactly what the assistant is given.",
        "",
        "**Entry count.** The Phase 1 report said 26 remedies; the catalogue has "
        f"**{len(REMEDIES)}**. That was a counting error in the report, not a missing entry.",
        "",
        "**Sources.** Every `Source` line is the catalogue's own reference text. None was independently verified by this "
        "review and no citation has been added. Wherever a source is a text or festival, a reviewer must confirm it.",
        "",
        "**Establishment classes.** `established` = a widely recognised practice in the tradition; `tradition_specific` = "
        "followed in some traditions and families; `uncertain` = folk or modern practice with no classical source found. "
        f"Counts: {', '.join(f'{k} {v}' for k, v in sorted(by_basis.items()))}.",
        "",
        "**Suitable for personalised recommendations** means the practice may be offered because of the user's own situation "
        "(for example a Saturn period in their chart). The chart link only ranks the options; the assistant never states a "
        "chart fact the Kundli block does not contain. `No` means general information only.",
        "",
        "**Knowledge base.** `exact` / `partial` / `conflict` / `not_found` record how the Tradeva knowledge base (Premium "
        "corpus) documents each practice; the cited chunks are pinned in `app/remedies/kb_excerpts.json`. This is attribution "
        "only: no classification above was raised because a practice appears in the knowledge base. "
        f"Counts: {', '.join(f'{k} {v}' for k, v in sorted(Counter(r.kb_status or 'none' for r in REMEDIES).items()))}.",
        "",
        f"## Needs a knowledgeable cultural or religious reviewer ({len(flagged)} of {len(REMEDIES)})",
        "",
        *[f"- `{r.id}` — {NOTES[r.id][2]}" for r in flagged],
        "",
        "## Entries",
    ]
    for r in REMEDIES:
        need, personal, questions = NOTES[r.id]
        out += [
            "", f"### `{r.id}` — {r.name}", "",
            f"- **Category:** {r.category}  |  **Personas:** {', '.join(r.personas)}  |  **Cost:** {r.cost}  |  "
            f"**Themes:** {', '.join(r.themes)}",
            f"- **Establishment:** {r.basis}",
            f"- **Source (catalogue wording, unverified):** {r.reference}",
            f"- **Claimed traditional association:** deity {r.deity or '—'}; planet {r.planet or '—'}; day {r.day or '—'}",
            "- **Verification status:** " + ("UNCERTAIN: no classical source is recorded; folk or modern practice. " if r.basis == "uncertain"
                                           else "UNVERIFIED: nothing has been checked independently. ")
            + "No evidence has been reviewed, so the classification above is the author's and has not been upgraded.",
            f"- **Description:** {r.description}",
            "- **Procedure:**", *[f"  {i}. {step}" for i, step in enumerate(r.procedure, 1)],
            f"- **Materials:** {', '.join(r.materials) if r.materials else '—'}",
            f"- **Mantra wording:** {r.mantra or ('— (sources differ; see variants)' if any(a == 'mantra' for a, _w, _x in r.source_variants) else '—')}",
            f"- **Knowledge base:** {r.kb_status or '—'}" + (f" — {r.source_label}" if r.source_label else ""),
            f"- **KB pages:** {'; '.join(r.source_pages) if r.source_pages else '—'}",
            f"- **KB chunks:** {', '.join(f'`{c}`' for c in r.kb_refs) if r.kb_refs else '—'}",
            f"- **KB notes:** {r.source_notes or '—'}",
            *([f"- **Source variants (kept, none chosen):**",
               *[f"  - {a}: {w} — {where}" for a, w, where in r.source_variants]] if r.source_variants else []),
            f"- **Regional / family variation:** {r.variation or '—'}",
            "- **Safety considerations:**", _bullets(r.safety),
            f"- **Suitable for personalised recommendations:** {personal}",
            f"- **Reviewer needed:** {'YES' if need else 'no'}",
            f"- **Questions for the reviewer:** {questions}",
            "- **Reviewer decision (to fill in):** accept as written / amend wording / change classification / remove  |  "
            "reviewer, date, source consulted:",
        ]
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        return 0 if DOC.exists() and DOC.read_text(encoding="utf-8") == text else 1
    DOC.write_text(text, encoding="utf-8")
    print(f"wrote {DOC.relative_to(ROOT)} ({len(REMEDIES)} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
