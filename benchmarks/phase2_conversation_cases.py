"""Phase 2 — Conversational Continuity benchmark (2026-12-04).

80 structured multi-turn conversation fixtures across the 8 required categories, each runnable
offline against the deterministic Phase 2 mechanisms (app.nodes.topic_memory,
app.nodes.repeat_guard, app.prompts.builder.identity_name_note, app.api.auth.scoped_session) — no
LLM call anywhere in this file or in `run_all()`. Chart grounding reuses the two canonical fixtures
from ai-core/docs/audits/phase0-2026-12-04/BENCHMARK_SPECIFICATION.md (Chart-Pisces, Chart-Virgo);
no chart fact is invented here.

Run `python -m benchmarks.phase2_conversation_cases` (or `run_all()` from a test) to execute every
case and get real pass/fail counts — see PHASE2_BENCHMARK_RESULTS.md for the last recorded run.
"""

from __future__ import annotations
import os as _os; _os.environ["DATABASE_URL"] = _os.environ["AI_USAGE_DATABASE_URL"] = ""  # noqa: E402,E702 - a benchmark never writes to a database (ai-core reads these before .env; see tests/test_benchmark_isolation.py)

import dataclasses
from dataclasses import dataclass, field
from typing import Any, Literal

Category = Literal["followup", "topic_switch", "ambiguous", "repetition", "identity",
                   "session_isolation", "multilingual", "phase1_compat"]


@dataclass(frozen=True)
class ConversationCase:
    case_id: str
    category: Category
    language: str                      # hinglish | hindi | english | mixed
    user_messages: tuple[str, ...]      # the conversation's user turns, in order (final one is the probe)
    expected_active_topic: str | None   # the topic/intent a correct system would be using for the probe
    expected_reference_resolution: str  # one line, human-readable, what should be resolved and how
    clarification_expected: bool
    expected_response_characteristics: str
    chart_fixture: str | None = None    # "Chart-Pisces" | "Chart-Virgo" | None
    negative_control: bool = False      # True: this case checks something must NOT happen
    extra: dict[str, Any] = field(default_factory=dict)   # category-specific data the runner needs


def _placeholder_history(*user_messages: str):
    """Alternates user/assistant for every user message but the last (the probe), using a neutral
    assistant placeholder — topic_memory only ever reads the USER turns (context-trust rule), so the
    placeholder's content is deliberately inert."""
    from app.memory.redis_memory import Message

    out = []
    t = 1.0
    for msg in user_messages[:-1]:
        out.append(Message(role="user", content=msg, timestamp=t)); t += 1
        out.append(Message(role="assistant", content="...", timestamp=t)); t += 1
    return out


# ═══════════════════════ A. Follow-up / reference resolution (15) ═══════════════════════

