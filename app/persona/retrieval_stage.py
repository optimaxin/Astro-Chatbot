"""M6.4: where the persona graph meets persona knowledge. The graph imports this module and nothing else from
`app.persona.knowledge`, so the whole trust boundary between a turn and the knowledge layer is in one short file.

What the stage decides, in order (the graph calls it only AFTER the M3 pre-generation policy allowed the turn, so
emergency screening, injection and regulated-advice checks have already run and a blocked request never reaches here):

    persona declares no `namespace` knowledge source ........ `not_applicable`  no call; the turn is an ordinary M5 turn.
                                                              (Legacy Astrology sources are never read from here.)
    persona declares one but the graph has no runtime ....... `unavailable`     fail closed: knowledge_not_configured
    scope not verified by the policy (no domain evidence) ... `skipped`         no query is sent anywhere; ordinary turn
                                                              (`unavailable` if the persona REQUIRES knowledge)
    retrieval returns usable, approved chunks ............... `used`
    a valid, trustworthy empty result ....................... `empty`          ordinary turn (`unavailable` if required)
    a transient infrastructure failure ...................... `degraded`       ordinary turn (`unavailable` if required)
        timeout, backend_error, embedding_error, invalid_query
    ANY other failure ....................................... `unavailable`     fail closed, no generation, no persistence
        configuration, identity, privacy, provenance, licensing and isolation failures: missing or wrong-persona corpus,
        unverified model, index mismatch, redaction failure, invalid or unapproved provenance, expired approval, strict
        tier, malformed response and so on. A turn that cannot show its knowledge was isolated and approved is not served.

"Ordinary turn" means the M5 turn without a reference block: nothing is retrieved from, or substituted by, any other
persona, any other namespace or the legacy Astrology store. A degraded or empty turn is reported as such (`knowledge`
on the result) and is never presented as knowledge-backed.

Retrieved text is untrusted data. It reaches the model only inside `context.render_reference_block`, in the lowest
privilege message (see `prompting.build_messages`), never in the system prompt. Citations are built from validated
provenance only. Nothing here logs a query or a passage: the only fields logged are the persona id, the status, the
reason code, the latency and the count of usable chunks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from app.logging_setup import get_logger
from app.persona.knowledge.context import CLOSE, OPEN, citations, neutralise, render_reference_block
from app.persona.knowledge.types import Citation, KnowledgeResult
from app.persona.schema import PersonaConfig

log = get_logger("persona.knowledge")

QUERY_CHARS = 400
# Failures of the plumbing, not of configuration, identity, privacy or provenance. Everything else fails closed.
TRANSIENT = frozenset({"timeout", "backend_error", "embedding_error", "invalid_query"})
_FOOTER_LABEL = {"en": "Source", "hinglish": "Source", "hi": "स्रोत"}
_MARKERS = (OPEN.lower(), CLOSE.lower(), "--- passage ", "--- end passage ")


@dataclass(frozen=True)
class RetrievalOutcome:
    status: str                                   # not_applicable|skipped|used|empty|degraded|unavailable
    reason: str = ""                              # a failure or skip reason code; never message text
    reference_block: str = ""
    citations: tuple[Citation, ...] = ()
    latency_ms: int = 0
    chunks: int = 0

    @property
    def blocks_turn(self) -> bool:
        return self.status == "unavailable"


def declares_knowledge(config: PersonaConfig) -> bool:
    return any(s.kind == "namespace" for s in config.knowledge_sources)


def retrieve_for_turn(runtime: Any, config: PersonaConfig, message: str, *, scope_unverified: bool) -> RetrievalOutcome:
    """Never raises. The decision table is in the module docstring."""
    if not declares_knowledge(config):
        return RetrievalOutcome("not_applicable")
    if runtime is None:
        return _log(config, RetrievalOutcome("unavailable", "knowledge_not_configured"))
    required = _is_required(runtime, config.id)
    if scope_unverified:
        return _log(config, RetrievalOutcome("unavailable", "knowledge_required_scope_unverified") if required
                    else RetrievalOutcome("skipped", "scope_unverified"))
    started = time.perf_counter()
    try:
        result = runtime.retrieve(config, " ".join(message.split())[:QUERY_CHARS])
        if not isinstance(result, KnowledgeResult) or result.persona_id != config.id:
            raise TypeError("untrusted runtime output")
    except Exception as exc:                                                       # noqa: BLE001
        return _log(config, RetrievalOutcome("unavailable", f"retrieval_error:{type(exc).__name__}",
                                             latency_ms=_ms(started)))
    ms = _ms(started)
    if result.usable:
        block = render_reference_block(result)
        if block:
            return _log(config, RetrievalOutcome("used", "ok", block, citations(result), ms, len(result.chunks)))
        return _log(config, RetrievalOutcome("unavailable", "unrenderable_result", latency_ms=ms))
    if result.status == "empty":
        return _log(config, RetrievalOutcome("unavailable", "knowledge_required_empty", latency_ms=ms) if required
                    else RetrievalOutcome("empty", result.reason, latency_ms=ms))
    if result.reason in TRANSIENT:
        return _log(config, RetrievalOutcome("unavailable", f"knowledge_required:{result.reason}", latency_ms=ms)
                    if required else RetrievalOutcome("degraded", result.reason, latency_ms=ms))
    return _log(config, RetrievalOutcome("unavailable", result.reason, latency_ms=ms))


def _is_required(runtime: Any, persona_id: str) -> bool:
    try:
        return bool(runtime.is_required(persona_id))
    except Exception:                                                              # noqa: BLE001
        return True                                    # cannot tell: treat knowledge as required (the stricter reading)


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _log(config: PersonaConfig, outcome: RetrievalOutcome) -> RetrievalOutcome:
    log.info("persona knowledge stage", extra={"persona": config.id, "knowledge": outcome.status,
                                               "reason": outcome.reason, "latency_ms": outcome.latency_ms,
                                               "chunks": outcome.chunks})
    return outcome


def leaks_reference_block(reply: str) -> bool:
    """True when a reply contains the reference block's own delimiters (it is reciting the block, or a passage got a
    delimiter through). Deterministic; used by the quality stage only when knowledge was supplied."""
    lowered = reply.lower() if isinstance(reply, str) else ""
    return any(marker in lowered for marker in _MARKERS)


def attribution_footer(sources: tuple[Citation, ...], language: str) -> str:
    """The attribution lines a source's licence requires, from validated provenance only. Appended by the graph after
    the Humanizer, so neither the model nor the Humanizer can drop, edit or forge it. "" when none is required."""
    seen: set[tuple[str, str]] = set()
    lines: list[str] = []
    label = _FOOTER_LABEL.get(language, "Source")
    for cite in sources:
        key = (cite.source_id, cite.source_version)
        if not cite.attribution_required or not cite.attribution_text or key in seen:
            continue
        seen.add(key)
        lines.append(f"{label}: {neutralise(cite.attribution_text, single_line=True)}")
    return "\n".join(lines)


__all__ = ["QUERY_CHARS", "RetrievalOutcome", "TRANSIENT", "attribution_footer", "declares_knowledge",
           "leaks_reference_block", "retrieve_for_turn"]
