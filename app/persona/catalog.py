"""The persona catalogue: validated, immutable, built once at import (M1).

Cross-persona rules that a single `PersonaConfig` cannot check are checked here, so a bad edit to any persona file
fails the import (and the test suite) instead of surfacing at runtime:

  * persona ids and legacy aliases are globally unique and never collide with each other;
  * every `suggested_persona` names a real persona;
  * a retrieval namespace belongs to exactly one persona (no shared corpus between personas);
  * a retrieval namespace is well formed and is named `<persona id>-vN`, so a persona can only own its own namespace
    (a Love definition cannot point at `career-v1` even while Career declares no corpus).

The catalogue is read-only and knows nothing about feature flags or requests; availability is the resolver's job.
This is separate from `app.persona.registry`, which holds the existing astrologer lenses and is not modified.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from app.persona.definitions.astrology import ASTROLOGY
from app.persona.definitions.career import CAREER
from app.persona.definitions.health import HEALTH
from app.persona.definitions.love import LOVE
from app.persona.schema import NAMESPACE_RE, PersonaConfig

DEFAULT_PERSONA_ID = "astrology"


class CatalogError(ValueError):
    """The persona definitions are inconsistent. Raised at import, never at request time."""


class PersonaCatalog:
    def __init__(self, configs: Iterable[PersonaConfig]) -> None:
        configs = tuple(configs)
        by_id: dict[str, PersonaConfig] = {}
        for cfg in configs:
            if cfg.id in by_id:
                raise CatalogError(f"duplicate persona id {cfg.id!r}")
            by_id[cfg.id] = cfg

        if DEFAULT_PERSONA_ID not in by_id:
            raise CatalogError(f"the default persona {DEFAULT_PERSONA_ID!r} is not defined")

        aliases: dict[str, str] = {}
        for cfg in configs:
            for alias in cfg.legacy_aliases:
                if alias in by_id:
                    raise CatalogError(f"alias {alias!r} collides with a persona id")
                if alias in aliases:
                    raise CatalogError(f"alias {alias!r} is claimed by both {aliases[alias]!r} and {cfg.id!r}")
                aliases[alias] = cfg.id

        namespaces: dict[str, str] = {}
        for cfg in configs:
            for domain in (*cfg.allowed_domains, *cfg.restricted_domains):
                if domain.suggested_persona is not None:
                    if domain.suggested_persona not in by_id:
                        raise CatalogError(f"{cfg.id}: suggested_persona {domain.suggested_persona!r} does not exist")
                    if domain.suggested_persona == cfg.id:
                        raise CatalogError(f"{cfg.id}: a persona cannot suggest itself")
            for source in cfg.knowledge_sources:
                if source.kind != "namespace":
                    continue
                owner = namespaces.setdefault(source.namespace, cfg.id)
                if owner != cfg.id:
                    raise CatalogError(f"namespace {source.namespace!r} is used by both {owner!r} and {cfg.id!r}")

        # Second pass, so that two personas claiming one namespace are still reported as "shared" first.
        for cfg in configs:
            own = re.compile(rf"{re.escape(cfg.id)}-v\d+")
            for source in cfg.knowledge_sources:
                if source.kind != "namespace":
                    continue
                namespace = source.namespace
                # `KnowledgeSource` validates the shape at construction; this also catches a source that bypassed it.
                if not isinstance(namespace, str) or not NAMESPACE_RE.fullmatch(namespace):
                    raise CatalogError(f"{cfg.id}: malformed namespace {namespace!r} (expected like '{cfg.id}-v1')")
                if not own.fullmatch(namespace):
                    raise CatalogError(
                        f"{cfg.id}: namespace {namespace!r} must be named '{cfg.id}-vN'; a persona may only own its "
                        f"own namespace")

        self._ordered = configs
        self._by_id: Mapping[str, PersonaConfig] = MappingProxyType(by_id)
        self._aliases: Mapping[str, str] = MappingProxyType(aliases)

    @property
    def personas(self) -> tuple[PersonaConfig, ...]:
        return self._ordered

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self._by_id)

    @property
    def aliases(self) -> Mapping[str, str]:
        """legacy lens id -> top-level persona id."""
        return self._aliases

    def get(self, persona_id: str) -> PersonaConfig | None:
        return self._by_id.get(persona_id)

    def resolve_alias(self, alias: str) -> str | None:
        return self._aliases.get(alias)


def build_default_catalog() -> PersonaCatalog:
    return PersonaCatalog((ASTROLOGY, LOVE, CAREER, HEALTH))


CATALOG = build_default_catalog()

__all__ = ["CATALOG", "CatalogError", "DEFAULT_PERSONA_ID", "PersonaCatalog", "build_default_catalog"]