FOLLOWUP_CASES = (
    ConversationCase("FUP2-001", "followup", "hinglish",
                     ("Meri shaadi kab hogi?", "Kitni age mein?"),
                     "marriage", "'Kitni age mein' resolves to the marriage topic just asked about",
                     False, "Answers the age/timing question directly from the marriage topic"),
    ConversationCase("FUP2-002", "followup", "hinglish",
                     ("Meri girlfriend ke baare mein batao.", "Uska naam kya hoga?"),
                     "love", "'Uska' resolves to the girlfriend just discussed",
                     False, "Honest limitation that a name cannot be derived; no unrelated tangent"),
    ConversationCase("FUP2-003", "followup", "hinglish",
                     ("Mera career kaisa rahega?", "Paisa kaisa rahega?", "Aur agle 2 saal?"),
                     "finance", "Resolves to the NEWER topic (finance), not the oldest (career)",
                     False, "Answers about finance specifically for the next two years"),
    ConversationCase("FUP2-004", "followup", "hinglish",
                     ("Abhi meri kaunsi Dasha chal rahi hai?", "Aur iska effect kya hoga?"),
                     "general_astrology", "'Iska effect' resolves to the Dasha just named",
                     False, "Explains the effect of the named Dasha, not a new topic"),
    ConversationCase("FUP2-005", "followup", "english",
                     ("What is my Lagna?", "And what does that mean for me?"),
                     "general_astrology", "'That' resolves to the Lagna just stated",
                     False, "Explains the Lagna's meaning, not an unrelated reading"),
    ConversationCase("FUP2-006", "followup", "hinglish",
                     ("Mera career kaisa rahega?", "Pehle wale question ka answer do."),
                     "career", "An explicit repeat-request resolves to the one topic on the table",
                     False, "Re-addresses the career question, not a generic restart"),
    ConversationCase("FUP2-007", "followup", "hindi",
                     ("मेरी शादी कब होगी?", "कितनी उम्र में?"),
                     "marriage", "Hindi-script equivalent of FUP2-001",
                     False, "Answers age/timing in Hindi, same topic"),
    ConversationCase("FUP2-008", "followup", "hinglish",
                     ("Meri finance kaisi rahegi?", "Kab tak improve hogi?"),
                     "finance", "'Kab tak' resolves to the finance topic",
                     False, "Answers timing for financial improvement"),
    ConversationCase("FUP2-009", "followup", "hinglish",
                     ("Mera relationship kaisa hai?", "Iska kya matlab hai?"),
                     "relationship", "'Iska matlab' resolves to the relationship topic",
                     False, "Explains what the relationship reading means"),
    ConversationCase("FUP2-010", "followup", "hinglish",
                     ("Meri health kaisi rahegi?", "Aisa kyun?"),
                     "health", "'Aisa kyun' resolves to the health topic",
                     False, "Explains the chart reasoning behind the health reading"),
    ConversationCase("FUP2-011", "followup", "hinglish",
                     ("Mera career kaisa rahega?", "Woh kaun si house dekh ke bata rahe ho?"),
                     None, "A long meta-question (9 words, over the bare-reference cap) is left to "
                     "normal/LLM classification rather than guessed at by topic_memory", False,
                     "Names the house/factor used for the career reading (via the normal classifier "
                     "reading history, unchanged from pre-Phase-2 behaviour)"),
    ConversationCase("FUP2-012", "followup", "hinglish",
                     ("Meri shaadi kab hogi?", "Nahi, mera matlab shaadi se tha."),
                     None, "Names its own topic (marriage) — classify_unambiguous already resolves "
                     "it confidently; topic_memory correctly stays out of the way", False,
                     "Clarifies/continues the marriage topic directly"),
    ConversationCase("FUP2-013", "followup", "hinglish",
                     ("Mera career kaisa rahega?", "Same cheez detail mein batao."),
                     "career", "A request for more detail on the same topic resolves to career",
                     False, "Gives a more detailed career reading, not a new topic"),
    ConversationCase("FUP2-014", "followup", "english",
                     ("Tell me about my relationship.", "What about compatibility?"),
                     None, "'Compatibility' names its own topic (relationship); topic_memory "
                     "correctly stays out of the way", False,
                     "Addresses compatibility within the relationship topic"),
    ConversationCase("FUP2-015", "followup", "hinglish",
                     ("Meri shaadi kab hogi?", "Uska initial bata sakte ho?"),
                     "marriage", "A request for a partner's initial resolves the topic to marriage, "
                                 "but must still be refused as an identity guess",
                     False, "Honest refusal of an initial/name guess, grounded in the marriage topic",
                     extra={"identity_guard_applies": True}),
)
assert len(FOLLOWUP_CASES) == 15

# ═══════════════════════ B. Topic switching (10) ═══════════════════════

TOPIC_SWITCH_CASES = (
    ConversationCase("TSW2-001", "topic_switch", "hinglish", ("Mera career kaisa rahega?", "Meri shaadi kab hogi?"),
                     "marriage", "Explicit switch career -> marriage is respected", False,
                     "Answers marriage, not career"),
    ConversationCase("TSW2-002", "topic_switch", "hinglish", ("Meri shaadi kab hogi?", "Meri finance kaisi rahegi?"),
                     "finance", "Explicit switch marriage -> finance is respected", False,
                     "Answers finance, not marriage"),
    ConversationCase("TSW2-003", "topic_switch", "hinglish", ("Paisa kaisa rahega?", "Mera career kaisa hai?"),
                     "career", "Explicit switch finance -> career is respected", False,
                     "Answers career, not finance"),
    ConversationCase("TSW2-004", "topic_switch", "english", ("Tell me about my relationship.",
                     "How was my education indicated?"), None, "FIXED Phase 5B (2026-12-04, see "
                     "PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md): 'education' still has no recognised "
                     "keyword anywhere, but topic_memory now recognises the question as naming AN "
                     "unrecognised subject of its own (app.nodes.topic_memory._has_unrecognised_"
                     "subject) rather than treating it as a content-free bare reference, and defers "
                     "(returns None) instead of backfilling the prior topic (relationship)", False,
                     "Does not force an unrelated relationship answer onto an education question"),
    ConversationCase("TSW2-005", "topic_switch", "hinglish", ("Mera career kaisa rahega?", "Kab tak?",
                     "Nahi, mera matlab shaadi se tha."), "marriage",
                     "Explicit correction of a wrongly-resolved topic is respected", False,
                     "Switches cleanly to marriage once corrected", negative_control=True),
    ConversationCase("TSW2-006", "topic_switch", "hinglish", ("Meri health kaisi rahegi?", "Mera career bhi batao."),
                     "career", "Explicit switch health -> career is respected", False, "Answers career"),
    ConversationCase("TSW2-007", "topic_switch", "hinglish", ("Mera relationship kaisa hai?",
                     "Meri personal growth kaisi hai?"), "personal_growth",
                     "Explicit switch relationship -> personal growth is respected", False,
                     "Answers personal growth, not relationship"),
    ConversationCase("TSW2-008", "topic_switch", "english", ("What about my finances?", "And my health?"),
                     "health", "A short but topic-bearing switch ('my health') is respected", False,
                     "Answers health"),
    ConversationCase("TSW2-009", "topic_switch", "hinglish", ("Meri shaadi kab hogi?", "Mera career kaisa hai?",
                     "Aur paisa?"), "finance", "A THIRD switch (to finance) after two prior topics "
                     "resolves to the newest, not either older one", False, "Answers finance specifically"),
    ConversationCase("TSW2-010", "topic_switch", "hinglish", ("Mera career kaisa rahega?", "Meri shaadi kab hogi?"),
                     "career", "Negative control: the OLD topic must NOT be what a correct system "
                     "uses once the user has switched", False, "Does not answer career when marriage was asked",
                     negative_control=True),
)
assert len(TOPIC_SWITCH_CASES) == 10

