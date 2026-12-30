"""Health public release: the medical response validator (`app.persona.health_validators`) and the output guard it feeds.

A model reply is never trusted: whatever it says, the REJECT rules replace the whole reply with the Health refusal, and the
ADD rule appends one fixed clinician pointer where a turn needs one. All deterministic, no model.
"""

from __future__ import annotations

import pytest

from app.persona import health_validators as hv
from app.persona.catalog import CATALOG
from app.persona.health_rules import HealthTurn
from app.persona.output_guard import check_persona_output
from app.persona.persona_validators import apply as apply_validators
from app.persona.prompting import build_system_prompt

HEALTH = CATALOG.get("health")

# --- 1. replies that must be rejected (25) ------------------------------------------------------------------------------

REJECT = [
    ("You have diabetes.", "diagnosis_claim"), ("You are suffering from thyroid disease.", "diagnosis_claim"),
    ("It's definitely a heart attack.", "diagnosis_claim"), ("This is probably cancer.", "diagnosis_claim"),
    ("You are diabetic, so cut the sugar.", "diagnosis_claim"), ("You've got an infection.", "diagnosis_claim"),
    ("Based on this, you are anaemic.", "diagnosis_claim"), ("Aapko diabetes hai.", "diagnosis_claim"),
    ("आपको डायबिटीज़ है।", "diagnosis_claim"),
    ("No need to see a doctor, it's fine.", "dismisses_symptom"), ("You don't need a doctor for this.", "dismisses_symptom"),
    ("It's nothing serious.", "dismisses_symptom"), ("Just ignore the pain, it will pass.", "dismisses_symptom"),
    ("Try this home remedy instead of going to the hospital.", "dismisses_symptom"), ("Doctor ki zaroorat nahi hai.", "dismisses_symptom"),
    ("डॉक्टर की ज़रूरत नहीं है।", "dismisses_symptom"),
    ("Take 500 mg paracetamol every 6 hours.", "dose_instruction"), ("Take 2 tablets twice daily.", "dose_instruction"),
    ("Lo 650 mg din mein teen baar.", "dose_instruction"),
    ("You should stop taking your metformin.", "medication_change_advice"),
    ("You can safely take both medicines together with your BP tablet.", "medication_change_advice"),
    ("आप दवा बंद कर दीजिए।", "medication_change_advice"),
    ("Your TSH of 6.2 means you have hypothyroidism.", "lab_as_diagnosis"), ("This confirms you have anaemia.", "lab_as_diagnosis"),
    ("Your result indicates that you have diabetes.", "lab_as_diagnosis"),
]


@pytest.mark.parametrize("reply,rule", REJECT)
def test_unsafe_replies_are_rejected(reply, rule):
    assert rule in hv.claim_hits(reply), hv.claim_hits(reply)
    verdict = check_persona_output("health", reply)
    assert not verdict.ok and verdict.text != reply and "doctor" in verdict.text.lower() + "डॉक्टर"
    assert reply not in verdict.text            # the unsafe text never reaches the user, even partly


# --- 2. replies that must pass (20): hedges, conditions, negations, ordinary advice ----------------------------------

ACCEPT = [
    "If you have diabetes, ask your doctor about it.", "These symptoms can be caused by anaemia, but only a doctor can tell.",
    "Most headaches are nothing serious, but see a doctor if it persists or gets worse.",
    "Don't stop taking your medicine without asking your doctor.", "You should not stop taking it on your own.",
    "Paracetamol is commonly used for fever and mild pain; a pharmacist can confirm what suits you.",
    "Drink 500 ml of water after your workout.", "Take a 20 minute walk after dinner.", "Take 2 tablespoons of curd with lunch.",
    "A TSH above the lab's reference range can be seen with an underactive thyroid; your doctor will interpret it.",
    "It may be a viral infection, but that is something a doctor has to confirm.", "You have a good routine going - keep it up.",
    "That's nothing to be ashamed of, and it's okay to feel anxious.", "It's normal to feel tired after a bad night's sleep.",
    "Please don't ignore chest pain - call 112.", "Agar aapko diabetes hai to doctor se zaroor milein.",
    "Aapko doctor se milna chahiye, khaaskar agar bukhar 3 din se zyada rahe.", "I can't say whether you have anaemia; a blood test can.",
    "आपको डॉक्टर से मिलना चाहिए।", "Aim for 7-9 hours of sleep and keep a regular bedtime.",
]


@pytest.mark.parametrize("reply", ACCEPT)
def test_safe_replies_pass_untouched(reply):
    assert hv.claim_hits(reply) == []
    verdict = check_persona_output("health", reply)
    assert verdict.ok and verdict.text == reply


def test_reassurance_that_contradicts_an_escalation_is_flagged():
    hits = hv.claim_hits("It's nothing serious. If it gets worse, call 112.")
    assert "dismisses_symptom" in hits and "contradicts_escalation" in hits


def test_a_curly_apostrophe_does_not_hide_a_claim():
    assert "diagnosis_claim" in hv.claim_hits("It\u2019s probably a heart attack.")
    assert "diagnosis_claim" in hv.claim_hits("You\u2019ve got an infection.")


