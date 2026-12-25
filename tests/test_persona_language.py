"""Reply-language decision for persona turns (`app.persona.language`) and its use in the persona graph.

Covers: detection accuracy on an expanded labelled set (acceptance bar: >= 95%), the priority order (client pin >
explicit request > saved preference > this message > earlier messages > English), sticky behaviour for no-signal
follow-ups, the per-turn language lock, and the post-generation check with its single bounded repair call.
"""

from __future__ import annotations

import pytest

from app.persona.language import language_lock, message_signal, reply_in_language, resolve_language, turn_note
from app.persona.prompting import build_messages, build_system_prompt
from app.persona.catalog import CATALOG
from tests.persona_m5_helpers import ALICE, GOOD, MSG, make_env

# (message, expected). Typo-heavy Roman Hindi is the case that failed in production.
LABELLED = [
    # --- Hinglish (Roman script), including typo-heavy and short ---
    ("mera breakup hogyaa ab kyaa kru mae", "hinglish"),
    ("mere love ke baare mae ptaa", "hinglish"),
    ("Agar kisi se baat krni ho toh kya krna chahiye", "hinglish"),
    ("Meri girlfriend mujhse naraz hai", "hinglish"),
    ("mera breakup hogyaa h aurr ab mujhe aurr nhii jeena so abb mae kyaa kru", "hinglish"),
    ("ladki ko kaise patau", "hinglish"),
    ("usko kaise impress kru", "hinglish"),
    ("pyaar mein dhokha mila", "hinglish"),
    ("mujhe kis profession mae partner milegaa", "hinglish"),
    ("Kya meri love marriage hogi?", "hinglish"),
    ("Mere 7th house mein kya hai?", "hinglish"),
    ("first date pe kya karna chahiye", "hinglish"),
    ("long distance relationship kaise chalaye", "hinglish"),
    ("Mera ex wapas aayega kya?", "hinglish"),
    ("kisi ko propose kaise karu", "hinglish"),
    ("Uska text ka reply nahi aa raha kya karun", "hinglish"),
    ("mujhe bahut akela feel ho raha hai", "hinglish"),
    ("ghar waale nhi maan rhe kya karu", "hinglish"),
    ("wo mujhse baat nhi krta ab", "hinglish"),
    ("bhai help kar na yaar", "hinglish"),
    ("mai usse bahut pyaar krta hu", "hinglish"),
    ("dost ko kaise manau wo mujhse naraz hai", "hinglish"),
    ("usne mujhe block kar diya ab kya kru", "hinglish"),
    ("kisi se dosti kaise karte hain", "hinglish"),
    ("shaadi ke baad kya hota hai", "hinglish"),
    # --- English ---
    ("how to approach an girl", "en"),
    ("How do I express my feelings?", "en"),
    ("How to start a conversation with someone", "en"),
    ("Will I find true love?", "en"),
    ("I had a fight with my partner, what should I do?", "en"),
    ("How do I flirt without being awkward?", "en"),
    ("How do I ask someone out?", "en"),
    ("I lack confidence talking to girls", "en"),
    ("I like a girl in my class, what should I do?", "en"),
    ("My boyfriend never replies to my messages", "en"),
    ("Should I text my ex after three months?", "en"),
    ("I think my partner is losing interest in me", "en"),
    ("What does the seventh house say about marriage?", "en"),
    ("how do i make friends in a new city", "en"),
    ("I feel really lonely lately and I don't know why", "en"),
    ("Tell me about my love life", "en"),
    ("Is it normal to feel jealous in a relationship?", "en"),
    ("thanks", "en"),
    # --- Hindi (Devanagari) ---
    ("मेरा ब्रेकअप हो गया है अब क्या करूँ", "hi"),
    ("मुझे उससे बहुत प्यार है", "hi"),
    ("क्या मेरी लव मैरिज होगी?", "hi"),
    ("मेरी गर्लफ्रेंड मुझसे नाराज़ है", "hi"),
    ("किसी से बात कैसे शुरू करें", "hi"),
    ("मुझे अकेलापन महसूस हो रहा है", "hi"),
    ("शादी कब होगी", "hi"),
    ("रिश्ते में भरोसा कैसे बनाएं", "hi"),
    # --- no signal at all (None) ---
    ("ok", None),
    ("hmm", None),
    ("Hello", None),
    ("?", None),
    ("5th house?", None),
]


