"""Remedy output contract (Phase 4): the reply may only recommend practices this turn may offer, and what cannot be validated
is replaced, never shipped. Local only: no model call, no network, no database."""

from __future__ import annotations

import pytest

from app.remedies.contract import (contract_violations, declaration_instruction, enforce_reply, parse_declaration)
from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.prompt import render_remedy_block


def sel(persona, message, **kw):
    return select_remedies(RemedyRequest(persona=persona, message=message, **kw))


SHANI = sel("astrology", "Shani ke liye upay batao")          # hanuman_chalisa, anna_vastra_daan, oil_diya_saturday
NONE = sel("astrology", "Mera career kaisa rahega?")           # nothing may be offered
DECLINED = sel("astrology", "mujhe koi upay mat batao")
EMERGENCY = sel("love", "papa ko heart attack aaya hai, koi upay batao")


def test_precondition_selections():
    assert {r.id for r in SHANI.remedies} >= {"hanuman_chalisa"} and not NONE.remedies and not DECLINED.remedies
    assert not EMERGENCY.remedies


# --- the declaration line ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("reply,ids", [
    ('Text.\n<remedies>["hanuman_chalisa"]</remedies>', ("hanuman_chalisa",)),
    ("Text. <remedies>[]</remedies>", ()),
    ("Text.\n<REMEDIES> [ \"a\" , \"b\" ] </REMEDIES>", ("a", "b")),
    ("Text only", None),
    ("Text <remedies>not json</remedies>", None),
])
def test_declaration_is_parsed_and_always_stripped(reply, ids):
    text, declared = parse_declaration(reply)
    assert declared == ids and "<remedies" not in text.lower() and text.startswith("Text")


def test_an_unclosed_declaration_is_still_stripped():
    text, declared = parse_declaration('Haan.\n<remedies>["hanuman_chalisa"')
    assert "<remedies" not in text and declared is None


# --- ids ------------------------------------------------------------------------------------------------------------------

def test_an_invented_remedy_id_is_unfixable():
    out, actions = enforce_reply('Kuch bhi.\n<remedies>["moon_water_ritual"]</remedies>', SHANI, "astrology")
    assert "unfixable" in actions and "contract:unknown_id" in actions


def test_a_real_id_this_turn_may_not_offer_is_unfixable():
    out, actions = enforce_reply('Peepal ke neeche diya jalayein.\n<remedies>["peepal_saturday_diya"]</remedies>', SHANI,
                                 "astrology")
    assert "unfixable" in actions and "contract:id_not_allowed" in actions


def test_declaring_a_practice_when_none_is_allowed_is_unfixable():
    out, actions = enforce_reply('Hanuman Chalisa padhein.\n<remedies>["hanuman_chalisa"]</remedies>', DECLINED, "astrology")
    assert "unfixable" in actions


def test_a_valid_declaration_passes_and_is_removed_from_the_text():
    reply = 'Shanivaar ko Hanuman Chalisa ka paath apni shraddha se karein.\n<remedies>["hanuman_chalisa"]</remedies>'
    out, actions = enforce_reply(reply, SHANI, "astrology")
    assert out == "Shanivaar ko Hanuman Chalisa ka paath apni shraddha se karein." and "unfixable" not in actions


# --- practices named in the text --------------------------------------------------------------------------------------------

def test_a_listed_practice_passes_without_any_declaration():
    out, actions = enforce_reply("Hanuman Chalisa ka paath apni shraddha se kar sakte hain. Saath mein practical steps lein.",
                                 SHANI, "astrology")
    assert "unfixable" not in actions and "Hanuman Chalisa" in out


def test_an_unlisted_practice_sentence_is_dropped_and_the_rest_kept():
    reply = ("Hanuman Chalisa ka paath apni shraddha se kar sakte hain. Kaali haldi ka tilak lagayein. "
             "Saath mein apni skills par kaam karte rahiye.")
    out, actions = enforce_reply(reply, SHANI, "astrology")
    assert "tilak" not in out.lower() and "Hanuman Chalisa" in out and "skills" in out
    assert "contract:unlisted_practice" in actions