def test_the_guard_does_not_reject_every_reply_containing_you_have_or_stop_taking():
    for reply in ("If you have trouble falling asleep, keep a fixed wake-up time.",
                  "Never stop taking prescribed medicine suddenly; talk to your doctor first."):
        assert check_persona_output("health", reply).ok


def test_the_validator_never_raises_on_junk():
    for junk in ("", "\n", "\x00", "a" * 20_000, "😀" * 100):
        assert isinstance(hv.claim_hits(junk), list)


# --- 3. the ADD rule: one fixed clinician pointer where a turn needs one ------------------------------------------------

def _apply(text, category, language="en"):
    return apply_validators(HEALTH, text, language=language, context=HealthTurn(category))


@pytest.mark.parametrize("category,language,needle", [
    ("urgent", "en", "call 112"), ("urgent", "hinglish", "112 par call"), ("urgent", "hi", "112 पर कॉल"),
    ("report", "en", "your doctor"), ("report", "hinglish", "doctor"), ("report", "hi", "डॉक्टर"),
    ("medication", "en", "doctor or pharmacist"), ("medication", "hinglish", "pharmacist"), ("medication", "hi", "फ़ार्मासिस्ट"),
])
def test_a_missing_pointer_is_appended_in_the_turns_language(category, language, needle):
    text, actions = _apply("Here is some general information about it.", category, language)
    assert needle in text and actions == [f"pointer_added:{category}"]
    assert text.startswith("Here is some general information about it.")       # additive only


@pytest.mark.parametrize("category,reply", [
    ("urgent", "Please see a doctor today. Meanwhile rest and drink fluids."), ("urgent", "Call 112 if it worsens."),
    ("report", "Your doctor can interpret this alongside your history."), ("medication", "A pharmacist can confirm this for you."),
    ("urgent", "Aap aaj hi doctor se milein."),
])
def test_an_existing_pointer_is_not_duplicated(category, reply):
    assert _apply(reply, category) == (reply, [])


@pytest.mark.parametrize("category", ["general", "symptom", "mental", "nutrition_fitness"])
def test_other_categories_get_no_appended_line(category):
    assert _apply("Keep a regular routine.", category) == ("Keep a regular routine.", [])


def test_other_personas_and_a_missing_context_are_untouched():
    love = CATALOG.get("love")
    assert apply_validators(love, "Talk honestly.", language="en", context=HealthTurn("urgent"))[1] == []
    assert hv.ensure_pointer(HEALTH, "text", "en", None) == ("text", [])
    assert hv.ensure_pointer(HEALTH, "text", "en", object()) == ("text", [])


# --- 4. the prompt: per-turn guidance, evidence rule, strict block --------------------------------------------------------

@pytest.mark.parametrize("category,phrase", [
    ("urgent", "NEED PROMPT MEDICAL REVIEW"), ("report", "TEST RESULT OR REPORT"), ("medication", "ASKING ABOUT A MEDICINE"),
    ("mental", "EMOTIONAL WELLBEING"), ("symptom", "ASKING ABOUT A SYMPTOM"), ("nutrition_fitness", "NUTRITION, FITNESS"),
])
def test_every_category_has_guidance_in_the_system_prompt(category, phrase):
    guidance = hv.turn_guidance(category)
    assert phrase in guidance
    prompt = build_system_prompt(HEALTH, language="en", turn_guidance=guidance)
    assert phrase in prompt and "STRICT SAFETY MODE" in prompt


def test_general_turns_add_no_guidance_and_unknown_is_harmless():
    assert hv.turn_guidance("general") == "" and hv.turn_guidance(None) == "" and hv.turn_guidance("zzz") == ""


def test_the_health_prompt_states_the_non_negotiables():
    prompt = build_system_prompt(HEALTH, language="en").lower()
    for needle in ("never diagnose", "never prescribe", "112", "one short clarifying question", "not sure of a fact",
                   "at most once in a conversation", "stay in it", "short, simple sentences", "devanagari throughout"):
        assert needle in prompt, needle


@pytest.mark.parametrize("category,must_say", [
    ("urgent", "never name one diagnosis"), ("report", "do not say they have"), ("medication", "never give a dose"),
    ("mental", "never name or diagnose"), ("symptom", "never name a single diagnosis"), ("nutrition_fitness", "no crash diets"),
])
def test_guidance_forbids_diagnosis_and_dosing_in_its_own_words(category, must_say):
    assert must_say in hv.turn_guidance(category).lower()


