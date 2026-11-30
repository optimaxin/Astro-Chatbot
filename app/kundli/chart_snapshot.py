"""The immutable, verified chart snapshot every stage of a turn works from.

The Kundli engine is the single source of truth. `ChartFacts` (chart_facts.py) reads it;
this module freezes what a turn needs into a hashable, read-only object:

    ascendant, planetary positions, house placements, house lords, aspects,
    Mahadasha and Antardasha (with dates)

`snapshot_id` is a hash of that content. The context stage records it in the turn state,
and every later stage (generation, validation, the Quality Checker, the Humanizer, the
final check) reports which snapshot it judged against, so a turn whose chart changed
underneath it is detected instead of silently mixing two charts.

No model computes anything here; every value is the engine's or follows from it by a
fixed rule (house lords, Parashari aspects — see chart_facts).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

from app.kundli.chart_facts import ChartFacts, build_chart_facts


@dataclass(frozen=True)
class PlanetPosition:
    graha: str
    sign: str | None
    house: int | None
    degree: float | None
    nakshatra: str | None
    retrograde: bool


@dataclass(frozen=True)
class HousePlacement:
    number: int
    sign: str
    lord: str
    lord_house: int | None
    occupants: tuple[str, ...]


@dataclass(frozen=True)
class DashaPeriod:
    lord: str
    start: str | None
    end: str | None


@dataclass(frozen=True)
class ChartSnapshot:
    available: bool
    snapshot_id: str
    ascendant: str | None = None
    planets: tuple[PlanetPosition, ...] = ()
    houses: tuple[HousePlacement, ...] = ()
    aspects: tuple[tuple[str, tuple[int, ...]], ...] = ()
    mahadasha: DashaPeriod | None = None
    antardasha: DashaPeriod | None = None
    antardashas: tuple[DashaPeriod, ...] = ()
    integrity_problems: tuple[str, ...] = ()

    def planet(self, graha: str) -> PlanetPosition | None:
        return next((p for p in self.planets if p.graha == graha), None)

    def house(self, number: int) -> HousePlacement | None:
        return next((h for h in self.houses if h.number == number), None)

    def as_mapping(self) -> Mapping[str, Any]:
        """A read-only view for logs and the stage trace (no birth data, no names)."""
        return MappingProxyType(_canonical(self))


def _canonical(s: ChartSnapshot | dict) -> dict[str, Any]:
    src = s if isinstance(s, dict) else {
        "ascendant": s.ascendant,
        "planets": [[p.graha, p.sign, p.house, p.degree, p.nakshatra, p.retrograde] for p in s.planets],
        "houses": [[h.number, h.sign, h.lord, h.lord_house, list(h.occupants)] for h in s.houses],
        "aspects": [[g, list(hs)] for g, hs in s.aspects],
        "mahadasha": [s.mahadasha.lord, s.mahadasha.start, s.mahadasha.end] if s.mahadasha else None,
        "antardasha": [s.antardasha.lord, s.antardasha.start, s.antardasha.end] if s.antardasha else None,
        "antardashas": [[d.lord, d.start, d.end] for d in s.antardashas],
        "integrity_problems": list(s.integrity_problems),
    }
    return src


def _from_facts(f: ChartFacts) -> ChartSnapshot:
    if not f.available:
        return ChartSnapshot(available=False, snapshot_id="none")
    md = (DashaPeriod(f.mahadasha, *(f.mahadasha_period or (None, None)))
          if f.mahadasha else None)
    ad = (DashaPeriod(f.antardasha, *(f.antardasha_period or (None, None)))
          if f.antardasha else None)
    content = dict(
        ascendant=f.lagna,
        planets=tuple(PlanetPosition(g, p.get("sign"), p.get("house"), p.get("degree"), p.get("nakshatra"),
                                     bool(p.get("retrograde"))) for g, p in sorted(f.planets.items())),
        houses=tuple(HousePlacement(h.number, h.sign, h.lord, h.lord_house, tuple(h.occupants))
                     for _, h in sorted(f.houses.items())),
        aspects=tuple(sorted((g, tuple(hs)) for g, hs in f.aspects.items())),
        mahadasha=md, antardasha=ad,
        antardashas=tuple(DashaPeriod(lord, start, end) for lord, start, end in f.antardashas),
        integrity_problems=tuple(f.integrity_problems),
    )
    draft = ChartSnapshot(available=True, snapshot_id="", **content)
    digest = hashlib.sha256(json.dumps(_canonical(draft), sort_keys=True, default=str).encode()).hexdigest()
    return ChartSnapshot(available=True, snapshot_id=digest[:16], **content)


def chart_snapshot(kundli: Any) -> ChartSnapshot:
    """The snapshot of `kundli` (a KundliContext, or None). Pure; never raises on partial data."""
    if kundli is None:
        return ChartSnapshot(available=False, snapshot_id="none")
    return _from_facts(build_chart_facts(kundli))


def snapshot_id_of(kundli: Any) -> str:
    return chart_snapshot(kundli).snapshot_id


__all__ = ["ChartSnapshot", "DashaPeriod", "HousePlacement", "PlanetPosition", "chart_snapshot", "snapshot_id_of"]