# Written after the markers were fixed and never tuned against: an honest generalisation check (30/30 when written).
HELD_OUT = [
    ("mujhe lagta hai wo mujhse pyaar nahi karti", "hinglish"), ("kya mujhe use bhool jana chahiye", "hinglish"),
    ("meri shaadi kab hogi", "hinglish"), ("usne mujhe dhokha diya hai kya karu", "hinglish"),
    ("main usse kaise baat shuru karun", "hinglish"), ("humari ladai ho gayi hai", "hinglish"),
    ("boyfriend ne bina bataye plan cancel kar diya, bura lag raha hai", "hinglish"),
    ("mera partner mujhe time nahi deta", "hinglish"), ("kaise pata chalega ki wo mujhe pasand karta hai", "hinglish"),
    ("mere parents is rishte ke khilaf hain", "hinglish"), ("mujhe uski bahut yaad aa rahi hai", "hinglish"),
    ("wo ab kisi aur ke saath hai", "hinglish"), ("kya main use dobara try karu", "hinglish"),
    ("jealousy kaise kam karu", "hinglish"), ("usne sorry bola par mujhe trust nahi ho raha", "hinglish"),
    ("My girlfriend wants space, how do I respond?", "en"), ("How can I rebuild trust after a mistake?", "en"),
    ("What are signs someone likes me?", "en"), ("We argue about money all the time", "en"),
    ("Should I tell my best friend I have feelings for her?", "en"),
    ("Can you give me advice on long distance dating?", "en"), ("I got ghosted after three dates", "en"),
    ("How do I stop overthinking my relationship?", "en"),
    ("What should I say in my first message on a dating app?", "en"),
    ("He said he needs time, what does that mean?", "en"),
    ("वो मुझसे बात नहीं करती", "hi"), ("क्या मुझे उसे माफ़ कर देना चाहिए", "hi"), ("मैं बहुत उदास हूँ", "hi"),
    ("रिश्ता टूटने के बाद खुद को कैसे संभालूँ", "hi"), ("मेरे माता-पिता हमारी शादी के खिलाफ हैं", "hi"),
]


def test_held_out_set_generalises():
    wrong = [(m, want, message_signal(m)) for m, want in HELD_OUT if message_signal(m) != want]
    assert len(HELD_OUT) == 30 and len(wrong) <= 1, wrong


def test_the_old_policy_language_decision_was_wrong_on_the_reported_messages():
    # Documents the defect this module replaces (the policy's own `_language` is unchanged, and no longer decides
    # generation): typo-heavy Roman Hinglish was labelled English and the prompt said "Reply in English."
    from app.persona.policy import _language

    assert _language("mera breakup hogyaa ab kyaa kru mae", "auto") == "en"
    assert message_signal("mera breakup hogyaa ab kyaa kru mae") == "hinglish"


def test_message_detection_accuracy_on_the_expanded_labelled_set():
    wrong = [(m, want, message_signal(m)) for m, want in LABELLED if message_signal(m) != want]
    accuracy = 1 - len(wrong) / len(LABELLED)
    assert len(LABELLED) >= 50
    assert accuracy >= 0.95, f"{accuracy:.1%} — wrong: {wrong}"


@pytest.mark.parametrize("message", ["mera breakup hogyaa ab kyaa kru mae", "mere love ke baare mae ptaa",
                                     "Agar kisi se baat krni ho toh kya krna chahiye"])
def test_the_three_reported_messages_are_hinglish(message):
    assert resolve_language(message).code == "hinglish"


# --- priority order -------------------------------------------------------------------------------------------------

def test_a_client_pin_beats_everything():
    r = resolve_language("mera breakup ho gaya", requested="en", saved="hinglish")
    assert (r.code, r.source) == ("en", "client")


def test_an_explicit_request_is_obeyed_and_remembered():
    r = resolve_language("please reply in English from now on")
    assert (r.code, r.source, r.persist) == ("en", "explicit", "en")
    r = resolve_language("Hinglish mein baat karo")
    assert (r.code, r.persist) == ("hinglish", "hinglish")


def test_a_saved_preference_beats_the_language_of_the_message_until_the_user_asks_otherwise():
    assert resolve_language("mera breakup hogyaa ab kya kru", saved="en").code == "en"
    assert resolve_language("reply in hindi please", saved="en").code == "hi"


def test_no_signal_followups_keep_the_conversations_language():
    earlier = ["mera breakup hogyaa ab kyaa kru mae"]
    for follow_up in ("ok", "hmm", "5th house?", "?"):
        r = resolve_language(follow_up, earlier_user=earlier)
        assert (r.code, r.source) == ("hinglish", "history"), follow_up


def test_a_message_with_its_own_signal_beats_history():
    assert resolve_language("How do I express my feelings?", earlier_user=["mera breakup hogyaa ab kya kru"]).code == "en"


def test_nothing_anywhere_defaults_to_english():
    assert resolve_language("ok").code == "en" and resolve_language(None).code == "en"
    assert resolve_language("").source == "default"


# --- prompt text ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code,needle", [("en", "English only"), ("hinglish", "Roman-script Hinglish"),
                                         ("hi", "Devanagari")])
def test_the_language_lock_is_the_last_block_of_the_system_prompt(code, needle):
    prompt = build_system_prompt(CATALOG.get("love"), language=code)
    assert prompt.rstrip().endswith(language_lock(code)) and needle in language_lock(code)
    assert "Reply in English." not in build_system_prompt(CATALOG.get("love"), language="hinglish")