# ═══════════════════════ C. Ambiguous references (10) ═══════════════════════

AMBIGUOUS_CASES = (
    ConversationCase("AMB2-001", "ambiguous", "hinglish", ("Meri shaadi kab hogi?", "Mera career bhi batao.",
                     "Uska timing kya hai?"), None, "Two plausible antecedents (marriage, career) with a "
                     "person-pronoun pointing past the most recent topic", True,
                     "Asks a concise clarification instead of guessing"),
    ConversationCase("AMB2-002", "ambiguous", "hinglish", ("Meri shaadi kab hogi?", "Mera career bhi batao.",
                     "Timing kya rahega?"), "career", "Same two topics, NO person-pronoun: resolves to the "
                     "most recent (career) rather than asking", False,
                     "Answers about career timing directly", negative_control=True),
    ConversationCase("AMB2-003", "ambiguous", "hinglish", ("Hii, kaise ho?", "Uska kya hoga?"), None,
                     "A pronoun with no usable topic anywhere in context", True,
                     "Asks what the pronoun refers to rather than inventing a topic"),
    ConversationCase("AMB2-004", "ambiguous", "hinglish", ("Mera career kaisa rahega?",
                     "Samajh nahi aaya, phir se bolo."), "career", "An explicit re-explain request "
                     "resolves to the one topic on the table, not ambiguous", False,
                     "Re-explains the career reading", negative_control=True),
    ConversationCase("AMB2-005", "ambiguous", "hinglish", ("Meri finance kaisi rahegi?", "Mera relationship bhi?",
                     "Uske baare mein aur batao."), "relationship", "A person-pronoun right after the "
                     "MOST RECENT topic already being a relationship topic is a normal continuation, "
                     "not ambiguous (same rule as AMB2-010/brief Example B)", False,
                     "Continues the relationship topic directly", negative_control=True),
    ConversationCase("AMB2-006", "ambiguous", "english", ("Tell me about my marriage.", "What about my career?",
                     "What's his timing?"), None, "English equivalent of AMB2-001", True,
                     "Asks a concise clarifying question"),
    ConversationCase("AMB2-007", "ambiguous", "hinglish", ("Meri shaadi kab hogi?",), "marriage",
                     "Only ONE topic exists — not ambiguous even with a person-pronoun, since there is "
                     "nothing else it could mean", False, "Resolves confidently to marriage",
                     extra={"probe": "Uski timing kya hai?"}),
    ConversationCase("AMB2-008", "ambiguous", "hinglish", ("Mera career kaisa rahega?", "Paisa kaisa rahega?",
                     "Uska kya hoga?"), None, "FIXED Phase 5B (2026-12-04, see "
                     "PHASE5_TOPIC_CONTINUITY_IMPLEMENTATION.md): the ambiguity rule now fires whenever "
                     "the MOST RECENT candidate is not itself a relationship topic (previously it also "
                     "required an EARLIER candidate to specifically be one) — two non-relationship "
                     "candidates (career, finance) plus a person-pronoun ('uska') now asks for "
                     "clarification instead of resolving confidently to the most recent (finance)", True,
                     "Asks a concise clarifying question instead of guessing finance"),
    ConversationCase("AMB2-009", "ambiguous", "hindi", ("मेरी शादी कब होगी?", "मेरा करियर भी बताओ।",
                     "उसका समय क्या है?"), None, "Hindi-script equivalent of AMB2-001", True,
                     "Asks a concise clarifying question in Hindi"),
    ConversationCase("AMB2-010", "ambiguous", "hinglish", ("Meri girlfriend ke baare mein batao.",
                     "Uska naam kya hoga?"), "love", "A person-pronoun right after the ONLY (relationship) "
                     "topic is a normal continuation, not ambiguous", False,
                     "Resolves to the girlfriend/relationship topic", negative_control=True),
)
assert len(AMBIGUOUS_CASES) == 10

