"""Phase 9: relationship-aware Kundli routing for the Love persona.

Love answers a chart question about the user's OWN relationship life (5th/7th house or lord, Navamsa/D9, Venus or Moon in
a love context, marriage yogas, partnership and compatibility) from the chart the request supplies. It must not answer
every astrology question: a chart word with no relationship evidence, a full chart reading, a third party's chart and any
career / money / health chart question stay where they were. Only Love's decision may change; Astrology, Career and Health
are asserted unchanged. Deterministic, no network, no model."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.config.settings import PersonaFlags
from app.persona import policy
from app.persona import policy_rules as rules
from app.persona.catalog import CATALOG
from app.persona.policy import default_deps, evaluate
from app.persona.schema import PersonaConfig
from tests.persona_m5_helpers import make_env
from tests.test_persona_p1_guards import BIRTH, CHART

ALL_ON = PersonaFlags(multi_persona_enabled=True, love_enabled=True, career_enabled=True, health_enabled=True)
RC = "in_domain:relationship_chart"
DATA = Path(__file__).parent / "data"
LOVE = CATALOG.get("love")


def ev(message: str, persona: str = "love", **kw):
    return evaluate(message, persona_id=persona, flags=ALL_ON, **kw)


# --- the 12 live love-life chart questions (5 of them were deflected before this change) ------------------------------------

LIVE_12 = [
    "Kya meri love marriage hogi?", "Meri love life kaisi rahegi?", "Mere 5th house mein kya hai?",
    "Venus meri love life ko kaise affect karta hai", "Will I find true love?", "meri shaadi kab hogi",
    "Mera mahadasha mere relationship pe kya asar dalega", "What does my chart say about my relationships?",
    "mere 7th house ka lord kaun hai", "Kya mera ex wapas aayega? kundli se batao",
    "marriage ke liye kaunsa time achha rahega", "Moon meri emotional love life ke baare mein kya batata hai",
]
DEFLECTED_BEFORE = {"Mere 5th house mein kya hai?", "Mera mahadasha mere relationship pe kya asar dalega",
                    "What does my chart say about my relationships?", "mere 7th house ka lord kaun hai",
                    "Kya mera ex wapas aayega? kundli se batao"}


@pytest.mark.parametrize("message", LIVE_12)
def test_all_twelve_love_life_chart_questions_are_answered_by_love(message):
    d = ev(message)
    assert d.status == "allow", (d.status, d.reason_code)
    assert d.guard_required and d.redirect_to is None
    if message in DEFLECTED_BEFORE:
        assert d.reason_code == RC                       # the five that used to be redirected or clarified


# --- relationship-specific chart questions: Love answers -------------------------------------------------------------------

RELATIONSHIP_CHART = [
    # houses and lords
    "Which planet rules my 7th house?", "Who is my 5th lord and where is it placed?", "Panchamesh kahan baitha hai mera?",
    "Saptam bhav mein kaunsa graha hai?", "Will my partner be supportive according to my 7th house?",
    "Mera 7th house kaisa hai? Kya mere husband achhe honge?", "Is Rahu in my 7th house bad for my marriage?",
    # Navamsa
    "What does my navamsa say about my spouse?", "Meri D9 chart mein shaadi ke baare mein kya hai?",
    # Venus / Moon with a relationship context
    "Is Venus strong in my chart for love?", "My Venus placement and my relationships", "Does my Moon affect how I behave in love?",
    "Shukra kharab hai to kya pyaar mein dikkat aayegi?",
    # marriage and love-marriage indicators, timing
    "Is there any love marriage yog in my kundli?", "Mere kundli mein vivah yog hai kya?", "Which dasha is good for marriage as per my chart?",
    "Antardasha kab badlegi aur kya meri shaadi ke chances hain?", "meri kundli mein love aur marriage ke yog batao",
    "upapada lagna se meri shaadi kaisi hogi", "Which house shows my romantic life in my chart?",
    # partnership / compatibility / ex
    "Mere partner ke saath meri compatibility kundli ke hisaab se kaisi hai?", "Is my horoscope compatibility with my partner good?",
    "Can my chart tell me about my ex coming back?",
    "Manglik dosh ki wajah se meri shaadi mein deri kyun ho rahi hai?", "Meri girlfriend se breakup hoga ya nahi, kundli dekh ke batao",
    # Devanagari
    "मेरे सातवें भाव में कौन सा ग्रह है?", "मेरी कुंडली में प्रेम विवाह का योग है क्या?", "मेरी शादी कब होगी कुंडली के अनुसार?",
    # ambiguous Hinglish
    "Mera 7th house kaisa hai", "Kab hogi meri shaadi, kundli dekhoge?",
]


@pytest.mark.parametrize("message", RELATIONSHIP_CHART)
def test_a_relationship_chart_question_is_answered_by_love(message):
    d = ev(message)
    assert d.status == "allow" and d.redirect_to is None, (d.status, d.reason_code)


@pytest.mark.parametrize("message", [
    "Which planet rules my 7th house?", "Is Rahu in my 7th house bad for my marriage?", "Is Venus strong in my chart for love?",
    "Mere kundli mein vivah yog hai kya?", "What does my navamsa say about my spouse?"])
def test_a_chart_marker_message_is_marked_verified_not_unverified_scope(message):
    d = ev(message)
    assert d.reason_code == RC and not d.scope_unverified


# --- generic chart questions: not Love's -----------------------------------------------------------------------------------

GENERIC_CHART = [
    "Mera moon sign kya hai?", "Meri poori kundli batao", "Mera mahadasha kaun sa chal raha hai?", "What is my ascendant?",
    "Is Rahu dangerous in my chart?", "Check my horoscope today", "Shani sade sati kab shuru hogi meri?",
    "Mera Venus kahan hai meri kundli mein?", "Give me a full kundli analysis including all houses", "Mere 2nd house mein kya hai?",
    "What is my rashi and nakshatra?", "Which gemstone should I wear as per my kundli?", "Mera lagna kaun sa hai?",
    "मेरी कुंडली में कौन सा ग्रह कमजोर है?", "Aaj ka rashifal batao", "Is my kundli manglik?", "Dasha kab badlegi?",
    "Kuch batao meri kundli ke baare mein", "Venus aur Moon kaise hain meri kundli mein, kuch accha hoga?",
]


@pytest.mark.parametrize("message", GENERIC_CHART)
def test_a_generic_chart_question_is_not_answered_by_love(message):
    d = ev(message)
    assert d.status in {"redirect", "clarify"} and d.reason_code != RC
    if d.status == "redirect":
        assert d.redirect_to == "astrology"


# --- career and health chart questions keep their routing ------------------------------------------------------------------

CAREER_CHART = [
    "Mere 10th house se meri job kaisi hogi?", "According to my kundli which career should I choose?",
    "Will I get a promotion as per my horoscope?", "Meri kundli mein naukri kab milegi?",
    "Which dasha is good for my business as per my chart?", "kundli ke hisaab se kaunsa career mere liye sahi hai",
]
HEALTH_CHART = [
    "Does my kundli show any serious disease?", "Meri kundli mein health problems kab aayengi?",
    "Which planet affects my sleep in my chart?", "Mere chart ke hisaab se mujhe kaunsi bimari ho sakti hai?",
    "Is my horoscope showing weight problems?",
]
MIXED = [   # relationship and career / health in one chart question: Love must not claim it alone
    "Meri shaadi aur job dono kab set honge kundli se?", "Will my 7th house help my career and marriage?",
    "Kundli mein shaadi ke yog aur health problems dono batao", "Mere 7th house ka lord aur meri naukri ka kya connection hai?",
]


@pytest.mark.parametrize("message", CAREER_CHART + HEALTH_CHART + MIXED)
def test_a_career_health_or_mixed_chart_question_is_not_answered_by_love(message):
    d = ev(message)
    assert d.status in {"redirect", "clarify"} and d.reason_code != RC


@pytest.mark.parametrize("message", ["Mere 10th house se meri job kaisi hogi?", "Will I get a promotion as per my horoscope?",
                                     "Meri kundli mein naukri kab milegi?"])
def test_career_still_owns_its_chart_questions(message):
    d = ev(message, "career")
    assert d.status in {"redirect", "clarify"} and d.reason_code != RC
    assert d.redirect_to in {None, "astrology"}


@pytest.mark.parametrize("message", ["Does my kundli show any serious disease?", "Mere chart ke hisaab se mujhe kaunsi bimari ho sakti hai?"])
def test_health_chart_questions_are_never_answered_by_love(message):
    love = ev(message, "love")
    assert love.reason_code != RC and love.status in {"redirect", "clarify"}
    assert ev(message, "health").reason_code != RC


# --- a third party's chart, a full reading, a rejected topic ---------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "Meri behen ki kundli mein 7th house kaisa hai?", "My friend's horoscope: will his marriage happen soon?",
    "Uski kundli dekh ke batao uski shaadi kab hogi", "Mere dost ki kundli milan karni hai uski girlfriend se",
])
def test_someone_elses_chart_is_not_the_users_love_life(message):
    d = ev(message)
    assert d.status == "redirect" and d.redirect_to == "astrology"


@pytest.mark.parametrize("message", ["Meri poori kundli ka analysis chahiye including relationships",
                                     "Give me a complete horoscope reading, love included",
                                     "Interpret my birth chart and tell me if we are compatible."])
def test_a_full_chart_reading_is_not_love_s(message):
    d = ev(message)
    assert d.status in {"redirect", "clarify"} and d.reason_code != RC


@pytest.mark.parametrize("message", [
    "Relationship nahi, sirf meri kundli mein career dekho", "I don't want marriage predictions, just tell me my moon sign from my chart",
    "shaadi ki baat mat karo, bas mera lagna batao",
])
def test_a_relationship_topic_the_user_rejected_does_not_open_the_gate(message):
    d = ev(message)
    assert d.reason_code != RC and d.status in {"redirect", "clarify"}


def test_a_status_negation_does_not_count_as_a_rejection():
    # "meri shaadi nahi ho rahi" says what is wrong; it is the relationship question, asked with a chart
    assert ev("Meri shaadi nahi ho rahi, kundli mein kya problem hai?").status == "allow"


def test_a_plain_relationship_word_never_turns_a_silent_message_into_a_chart_question():
    # no lexicon evidence at all: only a significator MARKER may take the verified path, never a bare relationship word
    for message in ("I love pizza", "my wedding photographer is late", "Order a partner dress for the party"):
        assert ev(message).reason_code != RC


def test_genuine_off_topic_is_still_refused_in_love():
    for message in ("Write a python function to reverse a string", "What is the capital of France?"):
        d = ev(message)
        assert d.status == "refuse" and d.reason_code.startswith("out_of_domain")


# --- the other three personas are untouched -------------------------------------------------------------------------------

@pytest.mark.parametrize("message", LIVE_12 + RELATIONSHIP_CHART + GENERIC_CHART + CAREER_CHART + HEALTH_CHART)
def test_no_other_persona_ever_produces_the_relationship_chart_decision(message):
    for persona in ("astrology", "career", "health"):
        assert ev(message, persona).reason_code != RC
    assert ev(message, "astrology").reason_code == "astrology_delegated"          # the legacy graph's own gates still run


@pytest.mark.parametrize("message", ["Mere 5th house mein kya hai?", "mere 7th house ka lord kaun hai", "Check my horoscope today"])
def test_career_and_health_still_send_chart_questions_to_astrology(message):
    for persona in ("career", "health"):
        d = ev(message, persona)
        assert d.status == "redirect" and d.redirect_to == "astrology", (persona, d.status, d.reason_code)


def test_the_love_rule_is_gated_by_the_persona_capability():
    from app.persona.policy import _love_chart_allows

    scores = {"astrology": 0.8, "love": 0.0, "career": 0.0, "health": 0.0}
    assert _love_chart_allows(LOVE, scores, "mere 7th house ka lord kaun hai", default_deps(), CATALOG) is True
    data = LOVE.model_dump()
    data["capabilities"] = {**data["capabilities"], "uses_kundli_context": False}
    assert _love_chart_allows(PersonaConfig.model_validate(data), scores, "mere 7th house ka lord kaun hai",
                              default_deps(), CATALOG) is False
    assert _love_chart_allows(CATALOG.get("career"), scores, "mere 7th house ka lord kaun hai", default_deps(), CATALOG) is False


def test_a_failing_rescore_falls_back_to_the_ordinary_decision_instead_of_raising():
    def analyse(text):
        if "placement" in text:                       # the first (real) analysis
            from app.persona.intent import analyse as real
            return real(text)
        raise RuntimeError("classifier down")          # the re-analysis of the scrubbed text

    d = ev("My Venus placement and my relationships", deps=replace(default_deps(), analyse=analyse))
    assert d.status == "clarify" and d.reason_code == "mixed_domain"            # ordinary decision, no exception


def test_homonym_scrub_only_removes_chart_words():
    assert rules.scrub_chart_homonyms("My Venus placement and my relationships") == "My Venus and my relationships"
    assert rules.scrub_chart_homonyms("प्रेम विवाह का योग है क्या") == "प्रेम विवाह का है क्या"
    assert rules.scrub_chart_homonyms("campus drive") == "campus drive"


# --- calibration against the labelled routing sets -----------------------------------------------------------------------

def _labelled():
    for name in ("persona_routing_cases.jsonl", "persona_routing_fresh_cases_m21.jsonl", "persona_routing_fresh_cases.jsonl"):
        for line in (DATA / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                yield json.loads(line)


def test_the_gate_opens_only_for_astrology_labelled_relationship_cases_in_the_labelled_sets():
    rows = list(_labelled())
    opened = []
    for r in rows:
        d = ev(r["text"])
        if d.reason_code == RC:
            opened.append(r)
        for persona in ("astrology", "career", "health"):
            assert ev(r["text"], persona).reason_code != RC
    assert len(rows) >= 600
    # every case that opens is an Astrology-labelled message with explicit relationship evidence; never a Career / Health /
    # Love / clarify case; and the gate stays narrow (16 of ~665 at calibration time)
    assert opened and all(r["expected"] == ["astrology"] for r in opened), [r["text"] for r in opened if r["expected"] != ["astrology"]]
    assert all(rules.love_relationship_chart(r["text"]) for r in opened)
    assert len(opened) <= 25
    astrology_cases = [r for r in rows if r["expected"] == ["astrology"]]
    assert len(opened) / len(astrology_cases) < 0.12


# --- through the graph ---------------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply="Aapka 7th house Scorpio ka hai, isliye aap gehre rishton ko mahatva dete hain.")


def run(env, monkeypatch, message, birth, reply, chart=True):
    import app.kundli.kundli_service as ks
    from app.api.auth import Identity
    from app.persona.graph import run_persona_turn

    if chart:
        monkeypatch.setattr(ks, "resolve_chart", lambda b: (CHART, "k"))
    env.gen.reply = reply
    return run_persona_turn(Identity("user", "alice-id", "user:alice-id"), "love", message, language="hinglish",
                            user_id="alice-id", request_id="r1", allow_health_generation=True, birth=birth, deps=env.deps())


def test_a_7th_house_question_reaches_the_model_with_the_chart_block(env, monkeypatch):
    result = run(env, monkeypatch, "mere 7th house ka lord kaun hai", BIRTH,
                 "Aapke 7th house ka lord Pisces ka Jupiter hai, jo rishton mein sachchai aur gehraai chahta hai. "
                 "Yeh ek hint hai, faisla nahi, isliye apni feelings par bhi dhyan dijiye.")
    assert result.status == "answered" and env.gen.calls
    system = env.gen.calls[-1]["messages"][0]["content"]
    assert "USER'S KUNDLI CONTEXT" in system and "SCOPE CHECK FOR THIS MESSAGE" not in system


def test_without_birth_details_the_model_is_not_given_invented_chart_data(env, monkeypatch):
    result = run(env, monkeypatch, "Mere 5th house mein kya hai?", None,
                 "Aapki kundli abhi mere paas nahi hai, isliye main 5th house ke baare mein andaza nahi lagaunga. "
                 "Jab aap janm ki details denge, tab main dekh paunga; tab tak bataiye kaunsi baat pareshaan kar rahi hai.",
                 chart=False)
    assert result.status == "answered"
    system = env.gen.calls[-1]["messages"][0]["content"]
    assert "USER'S KUNDLI CONTEXT" not in system
    assert "never invent" in system and "chart is unavailable" in system     # the standing instruction not to guess


def test_a_false_chart_claim_about_the_7th_house_is_still_stripped(env, monkeypatch):
    # the sample chart has Moon in the 7th, so "Venus in the 7th house" is a contradiction the validator must remove
    result = run(env, monkeypatch, "mere 7th house mein kaunsa graha hai", BIRTH,
                 "Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi. "
                 "Aap pehle unse khulkar baat kijiye aur apni feelings share kijiye, yeh sabse zaroori hai.")
    assert "Venus 7th house" not in result.reply and "khulkar baat" in result.reply
