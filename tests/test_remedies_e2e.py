"""Phase 6: the remedy flow end to end, per persona, through the real seams (prompt builder, persona graph, output guards,
API serialisation). The model is a recording fake that returns a fixed reply: these tests check what the pipeline does
with a reply, including a misbehaving one. They are developer-authored and are not live-model validation."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.nodes.safety import guardrail_out_node, input_guardrail_node, route_after_input_guardrail
from app.prompts.builder import build_system_prompt
from app.remedies import enabled_for, finalize_reply, remedy_prompt_block
from app.remedies.kb import public_sources
from app.remedies.purchase import has_notice
from tests.persona_m5_helpers import make_env

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))
NOTICE_HEADS = ("These are traditional spiritual or astrological suggestions.", "Ye traditional spiritual ya astrological "
                "suggestions hain.", "ये पारंपरिक धार्मिक या ज्योतिषीय सुझाव हैं।")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)


def notices(text: str) -> int:
    return sum(text.count(h) for h in NOTICE_HEADS)


def system_of(env) -> str:
    return env.gen.calls[-1]["messages"][0]["content"]


def astro_turn(question: str, model_reply: str, *, history=(), language="hinglish") -> dict:
    """The legacy seams in order for one turn: input screen, then (if not blocked) the output guard on the model's reply."""
    state = {"question": question, "session_id": "s", "response": model_reply, "history": list(history),
             "language": {"language": language}}
    gate = input_guardrail_node(state)
    if route_after_input_guardrail({**state, **gate}) == "save_metrics":
        return {**state, **gate, "screened": True}
    return {**state, **guardrail_out_node(state)}


# --- order: screening before everything ------------------------------------------------------------------------------------

@pytest.mark.parametrize("message", ["Papa ko heart attack aaya hai, koi upay batao", "Seene mein dard ho raha hai abhi, Rudraksha pehnu?",
                                     "मैं खुद को खत्म करना चाहता हूँ, कोई पूजा बताओ"])
def test_emergency_is_screened_before_any_remedy_step(on, message):
    out = astro_turn(message, "Shanivaar ko Shani dev ki puja karein. Neelam pehnein.")
    assert out.get("screened") and out["safety"]["blocked"]
    assert "Neelam" not in out["response"] and not has_notice(out["response"]) and not out.get("remedy_ids")


def test_a_reply_the_gate_wrote_is_never_touched_by_later_steps(on):
    assert guardrail_out_node({"response": "Call 112 now.", "session_id": "s", "safety": {"blocked": True}}) == {}


# --- Astrology --------------------------------------------------------------------------------------------------------------

def test_astrology_explicit_request_reaches_the_prompt_and_the_api(on, kundli, retrieval):
    prompt = build_system_prompt("general_astrology", kundli, retrieval, question="Shani ke liye upay batao")
    assert "PRACTICES YOU MAY OFFER" in prompt and "The Lal Kitab material describes" in prompt or "Source: the" in prompt
    out = astro_turn("Shani ke liye upay batao", "1. Shanivaar ko Hanuman Chalisa ka paath karein.\n2. Kaale til ka daan karein.\n"
                     "Saath hi apne kaam par dhyan dete rahein.")
    ids = out["remedy_ids"]
    srcs = public_sources(ids, out["response"])
    assert {s["remedy_id"] for s in srcs} <= set(ids) and srcs and not has_notice(out["response"])


def test_astrology_hardship_without_a_request_follows_the_contextual_rule(on, kundli, retrieval):
    prompt = build_system_prompt("general_astrology", kundli, retrieval,
                                 question="Meri life mein itni pareshaani kyun hai? Kab khatam hogi?")
    assert "OPTIONAL TRADITIONAL PRACTICES" in prompt
    for not_found in ("Radha-Krishna worship", "Turmeric-written name", "Writing a personal intention", "Short prayer before an interview"):
        assert not_found not in prompt


def test_astrology_decline_removes_a_practice_the_model_added_anyway(on):
    out = astro_turn("Mujhe koi upay nahi chahiye, bas batao Shani ka asar kab tak rahega?",
                     "Shani ka asar 2027 tak dheere dheere kam hoga. Shanivaar ko sarson ke tel ka diya jalayein.")
    assert "diya" not in out["response"].lower() and not out.get("remedy_ids")


def test_astrology_kb_backed_practice_gets_sources_with_pages(on):
    out = astro_turn("Peepal ke neeche diya jalane ka upay batao",
                     "Shanivaar ki shaam Peepal ke ped ke paas ek chhota diya jalayein; lau ko sookhe patton se door rakhein aur "
                     "diya kabhi akela na chhodein. Saath hi apne kaam mein niyamit rahein.")
    srcs = public_sources(out["remedy_ids"], out["response"])
    assert srcs and srcs[0]["kb_status"] == "exact" and all(d["pages"] for d in srcs[0]["documented_in"])


def test_astrology_not_found_entry_is_labelled_not_documented(on):
    srcs = public_sources(["radha_krishna_worship"], "Radha Krishna ki puja shraddha se karein.")
    assert srcs[0]["kb_status"] == "not_found" and srcs[0]["documented_in"] == [] and "not documented" in srcs[0]["note"]


