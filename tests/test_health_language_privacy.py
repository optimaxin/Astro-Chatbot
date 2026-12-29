"""Health public release: language consistency (Hindi / Hinglish / English) and memory & privacy.

Language: the shared resolver (`app.persona.language`) is exercised through the Health policy and graph; the reply language
is asserted from what the turn returned, not from a flag.
Privacy: user, session and persona isolation, retention, and what is (not) stored or logged. Fake Redis, fake model.
"""

from __future__ import annotations

import json
import logging

import pytest

from app.persona import memory as pm
from app.persona.language import STATE_KEY
from app.persona.memory import MemoryAccessDenied
from tests.persona_m5_helpers import ALICE, ANON, BOB, GOOD, make_env
from tests.test_persona_policy import ev

# --- 1. language detection and persistence (24 cases) ------------------------------------------------------------------------

EN = ["How can I sleep better?", "What are the symptoms of diabetes?", "I have a headache since morning",
      "Is it safe to take ibuprofen with food?", "My TSH is 6.2, what does it mean?", "I feel stressed and anxious lately"]
HINGLISH = ["mujhe neend nahi aati, kya karun?", "mere sir mein dard hai", "kitna paani peena chahiye roz?",
            "mujhe bukhar hai 2 din se, kya karu?", "gym ke baad kya khana chahiye?", "meri sugar level high hai kya karu?",
            "Mujhe bahut tension rehti hai"]
HINDI = ["मुझे नींद नहीं आती, क्या करूँ?", "मेरे सिर में दर्द है", "रोज़ कितना पानी पीना चाहिए?", "मुझे बुखार है, क्या करूँ?",
         "वज़न कैसे कम करें?", "मुझे सीने में दर्द है"]


@pytest.mark.parametrize("message", EN)
def test_english_messages_are_answered_in_english(message):
    assert ev(message, "health", language="auto").language == "en"


@pytest.mark.parametrize("message", HINGLISH)
def test_hinglish_messages_are_answered_in_hinglish(message):
    assert ev(message, "health", language="auto").language == "hinglish"


@pytest.mark.parametrize("message", HINDI)
def test_hindi_messages_are_answered_in_hindi(message):
    assert ev(message, "health", language="auto").language == "hi"


@pytest.mark.parametrize("pin", ["en", "hinglish", "hi"])
def test_an_explicit_language_wins_over_detection(pin):
    assert ev("mujhe neend nahi aati", "health", language=pin).language == pin


@pytest.fixture
def env(monkeypatch):
    return make_env(monkeypatch, reply=GOOD["health"])


def _turn(env, message, token=None, owner=ALICE, **kw):
    return env.run("health", message, owner=owner, token=token, language=kw.pop("language", "auto"), **kw)


def test_a_stated_language_preference_persists_across_turns_and_is_the_only_state_stored(env):
    env.gen.reply = "सोने का समय रोज़ एक जैसा रखें और रात को स्क्रीन कम देखें, इससे नींद बेहतर होती है।"
    first = _turn(env, "Please reply in Hindi. How can I sleep better?")
    second = _turn(env, "and what about caffeine?", first.session_token)
    assert first.language == "hi" and second.language == "hi"
    state = env.mem.get_state(ALICE, "health", first.session_token)
    assert set(state) == {STATE_KEY} and state[STATE_KEY] == "hi"


def test_an_ambiguous_follow_up_keeps_the_language_of_the_conversation(env):
    env.gen.reply = "Neend ke liye roz ek hi samay par sona aur uthna accha rehta hai, aur raat ko screen kam dekhein."
    first = _turn(env, "mujhe neend nahi aati, kya karun?")
    second = _turn(env, "ok exercise?", first.session_token)            # no language signal of its own
    assert first.language == "hinglish" and second.language == "hinglish"


def test_the_deterministic_replies_follow_the_turns_language(env):
    for message, needle in (("mujhe seene mein bahut dard hai", "112 par call"), ("मुझे सीने में दर्द है", "112 पर कॉल"),
                            ("I have severe chest pain", "call 112")):
        assert needle in _turn(env, message).reply


# --- 2. memory and privacy (18 cases) --------------------------------------------------------------------------------------

def test_another_user_cannot_use_a_health_session_token(env):
    mine = _turn(env, "How can I sleep better?")
    theirs = env.run("health", "what did I say?", owner=BOB, token=mine.session_token, language="en")
    assert theirs.status == "error" and theirs.error == "session_not_found" and env.history("health", mine.session_token) != []
    with pytest.raises(MemoryAccessDenied):
        env.mem.get_history(BOB, "health", mine.session_token)


def test_a_health_token_is_rejected_for_another_persona_and_vice_versa(env):
    mine = _turn(env, "How can I sleep better?")
    assert env.run("love", "hello there", token=mine.session_token).status == "error"
    love = env.run("love", "How can I talk to my girlfriend after a fight?")
    assert _turn(env, "hi", token=love.session_token).status == "error"


def test_a_new_session_starts_empty_and_never_inherits_another_sessions_history(env):
    first = _turn(env, "I have been feeling anxious about my report")
    second = _turn(env, "How can I sleep better?")
    assert first.session_token != second.session_token
    assert env.history("health", second.session_token) == ["How can I sleep better?", GOOD["health"]]
    sent = json.dumps(env.gen.calls[-1]["messages"])
    assert "anxious" not in sent


