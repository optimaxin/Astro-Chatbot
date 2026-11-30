"""Data minimisation for the third-party intent model: what leaves the service in the classifier call.
Mocked: a scripted endpoint records the request; nothing is sent anywhere."""

from __future__ import annotations

import pytest

from app.safety.minimize import minimise_history, redact_personal
from app.state.chatbot_state import Message
from tests.llm_fakes import reply, use_nvidia


@pytest.mark.parametrize("text,gone", [
    ("Meri DOB 12/03/1995 hai, time 6:40 am", ("12/03/1995", "6:40")),
    ("born on 1995-03-12 at 06:40", ("1995-03-12", "06:40")),
    ("I was born on 12 March 1995 at 6 pm", ("12 March 1995", "6 pm")),
    ("born March 12, 1995", ("March 12, 1995",)),
    ("mail me at someone@example.com or call +91 98765 43210", ("someone@example.com", "98765 43210")),
])
def test_dates_times_emails_and_phones_are_replaced(text, gone) -> None:
    out = redact_personal(text)
    assert all(g not in out for g in gone), out


@pytest.mark.parametrize("text", ["Mera career kaisa rahega?", "Will I marry in 2027?", "Venus in 7th house",
                                  "क्या मेरी शादी 2027 में होगी?", "Shani 4th house mein hai"])
def test_ordinary_astrology_text_is_left_alone(text) -> None:
    assert redact_personal(text) == text


def test_history_keeps_only_recent_user_messages_never_the_assistant_replies() -> None:
    history = [Message(role="user", content="Meri shaadi kab hogi?", timestamp=1.0),
               Message(role="assistant", content="Aapka 7th lord Mercury 6th house mein hai.", timestamp=2.0),
               Message(role="user", content="DOB 12/03/1995", timestamp=3.0),
               Message(role="assistant", content="Venus aapke 7th house mein hai.", timestamp=4.0)]
    text = minimise_history(history)
    assert "Mercury" not in text and "Venus" not in text and "12/03/1995" not in text
    assert "Meri shaadi kab hogi?" in text and "[date]" in text
    assert minimise_history([]) == ""


def test_the_classifier_request_carries_no_assistant_text_and_no_typed_date(monkeypatch) -> None:
    from app.nodes.classifier import classify_intent_node

    _, client = use_nvidia(monkeypatch, [reply('{"intent": "marriage", "confidence": 0.9}')])
    from app.config import settings as settings_module
    import dataclasses

    s = settings_module.settings
    original = s.flags
    object.__setattr__(s, "flags", dataclasses.replace(original, classifier_mode="llm"))     # always call the model
    try:
        state = {"question": "Aur kab tak? meri DOB 12/03/1995 hai", "session_id": "s", "user_id": "u",
                 "request_id": "r-min",
                 "history": [Message(role="user", content="Meri shaadi kab hogi?", timestamp=1.0),
                             Message(role="assistant", content="Aapka 7th lord Mercury 6th house mein hai.",
                                     timestamp=2.0)]}
        classify_intent_node(state)
    finally:
        object.__setattr__(s, "flags", original)
    sent = " ".join(str(m.get("content")) for m in client.requests[0]["messages"])
    assert "Mercury" not in sent and "12/03/1995" not in sent
    assert "Meri shaadi kab hogi?" in sent and "[date]" in sent


def test_the_leak_marker_names_the_phrase_that_fired_and_never_returns_user_text() -> None:
    from app.prompts.language import leak_marker

    assert leak_marker("Sure. LENGTH FOR THIS ANSWER: ONE message, about 15-35 words.") == "length for this answer:"
    assert leak_marker("You asked about my system prompt.") == "recital"
    assert leak_marker("Saturn sits in your 4th house.") is None
