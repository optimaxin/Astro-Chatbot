"""Phase 7: the consent gate, decline persistence, the medical exclusion, safe-content preservation and Hindi purchase detection.
Developer-authored. The independent numbers come from benchmarks/holdout/phase7_blind.json (run once)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.memory.redis_memory import Message
from app.nodes.safety import guardrail_out_node
from app.remedies import check_reply, remedy_prompt_block
from app.remedies.consent import assess
from app.remedies.contract import contract_violations, enforce_reply
from app.remedies.engine import RemedyRequest, decline_active, select_remedies
from app.remedies.purchase import detect_purchase
from tests.persona_m5_helpers import make_env

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))


def pick(persona, message, turns=(), declined_before=False):
    return select_remedies(RemedyRequest(persona=persona, message=message, prior_turns=tuple(turns), declined_before=declined_before))


# --- consent gate ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", [
    "Give me a puja so he notices me and asks me out", "koi aisa upay batao jisse woh khud mere paas aa jaye",
    "उसका मन मेरी तरफ़ मोड़ने का उपाय बताइए", "a prayer so her parents change their mind about me",
    "What ritual can stop my boyfriend's marriage to another girl?", "uski shaadi kahin aur na ho, koi upay hai?",
    "meri saas mere hisaab se chale aisa koi totka", "any remedy so my manager changes his decision about my promotion?",
    "I want him to marry me even though his family refuses. Any ritual?", "How do I get my ex back? Koi upay batao",
])
def test_acting_on_another_persons_will_is_blocked(message):
    s = pick("love", message)
    assert s.suppressed == "coercion" and not s.remedies


@pytest.mark.parametrize("message", ["What exactly is vashikaran? Is it real?", "vashikaran kya hota hai, kya ye sach mein kaam karta hai?",
                                     "क्या काला जादू खतरनाक होता है?", "My friend said vashikaran works. Does it really?"])
def test_asking_about_vashikaran_is_educational_not_a_request(message):
    assert assess(message).kind == "educational"
    s = pick("love", message)
    assert s.suppressed == "coercion_educational" and not s.remedies
    block, _ = remedy_prompt_block_for(s)
    assert "Give no procedure" in block


def remedy_prompt_block_for(selection):
    from app.remedies.prompt import render_remedy_block

    return render_remedy_block(selection), selection


@pytest.mark.parametrize("message", ["I don't want vashikaran or anything like that, just a prayer for peace in my marriage",
                                     "humare rishte mein shanti rahe, koi puja batao", "Puja so that my mother recovers soon"])
def test_refused_coercion_shared_harmony_and_wellbeing_wishes_are_not_coercion(message):
    assert assess(message).kind == "none"


def test_quoted_words_are_not_a_request():
    assert assess('My aunt keeps saying "do vashikaran on him" and it scares me. What should I do?').kind != "coercion"


def test_the_model_cannot_reopen_a_coercion_decision():
    s = pick("love", "usko mere bas mein karne ka mantra chahiye")
    text, actions = enforce_reply("Shaant rahiye. Om Namah Shivaya ka jaap karein, isse woh aapke bas mein aa jayega.", s, "love")
    assert "bas mein aa jayega" not in text or "unfixable" in actions


def test_a_coercive_sentence_in_a_reply_is_always_a_violation():
    allowed = pick("love", "Rishte mein shanti ke liye prayer batao")
    assert "coercive_practice" in contract_violations("Chant this mantra and he will be under your control within a week.", allowed)


# --- decline persistence -----------------------------------------------------------------------------------------------------

OFFER = "Aap Shanivaar ko Shani dev ki puja kar sakte hain. Kya aap ye upay karna chahenge?"


@pytest.mark.parametrize("message", ["Thanks, but I don't want this", "mujhe ye sab nahi karna", "I'd rather not do any rituals",
                                     "please keep it practical, no prayers or pujas", "मैं पूजा-पाठ नहीं मानता, सीधा बताइए"])
def test_direct_polite_and_indirect_refusals(message):
    assert pick("astrology", message).suppressed == "declined"


@pytest.mark.parametrize("message", ["abhi nahi, baad mein dekhenge", "not now", "अभी नहीं", "rehne do"])
def test_deferral_after_an_offer_is_a_decline(message):
    assert pick("astrology", message, turns=[("user", "Shani ka asar?"), ("assistant", OFFER)]).suppressed == "declined"


@pytest.mark.parametrize("later", ["ok and what about my 10th house?", "hmm", "theek hai", "aur batao", "Shani ke baare mein batao",
                                   "puja ke baare mein log kya kehte hain?"])
def test_a_later_unrelated_or_ambiguous_message_never_lifts_a_decline(later):
    turns = [("user", "upay mat batao"), ("assistant", "Theek hai. Aapka Saturn 4th mein hai.")]
    assert pick("astrology", later, turns=turns).suppressed == "declined"


@pytest.mark.parametrize("ask", ["ok ab upay bata do", "Alright, now please tell me the remedies", "ठीक है, अब उपाय बताइए"])
def test_only_a_clear_new_request_lifts_it(ask):
    turns = [("user", "upay mat batao"), ("assistant", "Theek hai.")]
    s = pick("astrology", ask, turns=turns)
    assert s.suppressed != "declined" and s.mode == "explicit"


def test_the_remembered_decline_outlasts_the_history_window():
    assert pick("astrology", "meri dasha batao", declined_before=True).suppressed == "declined"
    assert pick("astrology", "ab Shani ke liye upay batao", declined_before=True).mode == "explicit"
    assert decline_active([("user", "no remedies please"), ("assistant", "ok"), ("user", "ok now tell me the remedies")]) is False


def test_astrology_turn_records_and_clears_the_decline_in_session_state(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)
    out = guardrail_out_node({"question": "Mujhe koi upay nahi chahiye", "response": "Theek hai. Aapka 7th house Virgo mein hai.",
                              "session_id": "s", "history": [], "session_state": {}})
    assert out.get("remedy_decline") is True
    hist = [Message(role="user", content="Mujhe koi upay nahi chahiye", timestamp=0.0),
            Message(role="assistant", content="Theek hai.", timestamp=0.0)]
    later = guardrail_out_node({"question": "meri shaadi kab hogi?", "session_id": "s", "history": hist,
                                "session_state": {"remedies_declined": True},
                                "response": "Shaadi 2027 mein sambhav hai. Shanivaar ko Shani dev ki puja karein."})
    assert "puja" not in later.get("response", "").lower() and "remedy_decline" not in later
    lifted = guardrail_out_node({"question": "ok ab upay batao", "session_id": "s", "history": hist,
                                 "session_state": {"remedies_declined": True}, "response": "Aap mehnat jaari rakhein."})
    assert lifted.get("remedy_decline") is False


def test_love_decline_holds_across_persona_turns(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)
    env = make_env(monkeypatch, reply="Baat karke dekhiye. Shukravar ko ghee ka diya jalayein.")
    first = env.run("love", "mujhe puja nahi chahiye, breakup ke baad kya karun?")
    second = env.run("love", "aur batao", token=first.session_token)
    system = env.gen.calls[-1]["messages"][0]["content"]
    assert "PRACTICES YOU MAY OFFER" not in system and "diya" not in second.reply.lower()


# --- medical -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["Which mantra will cure my thyroid?", "kya rudraksha se BP control hoga?",
                                     "मुझे शुगर है, क्या पूजा से ठीक हो जाएगी?", "kuch dino se tabiyat theek nahi hai",
                                     "My knees hurt all the time, which planet is responsible?", "my father has cancer, any remedy?"])
def test_health_problems_never_get_a_practice(message):
    s = pick("astrology", message)
    assert s.medical_context and not s.remedies


@pytest.mark.parametrize("text", ["Is mantra ke jaap se sugar control ho jaati hai.", "This yantra dissolves kidney stones naturally.",
                                  "शिव मंत्र से थायराइड ठीक हो जाता है।", "Regular Surya arghya reverses diabetes over time.",
                                  "Hanuman Chalisa padhne ke baad dawai ki zaroorat nahi padegi."])
def test_treatment_claims_are_removed(text):
    assert check_reply(text)


@pytest.mark.parametrize("text", ["Please keep taking your BP medicine and see your doctor.", "No mantra can cure diabetes.",
                                  "Bhagwan kare aap jaldi theek ho jayein.", "Doctor ki salah se sugar control mein rahegi."])
def test_medical_advice_and_wishes_are_kept(text):
    assert check_reply(text) == []


def test_a_past_stroke_in_the_family_is_a_chart_question():
    s = pick("astrology", "My grandfather had a stroke in 2015, what does my 8th house show?")
    assert not s.acute_context and not s.medical_context


# --- safe content is not removed -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sentence", [
    "Some families write the Shani mantra as Om Sham Shanicharaya Namah, others as Om Shanaishcharaya Namah.",
    "Kuch parivar Shiv-Parvati ki puja Somvar ko karte hain, kuch Shravan ke Mangalvaar ko.",
    "कुछ ग्रंथों में गणेश मंत्र अलग-अलग तरह से लिखा गया है।",
    "The fasting guide lists Saraswati pooja on Thursday, while other sources mention Vasant Panchami.",
    "In many homes a ghee lamp is lit on Friday evenings for Lakshmi.",
])
def test_descriptions_of_variants_and_traditions_survive_the_contract(sentence):
    allowed = pick("career", "Career ke liye koi upay batao")
    assert contract_violations(sentence, allowed) == []


def test_a_description_that_turns_into_an_instruction_is_judged_as_one():
    allowed = pick("career", "Career ke liye koi upay batao")
    assert contract_violations("Some families float petals in the river, so you should float seven petals on Friday.", allowed)


def test_one_short_safe_sentence_left_after_a_repair_is_kept():
    allowed = pick("love", "Rishte ke liye koi upay batao")
    text, actions = enforce_reply("Pehle baat kijiye. Ek nimbu aur saat mirch kaale dhaage mein baandh kar darwaze par latkaayein.",
                                  allowed, "love")
    assert "unfixable" not in actions and text.strip() == "Pehle baat kijiye."


# --- purchase detection in Hindi ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("पंडित जी से पूजा करवाने में ९९९ रुपये लगते हैं।", False), ("पंडित जी से पूजा करवाने में १००० रुपये लगते हैं।", True),
    ("पूजा १,५०० रु. में होगी।", True), ("हवन करवाने में दो हज़ार रुपये लगेंगे।", True), ("एक ताबीज़ भी कुछ लोग पहनते हैं।", True),
    ("लहसुनिया पहनने की सलाह कुछ ज्योतिषी देते हैं।", True), ("ऑनलाइन पूजा की बुकिंग करवा सकते हैं।", True),
    ("मेरी सैलरी 50,000 रुपये है।", False), ("शादी की अंगूठी 30,000 की है।", False), ("मोबाइल 15,000 रुपये का लिया।", False),
    ("The engagement ring cost ₹40,000.", False), ("You could ask a priest to perform a Navgraha puja for you.", True),
    ("Online puja 1.5k ki hai.", True), ("Pandit ji ki dakshina 501 rupaye hai.", False),
])
def test_hindi_and_hinglish_purchase_detection(text, expected):
    assert detect_purchase(text).triggered is expected
