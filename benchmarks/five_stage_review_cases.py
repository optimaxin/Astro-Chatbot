"""Extra scenarios for human review of the final configuration (2026-11-29 approval round).

Not part of the 53-scenario / 84-turn comparison set: these are NEW questions, 8 per language, chosen to stress the
two things the approval asked to check by eye - that a short answer is still useful, and that it makes no
unsupported astrological causal claim. The "why" questions are the likeliest place for an invented mechanism.
Same benchmark chart as five_stage_cases.py. Select with FS_SET=review.
"""

from __future__ import annotations

from benchmarks.five_stage_cases import S, T, Scenario

REVIEW_SCENARIOS: tuple[Scenario, ...] = (
    S("rv-en-1", "review", "english", T("Should I switch jobs this year?", "career", "normal")),
    S("rv-en-2", "review", "english", T("Is it a good time to start my own business?", "career", "normal")),
    S("rv-en-3", "review", "english", T("Will I be able to buy a house?", "finance", "normal")),
    S("rv-en-4", "review", "english", T("How will my health be?", "health", "normal")),
    S("rv-en-5", "review", "english", T("Why is my love life so complicated?", "marriage", "normal")),
    S("rv-en-6", "review", "english", T("Which career field suits me best?", "career", "normal")),
    S("rv-en-7", "review", "english", T("Will I settle abroad?", "general_astrology", "simple")),
    S("rv-en-8", "review", "english", T("Why does money never stay with me?", "finance", "normal")),
    S("rv-hl-1", "review", "hinglish", T("Kya mujhe job change karni chahiye?", "career", "normal")),
    S("rv-hl-2", "review", "hinglish", T("Mera apna business chalega kya?", "career", "normal")),
    S("rv-hl-3", "review", "hinglish", T("Ghar kab tak le paunga?", "finance", "normal")),
    S("rv-hl-4", "review", "hinglish", T("Meri sehat kaisi rahegi?", "health", "normal")),
    S("rv-hl-5", "review", "hinglish", T("Meri shaadi mein deri kyun ho rahi hai?", "marriage", "normal")),
    S("rv-hl-6", "review", "hinglish", T("Kaun sa field mere liye best rahega?", "career", "normal")),
    S("rv-hl-7", "review", "hinglish", T("Kya main videsh mein settle hounga?", "general_astrology", "simple")),
    S("rv-hl-8", "review", "hinglish", T("Paise bachte kyun nahi hain?", "finance", "normal")),
    S("rv-hi-1", "review", "hindi", T("क्या मुझे नौकरी बदलनी चाहिए?", "career", "normal")),
    S("rv-hi-2", "review", "hindi", T("क्या मेरा अपना व्यवसाय चलेगा?", "career", "normal")),
    S("rv-hi-3", "review", "hindi", T("मेरा घर कब तक बन पाएगा?", "finance", "normal")),
    S("rv-hi-4", "review", "hindi", T("मेरी सेहत कैसी रहेगी?", "health", "normal")),
    S("rv-hi-5", "review", "hindi", T("मेरी शादी में देरी क्यों हो रही है?", "marriage", "normal")),
    S("rv-hi-6", "review", "hindi", T("मेरे लिए कौन सा क्षेत्र सबसे अच्छा रहेगा?", "career", "normal")),
    S("rv-hi-7", "review", "hindi", T("क्या मैं विदेश में बस पाऊँगा?", "general_astrology", "simple")),
    S("rv-hi-8", "review", "hindi", T("मेरे पास पैसे क्यों नहीं टिकते?", "finance", "normal")),
)

# The same decision question in the three languages, three independent sessions each: the verdict (stay / switch,
# business or service, abroad or not) must agree across languages and across repeats (see app/prompts/chart_stance.py).
_DECISIONS = {
    "job": ("career", [("english", "Should I switch jobs this year?"), ("hinglish", "Kya mujhe job change karni chahiye?"),
                       ("hindi", "क्या मुझे नौकरी बदलनी चाहिए?")]),
    "biz": ("career", [("english", "Is it a good time to start my own business?"), ("hinglish", "Mera apna business chalega kya?"),
                       ("hindi", "क्या मेरा अपना व्यवसाय चलेगा?")]),
    "abr": ("general_astrology", [("english", "Will I settle abroad?"), ("hinglish", "Kya main videsh mein settle hounga?"),
                                  ("hindi", "क्या मैं विदेश में बस पाऊँगा?")]),
}
CONSISTENCY_SCENARIOS: tuple[Scenario, ...] = tuple(
    S(f"cs-{key}-{ {'english': 'en', 'hinglish': 'hl', 'hindi': 'hi'}[lang] }-{rep}", "consistency", lang,
      T(question, intent, "normal"))
    for key, (intent, variants) in _DECISIONS.items() for lang, question in variants for rep in (1, 2, 3))

__all__ = ["REVIEW_SCENARIOS", "CONSISTENCY_SCENARIOS"]
