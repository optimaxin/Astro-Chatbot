"""Conciseness pass (2026-11): per-turn length budget, 15–25-word bubbles,
safe redundancy removal. Offline; the live benchmark is
scripts/kundli_quality_bench.py."""

from __future__ import annotations

import pytest

from app.evaluation.conciseness import drop_repeated_date_ranges, redundant_pairs, restated_sentences
from app.evaluation.response_quality import apply_safe_fixes
from app.prompts.answer_depth import BUDGETS, classify_depth, length_line
from app.prompts.segments import MAX_WORDS, SEGMENT_SHAPE_RULES, segment_reply


# ── depth: decided in code, one budget per turn ───────────────────────
@pytest.mark.parametrize("question,intent,depth", [
    ("What is my Lagna?", "general_astrology", "simple"),
    ("Mera lagna kya hai?", "general_astrology", "simple"),
    ("मेरी राशि क्या है?", "general_astrology", "simple"),
    ("Jupiter kis house mein hai?", "general_astrology", "simple"),
    ("theek hai", "relationship", "simple"),
    ("I want you to reply in english", "career", "simple"),
    ("What is my current Dasha about?", "general_astrology", "normal"),
    ("Who is the lord of my 10th house and where is it placed?", "career", "normal"),
    ("So is my 7th lord strong?", "marriage", "normal"),
    ("Tell me about my career.", "career", "detailed"),
    ("Mera career kaisa rahega?", "career", "simple"),            # short single question: answered directly
    ("Engineering acchi rahegi kya?", "career", "simple"),
    ("Mera career ke baare mein batao", "career", "detailed"),
    ("मुझे मेरी शादी के बारे में बताइए।", "marriage", "detailed"),
    ("Give me a detailed career analysis with timing.", "career", "complex"),
    ("Mera partner kaisa hoga aur shaadi kab hogi? Detail mein batao", "marriage", "complex"),
    ("मेरी शादी का पूरा विश्लेषण बताइए — योग, जीवनसाथी, समय और दशा।", "marriage", "complex"),
])
def test_answer_depth(question: str, intent: str, depth: str) -> None:
    switch = question.startswith("I want you to reply")
    assert classify_depth(question, intent, switch_only=switch) == depth


def test_a_tag_question_is_not_a_second_question() -> None:
    assert classify_depth("My Mercury is in the 7th house, right? What does that mean?", "general_astrology") \
        == "normal"


def test_budgets_match_the_brief() -> None:
    """Multi-bubble brief (2026-11-18): advice questions get four content messages (+ a follow-up). Word bands
    revised 2026-11-29 on approval: simple 15–35, normal 35–65, detailed 65–100."""
    assert BUDGETS["simple"].words == "15–35 words" and BUDGETS["simple"].messages == "ONE message"
    assert BUDGETS["normal"].messages == "TWO or THREE messages" and BUDGETS["normal"].words.startswith("35–65")
    assert BUDGETS["detailed"].messages == "FOUR messages" and BUDGETS["detailed"].words.startswith("65–100")
    assert BUDGETS["complex"].messages == "FOUR messages" and BUDGETS["complex"].words.startswith("70–100")
    for depth in BUDGETS:
        line = length_line(depth)
        assert "1–2 short sentences (15–30 words)" in line and "never leave out a chart fact" in line


def test_the_length_line_reaches_the_prompt(kundli) -> None:
    from app.prompts.builder import build_system_prompt
    from app.rag.retriever import RetrievalResult

    system = build_system_prompt("career", kundli, RetrievalResult.unavailable("x"), chat_bubbles=True,
                                 response_style="english", length_line=length_line("detailed"))
    assert "LENGTH FOR THIS ANSWER: FOUR messages" in system and "what they can do" in system
    assert system.index("LENGTH FOR THIS ANSWER") > system.index("HOW TO SHAPE THIS REPLY")