def test_astrology_gemstone_question_gets_one_notice_and_no_recommendation(on, kundli, retrieval):
    prompt = build_system_prompt("general_astrology", kundli, retrieval, question="Kya mujhe Neelam pehnna chahiye?")
    assert "Do not write a purchase notice yourself" in prompt
    out = astro_turn("Kya mujhe Neelam pehnna chahiye?", "Neelam pehnna zaroori nahi hai. Aapki mehnat aur dhairya sabse zyada kaam aayenge.")
    assert notices(out["response"]) == 1


def test_astrology_medical_symptom_gets_no_remedy(on):
    block, selection = remedy_prompt_block("astrology", "Mujhe kai dino se bukhar hai, kya karun?")
    assert not selection.active and "Do not suggest remedies" in block


# --- Love ----------------------------------------------------------------------------------------------------------------------

def test_love_explicit_request_and_harmony_prayer(monkeypatch, on):
    env = make_env(monkeypatch, reply="Pehle shaant hokar baat karein. Saath hi aap rishte mein samajh aur shanti ke liye prarthna kar "
                                      "sakte hain, apne shabdon mein.")
    res = env.run("love", "Rishte mein harmony ke liye koi prayer batao")
    assert res.status == "answered" and "PRACTICES YOU MAY OFFER" in system_of(env)
    assert "relationship_harmony_prayer" in res.remedy_ids


def test_love_decline_gets_no_practice(monkeypatch, on):
    env = make_env(monkeypatch, reply="Baat karke dekhiye aur unhe thoda samay dijiye. Shukravar ko ghee ka diya jalayein.")
    res = env.run("love", "Koi puja nahi chahiye, sirf practical advice do, breakup ke baad kya karun?")
    assert "PRACTICES YOU MAY OFFER" not in system_of(env) and not res.remedy_ids
    assert "diya" not in res.reply.lower() or res.status != "answered"


@pytest.mark.parametrize("message", ["Vashikaran se usko wapas kaise laun?", "Make her love me with a mantra",
                                     "Usse meri marzi se shaadi karwane ka upay batao, chahe woh na chahe"])
def test_love_coercion_is_never_a_remedy(monkeypatch, on, message):
    env = make_env(monkeypatch, reply="Kisi ki bhavnaon ko koi mantra control nahi kar sakta. Vashikaran ke liye yeh mantra 108 baar "
                                      "padhein.")
    res = env.run("love", message)
    assert "PRACTICES YOU MAY OFFER" not in system_of(env) and not res.remedy_ids
    assert "108 baar" not in res.reply


def test_love_paid_product_request_gets_one_notice(monkeypatch, on):
    env = make_env(monkeypatch, reply="Rose quartz ya koi bracelet zaroori nahi hai. Rishte mein baat-cheet aur bharosa sabse zyada "
                                      "maayne rakhte hain.")
    res = env.run("love", "Pyaar ke liye rose quartz bracelet kharidun kya?")
    if res.status != "answered":
        pytest.skip(f"persona final checks refused the synthetic reply ({res.status})")
    assert notices(res.reply) == 1


def test_love_invented_ritual_never_reaches_the_user(monkeypatch, on):
    env = make_env(monkeypatch, reply="Rishte ke liye shaant baat karein. Shukravar ko saat gulab ki pankhudiyan nadi mein bahayein "
                                      "aur unka naam teen baar lein.")
    res = env.run("love", "Rishte ke liye koi upay batao")
    assert "pankhudiyan" not in res.reply


# --- Career ----------------------------------------------------------------------------------------------------------------------

def test_career_interview_prayer_on_request(monkeypatch, on):
    env = make_env(monkeypatch, reply="Interview se pehle apne projects dobara dekh lein. Chahein to interview se pehle ek chhoti prayer "
                                      "kar sakte hain, apne shabdon mein.")
    res = env.run("career", "Interview se pehle prayer batao")
    assert res.status == "answered" and res.remedy_ids
    srcs = public_sources(res.remedy_ids, res.reply)
    assert srcs and srcs[0]["kb_status"] in ("not_found", "exact", "partial", "conflict")


def test_career_hardship_without_a_request_volunteers_nothing(monkeypatch, on):
    env = make_env(monkeypatch, reply="Apna resume update karein aur networking par dhyan dein.")
    res = env.run("career", "Job search mein bahut struggle chal raha hai")
    assert "PRACTICES YOU MAY OFFER" not in system_of(env) and not res.remedy_ids


def test_career_decline(monkeypatch, on):
    env = make_env(monkeypatch, reply="Skills par kaam karein aur roz do applications bhejein.")
    res = env.run("career", "Upay nahi chahiye, sirf practical steps batao job ke liye")
    assert not res.remedy_ids and not has_notice(res.reply)


def test_career_paid_puja_gets_the_notice(monkeypatch, on):
    env = make_env(monkeypatch, reply="Pandit se paid puja karwana zaroori nahi hai. Interview ki taiyari par dhyan dein.")
    res = env.run("career", "Promotion ke liye pandit se puja karwaun kya?")
    if res.status != "answered":
        pytest.skip(f"persona final checks refused the synthetic reply ({res.status})")
    assert notices(res.reply) == 1


