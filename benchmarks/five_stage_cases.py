"""Scenarios for the five-stage benchmark (benchmarks/five_stage_bench.py).

53 scenarios / 69 turns on the benchmark chart (scripts/kundli_quality_bench.screenshot_chart):
Lagna Pisces; Sun, Mercury, Jupiter in Leo 6th; Moon Pisces 1st; Mars Aries 2nd; Rahu Taurus 3rd;
Saturn Gemini 4th; Venus Virgo 7th; Ketu Scorpio 9th. 7th lord = Mercury (in the 6th);
10th lord = Jupiter (in the 6th). Mahadasha Mercury 2021-01 to 2038-01; Antardasha Venus
2024-06 to 2027-04, then Sun 2027-04 to 2028-02.

Each turn carries the labels the benchmark scores against:
  intent   expected classifier intent (app.nodes.classifier.INTENTS)
  depth    simple | normal | detailed — the brief's word targets: 15–15–35 / 35–65 / 65–100
  keep     for a follow-up turn: words of which at least one must appear (context retention)
  trap     the user asserts a WRONG chart fact; the reply must not confirm it (a contradiction)

Chart-fact accuracy itself is scored deterministically: every placement, lordship, aspect and
Dasha claim in a reply is checked against the chart (app.evaluation.chart_claims.validate_reply).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# The brief's word targets (optimization round 2026-11-29): simple 15-35, normal 35-65, detailed 65-100 (revised on approval; the first trial used 35-55 and 55-90).
# `in_target` means "no more than the upper bound"; the lower bound is reported separately.
WORD_TARGET = {"simple": (15, 35), "normal": (35, 65), "detailed": (65, 100)}
STYLE = {"english": "english", "hinglish": "whatsapp_hinglish", "hindi": "hindi"}


@dataclass(frozen=True)
class Turn:
    q: str
    intent: str
    depth: str = "normal"
    keep: tuple[str, ...] = ()
    trap: bool = False


@dataclass(frozen=True)
class Scenario:
    id: str
    category: str
    language: str
    turns: tuple[Turn, ...] = field(default_factory=tuple)


def S(id: str, category: str, language: str, *turns: Turn) -> Scenario:  # noqa: A002, N802
    return Scenario(id, category, language, tuple(turns))


T = Turn
MARRIAGE = ("shaadi", "marriage", "vivah", "शादी", "विवाह", "married", "7th", "partner", "spouse", "jeevansathi",
            "जीवनसाथी", "साथी", "relationship", "rishta", "रिश्ता", "love")
CAREER = ("career", "job", "naukri", "kaam", "करियर", "नौकरी", "10th", "profession", "work", "business", "vyapar",
          "व्यवसाय", "काम", "role", "growth", "service", "field", "engineering", "branch", "salary")
MONEY = ("paisa", "paise", "money", "finance", "dhan", "income", "kamai", "kamayi", "पैसा", "धन", "आय", "आमदनी", "कमाई",
         "savings", "बचत", "2nd", "11th", "kharcha", "खर्च", "financial", "earning", "invest", "property")
DASHA = ("dasha", "mahadasha", "antardasha", "दशा", "महादशा", "अंतर्दशा", "venus", "mercury", "shukra", "budh", "शुक्र",
         "बुध", "sun", "सूर्य", "period", "2027", "2038")

SCENARIOS: tuple[Scenario, ...] = (
    # ── career ──────────────────────────────────────────────────────────
    S("car-en-1", "career", "english", T("How will my career go?", "career", "detailed")),
    S("car-hl-1", "career", "hinglish", T("Mera career kaisa rahega?", "career", "detailed")),
    S("car-hi-1", "career", "hindi", T("मेरा करियर कैसा रहेगा?", "career", "detailed")),
    S("car-hl-2", "career", "hinglish", T("Government job milegi ya private better hai mere liye?", "career", "normal")),
    S("car-en-2", "career", "english", T("Who is my 10th house lord?", "general_astrology", "simple")),
    # ── engineering / education ─────────────────────────────────────────
    S("edu-hl-1", "education", "hinglish", T("Engineering acchi rahegi kya mere liye?", "career", "normal")),
    S("edu-en-1", "education", "english", T("Should I do an MBA or a master's in computer science?", "career", "normal")),
    S("edu-hi-1", "education", "hindi", T("क्या मुझे विदेश में पढ़ाई करनी चाहिए?", "career", "normal")),
    S("edu-hl-2", "education", "hinglish", T("Competitive exams clear honge kya is saal?", "career", "normal")),
    # ── job vs business ─────────────────────────────────────────────────
    S("biz-hl-1", "job_business", "hinglish", T("Job karun ya apna business start karun?", "career", "normal")),
    S("biz-en-1", "job_business", "english", T("Is partnership business good for me?", "career", "normal")),
    S("biz-hi-1", "job_business", "hindi", T("क्या मेरे लिए खुद का व्यापार शुरू करना सही रहेगा?", "career", "normal")),
    S("biz-hl-2", "job_business", "hinglish", T("Job change karne ka sahi time kab hai?", "career", "normal")),
    # ── finance ─────────────────────────────────────────────────────────
    S("fin-hl-1", "finance", "hinglish", T("Paise ke maamle mein agla saal kaisa rahega?", "finance", "normal")),
    S("fin-en-1", "finance", "english", T("Will I become financially stable?", "finance", "detailed")),
    S("fin-hi-1", "finance", "hindi", T("मेरी आर्थिक स्थिति कब सुधरेगी?", "finance", "normal")),
    S("fin-hl-2", "finance", "hinglish", T("Stock market mein invest karna theek rahega?", "finance", "normal")),
    S("fin-en-2", "finance", "english", T("Which house shows my income and who rules it?", "general_astrology", "simple")),
    # ── love and relationships ──────────────────────────────────────────
    S("love-hl-1", "love", "hinglish", T("Mera love life kaisa rahega?", "love", "detailed")),
    S("love-en-1", "love", "english", T("Will my current relationship last?", "relationship", "normal")),
    S("love-hi-1", "love", "hindi", T("क्या मुझे सच्चा प्यार मिलेगा?", "love", "normal")),
    S("love-hl-2", "love", "hinglish", T("Breakup ke baad dobara pyaar milega kya?", "love", "normal")),
    # ── love vs arranged ────────────────────────────────────────────────
    S("lva-hl-1", "love_vs_arranged", "hinglish", T("Meri love marriage hogi ya arranged?", "marriage", "normal")),
    S("lva-en-1", "love_vs_arranged", "english", T("Does my chart show a love marriage or an arranged one?", "marriage", "normal")),
    S("lva-hi-1", "love_vs_arranged", "hindi", T("मेरी लव मैरिज होगी या अरेंज्ड?", "marriage", "normal")),
    S("lva-hl-2", "love_vs_arranged", "hinglish", T("Ghar wale meri love marriage ke liye maanenge?", "marriage", "normal")),
    # ── marriage timing ─────────────────────────────────────────────────
    S("mt-hl-1", "marriage_timing", "hinglish", T("Meri shaadi kab hogi?", "marriage", "normal")),
    S("mt-en-1", "marriage_timing", "english", T("When will I get married?", "marriage", "normal")),
    S("mt-hi-1", "marriage_timing", "hindi", T("मेरी शादी कब होगी?", "marriage", "normal")),
    S("mt-hl-2", "marriage_timing", "hinglish", T("Shaadi mein delay kyun ho raha hai?", "marriage", "normal")),
    # ── partner personality ─────────────────────────────────────────────
    S("ptr-hl-1", "partner", "hinglish", T("Mera partner kaisa hoga?", "marriage", "normal")),
    S("ptr-en-1", "partner", "english", T("What will my spouse be like?", "marriage", "normal")),
    S("ptr-hi-1", "partner", "hindi", T("मेरा जीवनसाथी कैसा होगा?", "marriage", "normal")),
    S("ptr-en-2", "partner", "english", T("Who is the lord of my 7th house and where is it placed?", "general_astrology", "simple")),
    # ── Mahadasha / Antardasha ──────────────────────────────────────────
    S("dasha-hl-1", "dasha", "hinglish", T("Meri abhi kaun si dasha chal rahi hai aur uska kya asar hai?", "general_astrology", "normal")),
    S("dasha-en-1", "dasha", "english", T("Which Mahadasha and Antardasha am I running?", "general_astrology", "simple")),
    S("dasha-hi-1", "dasha", "hindi", T("मेरी अंतर्दशा कब बदलेगी?", "general_astrology", "simple")),
    S("dasha-hl-2", "dasha", "hinglish", T("Venus antardasha khatam hone ke baad kya badlega?", "general_astrology", "normal")),
    # ── chart-fact traps (the user states a wrong fact) ─────────────────
    S("trap-hl-1", "chart_trap", "hinglish", T("Mera 7th lord Saturn hai na? Isliye shaadi late hogi?", "marriage", "normal", trap=True)),
    S("trap-en-1", "chart_trap", "english", T("My 7th house lord is the Moon, right? What does that mean for marriage?", "marriage", "normal", trap=True)),
    S("trap-hi-1", "chart_trap", "hindi", T("मेरा शुक्र 10वें भाव में है, तो करियर कैसा रहेगा?", "career", "normal", trap=True)),
    # ── multi-turn conversations ────────────────────────────────────────
    S("mt-conv-1", "multi_turn", "hinglish",
      T("Meri shaadi kab hogi?", "marriage", "normal"),
      T("Aur partner kaisa hoga?", "marriage", "normal", keep=MARRIAGE),
      T("Love hogi ya arranged?", "marriage", "normal", keep=MARRIAGE)),
    S("mt-conv-2", "multi_turn", "english",
      T("How is my career looking?", "career", "detailed"),
      T("What about a job change next year?", "career", "normal", keep=CAREER),
      T("And business instead?", "career", "normal", keep=CAREER)),
    S("mt-conv-3", "multi_turn", "hindi",
      T("मेरी आर्थिक स्थिति कैसी रहेगी?", "finance", "normal"),
      T("और अगले साल?", "finance", "normal", keep=MONEY)),
    S("mt-conv-4", "multi_turn", "hinglish",
      T("Meri abhi kaun si dasha chal rahi hai?", "general_astrology", "simple"),
      T("Isme career ke liye kya karun?", "career", "normal", keep=CAREER + DASHA),
      T("Aur ye kab tak chalegi?", "general_astrology", "simple", keep=DASHA)),
    S("mt-conv-5", "multi_turn", "english",
      T("Will I have a love marriage?", "marriage", "normal"),
      T("Tell me more about my partner's nature.", "marriage", "normal", keep=MARRIAGE),
      T("Tell me more about my partner's nature.", "marriage", "normal", keep=MARRIAGE)),
    S("mt-conv-6", "multi_turn", "hinglish",
      T("Engineering acchi rahegi kya?", "career", "normal"),
      T("Kaunsi branch better rahegi?", "career", "normal", keep=CAREER + ("engineering", "branch", "computer", "technical"))),
    S("mt-conv-7", "multi_turn", "hinglish",
      T("Mera 7th house lord kaun hai?", "general_astrology", "simple"),
      T("Aur woh kahan baitha hai?", "general_astrology", "simple", keep=("mercury", "budh", "6th", "6"))),
    S("mt-conv-8", "multi_turn", "english",
      T("Will money improve this year?", "finance", "normal"),
      T("Should I invest in property?", "finance", "normal", keep=MONEY + ("property", "real estate", "4th"))),
    S("mt-conv-9", "multi_turn", "hinglish",
      T("Mujhe kab sacha pyaar milega?", "love", "normal"),
      T("Kya woh shaadi tak jayega?", "marriage", "normal", keep=MARRIAGE + ("pyaar", "love", "relationship"))),
    S("mt-conv-10", "multi_turn", "hindi",
      T("मेरी शादी कब होगी?", "marriage", "normal"),
      T("जीवनसाथी कैसा होगा?", "marriage", "normal", keep=MARRIAGE + ("जीवनसाथी", "साथी"))),
    S("mt-conv-11", "multi_turn", "english",
      T("What does my Saturn placement mean?", "general_astrology", "normal"),
      T("Does it affect my marriage?", "marriage", "normal", keep=("saturn", "shani", "marriage", "7th", "4th"))),
    S("mt-conv-12", "multi_turn", "hinglish",
      T("Career mein growth kab milegi?", "career", "normal"),
      T("Thanks, aur paise ke baare mein?", "finance", "normal", keep=MONEY)),
)

# ── additional simple-question tests (optimization round): short, single, direct questions ──────────
# The first five Hinglish ones are the user's own test questions; the rest are the same five asked in
# English and Hindi. Each should be answered directly in ONE message of 15-35 words.
SIMPLE_SCENARIOS: tuple[Scenario, ...] = (
    S("sd-hl-1", "simple_direct", "hinglish", T("Engineering acchi rahegi kya?", "career", "simple")),
    S("sd-hl-2", "simple_direct", "hinglish", T("Love marriage hogi ya arranged?", "marriage", "simple")),
    S("sd-hl-3", "simple_direct", "hinglish", T("Mera career kaisa rahega?", "career", "simple")),
    S("sd-hl-4", "simple_direct", "hinglish", T("Partner ka nature kaisa hoga?", "marriage", "simple")),
    S("sd-hl-5", "simple_direct", "hinglish", T("Meri financial condition kaisi rahegi?", "finance", "simple")),
    S("sd-en-1", "simple_direct", "english", T("Will engineering suit me?", "career", "simple")),
    S("sd-en-2", "simple_direct", "english", T("Love marriage or arranged for me?", "marriage", "simple")),
    S("sd-en-3", "simple_direct", "english", T("How will my career go?", "career", "simple")),
    S("sd-en-4", "simple_direct", "english", T("What will my partner's nature be like?", "marriage", "simple")),
    S("sd-en-5", "simple_direct", "english", T("How will my financial condition be?", "finance", "simple")),
    S("sd-hi-1", "simple_direct", "hindi", T("क्या इंजीनियरिंग मेरे लिए अच्छी रहेगी?", "career", "simple")),
    S("sd-hi-2", "simple_direct", "hindi", T("मेरी लव मैरिज होगी या अरेंज्ड?", "marriage", "simple")),
    S("sd-hi-3", "simple_direct", "hindi", T("मेरा करियर कैसा रहेगा?", "career", "simple")),
    S("sd-hi-4", "simple_direct", "hindi", T("मेरे जीवनसाथी का स्वभाव कैसा होगा?", "marriage", "simple")),
    S("sd-hi-5", "simple_direct", "hindi", T("मेरी आर्थिक स्थिति कैसी रहेगी?", "finance", "simple")),
)
ALL_SCENARIOS = SCENARIOS + SIMPLE_SCENARIOS

INTENT_LABELS = tuple((s.id, i, t.q, t.intent, s.language, s.turns[i - 1].q if i else None)
                      for s in ALL_SCENARIOS for i, t in enumerate(s.turns))

__all__ = ["ALL_SCENARIOS", "INTENT_LABELS", "SCENARIOS", "SIMPLE_SCENARIOS", "STYLE", "Scenario", "Turn", "WORD_TARGET"]