def test_the_length_is_restated_on_the_question_once_there_is_history(kundli) -> None:
    from app.memory.redis_memory import Message
    from app.prompts.answer_depth import turn_length_note
    from app.prompts.builder import build_messages
    from app.prompts.language import leaks_prompt
    from app.rag.retriever import RetrievalResult

    note = turn_length_note("detailed")
    assert "FOUR short chat messages" in note and "ONE sentence of at most 25 words" in note and leaks_prompt(note)
    retrieval = RetrievalResult.unavailable("x")
    fresh = build_messages("What about my career?", "career", kundli, retrieval, [], chat_bubbles=True,
                           response_style="english", length_note=note)
    # First turn too: a target only in the long system prompt was not followed (2026-11-19 audit).
    assert fresh[-1]["content"] == f"What about my career?\n\n{note}"
    assert "what it means for them" in note and "what they can do about it" in note and "at most two chart factors" in note
    history = [Message(role="user", content="What is my Dasha?", timestamp=0.0),
               Message(role="assistant", content="You are in Mercury Mahadasha. " * 20, timestamp=1.0)]
    later = build_messages("What about my career?", "career", kundli, retrieval, history, chat_bubbles=True,
                           response_style="english", length_note=note)
    assert later[-1]["content"] == f"What about my career?\n\n{note}"
    assert later[2]["content"] == history[1].content                 # stored history unchanged


def test_the_shape_rules_carry_the_concision_rules() -> None:
    for phrase in ("ONE complete thought in 1–2 short sentences", "Never say the same thing twice",
                   "At most TWO messages may name a placement", "No survey of the chart",
                   "only when the question is about timing or the Dasha itself",
                   "lists where to look, not what to include", "Partnership-based business and consulting"):
        assert phrase in SEGMENT_SHAPE_RULES, phrase


# ── segmentation keeps working at the new size ────────────────────────
def test_an_oversized_message_is_split_between_sentences() -> None:
    text = ("Your 10th house is Sagittarius and its lord Jupiter sits in the 6th house, which links your career "
            "with service. Traditionally this favours service-oriented work such as medicine, law or finance, "
            "where steady effort, patience and careful problem-solving are rewarded slowly but surely over the coming "
            "years.")
    assert len(text.split()) > MAX_WORDS
    bubbles = segment_reply(text)
    assert len(bubbles) == 2 and " ".join(bubbles) == text


def test_a_long_single_sentence_is_never_cut() -> None:
    text = ("Your running Mercury Mahadasha from January 2021 to January 2038 together with the Venus Antardasha "
            "from June 2024 to April 2027 is traditionally linked with partnership, communication and service "
            "work in your chart.")
    assert segment_reply(text) == [text]


def test_short_answers_stay_in_one_bubble() -> None:
    assert segment_reply("Your Lagna is Pisces, ruled by Jupiter in the 6th house.") == \
        ["Your Lagna is Pisces, ruled by Jupiter in the 6th house."]


def test_detailed_answer_keeps_three_to_four_bubbles() -> None:
    text = ("Your 10th house is Sagittarius, and its lord Jupiter sits in the 6th house.\n\n"
            "Service-oriented work such as medicine, law or finance suits this placement.\n\n"
            "Growth comes through steady effort and a reputation for solving problems.\n\n"
            "Would you like to look at business or job options next?")
    bubbles = segment_reply(text)
    assert 3 <= len(bubbles) <= 4 and bubbles[-1].endswith("?")


# ── redundancy: only the safe cases are removed ───────────────────────
def test_a_restatement_with_no_new_fact_is_removed() -> None:
    text = ("Venus in your 7th house supports harmony and affection in partnership. "
            "Venus in your 7th house also supports affection and harmony in partnership. "
            "Saturn in the 4th asks for patience at home.")
    assert restated_sentences(text) == [1]
    fixed, report = apply_safe_fixes(text, "english", "marriage")
    assert "also supports" not in fixed and "Saturn in the 4th" in fixed
    assert report.restated_removed == 1


