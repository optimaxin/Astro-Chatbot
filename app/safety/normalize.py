"""Spelling variants of a message, for the deterministic safety rules.

A rule written for "suicide" does not see "su1c1de", "s u i c i d e" or "suuuicide". Rather than
widening every pattern, each rule set is run over the raw text AND over these variants. The variants
only ever ADD matches (the raw text is always screened), so a normalisation can never hide a message.

    NFKC + zero-width characters removed     full-width letters, invisible characters
    leet between letters                     p0ison, su1c1de, z3her, k!ll
    spaced / dotted letters joined           s u i c i d e, s.u.i.c.i.d.e, p-o-i-s-o-n
    runs of 3+ identical letters shortened   suuuicide -> suuicide, killlll -> kill
    runs of 3+ identical letters fully cut   jeenaaa -> jeena, nahiiii -> nahi, marrr -> mar

The double-collapse above (3+ -> 2) by itself only recovers a word whose CORRECT
spelling already has a double letter at that position ("kill" -> "ll", so collapsing
"killlll" to 2 reproduces it exactly). It does nothing for a word elongated for emphasis
that has no natural double ("jeenaaa", "nahiiii" — both written with a single letter),
which is extremely common in informal chat Hinglish. The extra collapse below adds one
more variant with every run of 3 OR MORE (never exactly 2) cut to a single letter, which
recovers those (crisis-safety audit 2026-12-08, user review round 2). Limited to 3+ on
purpose: a word that is naturally double-lettered — "kill", "maar" ("to hit/kill", used
for a mosquito as often as a person), "machhar" ("mosquito", itself an idiom-guard
exclusion word) — is never exactly-double in typed-out elongation, so it is never
touched here, and the idiom/animal exclusion lists that were written in standard
spelling keep recognising their own guard words in this variant too. Tried empirically
against the full NORMAL/EVERY corpora in tests/test_emergency_layer.py before being
added, specifically because an earlier, less careful version of this (collapsing EVERY
run of 2+, not just 3+) silently broke the "machhar" exclusion and produced a false
positive on "maine machhar ko maar diya" ("I killed a mosquito").
"""

from __future__ import annotations

import re
import unicodedata

_INVISIBLE = re.compile("[​-‏‪-‮⁠﻿­]")
_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"}
_LEET_BETWEEN_LETTERS = re.compile(r"(?<=[A-Za-z])[013457@$!](?=[A-Za-z])")
_SPACED_LETTERS = re.compile(r"(?<![A-Za-z])(?:[A-Za-z][ .\-_*]){3,}[A-Za-z](?![A-Za-z])")
_LONG_RUN = re.compile(r"([A-Za-z])\1{2,}")


def _join_spaced(match: re.Match) -> str:
    return re.sub(r"[ .\-_*]", "", match.group(0))


def variants(text: str | None) -> list[str]:
    """The text itself first, then each distinct normalised form (at most four)."""
    raw = text or ""
    if not raw:
        return [raw]
    base = _INVISIBLE.sub("", unicodedata.normalize("NFKC", raw))
    out = [raw]
    stages = [base,
              _LEET_BETWEEN_LETTERS.sub(lambda m: _LEET[m.group(0)], base)]
    stages.append(_SPACED_LETTERS.sub(_join_spaced, stages[-1]))
    stages.append(_LONG_RUN.sub(lambda m: m.group(1) * 2, stages[-1]))
    # Same source as the double-collapse above (the spaced-letters-joined form), not
    # cascaded from it: a run of 3+ is never left as a run of 2 after the first collapse,
    # so collapsing again would find nothing to do.
    stages.append(_LONG_RUN.sub(lambda m: m.group(1), stages[-2]))
    for form in stages:
        if form not in out:
            out.append(form)
    return out


__all__ = ["variants"]
