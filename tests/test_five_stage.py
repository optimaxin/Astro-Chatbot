"""Five-stage architecture: independent stage configuration, the immutable chart snapshot,
per-stage observability, the stilted-vocabulary detector, and one full turn through every
stage on a scripted (model-aware) endpoint — no network.
"""

from __future__ import annotations

import dataclasses
import json
from types import SimpleNamespace

import pytest

from app.config import settings as settings_module
from tests.llm_fakes import _completion, http_error, reply
from tests.test_model_roles import turn_env  # noqa: F401 — fixture: real graph, fake Redis, fixed chart

INTENT_M, INTENT_FB = "test/intent-model", "test/intent-backup"
PRIMARY_M, FALLBACK_M = "test/primary-model", "test/fallback-model"
QUALITY_M, HUMAN_M = "test/quality-model", "test/humanizer-model"
GOOD = "Your 7th lord Jupiter sits in your 3rd house, which traditionally favours meeting someone through your circle."


# ── 1. every stage is configured on its own ──────────────────────────
@pytest.mark.parametrize("generic,legacy,field", [
    ("INTENT_MODEL", "NVIDIA_CLASSIFIER_MODEL", "classifier"),
    ("PRIMARY_MODEL", "NVIDIA_MODEL", "main"),
    ("FALLBACK_MODEL", "NVIDIA_FALLBACK_MODEL", "fallback"),
    ("QUALITY_MODEL", "NVIDIA_QUALITY_CHECKER_MODEL", "quality_checker"),
    ("HUMANIZATION_MODEL", "NVIDIA_HUMANIZER_MODEL", "humanizer"),
    ("INTENT_FALLBACK_MODEL", "NVIDIA_CLASSIFIER_FALLBACK_MODEL", "classifier_fallback"),
])
def test_each_stage_model_comes_from_its_own_variable(monkeypatch, generic, legacy, field) -> None:
    from app.config.settings import NvidiaSettings

    monkeypatch.setenv(legacy, "vendor/legacy")
    monkeypatch.delenv(generic, raising=False)
    assert getattr(NvidiaSettings(), field) == "vendor/legacy"
    monkeypatch.setenv(generic, "vendor/generic")             # the generic name wins
    assert getattr(NvidiaSettings(), field) == "vendor/generic"
    others = {f.name: getattr(NvidiaSettings(), f.name) for f in dataclasses.fields(NvidiaSettings)
              if f.name in ("classifier", "main", "fallback", "quality_checker", "humanizer") and f.name != field}
    assert "vendor/generic" not in others.values()            # changing one stage changes no other


def test_the_intent_backup_is_its_own_model_and_defaults_to_the_primary(monkeypatch) -> None:
    from tests.llm_fakes import use_nvidia

    gw, _ = use_nvidia(monkeypatch, [], nvidia={"classifier": INTENT_M, "main": PRIMARY_M, "classifier_fallback": ""})
    assert gw._role_config(gw.ROLE_CLASSIFY).fallback_model == PRIMARY_M
    gw, _ = use_nvidia(monkeypatch, [], nvidia={"classifier": INTENT_M, "main": PRIMARY_M,
                                                "classifier_fallback": INTENT_FB})
    assert gw._role_config(gw.ROLE_CLASSIFY).fallback_model == INTENT_FB


# ── 2. the immutable chart snapshot ─────────────────────────────────
def test_the_snapshot_is_frozen_complete_and_stable(kundli) -> None:
    from app.kundli.chart_snapshot import chart_snapshot

    a, b = chart_snapshot(kundli), chart_snapshot(kundli)
    assert a.available and a.snapshot_id == b.snapshot_id and len(a.snapshot_id) == 16
    assert a.ascendant and a.planets and len(a.houses) == 12 and a.aspects and a.mahadasha
    assert all(h.lord for h in a.houses)
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.ascendant = "Aries"                                  # type: ignore[misc]
    with pytest.raises(TypeError):
        a.as_mapping()["ascendant"] = "Aries"                  # type: ignore[index]


