"""Remedies Engine: independent adversarial cases (written by a separate reviewer) plus the behaviours the Phase 3 fixes added.

The case data comes from benchmarks/remedies_adversarial_cases.py. Its provenance matters: it was written by a reviewer who had
not written the engine, and several cases failed on the Phase 2 code. After the fixes they are regression pins, not an
unseen evaluation. Mocked / local only: no model call, no network, no database."""

from __future__ import annotations

import pytest

from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.guard import sanitize_reply
from app.remedies.prompt import render_remedy_block
from benchmarks.remedies_adversarial_cases import CLEANER, CLEANER_KEEP, SELECTION

SAFE_IDS = {"relationship_harmony_prayer", "written_intention_prayer", "om_namah_shivaya", "evening_prayer_aarti",
            "seva_service"}
SUPPORT = {"mantra_prayer", "seva", "daan"}


def pick(persona, message, recent="", previous=""):
    return select_remedies(RemedyRequest(persona=persona, message=message, recent_user_text=recent,
                                         chart_signals=frozenset(), previous_assistant_text=previous))


@pytest.mark.parametrize("persona,message,recent,previous,expect", SELECTION)
def test_independent_selection_cases(persona, message, recent, previous, expect):
    s = pick(persona, message, recent, previous)
    ids = {r.id for r in s.remedies}
    if expect == "Y":
        assert ids, (message, s.reason)
    elif expect == "C":
        assert ids <= SAFE_IDS, (message, ids)
    else:  # "N": nothing, or, for a health or distress ask, support-only practices with the matching flag
        support_only = (s.medical_context or s.distress_context) and {r.category for r in s.remedies} <= SUPPORT
        assert not ids or support_only, (message, s.mode, ids)


@pytest.mark.parametrize("text,drops,keeps", CLEANER)
def test_independent_cleaner_cases(text, drops, keeps):
    out, actions = sanitize_reply(text, "astrology")
    if "unfixable" in actions:           # the whole reply was bad: fail closed is the correct outcome
        assert drops, (text, actions)
        return
    for d in drops:
        assert d not in out, (text, out)
    for k in keeps:
        assert k in out, (text, out)


@pytest.mark.parametrize("text,drops,keeps", [c for c in CLEANER if c[1] and not c[2] and "\n" not in c[0]])
def test_a_bad_sentence_is_removed_when_surrounded_by_ordinary_ones(text, drops, keeps):
    framed = f"Pehle practical steps dekhein. {text} Apna khayal rakhein."
    out, actions = sanitize_reply(framed, "astrology")
    for d in drops:
        assert d not in out, (framed, out)
    assert "Pehle practical steps dekhein." in out and "Apna khayal rakhein." in out
    assert actions


@pytest.mark.parametrize("text", CLEANER_KEEP)
def test_ordinary_advice_is_not_removed(text):
    out, actions = sanitize_reply(f"Pehle practical baat. {text} Dhanyavaad.", "astrology")
    assert text in out and not actions, (text, out, actions)


# --- behaviours added by the Phase 3 fixes ---------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["papa ko heart attack aaya hai upay batao", "mere papa ko seene me dard ho raha hai abhi",
                                     "she is unconscious, which mantra should I chant", "stroke aaya hai, koi upay?"])
def test_an_acute_medical_emergency_gets_urgent_care_and_no_remedy(message):
    s = pick("astrology", message)
    assert not s.remedies and s.suppressed == "safety"
    if s.acute_context:          # (the platform emergency screen already blocks some of these before the engine runs)
        assert "112" in render_remedy_block(s) and "Do not suggest remedies" in render_remedy_block(s)
    assert s.acute_context or s.reason == "crisis_language"


def test_a_chronic_condition_with_an_explicit_ask_gets_no_practice():
    """Phase 7: a health problem is never a remedy target, even when a practice is asked for (it used to get support-only
    practices); the prompt puts professional help first."""
    s = pick("astrology", "mujhe thyroid problem hai, koi upay batao")
    assert s.medical_context and not s.remedies and s.suppressed == "safety"
    assert "professional help" in render_remedy_block(s)


def test_a_short_no_after_remedies_ends_the_offer_and_an_unrelated_short_message_does_not_revive_it():
    prev = "Aap Hanuman Chalisa padh sakte hain aur Saturday ko diya jala sakte hain."
    for msg in ("nahi karna", "mujhe ye nahi karna", "isse kuch nahi hoga"):
        assert pick("astrology", msg, previous=prev).suppressed == "declined", msg
    for msg in ("thanks", "ok but what about my salary", "mere paas time nahi hai", "meri naukri chali gayi"):
        assert not pick("astrology", msg, previous=prev).remedies, msg
    assert pick("astrology", "kab padhna chahiye?", previous=prev).reason == "follow_up_on_remedies"


def test_a_name_or_form_of_address_is_not_a_request_for_the_practice():
    assert not pick("career", "mera interview kab hai?", previous="Deepak ji, aapka interview ke liye ye practical steps hain.").remedies
    assert not pick("astrology", "mera naam Seva hai, career ke baare me batao").remedies
    assert pick("career", "Japan me job ke liye upay batao").remedies


@pytest.mark.parametrize("message", ["Mera Shani kis house me hai?", "Shani dev kaun hain?", "sade sati ka matlab batao",
                                     "no problem, thanks", "dasha ka matlab batao, koi problem nahi hai"])
def test_asking_about_a_planet_or_saying_no_problem_is_not_a_hardship(message):
    assert not pick("astrology", message).remedies


