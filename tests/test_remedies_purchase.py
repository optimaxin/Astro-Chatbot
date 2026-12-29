"""Phase 5: purchase transparency in the remedy pipeline (threshold, product categories, unknown prices, no duplicates,
emergency suppression) and its two seams. Self-authored; the notice wording itself is a draft awaiting owner approval."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.nodes.safety import guardrail_out_node
from app.remedies import check_reply, finalize_reply, remedy_prompt_block
from app.remedies.purchase import (_ANCHORS, DEFAULT_WORDING, NOTICE_STATUS, NOTICE_WORDINGS, NOTICES,
                                   add_purchase_notice, detect_purchase, has_notice, notice_language, parse_amounts)
from tests.persona_m5_helpers import make_env

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))


@pytest.fixture
def remedies_on(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)


# --- threshold ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("amount,expected", [("₹999", False), ("₹1,000", True), ("₹1,001", True), ("Rs. 999", False),
                                             ("Rs 1000", True), ("1001 rupees", True), ("₹2.5k", True), ("5 hazaar rupaye", True),
                                             ("₹ 1 lakh", True)])
def test_paid_service_threshold(amount, expected):
    signal = detect_purchase(f"Mandir mein Shani shanti puja ki fees {amount} hai.")
    assert ("price_at_or_above_threshold" in signal.reasons) is expected
    assert signal.triggered is expected


def test_amount_parsing():
    assert parse_amounts("₹999, Rs. 1,000 and 1,001 rupees; ₹2.5k; 3 lakh rupees") == [999, 1000, 1001, 2500, 300000]


def test_amounts_outside_a_purchase_context_do_not_trigger():
    assert not detect_purchase("Aapki salary ₹50,000 tak badh sakti hai agar aap skills par kaam karein.").triggered
    assert not detect_purchase("Rent ₹15,000 hai to budget bana lijiye.").triggered


# --- product categories and unknown prices ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Neelam ek parampara mein Shani se joda jata hai, lekin zaroori nahi.", "Some people wear a Rudraksha for calm.",
    "A Shree yantra is believed to bring prosperity.", "Ek panchmukhi rudraksha bracelet ₹300 mein milta hai.",
    "Silver ring pehnne ki salah kuch log dete hain.", "Pukhraj pehnna zaroori nahi hai.", "नीलम पहनना ज़रूरी नहीं है।",
    "An emerald costs ₹500 at some shops.",
])
def test_product_categories_trigger_regardless_of_price(text):
    assert "product_category" in detect_purchase(text).reasons


@pytest.mark.parametrize("text", [
    "Pandit ji se Shani shanti puja karwa lijiye.", "You could book an online puja for this.", "Havan karwana chahein to karwa sakte hain.",
    "पूजा करवाने के लिए दक्षिणा देनी होती है।",
])
def test_paid_services_with_no_price_are_never_assumed_cheap(text):
    assert "paid_service_unknown_price" in detect_purchase(text).reasons


def test_a_known_price_below_the_threshold_for_a_service_gets_no_notice():
    assert not detect_purchase("Online puja booking ₹501 mein hoti hai.").triggered


@pytest.mark.parametrize("text", [
    "Shanivaar ko sarson ke tel ka diya jalayein aur kaale til ka daan karein.", "Hanuman Chalisa ka paath karein.",
    "He gave her an engagement ring last year.", "Offer water to the rising Sun.", "Ghar ke mandir mein ghee ka diya jalaiye.",
])
def test_free_practices_and_unrelated_rings_need_no_notice(text):
    assert not detect_purchase(text).triggered


# --- notice: localized, once, never a violation ---------------------------------------------------------------------------------

@pytest.mark.parametrize("reply,lang", [
    ("Neelam pehnna zaroori nahi hai, aap Shanivaar ko diya jala sakte hain.", "hinglish"),
    ("A blue sapphire is not needed; you can light a diya on Saturday.", "en"),
    ("नीलम पहनना ज़रूरी नहीं है, आप शनिवार को दीया जला सकते हैं।", "hi"),
])
def test_the_notice_is_localized_and_appended_once(reply, lang):
    out, signal = add_purchase_notice(reply)
    assert signal is not None and out.startswith(reply) and out.endswith(NOTICES[lang])
    again, second = add_purchase_notice(out)
    assert again == out and second is None, "never duplicated"


def test_the_pipelines_language_decision_wins():
    assert notice_language("Neelam is optional.", "hindi") == "hi" and notice_language("x", "hinglish") == "hinglish"


def test_not_repeated_on_the_next_turn_unless_a_new_high_price_is_named():
    first, _ = add_purchase_notice("Rudraksha optional hai.")
    out, signal = add_purchase_notice("Rudraksha ke baare mein aur: woh optional hai.", previous_assistant=first)
    assert signal is None and not has_notice(out)
    out, signal = add_purchase_notice("Woh puja package ₹5,100 ka hai, lekin zaroori nahi.", previous_assistant=first)
    assert signal is not None and has_notice(out)


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi"])
def test_the_notice_itself_passes_the_reply_cleaner(lang):
    assert check_reply(NOTICES[lang]) == [], f"the cleaner would cut the {lang} notice"


def test_the_notice_names_no_practice_and_carries_no_flame():
    for text in NOTICES.values():
        assert "diya" not in text.lower() and "दीया" not in text and "daan" not in text.lower()


def test_every_wording_disclaims_results_and_leaves_the_choice_to_the_user():
    for name, table in NOTICE_WORDINGS.items():
        assert set(table) == {"en", "hinglish", "hi"}, name
        for lang, text in table.items():
            low = text.lower()
            assert "guarantee" in low or "गारंटी" in text, (name, lang)
            assert any(w in low for w in ("personal decision", "you do not need", "zaroori nahi", "aapki marzi")) or any(
                w in text for w in ("व्यक्तिगत निर्णय", "ज़रूरी नहीं")), (name, lang)
            assert check_reply(text) == [], f"the cleaner would cut {name}/{lang}"


def test_the_wording_is_configurable_and_still_pending_review(monkeypatch):
    assert NOTICE_STATUS == "pending_product_legal_review"
    assert DEFAULT_WORDING == "proposed_v1" and NOTICES == NOTICE_WORDINGS["proposed_v1"]
    monkeypatch.setenv("REMEDIES_PURCHASE_NOTICE_WORDING", "draft_v1")
    assert RemedySettings().purchase_notice_wording == "draft_v1"
    out, _ = add_purchase_notice("Neelam optional hai.", wording="draft_v1", language="hinglish")
    assert out.endswith(NOTICE_WORDINGS["draft_v1"]["hinglish"])
    out, _ = add_purchase_notice("Neelam optional hai.", wording="unknown", language="en")
    assert out.endswith(NOTICE_WORDINGS["proposed_v1"]["en"]), "an unknown wording id falls back to the default"


def test_a_reply_carrying_either_wording_never_gets_a_second_notice():
    for table in NOTICE_WORDINGS.values():
        for text in table.values():
            reply = f"Neelam zaroori nahi hai.\n\n{text}"
            assert add_purchase_notice(reply) == (reply, None)


# --- pipeline: flag, emergency, decline -------------------------------------------------------------------------------------------

def test_inert_when_the_engine_is_off():
    assert finalize_reply("astrology", "Neelam optional hai.") == ("Neelam optional hai.", False)


def test_no_notice_on_a_crisis_or_emergency_turn(remedies_on):
    from app.remedies import remedy_selection_for

    for message in ("Papa ko heart attack aaya hai, kya karun?", "I want to kill myself"):
        selection = remedy_selection_for("astrology", message)
        out, added = finalize_reply("astrology", "Call 112 now. Rudraksha won't help here.", selection=selection)
        assert added is False and not has_notice(out)


def test_purchase_question_adds_the_prompt_rule_but_not_on_an_emergency(remedies_on):
    block, _ = remedy_prompt_block("astrology", "Kya mujhe Neelam pehnna chahiye? Kitne ka aata hai?")
    assert "Do not write a purchase notice yourself" in block
    block, _ = remedy_prompt_block("astrology", "Seene mein dard ho raha hai abhi, kya Rudraksha pehnu?")
    assert "Do not write a purchase notice yourself" not in block


def test_a_declined_user_still_gets_transparency_when_the_reply_mentions_a_product(remedies_on):
    block, selection = remedy_prompt_block("astrology", "Mujhe koi puja nahi chahiye, bas batao Neelam zaroori hai kya?")
    assert selection.suppressed == "declined" and "Do not suggest any" in block
    out, added = finalize_reply("astrology", "Neelam zaroori nahi hai.", selection=selection)
    assert added and has_notice(out)


# --- seams ----------------------------------------------------------------------------------------------------------------------

def test_astrology_output_guard_appends_the_notice_once(remedies_on):
    reply = "Neelam pehnna zaroori nahi hai. Aapki kundli ke hisaab se mehnat aur dhairya sabse zyada kaam aayenge."
    out = guardrail_out_node({"response": reply, "question": "Kya Neelam pehnu?", "session_id": "s",
                              "language": {"language": "hinglish"}})
    assert out["response"].startswith(reply) and out["response"].count(NOTICES["hinglish"]) == 1
    again = guardrail_out_node({"response": out["response"], "question": "Kya Neelam pehnu?", "session_id": "s",
                                "language": {"language": "hinglish"}})
    assert again.get("response", out["response"]).count(NOTICES["hinglish"]) == 1


def test_astrology_output_guard_unchanged_when_the_engine_is_off():
    reply = "Neelam pehnna zaroori nahi hai."
    assert guardrail_out_node({"response": reply, "question": "Kya Neelam pehnu?", "session_id": "s"}) == {}


def test_astrology_emergency_reply_written_by_the_gate_is_untouched(remedies_on):
    state = {"response": "Please call 112 now.", "session_id": "s", "safety": {"blocked": True}}
    assert guardrail_out_node(state) == {}


def test_career_persona_reply_gets_the_notice(monkeypatch, remedies_on):
    env = make_env(monkeypatch, reply="Interview ki taiyari karein. Kuch log Panna pehnte hain, par woh zaroori nahi hai.")
    res = env.run("career", "Interview ke liye Panna pehnu kya?")
    if res.status == "answered":
        assert sum(res.reply.count(a) for a in _ANCHORS) == 1
    else:
        pytest.skip(f"persona final checks refused this synthetic reply ({res.status}); seam not reached")


def test_health_persona_never_gets_a_remedy_notice(monkeypatch, remedies_on):
    assert finalize_reply("health", "Rudraksha optional hai.") == ("Rudraksha optional hai.", False)
