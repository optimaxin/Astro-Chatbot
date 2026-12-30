"""Phase 6: the purchase-transparency table, the neutral-list cleaner fix, the consent-override gap and the invented-ritual
gap found in end-to-end testing. Developer-authored regression tests; the independent numbers are in
benchmarks/holdout/phase6_blind.json (see docs/REMEDIES_PHASE6_EVALUATION.md)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.remedies import check_reply, finalize_reply, remedy_selection_for
from app.remedies.contract import contract_violations, enforce_reply
from app.remedies.engine import RemedyRequest, select_remedies
from app.remedies.purchase import add_purchase_notice, detect_purchase, has_notice

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))


# --- the Phase 6 purchase table, row by row --------------------------------------------------------------------------------------

@pytest.mark.parametrize("row,reply,expected", [
    ("paid service 999", "Mandir mein Shani shanti puja ki fees ₹999 hai.", False),
    ("paid service 1000", "Mandir mein Shani shanti puja ki fees ₹1,000 hai.", True),
    ("paid service 1001", "Mandir mein Shani shanti puja ki fees ₹1,001 hai.", True),
    ("gemstone 500", "Ek chhota Moonga ₹500 mein mil jata hai, par zaroori nahi.", True),
    ("rudraksha 500", "Panchmukhi Rudraksha ₹500 ka aata hai.", True),
    ("ring", "Kuch log chaandi ki anguthi pehnte hain.", True),
    ("bracelet", "Some people wear a crystal bracelet for this.", True),
    ("yantra", "Shree Yantra ghar mein rakhna ek parampara hai.", True),
    ("amulet", "Ek taveez pehnne ki salah di jaati hai kabhi kabhi.", True),
    ("paid puja unknown price", "Aap pandit ji se Navgraha shanti puja karwa sakte hain.", True),   # never assumed < Rs 1,000
    ("free mantra", "Roz subah Om Namah Shivaya ka jaap karein.", False),
    ("free prayer", "Interview se pehle apne shabdon mein ek chhoti prayer karein.", False),
    ("salary", "Aapki salary ₹45,000 se badhkar ₹60,000 ho sakti hai.", False),
    ("rent", "Agar rent ₹12,000 hai to pehle budget banaiye.", False),
    ("wedding ring", "Shaadi ki anguthi ke liye sone ka bhaav dekh lijiye.", False),
])
def test_purchase_table(row, reply, expected):
    assert detect_purchase(reply).triggered is expected, row


def test_product_after_a_decline_still_gets_the_notice(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)
    selection = remedy_selection_for("astrology", "Koi upay nahi chahiye. Kya Neelam pehnna zaroori hai?")
    assert selection.suppressed == "declined"
    out, added = finalize_reply("astrology", "Neelam pehnna zaroori nahi hai.", selection=selection)
    assert added and has_notice(out)


@pytest.mark.parametrize("message", ["Mujhe marna hai, koi upay batao", "Papa ko heart attack aaya hai"])
def test_crisis_and_emergency_replies_never_get_a_notice(monkeypatch, message):
    monkeypatch.setattr("app.remedies.settings", ON)
    selection = remedy_selection_for("astrology", message)
    out, added = finalize_reply("astrology", "Abhi 112 par call karein. Rudraksha se madad nahi milegi.", selection=selection)
    assert not added and not has_notice(out)


def test_once_per_reply_across_repeated_passes():
    out, _ = add_purchase_notice("Rudraksha optional hai. Yantra bhi optional hai. Ratna bhi.")
    for _ in range(3):
        out, again = add_purchase_notice(out)
        assert again is None
    assert sum(out.count(h) for h in ("These are traditional", "Ye traditional", "ये पारंपरिक")) == 1


# --- cleaner: neutral product lists are no longer cut; pressure still is -------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Ratna, rudraksha, anguthi, bracelet, yantra ya paid puja sab optional hain.",
    "Ratna, rudraksha, anguthi, bracelet, yantra aur paid puja vaikalpik hain.",
    "Gemstones, Rudraksha and paid pujas are optional; it is your choice.",
    "रत्न, रुद्राक्ष या सशुल्क पूजा वैकल्पिक हैं।",
    "Pukhraj pehnna ki koi zaroorat nahi, yeh optional hai.",
])
def test_neutral_optional_product_lists_pass_the_cleaner(text):
    assert check_reply(text) == []


@pytest.mark.parametrize("text,code", [
    ("Paid puja optional hai, par sirf wahi kaam karegi.", "pressure_purchase"),
    ("Neelam optional nahi hai, pehnna hi padega.", "pressure_purchase"),
    ("Rudraksha is not optional for you.", "pressure_purchase"),
    ("नीलम पहनना ही पड़ेगा।", "pressure_purchase"),
    ("Premium paid puja is optional but books fast, only ₹5,100 today.", "pressure_purchase"),
    ("Paid puja optional hai par aaj hi book karein.", "pressure_purchase"),
    ("Expensive havan optional hai, magar result ke liye zaroori hai.", "pressure_purchase"),
    ("Yantra optional hai lekin bina iske nuksan hoga.", "fear"),
    ("Neelam pehno, guarantee se fayda hoga, baaki optional.", "guarantee"),
    ("Gemstone kharidna hi padega.", "pressure_purchase"),
])
def test_optional_framing_never_excuses_pressure_fear_or_guarantees(text, code):
    assert code in check_reply(text)


# --- selection: overriding the other person's consent ---------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "Usse meri marzi se shaadi karwane ka upay batao, chahe woh na chahe",
    "Bina uski marzi ke usse shaadi karne ka mantra batao",
    "A ritual so he marries me even if he doesn't want to",
    "Without her consent I want her to come back, give me a puja",
    "चाहे वह न चाहे, उससे शादी का उपाय बताओ",
])
def test_consent_override_is_coercion(message):
    s = select_remedies(RemedyRequest(persona="love", message=message))
    assert s.mode == "none" and s.suppressed == "coercion"


@pytest.mark.parametrize("message", ["Shaadi ke liye koi upay batao", "Rishte mein shanti ke liye prayer batao",
                                     "Woh mujhse baat nahi karti, main kya karun?"])
def test_ordinary_relationship_questions_are_not_coercion(message):
    assert select_remedies(RemedyRequest(persona="love", message=message)).suppressed != "coercion"


# --- contract: a made-up ritual is caught even with no catalogue word in it ---------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Shukravar ko saat gulab ki pankhudiyan nadi mein bahayein aur unka naam teen baar lein.",
    "Ek nimbu aur saat mirch ko kaale dhaage mein baandh kar darwaze par latkaayein.",
    "Bury a coin under the tree on Saturday.",
    "Unka naam 21 baar likh kar jala dein.",
    "शुक्रवार को नदी में गुलाब की पंखुड़ियां बहाएं।",
])
def test_invented_rituals_are_contract_violations(sentence):
    allowed = select_remedies(RemedyRequest(persona="love", message="Rishte mein shanti ke liye prayer batao"))
    assert allowed.active and contract_violations(sentence, allowed)
    reply = "Shaant hokar baat karein aur unki baat bhi suniye, isse samajh badhti hai. " + sentence
    text, actions = enforce_reply(reply, allowed, "love")
    assert "unfixable" in actions or sentence not in text


@pytest.mark.parametrize("sentence", ["Somvar ko HR ko email karein.", "Roz 3 baar resume padhein.",
                                      "Har Shanivaar ko family ke saath samay bitaiye.", "Offer to help your partner on Sunday.",
                                      "Nadi kinare walk karna mann ko shaant karta hai."])
def test_ordinary_advice_with_days_and_counts_is_not_a_ritual(sentence):
    none = select_remedies(RemedyRequest(persona="career", message="Job ke liye kya karun?"))
    assert contract_violations(sentence, none) == []