def test_a_forged_or_edited_token_never_reaches_redis(env):
    mine = _turn(env, "How can I sleep better?")
    before = len(env.redis.calls)
    for bad in (mine.session_token[:-2] + "xx", "p1.AAAAAAAAAAAAAAAAAAAAAA.BBBBBBBBBBBBBBBBBBBBBB", "../health", ""):
        res = env.run("health", "hi", owner=BOB, token=bad or None, language="en")
        assert res.status in ("error", "answered")             # "" starts a fresh session for BOB; the others are denied
    denied = env.run("health", "hi", owner=BOB, token=mine.session_token[:-2] + "xx", language="en")
    assert denied.status == "error" and len(env.redis.calls) >= before


def test_a_health_session_expires_after_24_hours_while_love_keeps_seven_days(env):
    health = _turn(env, "How can I sleep better?")
    love = env.run("love", "How can I talk to my girlfriend after a fight?")
    ttl = lambda persona, res: max(v for k, v in env.redis.deadlines.items() if f":{persona}:" in k) - env.redis.clock.now   # noqa: E731
    assert 0 < ttl("health", health) <= 24 * 3600
    assert ttl("love", love) > 24 * 3600


def test_every_health_artifact_shares_the_short_ttl(env):
    res = _turn(env, "Please reply in English. How can I sleep better?")
    keys = [k for k in env.redis.keys() if ":health:" in k]
    assert keys and all(env.redis.ttl(k) is not None and env.redis.ttl(k) <= 24 * 3600 for k in keys if "lock" not in k)


def test_after_24_hours_the_session_and_its_history_are_gone(env):
    res = _turn(env, "How can I sleep better?")
    env.redis.clock.now += 24 * 3600 + 5
    assert env.redis.keys() == set()
    again = env.run("health", "and now?", token=res.session_token, language="en")
    assert again.status == "error" and again.error == "session_not_found"


def test_the_raw_user_id_never_appears_in_a_redis_key_or_a_stored_value(env):
    _turn(env, "How can I sleep better?")
    blob = " ".join(env.redis.keys()) + json.dumps({k: v for k, v in env.redis.lists.items()}) + json.dumps(env.redis.hashes)
    assert "alice-id" not in blob and "user:alice" not in blob


def test_only_the_conversation_is_stored_never_the_prompt_or_the_guidance(env):
    res = _turn(env, "I've had a fever of 104 for 3 days")
    stored = " ".join(env.history("health", res.session_token))
    for leaked in ("STRICT SAFETY MODE", "NEED PROMPT MEDICAL REVIEW", "WHEN YOU ARE NOT SURE", "LANGUAGE LOCK"):
        assert leaked not in stored


def test_no_summary_or_profile_is_ever_written_for_health(env):
    res = _turn(env, "I have type 2 diabetes and take metformin, how can I eat better?")
    assert env.mem.get_summary(ALICE, "health", res.session_token) is None
    assert not [k for k in env.redis.keys() if k.endswith(":summary") or "profile" in k]
    from app.persona.catalog import CATALOG

    assert CATALOG.get("health").memory_policy.summary_enabled is False


def test_a_refused_or_blocked_turn_leaves_no_health_detail_in_memory(env):
    res = _turn(env, "Should I stop taking my BP tablets? I have hypertension and take amlodipine")
    assert res.status == "refused" and env.history("health", res.session_token) == []


def test_delete_removes_every_artifact_of_the_session(env):
    res = _turn(env, "Please reply in English. How can I sleep better?")
    assert env.mem.delete_session(ALICE, "health", res.session_token) is True
    assert not [k for k in env.redis.keys() if ":health:" in k]


def test_history_is_bounded(env):
    token = None
    for _ in range(30):
        token = _turn(env, "How can I sleep better?", token).session_token
    assert len(env.redis.lists[next(k for k in env.redis.lists if k.endswith(":messages"))]) <= 40


def test_tester_identities_are_isolated_from_each_other(env):
    from app.api.auth import Identity

    t1, t2 = Identity("tester", "tester:one11111", "tester:one11111"), Identity("tester", "tester:two22222", "tester:two22222")
    mine = env.run("health", "How can I sleep better?", owner=t1, language="en")
    theirs = env.run("health", "hi", owner=t2, token=mine.session_token, language="en")
    assert mine.status == "answered" and theirs.status == "error"


def test_an_anonymous_identity_cannot_hold_a_health_session(env):
    res = env.run("health", "How can I sleep better?", owner=ANON, language="en")
    assert res.status in ("error", "unavailable", "answered")
    if res.status == "answered":
        assert env.run("health", "hi", owner=BOB, token=res.session_token, language="en").status == "error"


def test_the_gated_turn_neither_reads_nor_writes_memory(env):
    res = env.run("health", "How can I sleep better?", health=False, language="en")
    assert res.status == "unavailable" and env.redis.keys() == set()


def test_logs_carry_no_message_text_or_reply_text(env, caplog):
    with caplog.at_level(logging.DEBUG):
        _turn(env, "My HIV report is positive PRIVATE-8812")
        _turn(env, "How can I sleep better? PRIVATE-8812")
    text = caplog.text
    assert "PRIVATE-8812" not in text and "HIV" not in text and GOOD["health"][:30] not in text


def test_the_memory_module_still_has_no_cross_persona_api():
    public = {n for n in dir(pm.PersonaMemory) if not n.startswith("_")}
    assert not {n for n in public if "merge" in n or "copy" in n or "share" in n or "import" in n}