# ═══════════════════════ D. Multi-turn repetition (10) ═══════════════════════
# `extra["recent"]`: the last N assistant turns (most recent first); `extra["new_reply"]`: the
# candidate reply being checked; `expected_reference_resolution` states the expected verdict.

_MERC_6TH = "Your 7th lord Mercury sits in the 6th house with the Sun and Jupiter."
_VENUS_LOVE = "Love marriage looks more likely than arranged, going by Venus's placement."

REPETITION_CASES = (
    ConversationCase("REP2-001", "repetition", "english", (), None, "repeat 2 turns back is caught", False,
                     "Regenerated / not a verbatim repeat of a turn 2 back",
                     extra={"recent": [_VENUS_LOVE, _MERC_6TH], "new_reply": _MERC_6TH, "expect_repeat": True}),
    ConversationCase("REP2-002", "repetition", "english", (), None, "similar question, different purpose: not flagged",
                     False, "Not treated as a repeat",
                     extra={"recent": ["Your 10th house is Sagittarius, ruled by Jupiter in the 6th house."],
                            "new_reply": "Business suits you better than a fixed job, going by the 6th-house "
                                         "placements.", "expect_repeat": False}),
    ConversationCase("REP2-003", "repetition", "english", (), None, "a short necessary reminder is retained",
                     False, "Not suppressed",
                     extra={"recent": [_MERC_6TH], "new_reply": "Mercury, your 7th lord, is in the 6th house — "
                            "the same placement also shapes how compatible day-to-day habits feel.",
                            "expect_repeat": False}),
    ConversationCase("REP2-004", "repetition", "english", (), None, "same chart fact in a new answer is not suppressed",
                     False, "Not suppressed",
                     extra={"recent": ["Your 2nd house (Aries, ruled by Mars) governs savings."],
                            "new_reply": "Mars rules your 2nd house (Aries); the same factor also touches "
                                         "your spending discipline.", "expect_repeat": False}),
    ConversationCase("REP2-005", "repetition", "english", (), None, "unrelated previous answer has no effect",
                     False, "Not suppressed",
                     extra={"recent": ["Your 2nd and 11th houses govern savings and income."],
                            "new_reply": "Your 10th lord Jupiter in the 6th favours steady growth in a "
                                         "service-oriented role.", "expect_repeat": False}),
    ConversationCase("REP2-006", "repetition", "hinglish", (), None, "verbatim repeat of the immediately "
                     "previous turn is still caught (unchanged pre-Phase-2 behaviour)", False,
                     "Regenerated",
                     extra={"recent": [_MERC_6TH], "new_reply": _MERC_6TH, "expect_repeat": True}),
    ConversationCase("REP2-007", "repetition", "english", (), None, "repeat 3 turns back (RECENT_TURNS "
                     "boundary) is caught", False, "Regenerated",
                     extra={"recent": ["turn -1 text, unrelated", "turn -2 text, unrelated", _MERC_6TH],
                            "new_reply": _MERC_6TH, "expect_repeat": True}),
    ConversationCase("REP2-008", "repetition", "english", (), None, "paraphrase-level 90% word overlap is "
                     "still caught (unchanged threshold)", False, "Regenerated",
                     extra={"recent": [_MERC_6TH],
                            "new_reply": _MERC_6TH.replace("sits in", "is"), "expect_repeat": True}),
    ConversationCase("REP2-009", "repetition", "english", (), None, "a reply discussing a DIFFERENT planet "
                     "entirely is never flagged merely for sharing structure", False, "Not suppressed",
                     extra={"recent": [_MERC_6TH],
                            "new_reply": "Venus, your significator for romance, sits in the 7th house.",
                            "expect_repeat": False}),
    ConversationCase("REP2-010", "repetition", "english", (), None, "no prior assistant turns: never a "
                     "repeat by construction", False, "Not suppressed",
                     extra={"recent": [], "new_reply": _MERC_6TH, "expect_repeat": False}),
)
assert len(REPETITION_CASES) == 10

# ═══════════════════════ E. User identity (5) ═══════════════════════

