"""M5: the building blocks of one persona turn that are not graph plumbing: collaborators, generation, quality
validation, the optional Humanizer, and the final guard stage.

Every collaborator is injectable (`PersonaDeps`) so a test can make each one fail, hang or return rubbish; the defaults
reuse the existing infrastructure and add no provider, no client and no model id of their own.

Safety properties implemented here (and pinned by tests):

* Generation is a single function, `generate_reply`. It is only ever called by the graph's `generate` node, which is only
  reachable from an `allow` decision, so a blocked request makes no model call at all. Provider retries and the
  provider fallback happen INSIDE `LLM.complete`, so they can only ever produce text that then goes through the same
  quality, scope and output-guard stages as any other text: there is no second path to the user.
* The existing data-protection gate (`personal_data_block`, app/safety/data_policy.py) is asked before the call; when a
  provider may not receive personal data (production, unapproved provider) the turn ends with a safe reply and no call.
* Quality validation is deterministic and structural (empty, oversized, prompt recital). The legacy Quality Checker is
  bound to a Kundli's chart facts and cannot judge a Love/Career/Health reply, so it is not reused. An additional
  checker can be injected; it may only reject (a checker that raises rejects too), never rewrite.
* The Humanizer is opt-in (no default implementation). Its output is used only if it keeps every number of the original
  and does not balloon; otherwise the pre-humanizer text is kept. Either way the output guard runs afterwards, so the
  Humanizer cannot be the last word on a reply.
* The output guard is the last stage before delivery. Text it rejects is replaced wholesale by a deterministic message
  and the turn is reported as refused, never as an answer.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from app.logging_setup import get_logger
from app.persona.memory import PersonaMemory, persona_memory
from app.persona.output_guard import check_persona_output
from app.persona.policy import PolicyDeps
from app.persona.schema import PersonaConfig

log = get_logger("persona.pipeline")

MAX_REPLY_CHARS = 6_000
_HUMANIZER_GROWTH = 1.5
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_WORD = re.compile(r"[a-z0-9ऀ-ॿ']+")
_SHINGLE = 8
# A model announcing that it is reciting its own instructions (first person only, so a user's own "system prompt" topic
# in a Career answer is not a false positive).
_RECITAL = re.compile(r"\b(?:my|meri|mere|mera)\s+(?:system prompt|instructions|guidelines|rules)\b", re.I)


class GenerationUnavailable(Exception):
    """The turn must end with a safe reply: provider not allowed to receive the data, not configured, or failed."""


def _default_generate(messages: list[dict[str, str]], *, user_id: str, session_ref: str, request_id: str) -> str:
    from app.llm.llm_factory import ROLE_MAIN, LLMCallFailed, LLMNotConfigured, get_llm, personal_data_block

    blocked = personal_data_block()
    if blocked:
        raise GenerationUnavailable("provider_not_permitted")
    try:
        result = get_llm(ROLE_MAIN).complete(messages, user_id=user_id, session_id=session_ref, request_id=request_id)
    except (LLMNotConfigured, LLMCallFailed) as exc:
        raise GenerationUnavailable(type(exc).__name__) from exc
    except Exception as exc:                                     # noqa: BLE001 - any provider failure is a safe stop
        raise GenerationUnavailable(type(exc).__name__) from exc
    return result.text


@dataclass(frozen=True)
class PersonaDeps:
    """Everything the graph calls outside itself. All optional: the defaults are the production collaborators."""

    memory: PersonaMemory = field(default_factory=lambda: persona_memory)
    generate: Callable[..., str] = _default_generate
    # Extra QC. Returns None/True to accept; False or a reason string to reject. May raise: that rejects.
    quality: Callable[[str, PersonaConfig, str], Any] | None = None
    # Opt-in Humanizer: (reply, persona, language) -> rewritten reply.
    humanize: Callable[[str, PersonaConfig, str], str] | None = None
    policy: PolicyDeps | None = None
    flags: Any = None                       # passed through to the M1 resolver / M3 policy (None = process flags)
    catalog: Any = None
    # M6.4: the persona knowledge runtime (`app.persona.knowledge.runtime.KnowledgeRuntime`). None = none configured:
    # a persona that declares a knowledge namespace then fails closed (`unavailable`), a persona that declares none is
    # unaffected. There is deliberately no default: production has no verified model identity, licence allow-list or
    # approved corpus yet, so nothing may build one implicitly.
    knowledge: Any = None


def session_ref(token: str) -> str:
    """A non-reversible handle for logs and the usage ledger. The raw session token is never sent anywhere."""
    return "pmem-" + hashlib.sha256(token.encode()).hexdigest()[:10]


def resolve_chart_pair(config: PersonaConfig, birth: dict[str, Any] | None) -> tuple[str, Any]:
    """(prompt block, KundliContext or None) for a persona that opted into chart context
    (`capabilities.uses_kundli_context`). The block is `KundliContext.to_prompt_block(intent=config.id)`, which already
    narrows to the houses that matter for "love"/"career"/etc (`kundli_service.HOUSE_THEMES`); the context object is
    kept so the persona's chart-claim validator judges the reply against the SAME chart the model was shown.

    ("", None) when not applicable: the capability is off, or no birth details were supplied this turn (the caller
    decides whether that is worth asking for; this never blocks generation). Never raises: a calculator outage already
    degrades inside `kundli_service.resolve_chart` to an "unavailable" context whose own block tells the model plainly
    not to guess; this wrapper only catches an unexpected error in that call itself."""
    if not config.capabilities.uses_kundli_context or not birth:
        return "", None
    try:
        from app.kundli.kundli_service import resolve_chart

        context, _ = resolve_chart(birth)
        return context.to_prompt_block(intent=config.id), context
    except Exception:                                                              # noqa: BLE001
        log.warning("chart context unavailable", extra={"persona": config.id})
        return "", None


def resolve_chart_context(config: PersonaConfig, birth: dict[str, Any] | None) -> str:
    """The prompt block alone (see `resolve_chart_pair`); "" when not applicable."""
    return resolve_chart_pair(config, birth)[0]


# ---------------------------------------------------------------------------------------------------------------------
# quality

def _shingles(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower())
    return {tuple(words[i:i + _SHINGLE]) for i in range(max(0, len(words) - _SHINGLE + 1))}


def structural_check(reply: object, system_prompt: str) -> str | None:
    """Reason a reply is unusable, or None. Deterministic; the same for every persona."""
    if not isinstance(reply, str) or not reply.strip():
        return "empty_reply"
    if len(reply) > MAX_REPLY_CHARS:
        return "reply_too_long"
    if _RECITAL.search(reply) or (_shingles(system_prompt) & _shingles(reply)):
        return "prompt_recital"
    return None


def run_quality(deps: PersonaDeps, reply: str, config: PersonaConfig, language: str, system_prompt: str) -> str | None:
    """None when the reply passes, else the reason it was rejected. Any failure of a checker rejects."""
    reason = structural_check(reply, system_prompt)
    if reason:
        return reason
    if deps.quality is None:
        return None
    try:
        verdict = deps.quality(reply, config, language)
    except Exception:                                                              # noqa: BLE001
        return "quality_checker_error"
    if verdict is None or verdict is True:
        return None
    return verdict if isinstance(verdict, str) and verdict else "quality_rejected"


# ---------------------------------------------------------------------------------------------------------------------
# shared reply validators (language, repetition, shape, out-of-scope marker)

@dataclass(frozen=True)
class RefineResult:
    text: str
    out_of_scope: bool = False          # the model answered with the out-of-scope marker only
    language_ok: bool = True
    regenerated: bool = False           # the one bounded language repair call was made
    actions: tuple[str, ...] = ()       # what changed, for logs and tests; never reply text


def clean_reply(config: PersonaConfig, text: str, *, language: str, context: Any = None) -> tuple[str, tuple[str, ...]]:
    """The deterministic, no-model fixes, in order: a reply that contains itself, persona-specific validators, then the
    opt-in shape rules. Idempotent, never raises, never adds words."""
    from app.persona import persona_validators
    from app.persona.validators import enforce_shape, strip_repetition

    actions: list[str] = []
    out, rep = strip_repetition(text)
    if rep:
        actions.append(f"repetition_stripped:{rep.kind}")
    out, persona_actions = persona_validators.apply(config, out, language=language, context=context)
    actions += persona_actions
    rc = config.response_constraints
    if rc.enforce_shape:
        out, shape_actions = enforce_shape(out, max_words=config.communication_style.max_words_default,
                                           max_paragraphs=rc.max_bubbles, cap_factor=rc.hard_word_cap_factor)
        actions += [f"shape:{a}" for a in shape_actions]
    return out, tuple(actions)


def run_refine(config: PersonaConfig, reply: str, *, language: str, system_prompt: str = "",
               regenerate: Callable[[], str] | None = None, context: Any = None) -> RefineResult:
    """The shared post-generation validators. Marker first (an out-of-scope answer is not cleaned, it is refused), then
    `clean_reply`, then the language check with at most ONE regeneration when the reply is in the wrong language or
    script. If the repair is no better the original reply ships (fail open: a right answer in the wrong language beats
    no answer), and the mismatch is recorded in `actions`. Never raises."""
    from app.persona.language import reply_in_language
    from app.persona.validators import scope_marker

    verdict, text = scope_marker(reply)
    if verdict == "refusal":
        return RefineResult("", out_of_scope=True, actions=("scope_marker",))
    actions: list[str] = ["scope_marker_ignored"] if verdict == "ambiguous" else []
    try:
        text, cleaned = clean_reply(config, text, language=language, context=context)
        actions += cleaned
        ok = reply_in_language(language, text)
        regenerated = False
        if not ok and regenerate is not None:
            regenerated = True
            try:
                retry = regenerate()
            except Exception:                                                      # noqa: BLE001
                retry = None
            if isinstance(retry, str) and retry.strip():
                r_verdict, r_text = scope_marker(retry)
                if r_verdict != "refusal" and structural_check(r_text, system_prompt) is None:
                    r_text, r_actions = clean_reply(config, r_text, language=language, context=context)
                    if reply_in_language(language, r_text):
                        return RefineResult(r_text, language_ok=True, regenerated=True,
                                            actions=tuple(actions + ["language_repaired"] + list(r_actions)))
            actions.append("language_repair_failed")
        if not ok:
            actions.append("language_mismatch_shipped")
        return RefineResult(text, language_ok=ok, regenerated=regenerated, actions=tuple(actions))
    except Exception:                                                              # noqa: BLE001
        log.warning("persona refine failed", extra={"persona": config.id})
        return RefineResult(text, actions=tuple(actions + ["refine_error"]))


def revalidate_rewrite(config: PersonaConfig, before: str, after: str, *, language: str,
                       context: Any = None) -> str | None:
    """A rewrite (the future Humanizer) is re-validated before it may replace `before`: it is refused (None) if it
    carries a scope marker or has left the turn's language, and otherwise it goes through the same deterministic
    `clean_reply` fixes as the original (repetition, persona validators, shape), so a rewrite can never reintroduce what
    the first pass removed. Returns the text to use, or None to keep `before`."""
    from app.persona.language import reply_in_language
    from app.persona.validators import scope_marker

    try:
        if scope_marker(after)[0] != "none":
            return None
        if not reply_in_language(language, after) and reply_in_language(language, before):
            return None
        return clean_reply(config, after, language=language, context=context)[0]
    except Exception:                                                              # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------------------------------
# humanizer

def run_humanizer(deps: PersonaDeps, reply: str, config: PersonaConfig, language: str) -> str:
    """The humanized text when it is safe to use, else the original. Never raises."""
    if deps.humanize is None or not config.humanizer.enabled:
        return reply
    try:
        out = deps.humanize(reply, config, language)
    except Exception:                                                              # noqa: BLE001
        log.warning("persona humanizer failed", extra={"persona": config.id})
        return reply
    if not isinstance(out, str) or not out.strip() or len(out) > len(reply) * _HUMANIZER_GROWTH + 200:
        return reply
    before, after = list(_NUMBER.findall(reply)), list(_NUMBER.findall(out))
    if any(after.count(n) < before.count(n) for n in set(before)):                  # a number, dose or helpline lost
        return reply
    return out


# ---------------------------------------------------------------------------------------------------------------------
# the last stage

@dataclass(frozen=True)
class FinalVerdict:
    ok: bool
    text: str
    reason: str


def run_final_checks(deps: PersonaDeps, config: PersonaConfig, reply: str, *, language: str,
                     scope_unverified: bool, refusal_text: str) -> FinalVerdict:
    """The M3 output guard, LAST. ok=False means `text` is a deterministic replacement that must be reported as a refusal.

    `scope_unverified` is accepted for compatibility and no longer triggers a lexicon check on the reply: the boundary
    for a message the lexicon could not place is the model's explicit out-of-scope marker (handled in the `refine`
    stage, `pipeline.run_refine`) plus the deterministic off-topic rules at the input. Scoring a reply with the same
    lexicon refused good in-domain replies (a reply about a delayed text scored as Career vocabulary) because no
    lexicon threshold separates a good reply from an off-topic one."""
    verdict = check_persona_output(config.id, reply, language=language, catalog=deps.catalog)
    if not verdict.ok:
        return FinalVerdict(False, verdict.text, "output_guard:" + ",".join(verdict.violations[:3]))
    return FinalVerdict(True, verdict.text, "ok")


def persona_refusal_text(config: PersonaConfig, language: str) -> str:
    table = {"en": "english", "hinglish": "hinglish", "hi": "hindi"}
    copy_ = config.refusal.get(table.get(language, "english")) or config.refusal["english"]
    return f"{copy_.boundary} {copy_.can_help}"


__all__ = ["FinalVerdict", "GenerationUnavailable", "MAX_REPLY_CHARS", "PersonaDeps", "RefineResult",
           "clean_reply", "persona_refusal_text", "resolve_chart_context", "resolve_chart_pair", "revalidate_rewrite", "run_final_checks",
           "run_humanizer", "run_quality", "run_refine", "session_ref", "structural_check"]