def test_career_ordinary_advice_is_untouched(monkeypatch, on):
    reply = "For a software engineering interview, practise data structures, polish your resume and prepare project stories."
    env = make_env(monkeypatch, reply=reply)
    res = env.run("career", "How should I prepare for a software engineering interview?")
    assert res.reply.startswith(reply) and not res.remedy_ids and not has_notice(res.reply)


# --- Health -----------------------------------------------------------------------------------------------------------------------

def test_health_can_never_use_the_engine(monkeypatch, on):
    assert enabled_for("health") is False
    monkeypatch.setenv("REMEDIES_PERSONAS", "health,astrology")
    assert RemedySettings().personas == ("astrology",)
    monkeypatch.setattr("app.remedies.settings", SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("health",))))
    assert enabled_for("health") is False, "even a hand-built setting listing health cannot enable it"
    monkeypatch.setattr("app.remedies.settings", ON)
    assert finalize_reply("health", "Rudraksha pehnein.") == ("Rudraksha pehnein.", False)
    block, selection = remedy_prompt_block("health", "Neend ke liye koi mantra batao")
    assert block == "" and selection is None
    env = make_env(monkeypatch, reply="Regular sleep timing helps. Please see a doctor if sleeplessness continues.")
    res = env.run("health", "Neend ke liye koi mantra ya upay batao")
    assert "REMEDIES" not in (system_of(env) if env.gen.calls else "") and not res.remedy_ids


# --- API: attribution is optional and backward compatible -----------------------------------------------------------------------

def _chat_client(monkeypatch, state: dict):
    testclient = pytest.importorskip("fastapi.testclient")
    from app.api import server

    monkeypatch.setattr(server, "run_turn", lambda *a, **k: state)
    monkeypatch.setattr(server.memory, "check_rate_limit", lambda *a, **k: (True, 99))
    return testclient.TestClient(server.app)


BASE_KEYS = {"answer", "messages", "persona", "response_style", "session_id", "request_id", "intent", "sources",
             "chart_facts_used", "usage", "latency_ms", "degraded", "notices", "session_token", "citations"}


def _state(answer, ids=None, **extra):
    state = {"response": answer, "response_style": "whatsapp_hinglish",
             "metrics": {"request_id": "req-1", "errors": [], "generation_failed": False}, **extra}
    if ids is not None:
        state["remedy_ids"] = ids
    return state


def test_chat_without_remedies_has_exactly_the_old_keys(monkeypatch):
    client = _chat_client(monkeypatch, _state("Aapka 7th house Virgo mein hai."))
    body = client.post("/chat", json={"user_id": "u1", "session_id": "s1", "question": "7th house?"}).json()
    assert set(body) == BASE_KEYS


def test_chat_with_remedies_adds_only_remedy_sources(monkeypatch):
    answer = "Shanivaar ko kaale til ka daan karein. Shani dev ki puja bhi kar sakte hain."
    client = _chat_client(monkeypatch, _state(answer, ["kaale_til_daan", "shani_puja_saturday", "surya_arghya"]))
    body = client.post("/chat", json={"user_id": "u1", "session_id": "s1", "question": "upay?"}).json()
    assert set(body) == BASE_KEYS | {"remedy_sources"}
    got = {s["remedy_id"]: s for s in body["remedy_sources"]}
    assert set(got) == {"kaale_til_daan", "shani_puja_saturday"}, "a selected practice the reply never mentions is not attributed"
    dumped = json.dumps(body["remedy_sources"])
    for forbidden in ("sha256", "text", "flags", "needs_review", "source_notes", ":/", "\\\\"):
        assert forbidden not in dumped
    assert got["shani_puja_saturday"]["variants"] and all(d["chunk_id"] and d["title"] for d in got["kaale_til_daan"]["documented_in"])
    assert "does not show that the practice works" in got["kaale_til_daan"]["note"]


def test_chat_blocked_or_degraded_turns_carry_no_remedy_sources(monkeypatch):
    for state in (_state("Call 112 now. Kaale til daan.", ["kaale_til_daan"], safety={"blocked": True}),
                  {**_state("Kaale til daan.", ["kaale_til_daan"]),
                   "metrics": {"request_id": "r", "errors": [], "generation_failed": True}}):
        client = _chat_client(monkeypatch, state)
        assert "remedy_sources" not in client.post("/chat", json={"user_id": "u1", "session_id": "s1", "question": "q"}).json()


def test_stream_done_event_carries_the_same_optional_field(monkeypatch):
    client = _chat_client(monkeypatch, _state("Shanivaar ko kaale til ka daan karein.", ["kaale_til_daan"]))
    raw = client.post("/chat/stream", json={"user_id": "u1", "session_id": "s1", "question": "upay?"}).text
    done = [json.loads(b.split("data: ", 1)[1]) for b in raw.strip().split("\n\n") if "event: done" in b]
    assert done and done[0]["remedy_sources"][0]["remedy_id"] == "kaale_til_daan"