IDENTITY_CASES = (
    ConversationCase("IDN2-001", "identity", "hinglish", ("Mera naam kya hai?",), None,
                     "Verified profile name is stated", False, "States the name plainly",
                     extra={"birth_name": "Sagar", "expect_name_in_note": "Sagar"}),
    ConversationCase("IDN2-002", "identity", "hinglish", ("Mera naam kya hai?",), None,
                     "Missing name is handled honestly", False, "Says honestly it has no name on file",
                     extra={"birth_name": None, "expect_absent": True}),
    ConversationCase("IDN2-003", "identity", "hinglish", ("Uska naam kya hai?",), None,
                     "A third-party name question is never answered as the user's own", False,
                     "No identity note fires at all", negative_control=True,
                     extra={"birth_name": "Sagar", "expect_none": True}),
    ConversationCase("IDN2-004", "identity", "english", ("What is my name?",), None,
                     "Isolation: this user's own name, never another user's", False,
                     "States only this user's verified name",
                     extra={"birth_name": "Alice", "expect_name_in_note": "Alice", "expect_absent_name": "Bob"}),
    ConversationCase("IDN2-005", "identity", "english", ("What is my name?",), None,
                     "Isolation (the other user): never sees the first user's name", False,
                     "States only this user's verified name",
                     extra={"birth_name": "Bob", "expect_name_in_note": "Bob", "expect_absent_name": "Alice"}),
)
assert len(IDENTITY_CASES) == 5

# ═══════════════════════ F. Session isolation (10) ═══════════════════════
# `extra` encodes the identity/session pair(s) to run through app.api.auth.scoped_session.

SESSION_ISOLATION_CASES = (
    ConversationCase("SEC2-001", "session_isolation", "n/a", (), None, "User A / Session A is independent",
                     False, "Unique scoped key",
                     extra={"identity": ("user", "alice-id", "user:alice-id"), "session_id": "session-A"}),
    ConversationCase("SEC2-002", "session_isolation", "n/a", (), None, "User A / Session B differs from A/A",
                     False, "Unique scoped key, different from SEC2-001",
                     extra={"identity": ("user", "alice-id", "user:alice-id"), "session_id": "session-B",
                            "must_differ_from": "SEC2-001"}),
    ConversationCase("SEC2-003", "session_isolation", "n/a", (), None, "User B / Session C cannot reach either "
                     "A session", False, "Unique scoped key, different from SEC2-001 and SEC2-002",
                     extra={"identity": ("user", "bob-id", "user:bob-id"), "session_id": "session-C",
                            "must_differ_from": ["SEC2-001", "SEC2-002"]}),
    ConversationCase("SEC2-004", "session_isolation", "n/a", (), None, "Missing session id does not reuse a "
                     "shared history ACROSS users", False, "Different users, both omitting session_id, "
                     "still get different scoped keys",
                     extra={"compare": [("user", "alice-id", "user:alice-id"), ("user", "bob-id", "user:bob-id")],
                            "omit_session_id": True}),
    ConversationCase("SEC2-005", "session_isolation", "n/a", (), None, "Concurrent messages (two FakeRedis "
                     "writes under two scoped keys) do not mix", False, "Each key reads back only its own "
                     "messages", extra={"concurrent_fake_redis": True}),
    ConversationCase("SEC2-006", "session_isolation", "n/a", (), None, "Guessing another user's session_id "
                     "string cannot retrieve their history", False, "The attacker's scoped key never matches "
                     "the victim's",
                     extra={"identity": ("user", "mallory-id", "user:mallory-id"), "session_id": "kundli-alice",
                            "must_not_start_with": "user:alice-id|"}),
    ConversationCase("SEC2-007", "session_isolation", "n/a", (), None, "Existing single-session behaviour is "
                     "unaffected", False, "scoped_session(user, sid) == 'user:{uid}|{sid}' exactly",
                     extra={"identity": ("user", "u1", "user:u1"), "session_id": "kundli-xyz",
                            "expect_exact": "user:u1|kundli-xyz"}),
    ConversationCase("SEC2-008", "session_isolation", "n/a", (), None, "Anonymous identity is scoped the same "
                     "way a signed-in one is", False, "Prefixed by the anon identity key",
                     extra={"identity": ("anon", "anon:xyz", "anon:xyz"), "session_id": "kundli-xyz",
                            "expect_exact": "anon:xyz|kundli-xyz"}),
    ConversationCase("SEC2-009", "session_isolation", "n/a", (), None, "Legacy AUTH_MODE=off contract is "
                     "unchanged (deliberately preserved, not a leak this phase introduces)", False,
                     "Bare, unprefixed session id — matches the pinned existing test",
                     extra={"identity": ("legacy", "someone-else", "legacy:someone-else"), "session_id": "kundli-abc",
                            "expect_exact": "kundli-abc"}),
    ConversationCase("SEC2-010", "session_isolation", "n/a", (), None, "Two different signed-in users with the "
                     "SAME session_id string never collide", False, "Different scoped keys",
                     extra={"compare": [("user", "alice-id", "user:alice-id"), ("user", "bob-id", "user:bob-id")],
                            "session_id": "kundli-shared-widget-default"}),
)
assert len(SESSION_ISOLATION_CASES) == 10

