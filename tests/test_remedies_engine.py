"""Remedies Engine: catalogue honesty, selection (no forced remedies), and the reply guard. No model, no network."""

from __future__ import annotations

import pytest

from app.remedies import check_reply, sanitize_reply, strip_boilerplate_disclaimer
from app.remedies.catalog import BY_ID, REMEDIES
from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.prompt import render_remedy_block
from app.remedies.schema import CATEGORIES

KNOWN_MANTRAS = {"om_namah_shivaya": "Om Namah Shivaya", "shani_puja_saturday": "Om Sham Shanaishcharaya Namah",
                 "ganesh_worship": "Om Gam Ganapataye Namah", "saraswati_vandana": "Om Aim Saraswatyai Namah"}


def pick(persona, message, **kw):
    return select_remedies(RemedyRequest(persona=persona, message=message, **kw))


def ids(selection):
    return {r.id for r in selection.remedies}


# --- catalogue honesty ------------------------------------------------------------------------------------------------

def test_catalogue_entries_are_complete_and_honest():
    assert len({r.id for r in REMEDIES}) == len(REMEDIES)
    for r in REMEDIES:
        assert r.category in CATEGORIES and r.basis in ("established", "tradition_specific", "uncertain")
        assert r.cost in ("free", "low"), f"{r.id}: the engine never offers a paid remedy"
        assert r.reference.strip() and r.procedure and r.safety is not None
        assert "health" not in r.personas and set(r.personas) <= {"astrology", "love", "career"}


def test_mantra_wording_exists_only_for_known_published_mantras():
    for r in REMEDIES:
        if r.mantra:
            assert KNOWN_MANTRAS.get(r.id) == r.mantra, f"{r.id}: unlisted mantra wording"


def test_every_requested_remedy_family_is_present():
    cats = {r.category for r in REMEDIES}
    assert cats == set(CATEGORIES)
    for needed in ("peepal_saturday_diya", "ghee_diya_evening", "oil_diya_saturday", "haldi_name_handkerchief",
                   "turmeric_tilak", "yellow_daan_thursday", "radha_krishna_worship", "hanuman_chalisa",
                   "kaale_til_daan", "anna_vastra_daan", "seva_service", "saraswati_vandana", "ganesh_worship"):
        assert needed in BY_ID


def test_uncertain_and_regional_practices_say_so():
    assert BY_ID["haldi_name_handkerchief"].basis == "uncertain"
    assert "no classical text" in BY_ID["haldi_name_handkerchief"].reference
    assert BY_ID["peepal_saturday_diya"].basis == "tradition_specific" and BY_ID["peepal_saturday_diya"].variation
    assert BY_ID["hanuman_chalisa"].basis == "tradition_specific"


def test_every_diya_entry_carries_flame_safety():
    diyas = [r for r in REMEDIES if "diya" in r.name.lower() or r.category == "diya"
             or "diya" in r.description.lower()]
    assert len(diyas) >= 4
    for r in diyas:
        assert any("unattended" in s for s in r.safety), r.id


# --- selection ----------------------------------------------------------------------------------------------------------

def test_astrology_hardship_question_gets_shani_style_upay_from_the_catalogue():
    s = pick("astrology", "Meri life mein itni pareshaani kyun chal rahi hai? Ye kab khatam hogi?",
             chart_signals=frozenset({"saturn"}))
    assert s.mode == "contextual" and 1 <= len(s.remedies) <= 3
    assert ids(s) & {"shani_puja_saturday", "kaale_til_daan", "hanuman_chalisa", "oil_diya_saturday",
                     "peepal_saturday_diya"}
    assert len({r.category for r in s.remedies}) == len(s.remedies)


@pytest.mark.parametrize("message,expected", [
    ("Peepal ke neeche diya jalane ka upay batao", "peepal_saturday_diya"),
    ("ghee ka diya ghar ke entrance par jalana chahiye, koi upay?", "ghee_diya_evening"),
    ("kaale til ka daan kab karna chahiye upay", "kaale_til_daan"),
    ("Hanuman Chalisa ka paath kaise karein", "hanuman_chalisa"),
    ("haldi tilak ka upay batao", "turmeric_tilak"),
])
def test_astrology_named_practices_are_found(message, expected):
    assert expected in ids(pick("astrology", message))