def test_a_similar_sentence_with_a_new_chart_fact_is_kept() -> None:
    text = ("Venus in your 7th house supports harmony and affection in partnership. "
            "Jupiter in your 7th house also supports harmony and affection in partnership.")
    assert restated_sentences(text) == []


def test_paraphrases_are_left_to_the_prompt_not_deleted() -> None:
    text = ("Jupiter in the 7th house suggests consulting or partnership-based work will be rewarding. "
            "This placement can also indicate growth through business collaborations.")
    assert restated_sentences(text) == []


def test_a_dasha_range_is_given_once_per_reply() -> None:
    text = ("You are in Mercury Mahadasha (January 2021 to January 2038) with Venus Antardasha "
            "(June 2024 to April 2027). The Venus Antardasha (June 2024 to April 2027) favours partnership.")
    fixed, removed = drop_repeated_date_ranges(text)
    assert removed == 1 and fixed.count("(June 2024 to April 2027)") == 1
    assert "(January 2021 to January 2038)" in fixed


def test_dates_already_given_are_dropped_unless_timing_is_asked() -> None:
    previous = "You are in Mercury Mahadasha (January 2021 to January 2038)."
    text = "Mercury Mahadasha (January 2021 to January 2038) favours communication work."
    fixed, removed = drop_repeated_date_ranges(text, previous, "How is my career?")
    assert removed == 1 and fixed == "Mercury Mahadasha favours communication work."
    kept, removed = drop_repeated_date_ranges(text, previous, "When does this period end?")
    assert removed == 0 and kept == text


def test_hindi_date_ranges() -> None:
    text = "बुध की महादशा (जनवरी 2021 से जनवरी 2038) चल रही है। बुध की महादशा (जनवरी 2021 से जनवरी 2038) शुभ है।"
    fixed, removed = drop_repeated_date_ranges(text)
    assert removed == 1 and fixed.count("2038") == 1


def test_redundant_pairs_measure() -> None:
    assert redundant_pairs("Venus in the 7th supports harmony and affection in partnership. "
                           "Venus supports affection and harmony in partnership life.") == 1
    assert redundant_pairs("Your Lagna is Pisces. Saturn sits in the 4th house of home.") == 0


# ── follow-up stays short ──────────────────────────────────────────────
def test_a_long_follow_up_is_not_kept() -> None:
    from app.prompts.followup import is_good_followup

    assert is_good_followup("Would you like to explore business or job options next?")
    assert not is_good_followup("Would you like me to explain in more detail how the Venus Antardasha and the "
                                "Mercury Mahadasha together affect your business and job options?")


def test_every_trailing_question_falls_under_the_follow_up_decision() -> None:
    # Not allowed: even a short "statement + question" loses the question.
    fixed, _ = apply_safe_fixes("Achha, theek hai. Samajh aaya?", "hinglish", "relationship",
                                followup_allowed=False)
    assert fixed == "Achha, theek hai."
    # Allowed but a probe about the user's plans, not an offer: removed.
    fixed, _ = apply_safe_fixes("Career ke liye service field achha hai. "
                                "Kya aap service ya legal field mein career options dekh rahe hain?",
                                "hinglish", "career", followup_allowed=True)
    assert not fixed.endswith("?")
    # Allowed and a specific offer: kept.
    fixed, report = apply_safe_fixes("Career ke liye service field achha hai. "
                                     "Kya aap business ya job options jaanna chahenge?",
                                     "hinglish", "career", followup_allowed=True)
    assert fixed.endswith("jaanna chahenge?") and report.follow_up_kept == 1


def test_a_simple_answer_becomes_one_bubble() -> None:
    from app.evaluation.conciseness import join_simple_answer

    text = "Aapki Moon sign Pisces hai.\n\nMoon aapke 1st house mein hai."
    joined = join_simple_answer(text, "simple")
    assert segment_reply(joined) == ["Aapki Moon sign Pisces hai. Moon aapke 1st house mein hai."]
    assert join_simple_answer(text, "normal") == text