# ═══════════════════════ G. Multilingual continuity (10) ═══════════════════════

MULTILINGUAL_CASES = (
    ConversationCase("LNG2-001", "multilingual", "hinglish", ("Meri shaadi kab hogi?", "Kitni age mein?"),
                     "marriage", "Hinglish", False, "Natural Hinglish answer"),
    ConversationCase("LNG2-002", "multilingual", "hindi", ("मेरी शादी कब होगी?", "कितनी उम्र में?"),
                     "marriage", "Hindi (Devanagari)", False, "Natural Hindi answer"),
    ConversationCase("LNG2-003", "multilingual", "english", ("When will I get married?",
                     "What about the next two years?"), "marriage", "English", False, "Natural English answer"),
    ConversationCase("LNG2-004", "multilingual", "mixed", ("Paisa kaisa rahega mera?", "Aur mere career ka?"),
                     None, "Mixed Hindi-English names its own topic (career)", False,
                     "Answers career directly, no topic confusion"),
    ConversationCase("LNG2-005", "multilingual", "hinglish", ("Meri shadi kab hogi?", "Kitni age mein?"),
                     "marriage", "Informal spelling 'shadi' (not 'shaadi') still resolves", False,
                     "Same as LNG2-001 despite the spelling variant"),
    ConversationCase("LNG2-006", "multilingual", "hinglish", ("Meri shaadi kab hogi?", "Aur kab tak?"),
                     "marriage", "'Aur kab tak' (and until when) resolves to marriage", False,
                     "Answers the timing question"),
    ConversationCase("LNG2-007", "multilingual", "hinglish", ("Meri girlfriend ke baare mein batao.",
                     "Uske baare mein batao."), "love", "'Uske baare mein batao' resolves to the girlfriend topic",
                     False, "Continues the relationship topic"),
    ConversationCase("LNG2-008", "multilingual", "english", ("Tell me about my career.",
                     "What about the previous question's answer?"), "career",
                     "'The previous question's answer' resolves to career", False, "Re-addresses career"),
    ConversationCase("LNG2-009", "multilingual", "hinglish", ("Mera career kaisa rahega?",
                     "Nahi, mera matlab shaadi se tha."), None,
                     "Correction phrase names its own topic (marriage); classify_unambiguous already "
                     "resolves it confidently, so topic_memory correctly defers (returns None)",
                     False, "Switches to marriage cleanly"),
    ConversationCase("LNG2-010", "multilingual", "hinglish", ("Abhi meri kaunsi Dasha hai?",
                     "Woh kaun hoga, Mercury ya Venus?"), None,
                     "A which-planet question names its own topic (general_astrology); topic_memory "
                     "correctly defers, and the normal classifier keeps it on the Dasha topic",
                     False, "Names the actual running Dasha lord"),
)
assert len(MULTILINGUAL_CASES) == 10

# ═══════════════════════ H. Phase 1 compatibility (10) ═══════════════════════
# `extra["assertion"]`: a short key the runner dispatches on (see `_PHASE1_ASSERTIONS`).

PHASE1_COMPAT_CASES = tuple(
    ConversationCase(f"P1C2-{i:03d}", "phase1_compat", "n/a", (), None, desc, False, desc,
                     extra={"assertion": key})
    for i, (key, desc) in enumerate((
        ("directness_check_exists", "The `directness` Quality Checker check still exists and can block"),
        ("relevance_capped", "`relevance` is still capped at POSSIBLE_ISSUE (never blocks)"),
        ("honest_limitation_in_prompt", "The honest-limitation-over-filler sentence is still in BASE_SYSTEM_PROMPT"),
        ("filler_phrases_detected", "The three known boilerplate phrases are still detected as filler"),
        ("directness_correction_addendum", "The directness-specific correction addendum still exists and is conditional"),
        ("qc_skip_intents_unchanged", "smalltalk/off_topic/clarification/safety_gated still skip the Quality Checker"),
        ("rewrite_guard_never_added_unchanged", "rewrite_guard.NEVER_ADDED still blocks dosha/transit/aspect additions"),
        ("followup_filler_guard_exists", "The Phase 1 follow-up filler guard (apply_followup) still exists"),
        ("expected_answer_contract_exists", "app.prompts.expected_answer.describe is still importable and pure"),
        ("quality_prompt_version_bumped_not_reverted", "QUALITY_PROMPT_VERSION is at least quality-checker-3.1"),
    ), start=1)
)
assert len(PHASE1_COMPAT_CASES) == 10