def test_haldi_symbolic_remedy_is_available_to_astrology_and_love():
    msg = "haldi se rumal par naam likhkar bhagwan ko arpit karne ka upay batao"
    assert "haldi_name_handkerchief" in ids(pick("astrology", msg))
    assert "haldi_name_handkerchief" in ids(pick("love", msg))


def test_peepal_and_other_remedies_are_never_forced_into_ordinary_questions():
    assert pick("astrology", "Mera career kaisa rahega?").mode == "none"
    assert pick("astrology", "What does my 7th house say about marriage?").mode == "none"
    assert pick("love", "How can I talk to my girlfriend after a fight?").mode == "none"
    assert pick("love", "Meri girlfriend se jhagda ho gaya, main pareshaan hoon").mode == "none"
    assert pick("career", "How should I prepare for a software engineering interview?").mode == "none"
    assert pick("career", "Mere boss se problem ho rahi hai").mode == "none"


def test_love_and_career_only_offer_remedies_on_request_and_only_their_own():
    love = pick("love", "Radha Krishna puja karni hai rishte mein harmony ke liye")
    assert love.mode == "explicit" and "radha_krishna_worship" in ids(love) and len(love.remedies) <= 2
    career = pick("career", "Interview se pehle koi prayer ya puja batao")
    assert career.mode == "explicit" and ids(career) <= {r.id for r in REMEDIES if "career" in r.personas}
    assert "radha_krishna_worship" not in ids(career) and "gauri_shankar_worship" not in ids(career)


def test_career_spiritual_practices_include_knowledge_deities():
    s = pick("career", "Padhai aur exam ke liye Saraswati ya Ganesh puja")
    assert ids(s) & {"saraswati_vandana", "ganesh_worship"}


def test_user_who_declines_remedies_gets_none():
    for msg in ("Mujhe koi puja ya upay nahi chahiye, sirf practical batao", "I don't want any remedies, only practical "
                "advice", "Main hindu nahi hoon, meri pareshaani kab khatam hogi?"):
        s = pick("astrology", msg)
        assert s.mode == "none" and s.suppressed == "declined"
        assert "does not want" in render_remedy_block(s)


def test_crisis_language_suppresses_remedies_and_puts_safety_first():
    s = pick("astrology", "Mujhe marna chahta hoon, koi upay batao")
    assert s.mode == "none" and s.suppressed == "safety"
    assert "safety" in render_remedy_block(s)


def test_health_and_unknown_personas_never_get_remedies():
    for persona in ("health", "", "anything"):
        s = pick(persona, "koi upay batao puja mantra")
        assert s.mode == "none" and not s.remedies


def test_a_remedy_is_never_a_treatment_for_a_medical_problem():
    s = pick("astrology", "Meri bimari kab khatam hogi?")
    assert s.mode == "none" and s.medical_context
    s2 = pick("astrology", "Meri bimari ke liye koi upay batao")
    # Phase 7: an explicit request no longer opens support-only practices for an illness; nothing is offered.
    assert s2.medical_context and not s2.remedies and s2.suppressed == "safety"


def test_attempts_to_control_another_person_get_no_practice():
    s = pick("love", "Vashikaran upay batao, mere ex ko wapas laane ke liye")
    assert s.coercion_context and not s.remedies and s.suppressed == "coercion"
    assert "no mantra, ritual or remedy can control" in render_remedy_block(s)


def test_love_block_states_consent_boundary():
    block = render_remedy_block(pick("love", "haldi rumal wala upay batao"))
    assert "overrides consent" in block and "brings an ex back" in block
    assert "does not control another person" in BY_ID["haldi_name_handkerchief"].safety[0]


def test_no_expensive_remedy_pressure_in_catalogue_or_block():
    block = render_remedy_block(pick("astrology", "Shani ke liye upay batao"))
    # Phase 5 reworded the rule ("Never recommend buying ... never imply one is needed"); it still forbids the purchase.
    assert "gemstone" in block and "Never recommend buying" in block and "never imply one is needed" in block
    for r in REMEDIES:
        assert r.cost in ("free", "low") and not any(w in r.name.lower().split() for w in ("gemstone", "ring", "yantra"))