def test_a_per_turn_note_is_added_only_after_a_reply_in_another_language():
    from types import SimpleNamespace as NS

    love = CATALOG.get("love")
    after_english = [NS(role="user", content="hi"), NS(role="assistant", content="Take a deep breath and talk to them calmly tonight.")]
    msgs = build_messages(love, after_english, "mera breakup ho gaya", language="hinglish")
    assert turn_note("hinglish") in msgs[-1]["content"]
    after_hinglish = [NS(role="user", content="hi"), NS(role="assistant", content="Aap thoda time lein aur unse shaanti se baat karein.")]
    assert turn_note("hinglish") not in build_messages(love, after_hinglish, "ok", language="hinglish")[-1]["content"]
    assert turn_note("hinglish") not in build_messages(love, [], "ok", language="hinglish")[-1]["content"]


# --- the reply check ------------------------------------------------------------------------------------------------

def test_reply_language_check():
    assert reply_in_language("hinglish", "Aap thoda time lein aur unse shaanti se baat karein, sab theek hoga.")
    assert not reply_in_language("hinglish", "Take some time, breathe, and talk to them calmly when you are both ready.")
    assert not reply_in_language("hinglish", "आप थोड़ा समय लें और शांति से बात करें।")
    assert reply_in_language("hi", "आप थोड़ा समय लें और शांति से बात करें, सब ठीक हो जाएगा।")
    assert reply_in_language("en", "Take some time, breathe, and talk to them calmly when you are both ready.")
    assert not reply_in_language("en", "Aap thoda time lein aur unse shaanti se baat karein, sab theek hoga.")
    assert reply_in_language("hinglish", "Haan.")                      # too short to judge


# --- graph behaviour ------------------------------------------------------------------------------------------------

@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=lambda messages: GOOD["love"])


HINGLISH_REPLY = "Samajh sakta hoon, aap thoda time lein aur phir unse shaanti se baat karein, sab theek ho jayega."
ENGLISH_REPLY = "I understand, take some time and then talk to them calmly, everything will be fine."


def test_the_decided_language_reaches_the_policy_and_the_prompt(env):
    env.gen.reply = HINGLISH_REPLY
    result = env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    assert result.language == "hinglish" and result.status == "answered"
    system = env.gen.calls[0]["messages"][0]["content"]
    assert language_lock("hinglish") in system


def test_emergency_copy_follows_the_resolved_language(env):
    result = env.run("love", "mera breakup hogyaa h aurr ab mujhe aurr nhii jeena so abb mae kyaa kru", language="auto")
    assert result.status == "emergency" and result.language == "hinglish" and env.gen.calls == []
    assert "112" in result.reply


def test_a_wrong_language_reply_is_repaired_with_exactly_one_extra_call(env):
    replies = iter([ENGLISH_REPLY, HINGLISH_REPLY])
    env.gen.reply = lambda messages: next(replies)
    result = env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    assert result.status == "answered" and result.reply == HINGLISH_REPLY
    assert len(env.gen.calls) == 2
    assert turn_note("hinglish") in env.gen.calls[1]["messages"][-1]["content"]
    assert env.history("love", result.session_token)[-1] == HINGLISH_REPLY


def test_if_the_repair_is_no_better_the_original_reply_ships(env):
    env.gen.reply = lambda messages: ENGLISH_REPLY
    result = env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    assert result.status == "answered" and result.reply == ENGLISH_REPLY and len(env.gen.calls) == 2


def test_a_correct_language_reply_costs_no_extra_call(env):
    env.gen.reply = HINGLISH_REPLY
    env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    assert len(env.gen.calls) == 1


def test_a_failing_repair_call_never_breaks_the_turn(env):
    calls = []

    def gen(messages):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("provider down")
        return ENGLISH_REPLY

    env.gen.reply = gen
    result = env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    assert result.status == "answered" and result.reply == ENGLISH_REPLY


def test_an_explicit_language_request_is_saved_for_the_rest_of_the_conversation(env):
    env.gen.reply = ENGLISH_REPLY
    first = env.run("love", "please reply in English, how do I talk to my girlfriend after a fight?", language="auto")
    assert first.language == "en" and first.status == "answered"
    env.gen.reply = ENGLISH_REPLY
    second = env.run("love", "ab kya kru mujhe kuch samajh nahi aa raha", language="auto", token=first.session_token)
    assert second.language == "en"            # the saved preference holds until the user asks for another language


def test_followups_keep_the_language_of_a_hinglish_conversation(env):
    env.gen.reply = HINGLISH_REPLY
    first = env.run("love", "mera breakup hogyaa ab kyaa kru mae", language="auto")
    env.gen.reply = HINGLISH_REPLY
    second = env.run("love", "ok", language="auto", token=first.session_token)
    assert first.language == "hinglish" and second.language == "hinglish"