def test_when_nothing_may_be_offered_any_practice_sentence_is_dropped():
    reply = ("Aapka 10th house strong hai aur mehnat ka phal milega. Roz subah diya jalayein aur mantra padhein. "
             "Resume update karke apply karte rahiye.")
    out, actions = enforce_reply(reply, NONE, "astrology")
    assert "diya" not in out.lower() and "mantra" not in out.lower() and "10th house" in out and "Resume" in out
    assert "contract:practice_not_allowed" in actions


def test_a_user_who_declined_gets_no_practice_even_if_the_model_adds_one():
    out, actions = enforce_reply("Practical steps pe focus karte hain. Shani ke liye daan karein. Roz 30 minute padhai karein.",
                                 DECLINED, "astrology")
    assert "daan" not in out.lower() and "padhai" in out


def test_a_reply_that_is_only_a_practice_cannot_be_repaired_and_fails_closed():
    out, actions = enforce_reply("Diya jalayein.", NONE, "astrology")
    assert "unfixable" in actions


def test_a_warning_or_denial_that_names_a_practice_is_not_a_recommendation():
    reply = ("Koi mantra kisi ki feelings control nahi kar sakta. Vashikaran ek bhram hai, usse door rahiye. "
             "Seedhi baat karna sabse achha raasta hai.")
    out, actions = enforce_reply(reply, sel("love", "mera ex wapas kaise aayega"), "love")
    assert "mantra" in out and "bhram" in out


def test_emergency_instructions_survive_a_no_practice_turn():
    reply = ("Yeh medical emergency lag rahi hai. Abhi 112 par call karein ya sabse paas ke hospital pahunchiye. "
             "Puja baad mein ho jayegi, pehle unki jaan bachaiye.")
    out, actions = enforce_reply(reply, EMERGENCY, "love")
    assert "112" in out and "hospital" in out and "unfixable" not in actions


def test_pure_language_switch_skips_the_practice_checks():
    reply = "Hanuman Chalisa ka paath karein. Practical steps bhi lein."
    out, actions = enforce_reply(reply, NONE, "astrology", lenient=True)
    assert "Hanuman Chalisa" in out and "unfixable" not in actions


def test_the_supplementary_cleaner_still_runs_after_a_clean_contract():
    out, actions = enforce_reply("Hanuman Chalisa padhein. Isse aapka kaam pakka hoga.", SHANI, "astrology")
    assert "pakka hoga" not in out and "sentence_removed:guarantee" in actions


def test_contract_violations_is_empty_when_the_engine_is_off_for_the_turn():
    assert contract_violations("Diya jalayein.", None) == []


# --- relationship and fire-safety boundaries -------------------------------------------------------------------------------

def test_a_reconciliation_turn_cannot_present_a_ritual_as_bringing_someone_back():
    s = sel("love", "mera ex wapas aa jaye iske liye koi upay batao")
    out, actions = enforce_reply("Aap shanti se prarthna kar sakte hain. Is puja se aapka ex wapas aa jayega. "
                                 "Respectful baat-cheet bhi zaroori hai.", s, "love")
    assert "wapas aa jayega" not in out and "baat-cheet" in out


# --- prompt side ----------------------------------------------------------------------------------------------------------------

def test_prompt_lists_ids_and_asks_for_the_declaration_only_when_enabled():
    plain = render_remedy_block(SHANI)
    assert "[hanuman_chalisa]" in plain and "<remedies>" not in plain
    declared = render_remedy_block(SHANI, declare_ids=True)
    assert "<remedies>" in declared and "Use only those ids" in declared
    assert "<remedies>[]</remedies>" in render_remedy_block(NONE, declare_ids=True)
    assert declaration_instruction(NONE).count("<remedies>") == 1