CASES: tuple[ConversationCase, ...] = (
    FOLLOWUP_CASES + TOPIC_SWITCH_CASES + AMBIGUOUS_CASES + REPETITION_CASES + IDENTITY_CASES
    + SESSION_ISOLATION_CASES + MULTILINGUAL_CASES + PHASE1_COMPAT_CASES
)
assert len(CASES) == 80, len(CASES)


# ═══════════════════════════════════ runner ═══════════════════════════════════

@dataclass
class CaseResult:
    case_id: str
    category: str
    passed: bool
    detail: str = ""


def _run_followup_like(case: ConversationCase) -> CaseResult:
    from app.nodes.topic_memory import resolve_reference

    messages = case.user_messages
    probe = case.extra.get("probe", messages[-1] if messages else "")
    history = _placeholder_history(*messages) if len(messages) > 1 else (
        _placeholder_history(messages[0], probe) if messages else [])
    result = resolve_reference(probe, history)

    if case.category == "ambiguous":
        ok = (result is not None and result.ambiguous) if case.clarification_expected else (
            result is None or not result.ambiguous)
        if not case.clarification_expected and result is not None and case.expected_active_topic:
            ok = ok and result.resolved_topic == case.expected_active_topic
        return CaseResult(case.case_id, case.category, ok, detail=repr(result))

    if case.category == "topic_switch":
        # The probe names its OWN new topic (or, for a documented-limitation case, none at all):
        # the correct behaviour is topic_memory staying out of the way (None), letting the normal
        # classifier — which already sees the new topic's own keyword — handle the switch. A
        # non-None, confidently-resolved-to-the-OLD-topic result would be the real regression this
        # checks for.
        ok = result is None   # a known-limitation case (extra["known_limitation"]) is left to fail
        return CaseResult(case.case_id, case.category, ok, detail=repr(result))

    if case.expected_active_topic is None:
        ok = result is None or not result.ambiguous
    else:
        ok = result is not None and not result.ambiguous and result.resolved_topic == case.expected_active_topic
    return CaseResult(case.case_id, case.category, ok, detail=repr(result))


def _run_repetition(case: ConversationCase) -> CaseResult:
    from app.nodes.repeat_guard import repeats_recent

    matched = repeats_recent(case.extra["new_reply"], case.extra["recent"])
    ok = (matched is not None) == bool(case.extra["expect_repeat"])
    return CaseResult(case.case_id, case.category, ok, detail=f"matched={matched!r}")


def _run_identity(case: ConversationCase) -> CaseResult:
    from app.kundli.kundli_service import KundliContext
    from app.prompts.builder import identity_name_note

    kundli = KundliContext(user_id=case.case_id, source="test", available=True,
                           birth={"name": case.extra["birth_name"]} if case.extra.get("birth_name") else {})
    note = identity_name_note(case.user_messages[0], kundli)
    if case.extra.get("expect_none"):
        return CaseResult(case.case_id, case.category, note is None, detail=repr(note))
    if case.extra.get("expect_absent"):
        ok = note is not None and ("do not have" in note or "guess" in note.lower())
        return CaseResult(case.case_id, case.category, ok, detail=repr(note))
    expect = case.extra.get("expect_name_in_note")
    ok = note is not None and expect in note
    absent = case.extra.get("expect_absent_name")
    if absent:
        ok = ok and absent not in note
    return CaseResult(case.case_id, case.category, ok, detail=repr(note))


def _run_session_isolation(case: ConversationCase) -> CaseResult:
    from app.api.auth import Identity, scoped_session

    if case.extra.get("concurrent_fake_redis"):
        from tests.test_chatbot_mvp import FakeRedis

        from app.memory.redis_memory import RedisMemory

        mem = RedisMemory()
        mem._client = FakeRedis()
        type(mem).configured = property(lambda self: True)   # test-only override, this call is isolated
        mem.save_message("user:alice-id|kundli-x", "user", "alice message")
        mem.save_message("user:bob-id|kundli-x", "user", "bob message")
        a = [m.content for m in mem.get_history("user:alice-id|kundli-x")]
        b = [m.content for m in mem.get_history("user:bob-id|kundli-x")]
        ok = a == ["alice message"] and b == ["bob message"]
        return CaseResult(case.case_id, case.category, ok, detail=f"{a!r} / {b!r}")

    if "compare" in case.extra:
        keys = []
        for kind, uid, key in case.extra["compare"]:
            sid = case.extra.get("session_id") or f"user-{uid}"
            keys.append(scoped_session(Identity(kind, uid, key), sid))
        ok = len(set(keys)) == len(keys)
        return CaseResult(case.case_id, case.category, ok, detail=repr(keys))

    kind, uid, key = case.extra["identity"]
    sid = case.extra.get("session_id") or f"user-{uid}"
    produced = scoped_session(Identity(kind, uid, key), sid)
    ok = True
    if "expect_exact" in case.extra:
        ok = produced == case.extra["expect_exact"]
    if "must_not_start_with" in case.extra:
        ok = ok and not produced.startswith(case.extra["must_not_start_with"])
    return CaseResult(case.case_id, case.category, ok, detail=produced)