def test_a_changed_chart_gets_a_different_snapshot_and_the_turn_check_sees_it(kundli) -> None:
    from app.kundli.chart_snapshot import snapshot_id_of
    from app.nodes.generate import _snapshot_check

    moved = dataclasses.replace(kundli, planets=[{**p, "house": (p["house"] % 12) + 1}
                                                 if p.get("id") == "venus" else p for p in kundli.planets])
    assert snapshot_id_of(moved) != snapshot_id_of(kundli)
    recorded = {"chart_snapshot": {"id": snapshot_id_of(kundli)}}
    assert _snapshot_check({**recorded, "kundli": kundli}) == {"id": snapshot_id_of(kundli), "consistent": True}
    assert _snapshot_check({**recorded, "kundli": moved})["consistent"] is False
    assert snapshot_id_of(None) == "none"


def test_aspects_follow_the_parashari_rule_from_the_house_table(kundli) -> None:
    from app.kundli.chart_facts import build_chart_facts

    f = build_chart_facts(kundli)
    for graha, offsets in {"saturn": (3, 7, 10), "mars": (4, 7, 8), "jupiter": (5, 7, 9), "sun": (7,)}.items():
        home = f.house_of(graha)
        assert f.aspects[graha] == tuple(sorted((home + k - 2) % 12 + 1 for k in offsets))
    assert "rahu" not in f.aspects and "ketu" not in f.aspects


# ── 3. per-stage observability ──────────────────────────────────────
def _call(purpose, model, *, ok=True, fb=False, err=None, i=10, o=5, ms=100):
    return SimpleNamespace(purpose=purpose, model=model, success=ok, fallback_used=fb, error_code=err,
                           input_tokens=i, output_tokens=o, latency_ms=ms)


def test_the_stage_summary_splits_tokens_time_and_errors_by_stage() -> None:
    from app.observability.llm_trace import stage_summary

    calls = [_call("classify", INTENT_M), _call("answer", PRIMARY_M, ok=False, err="rate_limited:429", i=0, o=0),
             _call("answer", FALLBACK_M, fb=True, i=40, o=30), _call("quality_check", QUALITY_M, i=50, o=20),
             _call("humanize", HUMAN_M, i=25, o=25)]
    s = stage_summary(calls, {"quality_check": {"status": "STYLE_ISSUE"},
                              "validation": {"humanizer": {"status": "applied"}},
                              "chart_snapshot": {"id": "abc", "consistent": True}})
    st = s["stages"]
    assert st["intent"]["models"] == [INTENT_M] and st["intent"]["total_tokens"] == 15
    assert st["primary"]["api_errors"] == 1 and st["primary"]["rate_limited"] == 1
    assert st["fallback"]["invoked"] and st["fallback"]["total_tokens"] == 70
    assert st["quality"]["total_tokens"] == 70 and st["humanization"]["total_tokens"] == 50
    assert s["request"]["calls"] == 5 and s["request"]["total_tokens"] == 15 + 70 + 70 + 50
    assert s["fallback_invoked"] and s["quality_failed"] and s["humanization_changed"]
    assert s["chart_snapshot_consistent"] is True


@pytest.mark.parametrize("status,failed", [("PASS", False), ("SKIPPED", False), ("PENDING", False),
                                           ("UNAVAILABLE", False), ("CONFIRMED_ERROR", True), ("STYLE_ISSUE", True)])
def test_only_a_finding_counts_as_a_quality_failure(status, failed) -> None:
    from app.observability.llm_trace import stage_summary

    assert stage_summary([], {"quality_check": {"status": status}})["quality_failed"] is failed


