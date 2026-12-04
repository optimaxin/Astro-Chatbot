"""Fixed, documented rules computed from the immutable chart facts (never from a model).

Everything here is a pure function of `ChartFacts`. Two kinds of rule live here and they are kept apart on purpose:

* MATHEMATICAL facts: planetary dignity (exaltation / debilitation / own sign, a lookup on the sign the engine
  computed), Parashari aspects (already in `ChartFacts.aspects`), house lordship (already in `ChartFacts.houses`).
  These are true or false for a given chart.
* PROJECT POLICY rules: which chart factors the product treats as evidence for "settle abroad", "change job" or
  "start a business", and which houses/karakas a topic is read from. They are conventional readings, written down
  once so that every language and every run reasons from the same inputs. They are NOT claims that astrology
  proves anything, and they are the part an astrologer should sign off (see docs/nvidia-provider.md).

A rule that cannot be evaluated (no whole-sign house table) returns None / [] so the caller says "unknown" instead of
guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.kundli.chart_facts import ORD, ChartFacts

# ── dignity: a lookup on the engine's sign, nothing more ─────────────────────
EXALTATION = {"sun": "Aries", "moon": "Taurus", "mars": "Capricorn", "mercury": "Virgo",
              "jupiter": "Cancer", "venus": "Pisces", "saturn": "Libra"}
DEBILITATION = {"sun": "Libra", "moon": "Scorpio", "mars": "Cancer", "mercury": "Pisces",
                "jupiter": "Capricorn", "venus": "Virgo", "saturn": "Aries"}
OWN_SIGNS = {"sun": ("Leo",), "moon": ("Cancer",), "mars": ("Aries", "Scorpio"), "mercury": ("Gemini", "Virgo"),
             "jupiter": ("Sagittarius", "Pisces"), "venus": ("Taurus", "Libra"), "saturn": ("Capricorn", "Aquarius")}


def dignity(graha: str, sign: str | None) -> str | None:
    """exalted | debilitated | own | None (a neutral sign, or Rahu/Ketu, which have no agreed dignity here)."""
    if not sign or graha not in EXALTATION:
        return None
    if EXALTATION[graha] == sign:
        return "exalted"
    if DEBILITATION[graha] == sign:
        return "debilitated"
    if sign in OWN_SIGNS[graha]:
        return "own"
    return None


def dignities(facts: ChartFacts) -> dict[str, str]:
    """graha -> exalted | debilitated | own, only for the grahas that have one."""
    out = {}
    for graha, p in facts.planets.items():
        d = dignity(graha, p.get("sign"))
        if d:
            out[graha] = d
    return out


_DIGNITY_POINTS = {"exalted": 1, "own": 1, "debilitated": -1}


def house_strength_evidence(facts: ChartFacts, house: int) -> tuple[int, list[str]] | None:
    """(score, reasons) for one house, or None when there is no house table.

    The score is the sum of +1 / -1 for every occupant of the house and for the house's lord that is in dignity
    (exalted or own sign) or debilitated. 0 means the chart data gives no dignity evidence either way. This is the
    ONLY thing the product accepts as grounds for calling a house strong or weak: full planetary strength (shadbala)
    is not computed."""
    fact = facts.houses.get(house)
    if fact is None:
        return None
    score, reasons = 0, []
    for graha in dict.fromkeys([*fact.occupants, fact.lord]):
        d = dignity(graha, facts.sign_of(graha))
        if d:
            score += _DIGNITY_POINTS[d]
            role = "occupant" if graha in fact.occupants else "lord"
            reasons.append(f"{role} {graha.capitalize()} is {d} in {facts.sign_of(graha)}")
    return score, reasons


# ── what a topic is read from (project policy) ───────────────────────────────
TOPIC_HOUSES: dict[str, frozenset[int]] = {
    "marriage": frozenset({2, 5, 7, 8, 11, 12}),
    "career": frozenset({1, 2, 3, 6, 7, 9, 10, 11}),
    "finance": frozenset({2, 4, 5, 6, 8, 9, 11, 12}),
    "health": frozenset({1, 3, 6, 8, 12}),
    "home": frozenset({2, 4, 11, 12}),
    "foreign": frozenset({3, 4, 7, 9, 12}),
    "education": frozenset({2, 4, 5, 9}),
    "children": frozenset({2, 5, 9, 11}),
}
TOPIC_KARAKAS: dict[str, frozenset[str]] = {
    "marriage": frozenset({"venus", "jupiter", "moon", "mars"}),
    "career": frozenset({"sun", "saturn", "mercury", "jupiter", "mars"}),
    "finance": frozenset({"jupiter", "venus", "mercury", "saturn"}),
    "health": frozenset({"sun", "moon", "mars", "saturn"}),
    "home": frozenset({"moon", "mars", "saturn", "venus"}),
    "foreign": frozenset({"rahu", "ketu", "saturn", "moon"}),
    "education": frozenset({"mercury", "jupiter"}),
    "children": frozenset({"jupiter"}),
}


def lorded_houses(facts: ChartFacts, graha: str) -> list[int]:
    return [n for n, h in facts.houses.items() if h.lord == graha]


def cause_is_relevant(facts: ChartFacts, topic: str, grahas: set[str], houses: set[int]) -> bool:
    """Is at least one of the cited chart factors connected to the topic the sentence draws a conclusion about?

    Connected = a cited house is one the topic is read from, or a cited graha sits in / rules such a house, or is a
    natural significator (karaka) of the topic. This tests RELEVANCE only: whether the reading is wise is not decidable
    from chart data, but a conclusion drawn from factors unrelated to its topic is not supported by the chart."""
    want_houses, want_karakas = TOPIC_HOUSES.get(topic), TOPIC_KARAKAS.get(topic, frozenset())
    if want_houses is None:
        return True
    reach = set(houses)
    for graha in grahas:
        if graha in want_karakas:
            return True
        home = facts.house_of(graha)
        if home:
            reach.add(home)
        reach.update(lorded_houses(facts, graha))
    return bool(reach & want_houses)


# ── "settle abroad": which chart factors count as evidence (project policy) ──
@dataclass(frozen=True)
class Indicator:
    label: str
    houses: frozenset[int] = field(default_factory=frozenset)
    grahas: frozenset[str] = field(default_factory=frozenset)


def foreign_indicators(facts: ChartFacts) -> list[Indicator]:
    """The chart factors the product accepts as grounds for saying foreign settlement is possible:
    1. any graha in the 12th house (the house of foreign lands);
    2. the lord of the 12th placed in the 12th itself, in the 9th (long journeys) or in the 4th (the home land:
       the 4th-12th link is the usual reading for living away from where one was raised);
    3. the lord of the 9th in the 12th.
    Nothing else is evidence (deliberately conservative: a node in a kendra, or the 12th lord in a house
    other than 4/9/12, is read differently by different schools and is NOT accepted here). An empty list means the chart gives no such factor and a positive prediction is
    unsupported."""
    if not facts.houses:
        return []
    out: list[Indicator] = []
    twelfth = facts.houses[12]
    for graha in twelfth.occupants:
        out.append(Indicator(f"{graha.capitalize()} is in the 12th house (foreign lands)", frozenset({12}), frozenset({graha})))
    if twelfth.lord_house in (4, 9, 12):
        out.append(Indicator(f"the 12th lord {twelfth.lord.capitalize()} is in the {ORD[twelfth.lord_house]} house",
                             frozenset({12, twelfth.lord_house}), frozenset({twelfth.lord})))
    ninth = facts.houses[9]
    if ninth.lord_house == 12:
        out.append(Indicator(f"the 9th lord {ninth.lord.capitalize()} is in the 12th house",
                             frozenset({9, 12}), frozenset({ninth.lord})))
    return out


# ── one stance per decision, from the chart, identical in every language (project policy) ──
@dataclass(frozen=True)
class Stance:
    topic: str
    lean: str            # supported | cautious | neutral | possible | not_shown
    basis: str           # the chart facts the lean rests on, in English
    advice: str          # what the answer should say, in English (the model answers in the user's language)


_DUSTHANA = (6, 8, 12)
_SUPPORTIVE = (1, 4, 5, 7, 9, 10, 11)


def decision_stance(topic: str, facts: ChartFacts) -> Stance | None:
    if not facts.houses:
        return None
    tenth = facts.houses[10]
    lord, at = tenth.lord, tenth.lord_house
    if at is None:
        return None
    where = f"the 10th lord {lord.capitalize()} is in the {ORD[at]} house"
    if topic == "job_change":
        if at in _DUSTHANA:
            return Stance(topic, "cautious", where + " (a house of service, effort and obstacles)",
                          "Lean towards staying and building in the current role; do not push an immediate switch, "
                          "and do not say a change is clearly favoured.")
        if at in _SUPPORTIVE:
            return Stance(topic, "supported", where, "A change is reasonably supported by the chart; keep it measured.")
        return Stance(topic, "neutral", where, "The chart neither clearly supports nor opposes a change; say so.")
    if topic == "own_business":
        seventh = house_strength_evidence(facts, 7)
        weak_seventh = bool(seventh and seventh[0] < 0)
        if at in _DUSTHANA or weak_seventh:
            why = [where] if at in _DUSTHANA else []
            if weak_seventh:
                why.append("the 7th house (dealings and partnerships) carries a debilitated planet or lord")
            return Stance(topic, "cautious", "; ".join(why),
                          "Service or employment, or a business with a trusted partner and a small start, fits the "
                          "chart better than going fully independent; do not call the 7th house strong.")
        return Stance(topic, "neutral", where, "The chart does not clearly favour or oppose independent business.")
    if topic == "foreign":
        found = foreign_indicators(facts)
        if found:
            return Stance(topic, "possible", "; ".join(i.label for i in found),
                          "Foreign settlement is a possibility, not a promise: name the factor that shows it and keep "
                          "the wording tentative.")
        return Stance(topic, "not_shown", "no graha in the 12th, and neither the 12th lord nor the 9th lord is "
                      "placed in a house that links them to foreign lands",
                      "Say the chart shows no clear sign of settling abroad; do not predict it.")
    return None


# ── what kind of statement is each check? (fact | project policy) ───────────────────────────────────────────────
# Three tiers of statement exist in a reading, and only the first is true or false:
#   fact       a chart fact (engine-computed placement, sign, dasha dates) or arithmetic on it (aspect, lordship, dignity
#              lookup). A reply that contradicts one is wrong, whatever school the reader follows.
#   tradition  a classical interpretation ("a debilitated Venus in the 7th is traditionally a caution for marriage").
#              Schools differ; the product does not judge these, it only makes sure the FACTS under them are right.
#   policy     a rule THIS PRODUCT chose so that every language and run reasons from the same inputs (the entries below).
#              Policies are conventions, not facts: until an astrologer has signed one off it is enforced conservatively
#              (an unsupported claim is hedged or removed, it is never "corrected" with a new prediction) and is reported
#              as policy so a reviewer can see exactly what it changed.
CLAIM_TIER = {"strength": "policy", "foreign_prediction": "policy", "causal_link": "policy"}


def claim_tier(kind: str) -> str:
    return CLAIM_TIER.get(kind, "fact")


@dataclass(frozen=True)
class PolicyRule:
    id: str
    what: str            # the rule, in one sentence an astrologer can accept or change
    used_by: str         # where it acts: the validator, the prompt, or both


POLICY_RULES: tuple[PolicyRule, ...] = (
    PolicyRule("strength_by_dignity_only",
               "A house or planet may be called strong or weak only by quoting a dignity (exalted, own sign, debilitated); "
               "no other strength measure (shadbala, aspects received, benefic company) is computed or accepted.",
               "validator (strength claims) + prompt"),
    PolicyRule("topic_houses", "Which houses each topic is read from (TOPIC_HOUSES: marriage, career, finance, health, "
               "home, foreign, education, children).", "validator (causal claims)"),
    PolicyRule("topic_karakas", "Which grahas are natural significators of each topic (TOPIC_KARAKAS).",
               "validator (causal claims)"),
    PolicyRule("causal_relevance", "A cause cited for a conclusion must connect to the topic through TOPIC_HOUSES or "
               "TOPIC_KARAKAS (occupying or ruling such a house, or being its karaka).", "validator (causal claims)"),
    PolicyRule("foreign_indicators", "Foreign settlement may be called possible only with: a graha in the 12th; the 12th "
               "lord in the 4th, 9th or 12th; or the 9th lord in the 12th. Nothing else counts.",
               "validator (foreign predictions) + prompt"),
    PolicyRule("stance_job_change", "10th lord in the 6th, 8th or 12th: lean to staying; in a supportive house "
               "(1, 4, 5, 7, 9, 10, 11): a change is reasonably supported; otherwise neutral.", "prompt (one verdict per question)"),
    PolicyRule("stance_own_business", "10th lord in a dusthana, or a debilitated planet/lord in the 7th: service or a "
               "partnership fits better than fully independent business; otherwise neutral.", "prompt (one verdict per question)"),
    PolicyRule("stance_foreign", "Foreign settlement: 'possible, not certain' when a foreign_indicators factor exists, "
               "otherwise 'not shown'.", "prompt (one verdict per question)"),
)

# rule id -> {"by": <astrologer>, "date": "YYYY-MM-DD", "scope": "..."}. EMPTY until a qualified astrologer has reviewed the
# rule and someone records it here (a code review, not a model, makes this change). Nothing in the code reads a sign-off
# to change behaviour: the registry exists so the gap is visible in the configuration check and in /health.
SIGNOFFS: dict[str, dict[str, str]] = {}


def policy_status() -> dict[str, object]:
    pending = [r.id for r in POLICY_RULES if r.id not in SIGNOFFS]
    return {"rules": len(POLICY_RULES), "signed_off": len(POLICY_RULES) - len(pending), "pending_signoff": pending}


__all__ = ["Indicator", "Stance", "dignity", "dignities", "house_strength_evidence", "foreign_indicators",
           "decision_stance", "cause_is_relevant", "lorded_houses", "TOPIC_HOUSES", "TOPIC_KARAKAS",
           "CLAIM_TIER", "claim_tier", "PolicyRule", "POLICY_RULES", "SIGNOFFS", "policy_status"]
