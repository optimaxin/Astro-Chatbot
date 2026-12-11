"""Human-evaluation package for the Quality Checker / Humanizer comparison (2026-11-20).

    python -m scripts.qc_human_eval prepare [--raters 5] [--sheet B-sheet.csv B-key.json]
    python -m scripts.qc_human_eval score   --key KEY.json  RATER1.csv RATER2.csv ...

`prepare` leaves the ORIGINAL blinded sheet and its unblinding key exactly as they are (they are copied
byte for byte into the package folder together with their SHA-256) and writes, for each rater, a rating
sheet over the SAME pairs with the six dimensions of docs/human-eval/qc-humanizer-2026-11-20/INSTRUCTIONS.md.
Each rater gets their own row order; the version order inside a pair is never changed, so one key unblinds
every sheet. Raters see the question and two versions, never the configuration, the checker or the key.

`score` reads the filled sheets, keeps every individual rating (ratings.json), and reports the mean per
dimension for the original vs the alternative, the preference split, the meaning verdicts and the
agreement between raters. With no filled sheet it says so and reports nothing: no score is invented.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import shutil
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "logs" / "replay"
PACKAGE = ROOT / "docs" / "human-eval" / "qc-humanizer-2026-11-20"
SCALE = ("naturalness", "hinglish_quality", "hindi_grammar", "conciseness", "factual_consistency",
        # Added 2026-12-01 for the Phase 3 NVIDIA/Sonnet/Haiku humanizer comparison (the dimensions
        # that study's own brief asked for and the original five did not already cover).
        "conversational_flow", "readability", "bubble_formatting", "gender_neutral")
APPLIES = {"hinglish_quality": {"hinglish"}, "hindi_grammar": {"hindi"}}      # NA elsewhere
MEANING = ("same", "minor_change", "major_change")
FIXED = ["pair", "language", "question", "version_1", "version_2"]


def columns() -> list[str]:
    cols = [f"v{n}_{d}_1to5" for n in (1, 2) for d in SCALE]
    return [*cols, "meaning_preserved_same_minor_major", "preferred_v1_v2_tie", "notes"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_sheet(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def prepare(raters: int, sheet: Path, key: Path, label: str, package: Path | None = None) -> None:
    package = package or PACKAGE
    package.mkdir(parents=True, exist_ok=True)
    orig = package / "original"
    orig.mkdir(exist_ok=True)
    for src in (sheet, key):
        dst = orig / f"{label}-{src.name}"
        if not dst.exists():
            shutil.copyfile(src, dst)                 # never overwritten: it is the record of what was frozen
    (orig / f"{label}-SHA256.txt").write_text(f"{sheet.name} {sha(sheet)}\n{key.name} {sha(key)}\n", encoding="utf-8")
    pairs = [{k: r[k] for k in FIXED} for r in read_sheet(sheet)]
    for i in range(raters):
        name = f"rater-{chr(97 + i)}"
        rng = random.Random(f"{label}:{name}")
        order = pairs[:]
        rng.shuffle(order)
        path = package / f"{label}-sheet-{name}.csv"
        if path.exists():
            continue                                    # a sheet may already hold a rater's work
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=[*FIXED, *columns()])
            w.writeheader()
            for p in order:
                w.writerow({**p, **{c: "" for c in columns()}})
    print(f"package: {package} ({len(pairs)} pairs, {raters} rater sheets, key untouched)")


def _num(value: str) -> float | None:
    value = (value or "").strip()
    if value.upper() in ("", "NA", "N/A"):
        return None
    try:
        x = float(value)
    except ValueError:
        raise SystemExit(f"not a number: {value!r}")
    if not 1 <= x <= 5:
        raise SystemExit(f"rating out of 1-5: {value!r}")
    return x


def score(key_path: Path, sheets: list[Path], package: Path | None = None) -> dict:
    key = json.loads(key_path.read_text(encoding="utf-8"))
    ratings: list[dict] = []
    for sheet in sheets:
        rater = sheet.stem.split("sheet-")[-1]
        for row in read_sheet(sheet):
            if not any((row.get(c) or "").strip() for c in columns()[:-1]):
                continue                                 # an unrated row
            meta = key[row["pair"]]
            orig_n = 1 if meta["original_is"] == "v1" else 2
            for n, role in ((1, "original" if orig_n == 1 else "alternative"), (2, "original" if orig_n == 2 else "alternative")):
                for d in SCALE:
                    v = _num(row[f"v{n}_{d}_1to5"])
                    if v is not None and row["language"] in APPLIES.get(d, {row["language"]}):
                        ratings.append({"rater": rater, "pair": row["pair"], "role": role, "dimension": d, "score": v,
                                        "language": row["language"], "configs": meta["alternative_from_configs"]})
            pref = (row["preferred_v1_v2_tie"] or "").strip().lower()
            ratings.append({"rater": rater, "pair": row["pair"], "role": "pair", "dimension": "preferred",
                            "score": {"v1": "original" if orig_n == 1 else "alternative",
                                      "v2": "original" if orig_n == 2 else "alternative"}.get(pref, pref or None),
                            "language": row["language"], "configs": meta["alternative_from_configs"]})
            ratings.append({"rater": rater, "pair": row["pair"], "role": "pair", "dimension": "meaning",
                            "score": (row["meaning_preserved_same_minor_major"] or "").strip().lower() or None,
                            "language": row["language"], "configs": meta["alternative_from_configs"]})
    if not ratings:
        return {"status": "PENDING", "reason": "no filled rater sheet was supplied", "raters": 0}
    raters = sorted({r["rater"] for r in ratings})
    out: dict = {"status": "SCORED", "raters": len(raters), "pairs_rated": len({r["pair"] for r in ratings})}
    if len(raters) < 3:
        out["warning"] = "fewer than 3 raters: treat these as indicative only"
    means: dict = {}
    for d in SCALE:
        for role in ("original", "alternative"):
            xs = [r["score"] for r in ratings if r["dimension"] == d and r["role"] == role]
            means.setdefault(d, {})[role] = {"mean": round(st.mean(xs), 2), "n": len(xs)} if xs else None
    out["mean_by_dimension"] = means
    out["preferred"] = dict(Counter(r["score"] for r in ratings if r["dimension"] == "preferred"))
    out["meaning_verdicts"] = dict(Counter(r["score"] for r in ratings if r["dimension"] == "meaning"))
    # agreement: per pair, role and dimension, how far apart two raters are
    by_item: dict = defaultdict(list)
    for r in ratings:
        if r["dimension"] in SCALE:
            by_item[(r["pair"], r["role"], r["dimension"])].append(r["score"])
    gaps = [abs(a - b) for xs in by_item.values() if len(xs) > 1 for i, a in enumerate(xs) for b in xs[i + 1:]]
    out["agreement"] = ({"mean_abs_difference": round(st.mean(gaps), 2), "within_1_point": f"{sum(g <= 1 for g in gaps)}/{len(gaps)}"}
                        if gaps else "needs at least 2 raters")
    # "P" marks a pair whose alternative is the NEW primary prompt (original = the old prompt), not a pipeline stage.
    for group, test in (("correction (configs C/D)", lambda c: bool({"C", "D"} & set(c))),
                        ("humanizer only (configs B/E)", lambda c: not {"C", "D", "P"} & set(c) and bool(set(c))),
                        ("primary prompt (new vs old)", lambda c: "P" in c)):
        sub: dict = {}
        for d in SCALE:
            for role in ("original", "alternative"):
                xs = [r["score"] for r in ratings if r["dimension"] == d and r["role"] == role and test(r["configs"])]
                sub.setdefault(d, {})[role] = round(st.mean(xs), 2) if xs else None
        if any(v for cell in sub.values() for v in cell.values()):
            out.setdefault("by_alternative_type", {})[group] = sub
    ((package or PACKAGE) / "ratings.json").write_text(json.dumps(ratings, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--raters", type=int, default=5)
    p.add_argument("--sheet", type=Path, default=SRC / "human-eval-sheet.csv")
    p.add_argument("--key", type=Path, default=SRC / "human-eval-key.json")
    p.add_argument("--label", default="A")
    p.add_argument("--package", type=Path, default=None, help="package folder (default: the qc-humanizer one)")
    p = sub.add_parser("score")
    p.add_argument("--package", type=Path, default=None)
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("sheets", type=Path, nargs="*")
    a = ap.parse_args()
    if a.cmd == "prepare":
        prepare(a.raters, a.sheet, a.key, a.label, a.package)
    else:
        print(json.dumps(score(a.key, a.sheets, a.package), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