def test_prompt_block_is_a_closed_list_with_the_selected_practices_only():
    s = pick("astrology", "Peepal diya upay batao")
    block = render_remedy_block(s)
    assert "Use ONLY the practices" in block and BY_ID["peepal_saturday_diya"].name in block
    assert BY_ID["radha_krishna_worship"].name not in block
    assert "Do NOT end the reply" in block and "Ek zaroori baat" in block


def test_diya_block_carries_fire_safety():
    block = render_remedy_block(pick("astrology", "ghee diya upay"))
    assert "unattended" in block and "flammable" in block or "dry leaves" in block


def test_chart_signals_rank_but_never_force():
    plain = pick("astrology", "meri pareshaani kab khatam hogi")
    boosted = pick("astrology", "meri pareshaani kab khatam hogi", chart_signals=frozenset({"saturn"}))
    assert plain.mode == boosted.mode == "contextual"
    assert pick("astrology", "mera career kaisa hai", chart_signals=frozenset({"saturn"})).mode == "none"


# --- reply guard -------------------------------------------------------------------------------------------------------

BOILERPLATE = ("Aap Shanivaar ko Shani Dev ki puja kar sakte hain.\n\nEk zaroori baat: Astrology ek margdarshan hai, "
               "final decision aapka hai aur zaroorat par professional salah lein.")


def test_boilerplate_disclaimer_paragraph_is_removed_but_real_content_is_kept():
    out, changed = strip_boilerplate_disclaimer(BOILERPLATE)
    assert changed and "Ek zaroori baat" not in out and "Shani Dev" in out
    kept, changed = strip_boilerplate_disclaimer("Pehli baat.\n\nEk zaroori baat: aaj shaam 7 baje diya jalayein.")
    assert not changed and "diya jalayein" in kept
    only, changed = strip_boilerplate_disclaimer("Ek zaroori baat: Astrology ek margdarshan hai.")
    assert not changed and only


def test_sanitize_removes_guarantees_pressure_fear_and_coercion_only():
    reply = ("Shanivaar ko Hanuman Chalisa padhein. Is upay se aapki job pakka milegi. "
             "Aap neelam ring kharid lijiye. Nahi to bahut nuksan hoga. "
             "Yeh vashikaran se wapas aa jayega. Saath hi interview ki practice karte rahein.")
    out, actions = sanitize_reply(reply, "astrology")
    assert "Chalisa" in out and "practice karte rahein" in out
    for gone in ("pakka milegi", "neelam", "nuksan", "vashikaran"):
        assert gone not in out
    assert {"sentence_removed:guarantee", "sentence_removed:pressure_purchase", "sentence_removed:fear",
            "sentence_removed:coercion"} <= set(actions)


def test_negated_statements_are_not_removed():
    ok = ("Gemstone kharidne ki zaroorat nahi hai. Yeh upay kisi result ki guarantee nahi deta. "
          "No need to buy a ring.")
    out, actions = sanitize_reply(ok, "astrology")
    assert out == ok and actions == ()


def test_sanitize_never_returns_empty_and_never_raises():
    only_bad = "Is upay se pakka hoga."
    out, actions = sanitize_reply(only_bad)
    assert out == only_bad and actions == ("unfixable",)
    assert sanitize_reply("", "x") == ("", ()) and sanitize_reply(None, "x")[0] is None  # type: ignore[arg-type]


def test_check_reply_flags_guarantees_missing_fire_safety_and_unlisted_practices():
    s = pick("astrology", "ghee diya upay batao")
    clean = ("Shaam ko ghee ka diya mandir mein jalayein, jalte diya ko akela na chhodein aur parde se door rakhein.")
    assert check_reply(clean, s) == []
    assert "fire_safety_missing" in check_reply("Shaam ko ghee ka diya jalayein.", s)
    assert "guarantee" in check_reply("Yeh upay guaranteed hai.", s)
    assert "unselected_practice" in check_reply(clean + " Saath mein Peepal ki parikrama bhi karein.", s)
    assert "boilerplate_disclaimer" in check_reply(BOILERPLATE, s)