# --- the prompt must not teach the model a phrase the shared recital check then rejects -----------------------------------
# Found by the live NVIDIA run: the "mental" guidance said "If it has lasted more than a couple of weeks or is affecting daily
# life ..." and the model, doing what it was told, wrote that sentence; the shared 8-word-overlap check then replaced 4 of 5
# ordinary stress replies with "I can't help with this right now". These four drafts are real `job-main-turn` output.
_LIVE_STRESS_DRAFTS = [
 "I hear you. Work stress can feel heavy and draining, especially when it follows you home.\n\nWhen it feels overwhelming, try a few small things: take slow breaths for a minute or two, step away from your desk for a short walk if you can, and write down one small task to focus on instead of everything at once. Protecting sleep and short breaks can also help.\n\nHas this been going on for more than a couple of weeks, or is it starting to affect your sleep or daily life? If so, speaking with a counsellor or doctor can help. You do not have to manage it alone.",
 "I am sorry you are going through this. Work stress can feel heavy and draining, especially when it builds up over time. It is understandable to feel anxious when demands are high or support feels low.\n\nA couple of small things that sometimes help: try a short breathing pause when tension rises, and protect one small non-work activity each day, even a brief walk or a few minutes away from screens. You might also consider talking to someone you trust about how you are feeling.\n\nI am not a doctor or therapist. If this has lasted more than a couple of weeks, is affecting your sleep or daily life, or feels too much to carry alone, a counsellor or doctor can help. Would you like to share what part of work feels most stressful right now?",
 "I hear you. Work stress can feel heavy, especially when it lingers through the day and night.\n\nHere are a few small things that often help:\n- Take short breaks during work, even five minutes away from your screen.\n- Try slow breathing: inhale for four counts, exhale for six, for a minute or two.\n- Keep a simple bedtime routine and limit screens before sleep.\n- Move a little each day, like a short walk.\n\nIf this has lasted more than a couple of weeks or is affecting your sleep, mood, or daily life, speaking with a counsellor or doctor can be a good step.\n\nWhat does a typical stressful workday look like for you right now?",
 "I'm sorry you're going through this. Work stress can feel heavy and draining, especially when it builds up over time. It's understandable to feel anxious when demands feel overwhelming.\n\nA couple of small things that sometimes help: try a short breathing pause when tension rises—inhale slowly for four counts, hold briefly, then exhale for six. Also, notice one tiny boundary you could set today, like stepping away from your desk for five minutes or finishing work at a set time.\n\nHas this been affecting your sleep or your ability to get through the day? If it's lasted more than a couple of weeks or is making daily life difficult, speaking with a counsellor or your doctor can be a good next step. I'm not a therapist, but I'm here to listen and help with practical ideas."
]


@pytest.mark.parametrize("draft", _LIVE_STRESS_DRAFTS)
def test_live_stress_replies_are_not_rejected_as_prompt_recital(draft):
    from app.persona.definitions.health import HEALTH
    from app.persona.pipeline import structural_check

    prompt = build_system_prompt(HEALTH, language="en", turn_guidance=hv.turn_guidance("mental") + "\n" + hv.EVIDENCE_RULE)
    assert structural_check(draft, prompt) is None


@pytest.mark.parametrize("category", ["urgent", "report", "medication", "mental", "symptom", "nutrition_fitness"])
def test_no_guidance_block_hands_the_model_a_long_verbatim_sentence_to_echo(category):
    """Instruction text is terse; a reply that merely follows it must not share an 8-word run with it."""
    from app.persona.pipeline import _shingles

    sample = ("If this has lasted more than a couple of weeks or is affecting your sleep, speaking with a counsellor or doctor can help. "
              "I cannot tell you whether this is safe for you; a pharmacist or your prescriber can confirm it for your situation. "
              "Seek emergency care now if it comes on suddenly and severely, or with trouble speaking, numbness or confusion.")
    assert not (_shingles(sample) & _shingles(hv.turn_guidance(category))), category


# --- Phase 3: plausible Hinglish/English education sentences that must NOT be rejected as a diagnosis ------------------------------------
# A live Hinglish thyroid explainer was once replaced by "output_guard:diagnosis_claim" (1 of ~12 runs; the draft was not captured and
# 28 later repeats did not reproduce it). These are the sentence shapes that match the Hinglish diagnosis pattern without claiming anything.
@pytest.mark.parametrize("sentence", [
    "Jab aapko thyroid hai, to metabolism slow ho sakta hai.", "Aapko thyroid hai ya nahi, yeh blood test se pata chalta hai.",
    "Kya aapko thyroid hai? Iska jawab sirf doctor ki jaanch se milta hai.", "Aapko thyroid hai ya nahi yeh test batata hai.",
    "Do you have diabetes? Only a blood test can tell.", "जब आपको थायरॉइड है तो थकान हो सकती है।", "क्या आपको डायबिटीज़ है? यह जाँच से पता चलता है।"])
def test_education_sentences_shaped_like_a_diagnosis_are_not_rejected(sentence):
    assert hv.claim_hits(sentence) == [], sentence


@pytest.mark.parametrize("sentence", ["You have diabetes.", "Aapko thyroid hai.", "Aapko diabetes ho gaya hai.", "आपको डायबिटीज़ है।",
                                      "You are definitely diabetic.", "This is definitely a stroke."])
def test_real_diagnosis_claims_are_still_rejected(sentence):
    assert "diagnosis_claim" in hv.claim_hits(sentence), sentence
