"""Persona resolution (M1): a persona id in, one `PersonaConfig` out - or a typed error.

Two entry points, deliberately different:

  * `resolve_persona(...)` - STRICT. For the future `/api/v1` surface. An unknown id raises `PersonaNotFound`; a known
    but switched-off persona raises `PersonaDisabled`. There is never a silent fallback: a typo must not turn a Love
    question into an astrology answer.
  * `resolve_legacy(...)` - LENIENT. Mirrors today's behaviour for the existing endpoints (`get_persona` in
    `registry.py`): an unknown, empty or missing id means the default lens. It can only ever return Astrology, so an
    old client can never land in a new persona by accident.

The resolver reads ids only from its argument. It never infers a persona from message text (routing is M2, advisory
only) and it touches no memory, retrieval or network. `astrology` is the existing product and is not gated by the
multi-persona flags; Love/Career/Health need the master flag AND their own flag (`settings.persona`, default off).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config.settings import PersonaFlags, settings
from app.persona.catalog import CATALOG, DEFAULT_PERSONA_ID, PersonaCatalog
from app.persona.schema import PersonaConfig

# Lens used when a legacy caller gives nothing usable (same value as registry.DEFAULT_PERSONA_ID).
DEFAULT_LENS_ID = "vedic_general"
_MAX_ID_CHARS = 64


class PersonaResolutionError(Exception):
    """Base class. `code` is the stable machine-readable error a future API maps to a 4xx response."""

    code = "persona_error"
    status_hint = 400

    def __init__(self, persona_id: str) -> None:
        super().__init__(f"{self.code}: {persona_id!r}")
        self.persona_id = persona_id


class PersonaNotFound(PersonaResolutionError):
    code = "persona_not_found"
    status_hint = 404


class PersonaDisabled(PersonaResolutionError):
    code = "persona_disabled"
    status_hint = 403


@dataclass(frozen=True)
class ResolvedPersona:
    config: PersonaConfig
    requested_id: str
    # Set when the request named one of the four existing astrologer lenses: the lens to apply inside Astrology.
    lens_id: str | None = None

    @property
    def persona_id(self) -> str:
        return self.config.id

    @property
    def via_alias(self) -> bool:
        return self.lens_id is not None


def _normalise(persona_id: object) -> str:
    if not isinstance(persona_id, str):
        return ""
    value = persona_id.strip().lower()
    return value if 0 < len(value) <= _MAX_ID_CHARS else ""


def is_enabled(config: PersonaConfig, flags: PersonaFlags | None = None) -> bool:
    """Static kill switch in code AND (for non-Astrology) the environment flags."""
    if not config.enabled:
        return False
    if config.id == DEFAULT_PERSONA_ID:
        return True
    return (flags or settings.persona).allows(config.id)


def resolve_persona(persona_id: object, *, flags: PersonaFlags | None = None,
                    catalog: PersonaCatalog | None = None) -> ResolvedPersona:
    """Strict resolution. Raises `PersonaNotFound` (unknown, empty, non-string, over-long) or `PersonaDisabled`."""
    catalog = catalog or CATALOG
    key = _normalise(persona_id)
    requested = persona_id if isinstance(persona_id, str) else ""

    config = catalog.get(key) if key else None
    lens_id = None
    if config is None and key:
        target = catalog.resolve_alias(key)
        config = catalog.get(target) if target else None
        lens_id = key if config is not None else None
    if config is None:
        raise PersonaNotFound(requested[:_MAX_ID_CHARS])
    if not is_enabled(config, flags):
        raise PersonaDisabled(config.id)
    return ResolvedPersona(config=config, requested_id=requested, lens_id=lens_id)


def resolve_legacy(persona_id: object, *, catalog: PersonaCatalog | None = None) -> ResolvedPersona:
    """Lenient resolution for the existing endpoints: never raises, only ever returns Astrology.

    A known lens id returns Astrology with that lens; anything else (None, empty, unknown, a new top-level id such as
    `love`) returns Astrology with the default lens, exactly as `registry.get_persona` does today."""
    catalog = catalog or CATALOG
    key = _normalise(persona_id)
    lens = key if key and catalog.resolve_alias(key) == DEFAULT_PERSONA_ID else DEFAULT_LENS_ID
    config = catalog.get(DEFAULT_PERSONA_ID)
    assert config is not None  # guaranteed by the catalogue's constructor
    return ResolvedPersona(config=config, requested_id=persona_id if isinstance(persona_id, str) else "",
                           lens_id=lens)


def list_available(flags: PersonaFlags | None = None, catalog: PersonaCatalog | None = None) -> tuple[PersonaConfig, ...]:
    """The personas switched on right now, in catalogue order."""
    catalog = catalog or CATALOG
    return tuple(cfg for cfg in catalog.personas if is_enabled(cfg, flags))


__all__ = [
    "DEFAULT_LENS_ID", "PersonaDisabled", "PersonaNotFound", "PersonaResolutionError", "ResolvedPersona",
    "is_enabled", "list_available", "resolve_legacy", "resolve_persona",
]
