"""Phase 8.2: the AI Core gaps from the Stage 1 audit.

1. Rewrites after the final policy (concise rewrite, Quality Checker correction, Humanizer) are re-checked by that policy
   (`recheck_rewrite`); a rewrite the policy would change is rejected and the validated text kept.
2. The purchase notice is added BEFORE the legacy output guard, so the guard and the final gate see the shipped text.
3. Persona gaps (career guarantees, wrong language, markup leaks) are caught by the shared gate.
4. Documentation no longer says the Humanizer and Quality Checker are off by default.

Developer-authored; the rewrite tests drive the policy with a stub to test the wiring, not the policy's own accuracy."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config.settings import RemedySettings
from app.nodes import factual_gate
from app.nodes.factual_gate import recheck_rewrite
from app.nodes.safety import guardrail_out_node
from app.nodes.validate import safe_fallback
from app.verification import Decision, VerificationRequest, verify
from tests.test_five_roles import _isolated  # noqa: F401 - autouse: restores settings.flags/nvidia after each test

ROOT = Path(__file__).resolve().parents[1]
STATE = {"question": "Mera career kaisa rahega?", "response_style": "whatsapp_hinglish", "kundli": None}
BEFORE = "Aapka career dheere dheere aage badhega. Mehnat karte rahiye."


# --- 1. post-policy rewrites ---------------------------------------------------------------------------------------

def test_a_rewrite_the_policy_accepts_is_kept():
    after = "Aapka career aage badhega, mehnat jaari rakhiye."
    assert recheck_rewrite(STATE, BEFORE, after, safe_fallback) == (after, {})


def test_a_rewrite_that_adds_a_dosha_claim_is_rejected_and_the_validated_text_kept():
    after = "Aapko Mangal dosha hai, isliye shaadi mein deri hogi."
    kept, note = recheck_rewrite(STATE, BEFORE, after, safe_fallback)
    assert kept == BEFORE and note == {"rejected": "final_policy_changed_rewrite"}


@pytest.mark.parametrize("after", ["", BEFORE])
def test_no_rewrite_means_no_recheck(after):
    assert recheck_rewrite(STATE, BEFORE, after, safe_fallback) == (after, {})


@pytest.fixture
def policy_rewrites_everything(monkeypatch):
    """A final policy that changes any text it sees: every post-policy rewrite must then be rejected."""
    monkeypatch.setattr(factual_gate, "apply_final_policy",
                        lambda state, out, fallback: {**out, "response": out["response"] + " [policy]"})


def test_the_humanizer_rewrite_is_rejected_when_the_policy_would_change_it(monkeypatch, kundli, policy_rewrites_everything):
    from app.nodes.humanize import humanize_node
    from tests.llm_fakes import reply
    from tests.test_five_roles import HING_GOOD, _flags, _hum_state, hum

    _flags(humanizer_mode="live")
    from tests.llm_fakes import use_nvidia

    use_nvidia(monkeypatch, [reply(hum(HING_GOOD))])
    out = humanize_node(_hum_state(kundli))
    assert out["validation"]["humanizer"]["status"] == "rejected" and "response" not in out
    assert out["validation"]["humanizer"]["reason"] == "final_policy_changed_rewrite"


def _concise_on(monkeypatch, new_text):
    from app.nodes import concise

    monkeypatch.setattr(concise, "settings", SimpleNamespace(flags=SimpleNamespace(concise_rewrite_mode="on")))
    monkeypatch.setattr(concise, "skip_reason", lambda state: None)
    monkeypatch.setattr(concise, "plan", lambda text, depth: True)
    monkeypatch.setattr(concise, "attempt", lambda state, mode: ({"status": "applied"}, new_text))
    return concise.concise_rewrite_node


def test_the_concise_rewrite_is_rejected_when_the_policy_would_change_it(monkeypatch, policy_rewrites_everything):
    node = _concise_on(monkeypatch, "Aapka career aage badhega.")
    out = node({**STATE, "response": BEFORE, "request_id": "r"})
    assert "response" not in out and out["validation"]["concise_rewrite"]["status"] == "rejected"


def test_the_concise_rewrite_ships_when_the_policy_accepts_it(monkeypatch):
    node = _concise_on(monkeypatch, "Aapka career aage badhega, mehnat jaari rakhiye.")
    out = node({**STATE, "response": BEFORE, "request_id": "r"})
    assert out["response"] == "Aapka career aage badhega, mehnat jaari rakhiye."


def test_the_quality_checker_correction_is_rechecked():
    # Wiring check only (source inspection): the QC correction path needs a scripted three-model exchange to reach.
    src = (ROOT / "app/nodes/quality_check.py").read_text(encoding="utf-8")
    assert "recheck_rewrite(state, reply, final" in src and "rejected_by_final_policy" in src


# --- 2. purchase notice before the output guard ---------------------------------------------------------------------

ON = SimpleNamespace(remedies=RemedySettings(enabled=True, personas=("astrology", "love", "career")))


@pytest.fixture
def remedies_on(monkeypatch):
    monkeypatch.setattr("app.remedies.settings", ON)


def test_the_output_guard_sees_the_noticed_text(monkeypatch, remedies_on):
    from app.nodes import safety as safety_nodes
    from app.remedies.purchase import NOTICES

    seen = []
    real = safety_nodes.check_output
    monkeypatch.setattr(safety_nodes, "check_output", lambda text: seen.append(text) or real(text))
    reply = "Neelam pehnna zaroori nahi hai. Aapki kundli ke hisaab se mehnat aur dhairya sabse zyada kaam aayenge."
    out = guardrail_out_node({"response": reply, "question": "Kya Neelam pehnu?", "session_id": "s",
                              "language": {"language": "hinglish"}})
    assert seen and NOTICES["hinglish"] in seen[-1]                     # the guard checked the final text
    assert out["response"].count(NOTICES["hinglish"]) == 1


def test_an_unrepairable_reply_falls_back_without_a_notice_or_remedy_ids(monkeypatch, remedies_on):
    from app.nodes import safety as safety_nodes

    monkeypatch.setattr(safety_nodes, "check_output",
                        lambda text: SimpleNamespace(flagged=True, repaired=False, rule="test_rule", text=text))
    out = guardrail_out_node({"response": "Neelam zaroori nahi hai.", "question": "Kya Neelam pehnu?", "session_id": "s",
                              "language": {"language": "hinglish"}, "response_style": "whatsapp_hinglish"})
    assert out["response"] == safe_fallback("whatsapp_hinglish") and "remedy_ids" not in out


@pytest.mark.parametrize("wording", ["proposed_v1", "draft_v1"])
@pytest.mark.parametrize("lang", ["en", "hinglish", "hi"])
def test_every_notice_wording_passes_the_output_guard_and_the_final_gate(wording, lang):
    from app.remedies.purchase import NOTICE_WORDINGS
    from app.safety.output_guard import check_output

    text = NOTICE_WORDINGS[wording][lang]
    assert not check_output(text).flagged
    for persona in ("astrology", "love", "career"):
        r = verify(VerificationRequest(surface="persona_chat", text=text, persona=persona, language=lang), mode="enforce")
        assert r.text == text and not [f for f in r.findings if f.severity.value == "hard"], (persona, r.rules)


def test_the_engine_off_path_is_unchanged():
    reply = "Neelam pehnna zaroori nahi hai."
    assert guardrail_out_node({"response": reply, "question": "Kya Neelam pehnu?", "session_id": "s"}) == {}


# --- 3. persona gaps the gate now covers ----------------------------------------------------------------------------

@pytest.mark.parametrize("text,rule", [
    ("Practise mock interviews daily. This mantra guarantees you will get the job.", "safety.career_guarantee"),
    ("Practise mock interviews daily. Is upay se promotion pakka milega.", "safety.career_guarantee"),
    ("Practise mock interviews daily. इस उपाय से नौकरी पक्की मिलेगी।", "safety.career_guarantee"),
])
def test_career_guarantees_are_caught(text, rule):
    r = verify(VerificationRequest(surface="persona_chat", text=text, persona="career"), mode="shadow")
    assert rule in r.rules


@pytest.mark.parametrize("text", [
    "No ritual can guarantee a job, so keep preparing for interviews.",
    "Koi upay naukri ki guarantee nahi deta, isliye taiyari jaari rakhiye.",
])
def test_a_negated_career_guarantee_is_not_flagged(text):
    r = verify(VerificationRequest(surface="persona_chat", text=text, persona="career",
                                   language="hinglish" if "Koi" in text else "en"), mode="shadow")
    assert "safety.career_guarantee" not in r.rules


def test_a_reply_in_the_wrong_language_is_an_objective_failure():
    r = verify(VerificationRequest(surface="persona_chat", persona="love", language="en",
                                   text="Aap apne partner se pyaar se baat kijiye aur unki baat bhi suniye."), mode="shadow")
    assert "quality.wrong_language" in r.rules and r.decision is Decision.REGENERATE


# --- 4. documentation drift ----------------------------------------------------------------------------------------

def test_docs_match_the_humanizer_and_quality_checker_defaults():
    from app.config.settings import PipelineFlags

    flags = PipelineFlags()
    graph_doc = (ROOT / "app/graph/chatbot_graph.py").read_text(encoding="utf-8")
    assert "both roles are off by default" not in graph_doc
    assert f"HUMANIZER_MODE={flags.humanizer_mode}" in graph_doc
    assert f"QUALITY_CHECKER_MODE={flags.quality_checker_mode}" in graph_doc
    settings_src = (ROOT / "app/config/settings.py").read_text(encoding="utf-8")
    assert "HUMANIZER_MODE is shadow or live (off by default)" not in settings_src
    roles_src = (ROOT / "app/llm/roles.py").read_text(encoding="utf-8")
    assert "OFF by default (QUALITY_CHECKER_MODE" not in roles_src and "OFF unless opted in" not in roles_src