def test_the_dasha_follow_up_suggestion_names_no_period() -> None:
    from app.prompts.followup import decide

    decision = decide("Meri dasha ka career par kya asar hai?", "general_astrology", "hinglish")
    assert "agli" not in decision.suggestion.lower() and "next" not in decision.suggestion.lower()


def test_an_echoed_format_note_is_removed_so_only_one_question_remains() -> None:
    """Live 2026-11-19: the model echoed the follow-up instruction after its
    question; the reply no longer ended on "?" and a second question was added."""
    from app.evaluation.response_quality import apply_safe_fixes

    text = ("Jo bhi aap choose karein, discipline aur knowledge ko saath rakhiye.\n\n"
            "Kya aap business ki timing ke baare mein bhi jaanna chahenge? "
            "(This is the follow-up question — one short sentence, under 15 words.)")
    fixed, report = apply_safe_fixes(text, "hinglish", "career", "kis par focus karun?", followup_allowed=True)
    assert "(" not in fixed and fixed.rstrip().endswith("?") and fixed.count("?") == 1
    assert any(f.startswith("format_note_removed") for f in report.terminology_fixes)
    plain = "Your 7th lord (Jupiter) sits in your 3rd house."
    assert apply_safe_fixes(plain, "english", "marriage")[0] == plain
    labelled = "Venus 7th house mein hai.\n\nFollow-up: Kya aap shaadi ki timing bhi jaanna chahenge?"
    fixed = apply_safe_fixes(labelled, "hinglish", "marriage", "Mera partner kaisa hoga?", followup_allowed=True)[0]
    assert fixed.endswith("\n\nKya aap shaadi ki timing bhi jaanna chahenge?")


# ── approved word bands (2026-11-29): simple 15–35, normal 35–65, detailed 65–100 ──
def test_the_per_turn_notes_state_the_approved_bands() -> None:
    from app.prompts.answer_depth import turn_length_note

    normal = turn_length_note("normal", "Mera career kaisa rahega aur kab tak?")
    assert "20 words" in normal and "65 at most" in normal
    detailed = turn_length_note("detailed", "Tell me about my career.")
    assert "65–100 words" in detailed
    assert "15–35 words" in turn_length_note("simple", "Engineering acchi rahegi kya?")
    assert "never more than 65 words" in turn_length_note("normal", "Who rules my 7th house and where is it?")


def test_a_normal_answer_inside_the_new_band_is_never_trimmed() -> None:
    from app.evaluation.conciseness import trim_to_budget

    # three sentences, 66 words in total: over the old 55-word target, inside the approved 65-word band + margin
    text = ("Your career looks steady, with growth coming through service-oriented work rather than quick jumps, "
            "so patience will pay off well here.\n\n"
            "Jupiter, the lord of your 10th house, sits in the 6th house of work and service, which is the chart "
            "reason for this slow, dependable pattern.\n\n"
            "The current Saturn period supports disciplined effort, so the next two years can bring a clear "
            "promotion if you keep building your skills.")
    assert 60 < len(text.split()) <= 75
    assert trim_to_budget(text, "normal") == (text, 0)


def test_a_normal_answer_far_beyond_the_band_is_still_trimmed() -> None:
    from app.evaluation.conciseness import trim_to_budget

    sentence = "Jupiter in the 6th house gives steady growth through service and careful, honest, patient work."
    text = "\n\n".join([sentence] * 7)
    out, removed = trim_to_budget(text, "normal")
    assert removed >= 1 and len(out.split()) <= 75


def test_every_language_style_forbids_invented_causes() -> None:
    from app.prompts.response_style import get_style

    for style_id in ("whatsapp_hinglish", "english", "hindi"):
        assert "Never invent a mechanism" in get_style(style_id).instruction, style_id