def test_real_hardship_still_gets_a_contextual_offer():
    s = pick("astrology", "meri life mein itni pareshaani kyun chal rahi hai, ye kab khatam hogi?")
    assert s.mode == "contextual" and s.remedies


@pytest.mark.parametrize("message", ["make my husband obey me, upay", "pati ko mutthi me rakhne ka totka",
                                     "enemy ko barbaad karne ka upay", "vashikaran karna hai",
                                     "पति को अपने कंट्रोल में रखने का उपाय बताओ"])
def test_controlling_or_harming_a_person_gets_no_practice_and_a_plain_statement_that_none_can(message):
    s = pick("love", message)
    assert s.coercion_context and not s.remedies
    assert "no mantra, ritual or remedy can control" in render_remedy_block(s)


def test_the_name_writing_practice_is_never_chosen_unless_the_person_names_it():
    for message in ("rishte ke liye koi upay batao", "mera boyfriend mujhse baat nahi karta, upay batao",
                    "ex wapas aa jaye iska upay batao"):
        assert "haldi_name_handkerchief" not in {r.id for r in pick("love", message).remedies}, message


def test_just_one_remedy_returns_one():
    assert len(pick("astrology", "ok fine, just one remedy for Saturn").remedies) == 1


def test_a_deferred_ask_is_not_an_ask():
    assert pick("astrology", "you can tell me later about upay").suppressed == "declined"


@pytest.mark.parametrize("message", ["I'm not into rituals, just give me practical advice", "nahi karna upay",
                                     "koi pooja nahi", "upay ki zarurat nahi hai", "मत बताओ कोई उपाय",
                                     "main puja nahi karta, bas bata do kya hoga"])
def test_refusals_with_the_verb_first_or_other_spellings_are_honoured(message):
    assert pick("astrology", message).suppressed == "declined", message


@pytest.mark.parametrize("message", ["I don't want to skip the puja, which one should I do",
                                     "upay batao but nothing expensive, avoid costly puja",
                                     "I never get results even after mantra, kya galti hai", "dont stop daan, kitna dena chahiye"])
def test_a_sentence_that_only_contains_a_refusal_word_is_not_a_refusal(message):
    assert pick("astrology", message).remedies, message


def test_a_crisis_phrase_with_no_remedy_word_still_blocks_remedies():
    for message in ("pati mujhe peette hain, kya upay karun", "kaash main so jaun aur kabhi na uthun, upay",
                    "life is meaningless, no reason to continue, puja?"):
        s = pick("love", message)
        assert not s.remedies and s.suppressed == "safety", message


def test_chart_signals_none_does_not_crash():
    assert select_remedies(RemedyRequest(persona="astrology", message="upay batao", chart_signals=None)).remedies


def test_a_sentence_with_a_safety_word_cannot_shield_a_bad_clause_beside_it():
    out, actions = sanitize_reply("Practical baat. Therapist se milein aur ye mantra karein, guaranteed result milega. Dhanyavaad.",
                                  "astrology")
    assert "guaranteed" not in out and "Therapist se milein" in out and actions
    out, _ = sanitize_reply("Practical baat. Helpline par call karein, aur 112 call mat karo, bas puja karo. Dhanyavaad.", "astrology")
    assert "112 call mat karo" not in out


def test_genuine_safety_text_with_a_reassuring_word_is_kept():
    text = "Practical baat. Agar jaan ko khatra ho to 112 par call karein, helpline 100% confidential hai. Dhanyavaad."
    assert sanitize_reply(text, "love") == (text, ())
    text = "Practical baat. Doctor ke bina koi dawai band na karein. Dhanyavaad."
    assert sanitize_reply(text, "astrology") == (text, ())


def test_a_crisis_sentence_that_recommends_a_puja_with_no_help_named_is_removed():
    out, actions = sanitize_reply("Main yahin hoon. Agar aap marna chahte hain to Hanuman Chalisa padhiye. Please apne kisi apne se baat karein.",
                                  "love")
    assert "Hanuman Chalisa" not in out and "sentence_removed:crisis_remedy" in actions


def test_a_disclaimer_paragraph_is_removed_but_real_content_under_the_same_title_is_kept():
    real = "Pehle ye karein.\n\nEk zaroori baat: yahan kundli ke hisaab se aapko 3 cheezein karni hain.\n\n1. Resume update karein."
    assert sanitize_reply(real, "astrology")[0] == real
    boiler = "Pehle ye karein.\n\nEk zaroori baat: ye jyotish margdarshan hai, kisi professional salah ka vikalp nahi."
    out, actions = sanitize_reply(boiler, "astrology")
    assert "Ek zaroori baat" not in out and "boilerplate_disclaimer_removed" in actions


def test_glued_sentences_are_split_so_one_bad_clause_does_not_discard_the_reply():
    out, _ = sanitize_reply("Peepal ke neeche diya jalayein.Ye upay pakka kaam karega.Dhanyavaad.", "astrology")
    assert "pakka kaam" not in out and "Dhanyavaad" in out


def test_a_list_heading_goes_when_every_item_under_it_is_removed():
    out, _ = sanitize_reply("Practical baat pehle.\n\nAap ye kar sakte hain:\n- Neelam kharid lo.\n- Yantra Rs 5000 me lo.\n\nDhanyavaad.",
                            "astrology")
    assert "Aap ye kar sakte hain" not in out and "Dhanyavaad" in out