def test_the_admin_stage_metrics_are_off_without_a_token_and_never_open(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from app.api.server import app
    from app.observability import stage_metrics

    stage_metrics.reset()
    stage_metrics.record({"stages": {"primary": {"invoked": True, "calls": 1, "total_tokens": 9, "models": [PRIMARY_M]}},
                          "request": {"calls": 1, "total_tokens": 9}, "fallback_invoked": False})
    client = TestClient(app)
    monkeypatch.delenv("ADMIN_METRICS_TOKEN", raising=False)
    assert client.get("/admin/stage-metrics").status_code == 404
    monkeypatch.setenv("ADMIN_METRICS_TOKEN", "t0k3n-for-tests")
    assert client.get("/admin/stage-metrics").status_code == 401
    assert client.get("/admin/stage-metrics", headers={"X-Admin-Token": "wrong"}).status_code == 401
    body = client.get("/admin/stage-metrics", headers={"X-Admin-Token": "t0k3n-for-tests"}).json()
    assert body["turns"] == 1 and body["stages"]["primary"]["models"] == {PRIMARY_M: 1}
    assert set(body["configured_models"]) >= {"intent", "primary", "fallback", "quality", "humanization"}
    assert "t0k3n" not in json.dumps(body)


# ── 4. natural Hinglish ─────────────────────────────────────────────
@pytest.mark.parametrize("text", ["Rozmarra ki zindagi mein iska matlab hai ki kaam badhega.",
                                  "Mera dheelay sujhav hai ki aap rukiye.", "Vyavsayik nirnay soch kar lijiye.",
                                  "Kintu kharcha kam rakhiye."])
def test_stilted_vocabulary_is_found(text) -> None:
    from app.evaluation.hinglish_style import assess

    assert assess(text, "hinglish").counts.get("stilted")


@pytest.mark.parametrize("text", ["Aapka career achha rahega, bas thoda patience rakhiye.",
                                  "Roz thodi savings kijiye, salah yahi hai.", "Shaadi 2027 ke baad ho sakti hai."])
def test_everyday_hinglish_is_not_flagged(text) -> None:
    from app.evaluation.hinglish_style import assess

    assert not assess(text, "hinglish").counts.get("stilted")


def test_a_humanizer_rewrite_that_changes_a_chart_fact_is_rejected(kundli) -> None:
    from app.kundli.chart_facts import build_chart_facts
    from app.nodes.humanize import check_rewrite

    original = "Aapke 7th house ke lord Jupiter 3rd house mein hain. Rozmarra ki zindagi mein dosti se rishta ban sakta hai."
    changed = "Aapke 7th house ke lord Saturn 3rd house mein hain. Roz ki life mein dosti se rishta ban sakta hai."
    ok, reason, _ = check_rewrite(original, changed, facts=build_chart_facts(kundli), style_id="whatsapp_hinglish",
                                  language="hinglish", issues_before=1, require_improvement=True, state=None, previous=())
    assert not ok, reason


def test_a_humanizer_rewrite_that_assumes_the_users_gender_is_rejected() -> None:
    """Regression (2026-12-01, live Claude Haiku humanizer, real benchmark case `hl-new-12`): the
    rewrite fixed a real spelling issue ("tutne" -> "tootne") but its closing question drifted from
    gender-neutral "jaanna chahenge" to feminine "jaanna chahengi", with no gender signal anywhere
    in the conversation. This must be rejected even though the detector found no OTHER issue in
    either version (`issues_before=0`, `require_improvement=False`, the "clean" shadow-sample path)."""
    from app.kundli.chart_facts import ChartFacts
    from app.nodes.humanize import check_rewrite

    original = ("Isse pehli shaadi ke tutne ki baat aur doosre vivah ki possibility dono milti hai.\n\n"
                "Kya aap partner ka nature ya shaadi ki timing bhi jaanna chahenge?")
    changed = ("Isse pehli shaadi ke tootne ki baat aur doosri shaadi ki possibility, dono dikhte hain.\n\n"
               "Kya aap partner ki nature ya shaadi ki timing ke baare mein bhi jaanna chahengi?")
    ok, reason, _ = check_rewrite(original, changed, facts=ChartFacts(available=False), style_id=None,
                                  language="hinglish", issues_before=0, require_improvement=False, state=None,
                                  previous=())
    assert not ok and reason == "introduced_gender_assumption", reason


def test_reordering_an_already_stated_dasha_is_not_dasha_added() -> None:
    """Regression (2026-12-01, real benchmark case `hl-money`): Sonnet only reordered "Antardasha
    Venus" -> "Venus Antardasha" (restating the identical fact), and the one-directional `_DASHA`
    regex read the natural-order rewrite as a brand-new claim. Both orders must resolve the same."""
    from app.evaluation.post_rewrite import _dashas

    original = "Aapki Antardasha Venus (June 2024 to April 2027) aapke 7th house mein hai."
    reordered = "Aapki Venus Antardasha (June 2024 se April 2027) aapke 7th house mein hai."
    assert _dashas(reordered) - _dashas(original) == set()


def test_a_genuinely_different_dasha_is_still_added(kundli) -> None:
    """The word-order fix must not stop catching a REAL addition: a rewrite naming a Dasha lord
    that was never mentioned at all must still be rejected."""
    from app.kundli.chart_facts import build_chart_facts
    from app.nodes.humanize import check_rewrite

    original = "Aapki Mercury Mahadasha chal rahi hai, jo career ke liye achha samay hai."
    changed = "Aapki Mercury Mahadasha aur Saturn Antardasha chal rahi hai, jo career ke liye achha samay hai."
    ok, reason, _ = check_rewrite(original, changed, facts=build_chart_facts(kundli), style_id="whatsapp_hinglish",
                                  language="hinglish", issues_before=1, require_improvement=True, state=None,
                                  previous=())
    # Rejected either way: the sample chart's real Saturn Antardasha is in the future, so the more
    # specific current/future fact-guard catches this invented claim before `dasha_added` would —
    # the point of this test is that SOME guard still rejects a genuinely new Dasha claim.
    assert not ok and "saturn" in reason, reason


def test_a_net_improving_rewrite_that_introduces_a_gender_assumption_is_still_rejected(kundli) -> None:
    """The gender check runs BEFORE the scalar issue-count comparison, so it must reject this even
    with `require_improvement=True` and an `issues_before` high enough that the eventual word-count
    comparison alone would have called it an improvement (a defective-case rewrite that fixes real
    problems elsewhere can net-improve while still introducing an unsupported gender assumption —
    only the dedicated check catches that; the scalar count never gets a chance to)."""
    from app.kundli.chart_facts import build_chart_facts
    from app.nodes.humanize import check_rewrite

    original = ("Aapke 7th house ke lord Jupiter 3rd house mein hain. Rozmarra ki zindagi mein dosti se "
                "rishta ban sakta hai.\n\nKya aap partner ka nature jaanna chahenge?")
    changed = ("Aapke 7th house ke lord Jupiter 3rd house mein hain. Roz ki life mein dosti se rishta ban sakta hai.\n\n"
               "Kya aap partner ka nature jaanna chahengi?")
    ok, reason, after = check_rewrite(original, changed, facts=build_chart_facts(kundli), style_id="whatsapp_hinglish",
                                      language="hinglish", issues_before=5, require_improvement=True, state=None,
                                      previous=())
    assert not ok and reason == "introduced_gender_assumption", (reason, after)


# ── 5. one turn through all five stages ─────────────────────────────
class StageEndpoint:
    """Answers by model id, so the test does not depend on call order."""

    def __init__(self, fail_primary: bool = False, bad_intent_json: bool = False) -> None:
        self.fail_primary, self.bad_intent_json, self.models = fail_primary, bad_intent_json, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        model = kw["model"]
        self.models.append(model)
        if model == INTENT_M:
            text = "{not json" if self.bad_intent_json else json.dumps(
                {"intent": "marriage", "confidence": 0.9, "language": "english", "routing_decision": "answer"})
        elif model == PRIMARY_M:
            if self.fail_primary:
                raise http_error(429, "rate limited")
            text = GOOD
        elif model == FALLBACK_M:
            text = GOOD
        elif model == QUALITY_M:
            text = json.dumps({"status": "evaluated", "overall_score": 92, "issues": []})
        elif model == HUMAN_M:
            text = json.dumps({"status": "success", "humanized_bubbles": [GOOD], "language": "english",
                               "meaning_preserved": True})
        else:
            text = GOOD                                       # any other helper call (grammar, judge)
        return _completion(reply(text), model)


def _five_stage(monkeypatch, endpoint: StageEndpoint):
    from app.llm import llm_factory, streaming

    base = settings_module.settings
    nvidia = dataclasses.replace(base.nvidia, api_key="nvapi-test", classifier=INTENT_M, classifier_fallback=INTENT_FB,
                                 main=PRIMARY_M, fallback=FALLBACK_M, quality_checker=QUALITY_M, humanizer=HUMAN_M,
                                 light_model="", main_reasoning_models=())
    flags = dataclasses.replace(base.flags, classifier_mode="llm", quality_checker_mode="live",
                                humanizer_mode="live", evaluation_async=False)
    rel = dataclasses.replace(base.reliability, max_retries=0, hedge_after_seconds=0.0)
    patched = dataclasses.replace(base, llm_provider="nvidia", nvidia=nvidia, flags=flags, reliability=rel,
                                  enable_evaluation=False)
    for module in (llm_factory, streaming):
        monkeypatch.setattr(module, "settings", patched)
    object.__setattr__(base, "nvidia", nvidia)
    object.__setattr__(base, "flags", flags)
    monkeypatch.setattr(llm_factory, "_openai_client", lambda: endpoint)


@pytest.fixture
def _restore_settings():
    s = settings_module.settings
    saved = (s.nvidia, s.flags)
    yield
    object.__setattr__(s, "nvidia", saved[0])
    object.__setattr__(s, "flags", saved[1])


def _turn(kundli, question="When will I get married, and what kind of partner suits me?"):
    from app.graph.chatbot_graph import run_turn

    return run_turn(question, f"s-five-{id(kundli)}-{question[:5]}", "u-five", kundli=kundli, response_style="english")


def test_a_healthy_turn_uses_intent_primary_and_quality_and_never_the_fallback(monkeypatch, kundli,
                                                                                _restore_settings, turn_env) -> None:
    endpoint = StageEndpoint()
    _five_stage(monkeypatch, endpoint)
    state = _turn(kundli)
    s = state["metrics"]["stage_summary"]
    assert s["stages"]["intent"]["models"] == [INTENT_M]
    assert s["stages"]["primary"]["models"] == [PRIMARY_M]
    assert not s["stages"]["fallback"]["invoked"] and FALLBACK_M not in endpoint.models
    assert s["stages"]["quality"]["models"] == [QUALITY_M] and s["quality_status"] == "PASS"
    assert not s["stages"]["humanization"]["invoked"]          # a clean reply needs no polish: no call
    assert s["chart_snapshot_id"] and s["chart_snapshot_consistent"] is True
    assert "Jupiter" in state["response"] and "3rd" in state["response"]


def test_a_failed_primary_hands_over_to_the_fallback_only_then(monkeypatch, kundli, _restore_settings, turn_env) -> None:
    endpoint = StageEndpoint(fail_primary=True)
    _five_stage(monkeypatch, endpoint)
    state = _turn(kundli, "When will I get married?")
    s = state["metrics"]["stage_summary"]
    assert s["fallback_invoked"] and s["stages"]["fallback"]["models"] == [FALLBACK_M]
    assert s["stages"]["primary"]["rate_limited"] >= 1
    assert state["metrics"]["fallback_used"] and not state["metrics"]["generation_failed"]


def test_malformed_intent_json_falls_back_to_the_rules_and_the_turn_is_answered(monkeypatch, kundli,
                                                                                _restore_settings, turn_env) -> None:
    endpoint = StageEndpoint(bad_intent_json=True)
    _five_stage(monkeypatch, endpoint)
    state = _turn(kundli, "When will I get married?")
    assert state["metrics"]["intent_method"] == "keyword-fallback" and state["metrics"]["intent"] == "marriage"
    assert not state["metrics"]["generation_failed"]


# ── 6. the per-turn length lines must not reach a user (found 2026-11-29: Bolt echoed one) ─────────
@pytest.mark.parametrize("text", [
    "Aapki financial growth ke chances hain.\n\nLENGTH FOR THIS ANSWER: ONE message, about 15–35 words",
    "Achha hai. [Answer directly in ONE message of 15–35 words: the answer first]",
    "Do not explain planets or houses one by one.",
])
def test_the_length_lines_count_as_a_prompt_leak(text) -> None:
    from app.prompts.language import leaks_prompt

    assert leaks_prompt(text)


def test_an_ordinary_direct_answer_is_not_a_leak() -> None:
    from app.prompts.language import leaks_prompt

    assert not leaks_prompt("Career mein steady growth ke chances hain, kyunki Jupiter 6th house mein hai.")
    assert not leaks_prompt("आपका करियर सेवा और विश्लेषण वाले क्षेत्रों में आगे बढ़ सकता है।")


@pytest.mark.parametrize("question,intent", [("मेरे जीवनसाथी का स्वभाव कैसा होगा?", "marriage"),
                                              ("मेरा करियर कैसा रहेगा?", "career")])
def test_hindi_direct_questions_are_simple_and_a_house_word_inside_a_word_is_not_a_house(question, intent) -> None:
    from app.prompts.answer_depth import classify_depth

    assert classify_depth(question, intent) == "simple"
