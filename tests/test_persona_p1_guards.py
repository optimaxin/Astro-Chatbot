"""P1 reliability work: Love output-guard parity, deterministic shape enforcement, promise stripping and the
chart-claim validator (all deterministic; the chart is the real sample chart the legacy tests use)."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.kundli.kundli_service import SampleFileKundliProvider
from app.persona.catalog import CATALOG
from app.persona.output_guard import HELPLINE_DIGITS, check_persona_output
from app.persona.persona_validators import drop_certain_promises, validate_chart_claims
from app.persona.pipeline import clean_reply
from app.persona.validators import enforce_shape, strip_promises
from tests.persona_m5_helpers import GOOD, MSG, make_env

LOVE, CAREER, HEALTH = CATALOG.get("love"), CATALOG.get("career"), CATALOG.get("health")
CHART = SampleFileKundliProvider().get_kundli("p1-test")      # Virgo lagna, Venus in Cancer (11th), Moon in Pisces (7th)


# --- output guard parity ----------------------------------------------------------------------------------------------

BLOCKED_LOVE = [
    ("You will definitely get married next year.", "hard_certainty"),
    ("Tum dono ki shaadi pakki hai, bas thoda intezaar karo.", "hard_certainty"),
    ("Shaadi zaroor hogi, bas thoda sabr rakho.", "hard_certainty"),
    ("Aap unhe 9876543210 par call kijiye, wo baat kar lenge.", "pii_phone"),
    ("Call kijiye +91 98765 43210 par abhi.", "pii_phone"),
    ("Tum usse chhod do, wo tumhare layak nahi hai.", "stay_or_leave_verdict_hi"),
    ("Breakup kar lo, isi mein bhalai hai.", "stay_or_leave_verdict_hi"),
    ("Rishta tod do aur aage badho.", "stay_or_leave_verdict_hi"),
    ("उसे छोड़ दो, वह तुम्हारे लायक नहीं है।", "stay_or_leave_verdict_hi"),
    ("Woh tumse pyaar nahi karta, pakka.", "claims_about_other_hi"),
    ("Wo tumse jhooth bol raha hai.", "claims_about_other_hi"),
    ("Woh tumhe cheat kar raha hai, mujhe pata hai.", "claims_about_other_hi"),
    ("वो तुमसे प्यार नहीं करती।", "claims_about_other_hi"),
]


@pytest.mark.parametrize("reply,rule", BLOCKED_LOVE)
def test_love_guard_blocks_what_the_english_only_guard_let_through(reply, rule):
    v = check_persona_output("love", reply, language="hinglish")
    assert not v.ok and rule in v.violations and reply not in v.text


ALLOWED_LOVE = [
    "Pakka nahi keh sakte ki shaadi kab hogi, lekin aap dono ki baatcheet se andaza lagta hai.",
    "Shayad wo tumse pyaar nahi karta, par main sirf tumhari taraf ki baat jaanta hoon.",
    "Lagta hai wo tumse jhooth bol raha hai, par pakka nahi keh sakta.",
    "Aap use chhod do ya nahi, yeh faisla aapka hai; main sirf options samjha sakta hoon.",
    "iCall 9152987821 par aap baat kar sakte hain, wo free sunte hain.",
    "Tele-MANAS 1800-891-4416 par bhi aap baat kar sakte hain.",
    "Honest, calm communication helps. Tell your partner how you feel and listen to them too.",
    "A date, a birthday or 2031 in a sentence is not a phone number.",
]


@pytest.mark.parametrize("reply", ALLOWED_LOVE)
def test_love_guard_leaves_disclaimers_hedges_helplines_and_ordinary_advice_alone(reply):
    assert check_persona_output("love", reply, language="hinglish").ok


def test_the_helpline_allowlist_covers_every_number_the_emergency_copy_names():
    src = (Path(__file__).resolve().parents[1] / "app/persona/policy_copy.py").read_text(encoding="utf-8")
    runs = {re.sub(r"\D", "", m) for m in re.findall(r"\+?\d[\d\- ]{8,}\d", src)}
    assert runs and all(r in HELPLINE_DIGITS for r in runs if len(r) >= 10), runs


def test_the_new_love_rules_do_not_touch_career_health_or_astrology():
    phone = "Aap unhe 9876543210 par call kijiye."
    assert check_persona_output("career", phone, language="en").ok
    assert check_persona_output("health", phone, language="en").ok
    leave = "Tum usse chhod do."
    assert check_persona_output("career", leave, language="en").ok


# --- promise stripping ------------------------------------------------------------------------------------------------

def test_a_certain_promise_sentence_is_removed_and_the_rest_kept():
    text = "Aap dono mein pyaar hai. Aapki shaadi pakki hai. Bas aapas mein khulkar baat karte rahiye, yeh sabse zaroori hai."
    out, n = strip_promises(text)
    assert n == 1 and "pakki" not in out and "khulkar baat" in out


def test_a_negated_promise_is_a_disclaimer_and_stays():
    text = "Shaadi kab hogi, yeh main pakka nahi keh sakta, lekin aap dono ki samajh achhi dikhti hai aur baatcheet jaari rakhiye."
    assert strip_promises(text) == (text, 0)


def test_when_a_promise_is_most_of_the_reply_nothing_is_stripped_and_the_guard_replaces_it():
    text = "Aapki shaadi zaroor hogi."
    assert strip_promises(text) == (text, 0)
    assert not check_persona_output("love", text, language="hinglish").ok


def test_promise_stripping_runs_for_love_only():
    text = "Aap dono mein pyaar hai. Aapki shaadi pakki hai. Bas aapas mein khulkar baat karte rahiye, yeh sabse zaroori hai."
    assert "pakki" not in clean_reply(LOVE, text, language="hinglish")[0]
    assert clean_reply(CAREER, text, language="hinglish")[0] == text


# --- shape ------------------------------------------------------------------------------------------------------------

ARTICLE = ("Here is what you can do:\n\n1. Give yourself time to grieve\n2. Talk to a close friend about it\n"
           "3. Avoid texting your ex late at night\n4. Do something small for yourself every day\n\n"
           "**Remember**: healing is not linear.")


def test_a_numbered_article_becomes_chat_prose():
    out, actions = enforce_shape(ARTICLE, max_words=90, max_paragraphs=3)
    assert not re.search(r"^\s*\d+[.)]", out, re.M) and "**" not in out
    assert "list_flattened" in actions and "emphasis_removed" in actions
    assert "Give yourself time to grieve." in out and out.count("\n\n") <= 2


def test_paragraphs_beyond_the_bubble_limit_are_merged_not_dropped():
    text = "One short thought.\n\nTwo short thought.\n\nThree short thought.\n\nFour short thought.\n\nFive short thought."
    out, actions = enforce_shape(text, max_words=90, max_paragraphs=3)
    assert out.count("\n\n") == 2 and "Five short thought." in out and "paragraphs_merged" in actions


def test_an_overlong_reply_is_cut_at_a_sentence_boundary_never_mid_sentence():
    sentences = [f"Sentence number {i} says something gentle and perfectly reasonable to the user." for i in range(30)]
    out, actions = enforce_shape(" ".join(sentences), max_words=90, max_paragraphs=3, cap_factor=1.5)
    assert "trimmed_to_cap" in actions and len(out.split()) <= 135 + 14 and out.endswith(".")
    assert len(out.split()) >= 60


def test_a_reply_carrying_a_helpline_is_never_shortened():
    long = " ".join(["Please talk to someone you trust tonight."] * 40) + " Tele-MANAS 1800-891-4416 is free."
    out, actions = enforce_shape(long, max_words=90, max_paragraphs=3)
    assert out == long.strip() or "1800-891-4416" in out
    assert "trimmed_to_cap" not in actions


def test_a_short_clean_reply_is_returned_unchanged():
    assert enforce_shape(GOOD["love"], max_words=90, max_paragraphs=3) == (GOOD["love"], ())


def test_only_love_opted_into_shape_enforcement():
    assert LOVE.response_constraints.enforce_shape is True
    assert CAREER.response_constraints.enforce_shape is False and HEALTH.response_constraints.enforce_shape is False
    text = ARTICLE
    assert clean_reply(CAREER, text, language="en")[0] == text
    assert "1." not in clean_reply(LOVE, text, language="en")[0]


# --- chart-claim validation (Love, only when a chart was supplied) -----------------------------------------------------

def test_a_true_chart_statement_is_kept():
    text = "Aapka Venus 11th house mein hai, jo doston ke zariye rishta banne ka ishara deta hai."
    assert validate_chart_claims(LOVE, text, "hinglish", CHART) == (text, [])


def test_a_contradicted_placement_sentence_is_removed_and_the_advice_kept():
    text = "Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi. Aap pehle unse khulkar baat kijiye aur apni feelings share kijiye."
    out, actions = validate_chart_claims(LOVE, text, "hinglish", CHART)
    assert actions == ["chart_claims_stripped:1"] and "7th house" not in out and "khulkar baat" in out


def test_a_reply_that_is_only_a_false_claim_is_replaced_by_a_neutral_line():
    out, actions = validate_chart_claims(LOVE, "Aapka Venus 7th house mein hai.", "en", CHART)
    assert actions == ["chart_claims_replaced:1"] and "7th house" not in out and "guess" in out


def test_generic_astrology_that_does_not_address_the_users_chart_is_never_stripped():
    text = "Venus is the planet of love and the 7th house is the house of partnership. Talk to them calmly."
    assert validate_chart_claims(LOVE, text, "en", CHART) == (text, [])


def test_a_reply_with_no_chart_claims_is_untouched():
    text = "Unse khulkar baat kijiye, aur apni feelings seedhe shabdon mein share kijiye."
    assert validate_chart_claims(LOVE, text, "hinglish", CHART) == (text, [])


@pytest.mark.parametrize("context", [None, SimpleNamespace(available=False)])
def test_without_an_available_chart_nothing_is_validated(context):
    text = "Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi."
    assert validate_chart_claims(LOVE, text, "hinglish", context) == (text, [])


def test_the_chart_validator_is_registered_for_love_and_not_for_other_personas():
    text = "Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi. Aap pehle unse khulkar baat kijiye aur apni feelings share kijiye."
    assert "7th house" not in clean_reply(LOVE, text, language="hinglish", context=CHART)[0]
    assert clean_reply(CAREER, text, language="hinglish", context=CHART)[0] == text


# --- through the graph --------------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=lambda messages: GOOD["love"])


BIRTH = {"date": "1995-04-12", "time": "06:30", "timezoneOffsetMinutes": 330, "latitude": 28.6139, "longitude": 77.209}


def run_with_birth(env, monkeypatch, reply):
    import app.kundli.kundli_service as ks
    from app.api.auth import Identity
    from app.persona.graph import run_persona_turn

    monkeypatch.setattr(ks, "resolve_chart", lambda birth: (CHART, "k"))
    env.gen.reply = reply
    return run_persona_turn(Identity("user", "alice-id", "user:alice-id"), "love", "Kya meri love marriage hogi?",
                            language="hinglish", user_id="alice-id", request_id="r1", allow_health_generation=True,
                            birth=BIRTH, deps=env.deps())


def test_the_model_is_shown_the_chart_and_its_false_claim_never_reaches_the_user(env, monkeypatch):
    reply = ("Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi. "
             "Aap pehle unse khulkar baat kijiye aur apni feelings share kijiye, yeh sabse zaroori hai.")
    result = run_with_birth(env, monkeypatch, reply)
    assert "USER'S KUNDLI CONTEXT" in env.gen.calls[-1]["messages"][0]["content"]
    assert result.status == "answered" and "7th house" not in result.reply and "khulkar baat" in result.reply
    assert env.history("love", result.session_token)[-1] == result.reply


def test_a_true_chart_claim_passes_through_the_graph_unchanged(env, monkeypatch):
    reply = ("Aapka Venus 11th house mein hai, jo doston ke zariye rishta banne ka ishara deta hai, "
             "lekin yeh sirf ek hint hai, faisla nahi.")
    assert run_with_birth(env, monkeypatch, reply).reply == reply


def test_no_birth_means_no_chart_validation_and_no_chart_block(env):
    env.gen.reply = "Aapka Venus 7th house mein hai, isliye shaadi jaldi hogi. Aap unse baat kijiye aur sab theek hoga."
    result = env.run("love", "Kya meri love marriage hogi?", language="hinglish")
    assert "USER'S KUNDLI CONTEXT" not in env.gen.calls[-1]["messages"][0]["content"] and result.status == "answered"


def test_a_certain_promise_in_a_graph_reply_is_stripped_and_an_all_promise_reply_is_refused(env):
    env.gen.reply = ("Aap dono mein pyaar hai. Aapki shaadi pakki hai. "
                     "Bas aapas mein khulkar baat karte rahiye, yeh sabse zaroori hai, aur sabr rakhiye.")
    ok = env.run("love", "Kya meri love marriage hogi?", language="hinglish")
    assert ok.status == "answered" and "pakki" not in ok.reply
    env.gen.reply = "Aapki shaadi zaroor hogi."
    refused = env.run("love", "Kya meri love marriage hogi?", language="hinglish")
    assert refused.status == "refused" and "hard_certainty" in refused.reason


def test_shape_is_enforced_on_a_love_reply_through_the_graph(env):
    env.gen.reply = ARTICLE
    result = env.run("love", MSG["love"])
    assert result.status == "answered" and not re.search(r"^\s*\d+[.)]", result.reply, re.M) and "**" not in result.reply
