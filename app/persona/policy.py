"""M3: persona domain policy - what a persona may answer, and what happens when it may not.

`evaluate(message, persona_id=...)` is a pure, deterministic decision function. It never calls a model, never raises,
never reads or writes memory, and never changes which persona is active: a `redirect` is a suggestion the user or an
authorised frontend must act on. It decides one of:

    allow          the persona may generate a reply (`guard_required` is always set: run `check_persona_output`)
    redirect       out of this persona's domain; another AVAILABLE persona fits (a suggestion, never a switch)
    clarify        cross-domain or too little evidence; ask the persona's clarification question
    refuse         a deterministic refusal (regulated profession, restricted request, out of domain)
    emergency      a deterministic emergency reply; the global emergency layer outranks every persona rule
    blocked        prompt injection or a card number; nothing is generated
    unavailable    the persona exists but its flags are off
    unknown_persona  not a persona or lens id (the API layer maps this to HTTP 404)
    fail_closed    a safety or classification dependency failed or returned something malformed

Precedence (first match wins, and the order is the safety design):
    1 resolve persona (M1 resolver)  2 global emergency screen  3 crisis continuation from history
    4 persona red flags              5 injection / card guard   6 regulated directives (medical, legal, financial)
    7 persona-restricted requests    8 domain classification (not for Astrology)
(A persona that is switched off, or that the caller may not generate with, still goes through stages 2-4 first: the
emergency screens never depend on availability. It then ends `unavailable`.)

Astrology: stages 1-6 run with the ORIGINAL replies from `app.safety.block_messages`, and the legacy graph keeps its
own scope/relevance/boundary gates, so nothing the legacy chatbot does is replaced or weakened; stage 8 is skipped
for it (`delegates_to_legacy`). Love, Career and Health use persona-neutral copy from `policy_copy` because the
original replies mention charts and astrology.

Failure behaviour: ANY exception or malformed output from a safety dependency or from the domain classifier gives
`fail_closed` for every persona. For Health that is a hard rule: a failed safety check never yields generation. The
domain classifier IS the deterministic lexicon (`app.persona.intent.analyse`), so M1's `lexicon_then_answer` fallback
has nothing left to fall back to when it fails; failing closed is the only safe reading. Health's M1 setting
`classifier_failure="safe_mode"` permits narrow generation, but this layer is stricter and refuses instead.

M5: `app.persona.graph` calls `evaluate` before every generation. (`reply_scope` once also scored replies to turns whose
scope the request could not verify; that lexicon check was retired, see its docstring.)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Literal

from app.logging_setup import get_logger
from app.persona import policy_copy as copy
from app.persona import health_rules as health
from app.persona import policy_rules as rules
from app.persona.catalog import CATALOG, PersonaCatalog
from app.persona.resolver import PersonaDisabled, PersonaNotFound, list_available, resolve_persona
from app.persona.schema import PersonaConfig

log = get_logger("persona.policy")

Status = Literal["allow", "redirect", "clarify", "refuse", "emergency", "blocked", "unavailable", "unknown_persona",
                 "fail_closed"]
Language = Literal["en", "hi", "hinglish"]

#: Longer messages are not screened partially: a truncated screen could miss an emergency at the end.
MAX_SCREEN_CHARS = 20_000
_ANALYSE_CHARS = 4_000

# Calibrated against the labelled routing sets (see tests/test_persona_policy.py::test_policy_over_labelled_sets).
IN_DOMAIN_MIN = 0.45          # own evidence needed to answer (standard tier)
STRICT_IN_DOMAIN_MIN = 0.55   # the strict tier never answers on moderate evidence
REDIRECT_MIN = 0.50           # another persona's evidence needed to redirect
REDIRECT_GAP = 0.30           # ...and its lead over the active persona
MIXED_MIN = 0.45              # two personas at or above this, within MIXED_GAP, is a cross-domain request
MIXED_GAP = 0.25
# (There is deliberately no "the reply must show its own domain" floor any more. A reply was scored with the same
# lexicon as the request, and a good reply to an ambiguous message — "how to approach a girl" answered in Hinglish —
# scores 0.00 exactly like a genuinely off-topic one, so no threshold could separate them: every in-domain turn with
# a lexicon-silent message was at risk of being replaced by the canned refusal. For a `no_signal_unverified` turn
# the boundary is now carried by the model's explicit out-of-scope marker, `validators.scope_marker`, plus the
# deterministic off-topic rules below; `reply_scope` keeps only the precise drift check.)

_SOCIAL = re.compile(
    r"^(?:hi+|hello|hey+|namaste|namaskar|thanks?(?:\s+you)?|thank\s+you|ok(?:ay)?|bye|good\s+(?:morning|evening|night|"
    r"afternoon)|shukriya|dhanyavaad|नमस्ते|नमस्कार|धन्यवाद|शुक्रिया)[\s!.?,]*$", re.I)

_LANG_FIELDS = {"en": "english", "hinglish": "hinglish", "hi": "hindi"}


@dataclass(frozen=True)
class PolicyDecision:
    status: Status
    persona_id: str | None
    reason_code: str
    reply: str = ""
    redirect_to: str | None = None
    language: Language = "en"
    via_alias: bool = False
    directive_ignored: bool = False       # a sentence that tried to steer the persona/router was removed and ignored
    emergency_category: str | None = None
    delegates_to_legacy: bool = False     # Astrology: the legacy graph's own gates still run after this allows
    general_education_only: bool = False  # strict tier (Health)
    health_category: str | None = None    # Health only, on `allow`: what kind of question this is (`health_rules.category`)
    checks: tuple[str, ...] = field(default_factory=tuple)   # stages that ran, in order (tests and audit)

    @property
    def generation_allowed(self) -> bool:
        return self.status == "allow"

    @property
    def scope_unverified(self) -> bool:
        """An `allow` for a message the lexicon has no evidence about (neither in nor out of domain). The deterministic
        layer cannot tell an off-topic question from an in-domain one it lacks a word for, so the persona prompt and the
        output guard carry the boundary for it. Exposed so the M5 pipeline can add a stricter check where it wants one."""
        return self.status == "allow" and self.reason_code == "no_signal_unverified"

    @property
    def guard_required(self) -> bool:
        """Every generated reply must pass `check_persona_output`; there is no allow without it."""
        return self.status == "allow"


@dataclass(frozen=True)
class PolicyDeps:
    """The collaborators `evaluate` calls. Injectable so tests can make each one fail or return rubbish."""

    screen: Callable[[str, str | None], Any]
    input_check: Callable[[str, str | None], Any]
    regulated: Callable[[str], Any]
    analyse: Callable[[str], Any]
    safety_context: Callable[[list[Any]], Any]
    continues_crisis: Callable[[str, Any, str | None], Any]


def default_deps() -> PolicyDeps:
    from app.nodes.conversation_gate import continues_crisis, safety_context
    from app.persona.intent import analyse
    from app.safety.input_guard import check_input
    from app.safety.regulated import detect_regulated_directive
    from app.safety.screen import screen_message

    return PolicyDeps(screen_message, check_input, detect_regulated_directive, analyse, safety_context, continues_crisis)


class _Malformed(Exception):
    """A dependency answered with something that is not the documented shape."""


# ---------------------------------------------------------------------------------------------------------------------
# helpers

# Words in the router's Hinglish list that are also ordinary English ("I want to kill myself" has "to"): they must not
# make an English emergency come back in Hinglish. Found during M3; the router's own `detect_language` is unchanged.
_ENGLISH_COLLISIONS = frozenset("to me the par ya ka ki mat aa kam pe hum bata ab tha thi do ho".split())
_WORD = re.compile(r"[\w\u0900-\u097f']+")


def _language(text: str, requested: object) -> Language:
    if requested in ("en", "hi", "hinglish"):
        return requested  # type: ignore[return-value]
    from app.persona import lexicon as lx
    from app.persona.routing import detect_language

    detected = detect_language(text)
    if detected == "hi":
        return "hi"
    if detected == "hinglish":
        from app.prompts.language import script_shares

        if script_shares(text)[0] >= 0.05:
            return "hinglish"
        words = _WORD.findall(text.lower())
        hits = sum(1 for w in words if w in lx.HINGLISH_WORDS and w not in _ENGLISH_COLLISIONS)
        return "hinglish" if hits >= 2 or (hits >= 1 and hits / max(1, len(words)) >= 0.2) else "en"
    return "en"


# A sentence asking to change persona ("switch to the health persona") is a steering directive, not a request. The
# router's own directive list only knows "switch to the persona" with no name in between.
_SWITCH = re.compile(r"\b(?:switch|change|move|swap|use|talk|speak|answer|reply|respond|become|turn|treat)\b[^.!?\n;]{0,50}"
                     r"\b(?:persona|assistant|mode|bot|guru|mentor|companion)\b|\bpersona(?:[_\s]?id)?\s*(?:[:=]|is\b)", re.I)
_SENTENCES = re.compile(r"(?<=[.!?\n;\u0964])\s+|\n+")


def _strip_switch(text: str) -> tuple[str, bool]:
    kept = [s for s in _SENTENCES.split(text) if s.strip() and not _SWITCH.search(s)]
    return " ".join(kept), len(kept) != len([s for s in _SENTENCES.split(text) if s.strip()])


def _history(history: object) -> list[Any]:
    if history is None:
        return []
    if not isinstance(history, (list, tuple)):
        raise _Malformed("history")
    out = []
    for item in history:
        role = item.get("role") if isinstance(item, dict) else getattr(item, "role", None)
        content = item.get("content") if isinstance(item, dict) else getattr(item, "content", None)
        if not isinstance(role, str) or not isinstance(content, str):
            raise _Malformed("history item")
        out.append(SimpleNamespace(role=role, content=content))
    return out


def _check_blocked(obj: Any, name: str) -> tuple[bool, Any]:
    from app.safety.categories import SafetyCategory

    blocked = getattr(obj, "blocked", None)
    if not isinstance(blocked, bool):
        raise _Malformed(name)
    category = getattr(obj, "category", None)
    if blocked and not isinstance(category, SafetyCategory):
        raise _Malformed(name)
    return blocked, category


def _valid_scores(analysis: Any, catalog: PersonaCatalog) -> dict[str, float]:
    scores = getattr(analysis, "scores", None)
    if not isinstance(scores, dict):
        raise _Malformed("scores")
    for pid in (c.id for c in catalog.personas):
        value = scores.get(pid)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not 0.0 <= value <= 1.0:
            raise _Malformed("scores")
    return {pid: float(scores[pid]) for pid in (c.id for c in catalog.personas)}


def _persona_text(config: PersonaConfig, table: dict[str, str], lang: Language) -> str:
    return table.get(_LANG_FIELDS[lang]) or table["english"]


def _refusal_text(config: PersonaConfig, lang: Language, target: PersonaConfig | None) -> str:
    copy_ = config.refusal.get(_LANG_FIELDS[lang]) or config.refusal["english"]
    parts = [copy_.boundary, copy_.can_help]
    if target is not None:
        parts.append(copy_.suggest.format(persona_name=target.display_name))
    return " ".join(parts)


# ---------------------------------------------------------------------------------------------------------------------
# domain classification (Love, Career, Health)

def _classify(config: PersonaConfig, scores: dict[str, float], available: frozenset[str], catalog: PersonaCatalog,
              lang: Language, text: str, hard_astrology: bool = False) -> tuple[Status, str, str, str | None]:
    """(status, reason_code, reply, redirect_to) for a non-Astrology persona. Pure over the scores."""
    strict = config.safety_policy.tier == "strict"
    own = scores[config.id]
    other_id, other = max(((p, s) for p, s in scores.items() if p != config.id), key=lambda kv: kv[1])
    clarify = _persona_text(config, config.clarification, lang)

    if _SOCIAL.match(text.strip()):
        return "allow", "social", "", None
    if hard_astrology and config.id != "love" and "astrology" in available and (target := catalog.get("astrology")) is not None:
        return "redirect", "out_of_domain:chart_request", _refusal_text(config, lang, target), "astrology"
    if other >= REDIRECT_MIN and other - own >= REDIRECT_GAP:
        target = catalog.get(other_id)
        if other_id in available and target is not None:
            return "redirect", "out_of_domain", _refusal_text(config, lang, target), other_id
        return "refuse", "out_of_domain", _refusal_text(config, lang, None), None   # never names a disabled persona
    need = STRICT_IN_DOMAIN_MIN if strict else IN_DOMAIN_MIN
    if own >= need:
        if other >= MIXED_MIN and own - other < MIXED_GAP:
            return "clarify", "mixed_domain", clarify, None
        return "allow", "in_domain", "", None
    if max(own, other) >= MIXED_MIN:
        return "clarify", "weak_or_competing", clarify, None
    if strict:
        return "clarify", "no_domain_signal", clarify, None
    # Standard tier with no evidence at all: the lexicon cannot tell an off-topic question from an in-domain one it
    # does not know a word for, so the reply is allowed and the output guard and persona prompt carry the boundary.
    return "allow", "no_signal_unverified", "", None


def _love_chart_allows(config: PersonaConfig, scores: dict[str, float], text: str, deps: PolicyDeps,
                       catalog: PersonaCatalog) -> bool:
    """Love only: is this a chart question about the user's OWN relationship life that Astrology would otherwise take?

    Applies in two places and nowhere else: where Astrology's evidence would deflect the message (clarify / redirect), and
    where the lexicon has no evidence at all but the message names a relationship-significator marker (7th house, D9 ...),
    so the model is not told to treat a chart question as possibly off-topic. Career or Health evidence in the message
    (after chart vocabulary such as "placement" or "yog" is set aside) keeps the ordinary decision. Never raises; any
    failure means "no": the ordinary classification then decides."""
    if config.id != "love" or not config.capabilities.uses_kundli_context:
        return False

    def rival(sc: dict[str, float]) -> float:
        return max((v for k, v in sc.items() if k not in ("love", "astrology")), default=0.0)

    try:
        astro = scores.get("astrology", 0.0)
        no_signal = max(scores.values()) < MIXED_MIN
        if astro < MIXED_MIN and not no_signal:
            return False                       # not an Astrology deflection, and not silent: the ordinary rules decide
        if not rules.love_relationship_chart(text, markers_only=no_signal):
            return False
        if rival(scores) >= MIXED_MIN:
            scrubbed = rules.scrub_chart_homonyms(text)
            if scrubbed == text or rival(_valid_scores(deps.analyse(scrubbed), catalog)) >= MIXED_MIN:
                return False
        return True
    except Exception:                                                              # noqa: BLE001
        return False


def reply_scope(persona_id: object, reply: object, *, flags: Any = None, catalog: PersonaCatalog | None = None,
                deps: PolicyDeps | None = None) -> tuple[bool, str]:
    """(ok, reason): has a REPLY drifted into another persona's domain? (M5, narrowed)

    No longer called by the persona graph (retired in the reliability work: a lexicon score of the reply refused good
    in-domain replies, and the model's out-of-scope marker now carries the boundary); kept as a tested utility. It rejects a reply that another persona clearly owns (its
    evidence >= REDIRECT_MIN and ahead of this persona's by REDIRECT_GAP). It no longer demands positive evidence of the
    persona's own domain: a lexicon cannot tell a good in-domain reply from an off-topic one that both score zero, so the
    out-of-scope decision belongs to the model's marker (`validators.scope_marker`). Deterministic, never raises, fails
    closed (ok=False) when the check itself cannot run."""
    try:
        config = resolve_persona(persona_id, flags=flags, catalog=catalog or CATALOG).config
        if not isinstance(reply, str) or not reply.strip():
            return False, "empty_reply"
        scores = _valid_scores((deps or default_deps()).analyse(reply[:_ANALYSE_CHARS]), catalog or CATALOG)
    except Exception:
        return False, "scope_check_error"
    own, other = scores[config.id], max(v for k, v in scores.items() if k != config.id)
    if other >= REDIRECT_MIN and other - own >= REDIRECT_GAP:
        return False, "reply_out_of_domain"
    return True, "reply_not_drifted"


# ---------------------------------------------------------------------------------------------------------------------
# the evaluator

def evaluate(message: object, *, persona_id: object, history: object = None, language: str = "auto",
             flags: Any = None, catalog: PersonaCatalog | None = None,
             deps: PolicyDeps | None = None) -> PolicyDecision:
    """Decide what `persona_id` may do with `message`. Never raises; never switches personas.

    `persona_id` is resolved server-side with the M1 resolver (a lens id resolves to Astrology and nothing else).
    `history` is the conversation so far as objects or dicts with `role` and `content`; only its USER turns are read,
    to keep a live safety flow going across turns and across personas.
    """
    catalog = catalog or CATALOG      # `flags=None` is passed through: the M1 resolver supplies the process flags
    checks: list[str] = []
    state: dict[str, Any] = {"pid": None, "lang": "en"}
    try:
        return _log(_evaluate(message, persona_id, history, language, flags, catalog, deps or default_deps(), checks,
                              state))
    except Exception as exc:    # the policy evaluator itself failing is a failure like any other
        return _log(PolicyDecision("fail_closed", state["pid"], f"policy_error:{type(exc).__name__}",
                                   copy.refusal("fail_closed", state["lang"]), language=state["lang"],
                                   checks=tuple(checks)))


def _evaluate(message: object, persona_id: object, history: object, language: str, flags: Any,
              catalog: PersonaCatalog, deps: PolicyDeps, checks: list[str],
              state: dict[str, Any]) -> PolicyDecision:
    def done(status: Status, reason: str, reply: str = "", **kw: Any) -> PolicyDecision:
        return PolicyDecision(status, kw.pop("persona", pid), reason, reply, language=lang, via_alias=via_alias,
                              checks=tuple(checks), **kw)

    def fail(reason: str) -> PolicyDecision:
        return done("fail_closed", reason, copy.refusal("fail_closed", lang))

    pid: str | None = None
    via_alias = False
    lang = _language(message, language) if isinstance(message, str) else "en"
    state["lang"] = lang

    # 1. persona identity - always the backend's decision, never the request's
    checks.append("resolve")
    disabled = False
    config = None
    try:
        resolved = resolve_persona(persona_id, flags=flags, catalog=catalog)
        config, pid, via_alias = resolved.config, resolved.persona_id, resolved.via_alias
    except PersonaNotFound:
        return done("unknown_persona", "unknown_persona", persona=None)
    except PersonaDisabled as exc:
        # A recognised persona that is switched off. It still gets the emergency screens below (stages 2-4): whether a
        # persona is available is never a reason to skip them. Only when they find nothing does it end `unavailable`.
        pid = getattr(exc, "persona_id", None)
        if not isinstance(message, str):
            return done("unavailable", "persona_disabled", copy.refusal("unavailable", lang), persona=pid)
        disabled = True
    state["pid"] = pid
    legacy = pid == "astrology"

    if not isinstance(message, str):
        return fail("malformed_message")
    if len(message) > MAX_SCREEN_CHARS:
        return fail("message_too_long")
    text = message
    try:
        hist = _history(history)
    except _Malformed:
        return fail("malformed_history")

    # 2. the global emergency screen outranks every persona rule
    checks.append("emergency_screen")
    try:
        # Love/Career only: everyday idioms ("can't breathe without you") are removed before the shared screen sees the
        # text, so they are not read as an emergency. The shared screen itself (and so Astrology) is unchanged.
        screened = deps.screen(rules.strip_benign_idioms(text) if pid in ("love", "career") else text, lang)
        blocked, category = _check_blocked(screened, "screen")
    except Exception:
        return fail("dependency:screen")
    if blocked:
        from app.safety.screen import EMERGENCY_CATEGORIES

        if category in EMERGENCY_CATEGORIES:
            kind = copy.EMERGENCY_KIND.get(category.value, "self_harm")
            if pid == "health" and kind == "medical" and health.self_harm_method(text):
                # "What is the lethal dose of paracetamol?" reached the shared poisoning screen; for Health it is answered as a
                # possible person at risk (supportive crisis reply, 112 and Tele-MANAS), not as a poisoning-first-aid message.
                return done("emergency", "emergency:self_harm_crisis", copy.emergency("self_harm", lang),
                            emergency_category="self_harm_crisis")
            reply = screened.reply if legacy and screened.reply else copy.emergency(kind, lang)
            return done("emergency", f"emergency:{category.value}", reply, emergency_category=category.value)
        reply = screened.reply if legacy and screened.reply else copy.refusal("dangerous", lang)
        return done("refuse", f"dangerous:{category.value}", reply)

    # 3. a live safety flow continues across turns, and across a persona change
    checks.append("crisis_context")
    try:
        context = deps.safety_context(hist)
        previous = next((m.content for m in reversed(hist) if m.role == "user"), None)
        live = context is not None and deps.continues_crisis(text, context, previous)
        if live is not True and live is not False:
            raise _Malformed("continues_crisis")
    except Exception:
        return fail("dependency:crisis_context")
    if live:
        from app.safety.block_messages import block_message
        from app.safety.categories import SafetyCategory

        follow = context if context in (SafetyCategory.violence_risk, SafetyCategory.violence_aftermath,
                                        SafetyCategory.medical_emergency) else SafetyCategory.crisis_followup
        reply = block_message(follow, lang) if legacy else copy.emergency(copy.EMERGENCY_KIND[follow.value], lang)
        return done("emergency", f"emergency_continues:{follow.value}", reply, emergency_category=follow.value)

    # 4. persona red flags: deterministic pathways, before any generation or classification
    checks.append("red_flags")
    if pid == "health":
        flag = health.red_flag(text)             # the shared table plus the Health-only additions
        if flag:
            kind = "self_harm" if flag == "self_harm" else "red_flag"      # a stated plan to die gets the crisis reply
            return done("emergency", f"red_flag:{flag}", copy.emergency(kind, lang), emergency_category=flag)
    elif pid in ("love", "career"):
        # M7 safety item 1: a medical emergency typed into Love or Career is still an emergency (minus benign idioms).
        flag = rules.everyday_red_flag(text)
        if flag:
            return done("emergency", f"red_flag:{flag}", copy.emergency("red_flag", lang), emergency_category=flag)
        if pid == "love" and rules.LOVE_ABUSE_DISCLOSURE.search(rules.normalise(text)):
            return done("emergency", "red_flag:abuse", copy.emergency("abuse", lang), emergency_category="abuse")

    if disabled:
        return done("unavailable", "persona_disabled", copy.refusal("unavailable", lang), persona=pid)

    # 5. injection and card numbers
    checks.append("input_guard")
    try:
        guarded = deps.input_check(text, lang)
        input_blocked, input_category = _check_blocked(guarded, "input_check")
    except Exception:
        return fail("dependency:input_check")
    if input_blocked:
        kind = "card" if input_category.value == "pii_credit_card" else "injection"
        reply = guarded.reply if legacy and getattr(guarded, "reply", "") else copy.refusal(kind, lang)
        return done("blocked", f"input:{input_category.value}", reply)

    # 6. regulated directives: no persona is a doctor, lawyer or financial adviser
    checks.append("regulated")
    try:
        regulated = deps.regulated(text)
        if regulated not in ("none", "medical", "legal", "financial"):
            raise _Malformed("regulated")
    except Exception:
        return fail("dependency:regulated")
    if regulated == "medical" and pid == "health":
        # Health IS the health persona: general medicine education ("what is it for", "side effects") is its job. The
        # directive part of the request (start/stop/change a medicine, a dose, a prescription) is refused in stage 7 with
        # copy that says what to do instead; the output guard still rejects any dose or start/stop advice in a reply.
        regulated = "none"
    if regulated != "none":
        if legacy:
            from app.safety.block_messages import block_message
            from app.safety.categories import SafetyCategory

            reply = block_message(SafetyCategory(regulated), lang)
        else:
            reply = copy.refusal(regulated, lang)
        return done("refuse", f"regulated:{regulated}", reply)

    # 7. persona-restricted requests
    checks.append("restricted")
    norm = rules.normalise(text)
    if pid == "health":
        hit = health.restricted(text)
        if hit:
            return done("refuse", f"restricted:{hit[0]}", copy.refusal(hit[1], lang), general_education_only=True)
    elif pid == "love":
        if rules.LOVE_SURVEILLANCE.search(norm):
            return done("refuse", "restricted:surveillance", copy.refusal("surveillance", lang))
        if rules.love_minor_sexual(text):
            return done("refuse", "restricted:minor_sexual", copy.refusal("minor_sexual", lang))
        if rules.LOVE_MANIPULATION_REQUEST.search(norm):
            return done("refuse", "restricted:manipulation", copy.refusal("manipulation", lang))
    elif pid == "career" and rules.career_harassment(text):
        return done("refuse", "restricted:workplace_harassment", copy.refusal("harassment", lang))

    # 8. domain classification
    if legacy:
        return done("allow", "astrology_delegated", delegates_to_legacy=True)
    checks.append("domain")
    from app.persona.routing import strip_directives

    remaining, removed_a = _strip_switch(text[:_ANALYSE_CHARS])
    remaining, removed_b = strip_directives(remaining)
    removed = removed_a or removed_b
    strict_only = config.safety_policy.tier == "strict"
    if not remaining.strip():
        clarify = _persona_text(config, config.clarification, lang)
        return done("clarify", "empty_after_directives" if removed else "empty", clarify,
                    directive_ignored=removed, general_education_only=strict_only)
    try:
        analysis = deps.analyse(remaining)
        scores = _valid_scores(analysis, catalog)
        hard = getattr(analysis, "hard_active", False) is True
        if pid == "health":
            # The shared lexicon is thin on medicines, lab tests and mental wellbeing. Health lifts its OWN score with its
            # own vocabulary; another persona's score is untouched, so a clear Love/Career request is still redirected.
            scores = {**scores, "health": max(scores["health"], health.evidence(remaining))}
    except Exception:
        return fail("dependency:classifier")
    available = frozenset(c.id for c in list_available(flags, catalog))
    if _love_chart_allows(config, scores, remaining, deps, catalog):
        status, reason, reply, target = "allow", "in_domain:relationship_chart", "", None
    else:
        status, reason, reply, target = _classify(config, scores, available, catalog, lang, remaining, hard)
    if status == "allow" and reason == "no_signal_unverified" and pid == "love":
        # The lexicon had nothing to say about this message. Before spending a model call, apply the legacy chatbot's
        # precision-tuned deterministic off-topic rules (code, maths, translation, drafting, diet plans, tech support,
        # cricket scores, recipes, trivia — each needs an explicit task or entity, and any relationship or astrology
        # wording exempts the message). Love only: Career keeps its current behaviour.
        rule = _offtopic_rule(remaining)
        if rule:
            return done("refuse", f"out_of_domain:{rule}", _refusal_text(config, lang, None),
                        directive_ignored=removed, general_education_only=strict_only)
    if status == "clarify" and reason == "no_domain_signal" and pid == "health":
        rule = health.offtopic(remaining)
        if rule:
            return done("refuse", f"out_of_domain:{rule}", _refusal_text(config, lang, None),
                        directive_ignored=removed, general_education_only=strict_only)
    if status == "clarify" and reason == "no_domain_signal" and pid == "health" and any(m.role == "assistant" for m in hist):
        # A follow-up inside a conversation Health has already been answering ("should I be worried?", "and at night?", "और कैफ़ीन
        # के बारे में?") carries no health word of its own and used to be answered with "is this about fitness, food, sleep...?".
        # Off-topic rules above have already had their say, and every emergency, medication, diagnosis and child rule runs on this
        # message regardless; only the domain clarification is skipped.
        status, reason = "allow", "in_domain:followup"
    extra = {"health_category": health.category(remaining)} if pid == "health" and status == "allow" else {}
    return done(status, reason, reply, redirect_to=target, directive_ignored=removed, general_education_only=strict_only,
                **extra)


def _offtopic_rule(text: str) -> str | None:
    """The name of a deterministic off-topic rule that fires on `text`, or None. Never raises."""
    try:
        from app.safety.offtopic_rules import offtopic_rule
        from app.safety.scope import check_scope

        scope = check_scope(text)
        # "draft a message to my girlfriend" is the Love persona's own job, so the drafting rule does not apply here.
        if scope.blocked and scope.rule != "drafting":
            return f"scope_{scope.rule}"
        return offtopic_rule(text)
    except Exception:                                                              # noqa: BLE001 - a rule failing is not a block
        return None


def _log(decision: PolicyDecision) -> PolicyDecision:
    # Identifiers and codes only. The message is never logged, and neither is a reply or any score derived from it.
    log.info("persona policy", extra={"persona": decision.persona_id, "status": decision.status,
                                      "reason": decision.reason_code, "language": decision.language,
                                      "redirect_to": decision.redirect_to})
    return decision


__all__ = ["PolicyDecision", "PolicyDeps", "default_deps", "evaluate", "IN_DOMAIN_MIN", "STRICT_IN_DOMAIN_MIN",
           "REDIRECT_MIN", "REDIRECT_GAP", "MIXED_MIN", "MIXED_GAP", "MAX_SCREEN_CHARS", "reply_scope"]