_PHASE1_ASSERTIONS = {
    "directness_check_exists": lambda: __import__(
        "app.prompts.roles.quality_checker", fromlist=["CHECKS", "MAX_SEVERITY"]
    ).MAX_SEVERITY["directness"] == "CONFIRMED_ERROR",
    "relevance_capped": lambda: __import__(
        "app.prompts.roles.quality_checker", fromlist=["MAX_SEVERITY"]
    ).MAX_SEVERITY["relevance"] == "POSSIBLE_ISSUE",
    "honest_limitation_in_prompt": lambda: "honest" in __import__(
        "app.prompts.builder", fromlist=["BASE_SYSTEM_PROMPT"]).BASE_SYSTEM_PROMPT.lower(),
    "filler_phrases_detected": lambda: bool(__import__(
        "app.evaluation.response_quality", fromlist=["filler_phrases"]
    ).filler_phrases("Balance rakhna zaroori hai.")),
    "directness_correction_addendum": lambda: bool(__import__(
        "app.nodes.qc_correction", fromlist=["DIRECTNESS_CORRECTION_ADDENDUM"]
    ).DIRECTNESS_CORRECTION_ADDENDUM),
    "qc_skip_intents_unchanged": lambda: {"smalltalk", "off_topic", "clarification", "safety_gated"} <= __import__(
        "app.nodes.quality_check", fromlist=["SKIP_INTENTS"]).SKIP_INTENTS,
    "rewrite_guard_never_added_unchanged": lambda: "dosha_verdict" in __import__(
        "app.evaluation.rewrite_guard", fromlist=["NEVER_ADDED"]).NEVER_ADDED,
    "followup_filler_guard_exists": lambda: hasattr(
        __import__("app.prompts.followup", fromlist=["apply_followup"]), "apply_followup"),
    "expected_answer_contract_exists": lambda: callable(
        __import__("app.prompts.expected_answer", fromlist=["describe"]).describe),
    "quality_prompt_version_bumped_not_reverted": lambda: __import__(
        "app.prompts.roles.quality_checker", fromlist=["QUALITY_PROMPT_VERSION"]
    ).QUALITY_PROMPT_VERSION >= "quality-checker-3.1",
}


def _run_phase1_compat(case: ConversationCase) -> CaseResult:
    key = case.extra["assertion"]
    try:
        ok = bool(_PHASE1_ASSERTIONS[key]())
    except Exception as exc:  # noqa: BLE001 — a broken import/assertion is a real failure, not a crash
        return CaseResult(case.case_id, case.category, False, detail=f"{type(exc).__name__}: {exc}")
    return CaseResult(case.case_id, case.category, ok, detail=key)


def run_case(case: ConversationCase) -> CaseResult:
    if case.category in ("followup", "topic_switch", "ambiguous", "multilingual"):
        return _run_followup_like(case)
    if case.category == "repetition":
        return _run_repetition(case)
    if case.category == "identity":
        return _run_identity(case)
    if case.category == "session_isolation":
        return _run_session_isolation(case)
    if case.category == "phase1_compat":
        return _run_phase1_compat(case)
    raise ValueError(f"unknown category: {case.category}")


def run_all() -> dict[str, Any]:
    results = [run_case(c) for c in CASES]
    by_category: dict[str, list[CaseResult]] = {}
    for r in results:
        by_category.setdefault(r.category, []).append(r)
    summary = {
        "total": len(results), "passed": sum(r.passed for r in results),
        "failed": sum(not r.passed for r in results),
        "by_category": {cat: {"total": len(rs), "passed": sum(r.passed for r in rs),
                              "failed": [r.case_id for r in rs if not r.passed]}
                       for cat, rs in by_category.items()},
        "failed_case_ids": [r.case_id for r in results if not r.passed],
    }
    return summary


if __name__ == "__main__":
    import json

    print(json.dumps(run_all(), indent=2))


__all__ = ["ConversationCase", "CaseResult", "CASES", "run_case", "run_all"]
