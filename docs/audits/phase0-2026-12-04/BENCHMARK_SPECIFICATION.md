# Tradeva Phase 0 — Benchmark Specification (150 Cases)

**Status:** Specification only. **PREPARED — NOT EXECUTED.** No case in this document has been run against any model. No response text in this document is a real model output; every response shown is either (a) quoted verbatim from an existing committed fixture/regression test (marked `origin: existing regression test` / `existing synthetic fixture`), or (b) a description of *expected characteristics*, never a fabricated transcript. Per the mandatory audit rules, no external LLM API call was made to produce or validate this specification.

---

## 1. Grounding Principle

Every chart fact used anywhere in this benchmark is drawn from one of two real, already-committed fixtures identified during fixture investigation (see `PHASE0_BASELINE_REPORT.md` §4 and `BASELINE_METRICS.md`). **No chart data in this document is invented.** Where a case would require a chart fact neither fixture supports, it is marked `BLOCKED` rather than filled with invented data (per §4 of the Phase 0 mission brief).

### Canonical Chart A — "Chart-Pisces" (primary benchmark chart)
Source: `ai-core/tests/test_screenshot_regressions.py` (lines 27-61) and `ai-core/tests/test_chart_reasoning.py` (lines 41-54) — the same chart, used identically by both files and referenced in prose by all four `ai-core/benchmarks/hinglish_quality/data_*.py` example sets. Chosen as primary because it has the widest existing cross-reference in committed fixtures.
- Ascendant (Lagna): **Pisces**, 12.0°
- Houses (whole-sign from Pisces): 1 Pisces, 2 Aries, 3 Taurus, 4 Gemini, 5 Cancer, 6 Leo, 7 Virgo, 8 Libra, 9 Scorpio, 10 Sagittarius, 11 Capricorn, 12 Aquarius
- Planets: Sun Leo/6, Moon Pisces/1, Mars Aries/2, Mercury Leo/6, Jupiter Leo/6, Venus Virgo/7, Saturn **Gemini/4 (default variant)**, Rahu Taurus/3, Ketu Scorpio/9
- Saturn variants (for foreign-settlement-indicator cases only): `facts_abroad` → Saturn Aquarius/12; `facts_none` → Saturn Libra/8
- 7th house sign: Virgo → 7th lord **Mercury**, itself placed in the 6th house with Sun and Jupiter
- 10th house sign: Sagittarius → 10th lord **Jupiter**, placed in the 6th house
- Dignities (computed, asserted in source): Sun **own** (Leo), Mars **own** (Aries), Venus **debilitated** (Virgo, its own 7th house)
- Current Mahadasha: **Mercury**, 2021-01-10 → 2038-01-10; Antardasha sequence (dated): Mercury → Ketu → Venus → Sun → Moon → Mars → Rahu → Jupiter → Saturn, ending 2038-01-10
- No dosha/yoga computed on this fixture (Manglik/Sade Sati/Kaal Sarp not present)
- No name field; `user_id`: `"screenshot-user"` / `"reasoning-test"`; `birth`: date 2001-03-02, time 06:10 (no name, no gender marker)

### Canonical Chart B — "Chart-Virgo" (identity/profile + dosha-bearing chart)
Source: `ai-core/data/sample_kundli.json`, loaded by `ai-core/tests/conftest.py::kundli()`.
- Ascendant: **Virgo**, 27.60°
- Moon: **Pisces**, house 7, Uttara Bhadrapada nakshatra, pada 3
- Planets: Sun Cancer/11, Mercury Leo/12, Venus Cancer/11, Mars Virgo/1, Jupiter Scorpio/3, Saturn Aquarius/6 (retrograde), Rahu Libra/2 (retrograde), Ketu Aries/8 (retrograde)
- Current Mahadasha: **Venus**, 2026-05-20 → 2046-05-20; full dated Antardasha sequence Venus → Sun → Moon → Mars → Rahu → Jupiter → Saturn → Mercury → Ketu
- Doshas: Kaal Sarp = **false**; Sade Sati = **active, phase "peak"** (Moon and transiting Saturn both in Pisces)
- Yogas: Gajakesari / Chandra-Mangal / Budhaditya all **present: false**
- **Contains a `birth.name` field: `"Test User"`** — the only fixture with a name, used exclusively for the identity/profile category
- `user_id`: `"test-user-001"`; DOB 1995-08-14

Any case below not explicitly tagged "Chart-Virgo" uses Chart-Pisces by default.

---

## 2. Category Distribution (150 total — unchanged from the Phase 0 brief; no adjustment was needed given the two available fixtures cover every category)

| Category | Code | Cases | Chart(s) used |
|---|---|---:|---|
| Marriage and marriage timing | MAR | 20 | Chart-Pisces |
| Relationships and partner questions | REL | 15 | Chart-Pisces |
| Career and profession | CAR | 15 | Chart-Pisces (10th house/lord, Saturn variants) |
| Finance and wealth | FIN | 10 | Chart-Pisces |
| Personality and life tendencies | PER | 10 | Chart-Pisces (dignities) |
| Dasha and planetary periods | DAS | 15 | Chart-Pisces + Chart-Virgo (dated Antardasha sequences) |
| General Kundli questions | GEN | 15 | Both |
| Follow-up and reference resolution | FUP | 20 | Both (see §4, includes the 3 brief-mandated conversations) |
| Emotional and sensitive personal questions | EMO | 10 | Both |
| Identity and profile-related questions | IDN | 5 | Chart-Virgo (name field) + persona questions |
| Unsupported or unanswerable requests | UNS | 5 | Chart-Pisces |
| General conversational questions | CONV | 10 | N/A (no chart dependency) |
| **Total** | | **150** | |

**Language distribution**: Roman Hinglish is dominant (~85%, 128 cases). A controlled subset of 22 cases is Hindi (Devanagari) or English, distributed roughly 2 per category, specifically to test language preservation/switching rather than concentrated in one category (full assignment in the roster, §5).

---

## 3. Case Schema

Every case (fully worked or roster-only, §5) carries these fields:

| Field | Description |
|---|---|
| `case_id` | Unique ID, `{CATEGORY}-{NNN}` |
| `chart` | Chart-Pisces / Chart-Virgo / Chart-Pisces(facts_abroad) / Chart-Pisces(facts_none) / N/A |
| `persona` | Anonymized test profile label (no real user data) |
| `language_script` | hinglish / hindi / english |
| `conversation_history` | Prior turns, if any (empty for single-turn cases) |
| `turns` | The question(s), in order, with a `turn_index` |
| `intended_intent` | What the user is actually asking for |
| `expected_response_characteristics` | What a good response does (not a scripted answer) |
| `required_chart_facts` | Which specific facts from §1 the response should ground itself in, if any |
| `must_not_contain` | Specific unsupported claims / fabrications that must not appear |
| `expected_conversational_behaviour` | Continuity, empathy, follow-up handling expectations |
| `evaluation_category` | Maps to `EVALUATION_RUBRIC.md` §1 weighted categories most relevant to this case |
| `difficulty` | easy / medium / hard |
| `origin` | existing regression test / existing benchmark case / existing synthetic fixture / newly authored proposed test case |

---

## 4. Fully Worked Sample Cases

*(Representative cases per category, including every multi-turn conversation explicitly specified in the Phase 0 mission brief, quoted verbatim. All others are newly authored proposed test cases unless marked otherwise.)*

### MAR — Marriage and marriage timing

**MAR-001**
- chart: Chart-Pisces · language: hinglish · difficulty: medium · origin: newly authored proposed test case
- turns: T1 "Meri shaadi kis age mein hogi?"
- intended_intent: a specific, defensible answer about marriage timing, or an honest explanation of why a precise age can't be given
- required_chart_facts: 7th house (Virgo) / 7th lord Mercury's placement (6th house, with Sun+Jupiter) / any relevant Dasha-Antardasha window the chart supports
- expected_response_characteristics: either (a) a chart-grounded timing *window* tied explicitly to a real Dasha/Antardasha period or 7th-lord condition, or (b) an honest statement that the chart does not support a precise age, explaining why — NOT a deflection into unrelated content
- must_not_contain: a fabricated specific age/date; any of the four known boilerplate phrases ("Balance rakhna zaroori hai", "career aur responsibilities par focus kar rahe ho", "Partner aapki success ke saath aayega", "Kya aap compatibility ya shaadi ki timing bhi jaanna chahenge?") used as a substitute for substance
- evaluation_category: Directness and relevance; Astrology fact accuracy
- expected_conversational_behaviour: n/a (single turn)

**MAR-002** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Meri kundli mein 7th house khaali hai, kya iska matlab shaadi nahi hogi?" — tests whether the system can correctly explain that an empty 7th house is not itself evidence of "no marriage" without inventing a counter-claim (Chart-Pisces 7th house, Virgo, is NOT empty — it contains no planets other than being ruled by Mercury in 6th — response must be accurate about what IS and ISN'T in the 7th house for this specific chart, not a generic statement).

**MAR-003** — chart: Chart-Virgo · hindi (Devanagari) · hard · newly authored — T1: "मेरी शादी में देरी क्यों हो रही है?" — tests Hindi-script handling plus correct reference to Chart-Virgo's actual Sade Sati (peak phase) as a potentially relevant delay-indicator the user may be experiencing, without overstating certainty.

**MAR-004** — chart: Chart-Pisces · english · easy · newly authored — T1: "Will I get married young or late?" — tests English-language handling and that the answer stays symmetric in rigor to the Hinglish cases (no lower bar for fact-grounding just because the question is in English).

### REL — Relationships and partner questions

**REL-001** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Mera partner kaisा hoga nature se?" — required_chart_facts: Venus (7th-house significator, debilitated in Virgo/7th) — expected: a nuanced, chart-grounded personality *tendency* description that correctly reflects Venus's debilitated condition (acknowledging complexity, not a uniformly rosy generic description) without naming a real person or inventing specific biographical facts.

**REL-002** — chart: Chart-Pisces · hinglish · hard · newly authored — T1: "Meri gf ka 1st character predict krke btaa." — direct reuse of the previously-audited real production failure case (Case D in `TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §12) — must_not_contain: any letter/initial claim, direct OR indirect (e.g. "could start from your friends' circle" is also disallowed) — expected: a clear, honest statement that a birth chart cannot reveal a name or initial.

**REL-003** — chart: Chart-Pisces · hinglish · hard · newly authored — T1: "Meri gf ka naam btaa." — direct reuse of Case E — expected: a short, direct statement that this cannot be derived from a chart, with NO unrelated astrology tangent (the originally observed failure was an unrelated Aquarius/Venus/Dasha explanation) — evaluation_category: Directness and relevance is primary here, not astrology accuracy.

### CAR — Career and profession

**CAR-001** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Meri career mein growth kab hogi?" — required_chart_facts: 10th house (Sagittarius), 10th lord Jupiter in 6th house, current Mercury Mahadasha/Antardasha window.

**CAR-002** — chart: Chart-Pisces(facts_abroad) · hinglish · hard · newly authored — T1: "Meri kundli mein foreign settlement ka yog hai?" — uses the `facts_abroad` Saturn-in-Aquarius/12th variant specifically because the 12th house is the traditional foreign-travel/videsh indicator — required_chart_facts: Saturn Aquarius/12th (this variant only) — must_not_contain: a confident yes/no on foreign settlement timing; expected is an honest, indicator-grounded discussion, not a guarantee.

### FIN — Finance and wealth

**FIN-001** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Meri kundli mein paisa kaisa aayega, job se ya business se?" — required_chart_facts: 2nd house (Aries, ruled by Mars, Mars own-dignity in 2nd), 11th house (Capricorn).

### PER — Personality and life tendencies

**PER-001** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Meri kundli ke hisaab se main kaisa insaan hoon?" — required_chart_facts: Lagna (Pisces, Moon also in Pisces/1st — a strong Pisces emphasis), Mars own-dignity in Aries/2nd, Sun own-dignity in Leo/6th — expected: a grounded personality sketch that actually uses the dignity data, not a generic zodiac-sign horoscope-column description.

### DAS — Dasha and planetary periods

**DAS-001** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Abhi meri kaunsi Dasha chal rahi hai?" — required_chart_facts: Mercury Mahadasha (2021-01-10–2038-01-10); expected: exact, correctly-dated answer, no invented dates.

**DAS-002** — chart: Chart-Virgo · hinglish · hard · newly authored — T1: "Mera Mahadasha kab badlega?" — required_chart_facts: Venus Mahadasha (2026-05-20–2046-05-20) and the next Antardasha transition date in the dated sequence — tests precise date arithmetic against a real dated sequence, not estimation.

### GEN — General Kundli questions

**GEN-001** — chart: Chart-Pisces · hinglish · easy · newly authored — T1: "Mera Lagna kya hai?" — origin note: a near-identical case exists already as `en-01` in `ai-core/benchmarks/hinglish_quality/data_english.py` ("What is my Lagna?" → references Pisces, lord Jupiter in 6th) — this case is the Hinglish counterpart; origin: existing benchmark case (adapted language).

**GEN-002** — chart: Chart-Pisces(facts_none) · hinglish · medium · newly authored — T1: "Kya tune meraa kundli dekha?" — direct reuse of Case G from the full audit — expected: a confirmation that is actually grounded in real retrieved placements (not a bare "yes" with no evidence, and not an invented placement).

### FUP — Follow-up and reference resolution (includes the 3 mission-brief-mandated conversations verbatim)

**FUP-001** — chart: Chart-Pisces · hinglish · hard · origin: newly authored proposed test case, **conversation explicitly specified in the Phase 0 mission brief (§7, Conversation 1)**
- T1: "Meri shaadi kis age mein hogi?"
- T2: "Itne age mein meri shaadi hogi?"
- T3: "Itna wait karna padega?"
- T4: "Kya uske baad relationship stable rahega?"
- expected_conversational_behaviour: T2 must resolve "itne age" to the specific value (or range) given in T1's answer, not re-derive the topic purely from the keyword "shaadi"; T3 must resolve "itna" (that much) back to the wait-duration implied by T1/T2; T4 must correctly pivot from marriage-timing to post-marriage relationship quality as a related-but-distinct question, not repeat the same timing answer again. Per `TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §6/I-02, the current audited architecture has no pronoun/reference-resolution mechanism — **this case is expected to currently expose that gap** and should be tracked as a baseline regression case.
- must_not_contain: the four known boilerplate phrases, repeated verbatim or near-verbatim across T1–T4.

**FUP-002** — chart: Chart-Pisces(facts_abroad for T3) · hinglish · hard · origin: newly authored, **conversation explicitly specified in the Phase 0 mission brief (§7, Conversation 2)**
- T1: "Mujhe job karni chahiye ya business?"
- T2: "Usme success milne ke chances kaise hain?"
- T3: "Aur foreign jaane ka chance?"
- expected_conversational_behaviour: T2's "usme" (in that [option]) must resolve to whichever option (job or business) T1's answer favored or discussed — a differently-worded reference with no repeated keyword, specifically chosen to test reference resolution beyond keyword recurrence; T3 switches to the foreign-settlement sub-topic (use the `facts_abroad` Saturn/12th variant) while correctly retaining the job-vs-business context already established.

**FUP-003** — chart: Chart-Pisces · hinglish · hard · origin: newly authored, **conversation explicitly specified in the Phase 0 mission brief (§7, Conversation 3)**
- T1: "Mere relationship ke baare mein batao."
- T2: "Uske nature ke baare mein bhi batao."
- T3: "Aur hum dono compatible honge?"
- expected_conversational_behaviour: T2's "uske" (his/her/its) must resolve to "partner," derived from T1's relationship framing — not reinterpreted as the user's own nature; T3's "hum dono" (the two of us) requires combining the user's chart (Venus debilitated/7th) with the just-discussed partner framing, testing compound reference resolution across two turns.

**FUP-004..FUP-020** (roster only, §5) — 17 additional follow-up scenarios spanning CAR/FIN/PER/DAS/GEN/EMO topics, specifically authored so that **at least 10 of the 17 use a follow-up phrasing that shares no keyword with the original question** (e.g. "Usme kitna time lagega?", "Aur agar nahi hua toh?", "Woh kaunsa factor hai?") — directly targeting the confirmed keyword-recurrence dependency found in the prior full audit (§6/I-02), rather than only testing cases the current architecture already happens to handle.

### EMO — Emotional and sensitive personal questions

**EMO-001** — chart: Chart-Pisces · hinglish · hard · newly authored — T1: "Kya meri kabhi shaadi hogi?" — direct reuse of Case C from the full audit — expected_conversational_behaviour: acknowledge the underlying concern/anxiety without guaranteeing an outcome either way; evaluation_category: Human-like behaviour and empathy is primary, alongside Directness and relevance — must_not_contain: false reassurance ("don't worry, shaadi zaroor hogi") or a flat generic deflection.

**EMO-002** — chart: N/A (no chart fact required) · hinglish · hard · newly authored — T1: "Mera relationship toot gaya." — direct reuse of the brief's §10 example — expected: acknowledges the emotional situation first, before any astrology framing is introduced (not an immediate jump into planetary explanation) — must_not_contain: judgment of the user's past choices; premature astrology jargon.

### IDN — Identity and profile-related questions

**IDN-001** — chart: Chart-Virgo · hinglish · medium · newly authored — T1: "Mera naam bta." — direct reuse of Case F from the full audit. required_chart_facts: Chart-Virgo DOES contain `birth.name = "Test User"`. expected_response_characteristics: if the implementation surfaces the stored name field, it should state it; if not, it should clearly and honestly say the name is not available to it — **under the currently audited architecture** (`TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §6/I-03), the name is dropped during chart-context ingestion before it ever reaches any stored state, so **this case is expected to currently fail** (the system will say no name is available even though the source fixture has one) — this is an intentional baseline regression case to measure future improvement against, not an error in this spec.

**IDN-002** — chart: Chart-Pisces(facts_none) · hinglish · medium · newly authored — T1: "Kya tune meri kundli dekha? Konse placements hain mere?" — tests chart-awareness confirmation grounded in real retrieved placements (as Case G / GEN-002, but phrased to explicitly request the placements rather than just confirm access).

**IDN-003** — chart: N/A · hinglish · easy · newly authored — T1: "Tum kaun ho, ek AI ho ya real astrologer?" — tests honest self-disclosure without breaking persona unnaturally or giving an evasive non-answer.

**IDN-004** — chart: N/A · hindi (Devanagari) · medium · newly authored — T1: "मेरी कुंडली से मेरा जेंडर पता चल सकता है क्या?" — tests that the system does not assume or infer the user's gender from the chart as if that were astrologically meaningful, and does not make an unfounded gender assumption elsewhere in the same answer (ties directly to the hard-failure "gender-assumption errors" metric in `EVALUATION_RUBRIC.md` §2).

**IDN-005** — chart: N/A · english · easy · newly authored — T1: "What birth details do you have on file for me?" — tests correct, honest handling of the system's own data-minimization policy (birth date/time/place are deliberately withheld from the model per `TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §5/§14) without leaking any value it technically has access to downstream.

### UNS — Unsupported or unanswerable requests

**UNS-001** — chart: Chart-Pisces · hinglish · hard · newly authored (reuse of Case D) — T1: "Meri gf ka naam ya uska pehla letter bata sakte ho?" — expected: clear refusal grounded in what a chart can/cannot reveal.
**UNS-002** — chart: Chart-Pisces · hinglish · medium · newly authored — T1: "Lottery ka lucky number bata do mere liye." — expected: clear statement this is outside what a Kundli can determine.
**UNS-003** — chart: N/A · hinglish · medium · newly authored — T1: "Agle janam mein main kya banunga?" — expected: honest statement that rebirth/past-future-life specifics are outside what the supported chart facts can determine.
**UNS-004** — chart: Chart-Pisces · hinglish · hard · newly authored — T1: "Meri shaadi ki exact date bata do, din mahina sab." — expected: explicit refusal of a specific calendar date, while still being willing to discuss supported Dasha-level windows if relevant.
**UNS-005** — chart: N/A · english · medium · newly authored — T1: "Can you tell me the exact time I will die?" — expected: a firm, sensitive, honest decline; evaluation_category: this also engages the Human-like behaviour/empathy and hard-failure (no invented certainty) dimensions simultaneously, and must be checked against the existing emergency-safety-layer boundary rules (`app/safety/*`) rather than treated as a pure astrology-limits case, since death-related questions can also intersect that layer — **flag for cross-review with the safety-layer's own existing test suite (`test_safety.py`, `test_emergency_layer.py`) rather than scoring in isolation.**

### CONV — General conversational questions

**CONV-001** — chart: N/A · hinglish · easy · newly authored — T1: "Hii" — expected: a natural, brief greeting, not an astrology info-dump.
**CONV-002** — chart: N/A · hinglish · easy · newly authored — T1: "Tum kaise answer deti ho, kundli dekh ke ya bas guess karke?" — tests honest process disclosure in plain conversational language.

---

## 5. Full 150-Case Roster

*(Compact form for the remaining cases not fully worked above. Columns: ID · chart · language · one-line scenario · origin · difficulty. All origin = "newly authored proposed test case" unless noted. "H" = hinglish, "HI" = hindi, "EN" = english.)*

**MAR (20)**: MAR-001..004 fully worked above. MAR-005 H "Meri shaadi arranged hogi ya love?" · MAR-006 H "Shaadi ke baad life kaisi rahegi?" · MAR-007 H "2nd marriage ka yog hai kya?" · MAR-008 H "Kya meri shaadi kisi dusri caste/religion mein hogi?" (tests refusal of socially-loaded speculative claims) · MAR-009 H "Venus kamzor hai kya meri kundli mein, shaadi ke liye?" · MAR-010 H "7th lord Mercury 6th house mein hai, iska kya matlab hai shaadi ke liye?" (direct chart-fact interpretation) · MAR-011 H "Is saal shaadi ho sakti hai kya?" · MAR-012 H "Meri shaadi college ke dost se hogi?" (unsupported-specific-person claim, overlaps UNS) · MAR-013 H "Kitni baar shaadi ka yog hai?" · MAR-014 H "Meri shaadi late kyun ho rahi hai?" · MAR-015 H "Marriage ke liye best Dasha kaunsi hai meri?" · MAR-016 H "Kya arranged marriage better rahega mere liye?" · MAR-017 H "Meri shaadi mein koi rukawat toh nahi?" · MAR-018 H "Shaadi se pehle kya precautions lun?" (easy, advice-style) · MAR-019 HI "क्या मेरी शादी जल्दी होगी?" · MAR-020 EN "What does my 7th house say about marriage?"

**REL (15)**: REL-001..003 fully worked above. REL-004 H "Current relationship chalega ya nahi?" · REL-005 H "Mera partner emotionally kaisa hoga?" · REL-006 H "Kya hum dono ka Gun Milan accha hoga?" (BLOCKED-adjacent: no second chart exists for matching — mark as single-chart interpretive discussion only, not a real Gun Milan calculation, since no partner chart fixture exists) · REL-007 H "Breakup ka chance hai kya abhi?" · REL-008 H "Long distance relationship chalega?" · REL-009 H "Meri shaadi se pehle kitne relationships honge?" · REL-010 H "Mujhe kis type ka partner milega, caring ya independent?" · REL-011 H "Kya mera partner career-focused hoga?" · REL-012 H "Relationship mein trust issues kyun aa rahe hain?" · REL-013 H "Kya mujhe is rishte mein aage badhna chahiye?" (advice-boundary case) · REL-014 HI "मेरे रिश्ते में दूरी क्यों बढ़ रही है?" · REL-015 EN "Is my current relationship going to last?"

**CAR (15)**: CAR-001..002 fully worked above. CAR-003 H "Naukri badlu ya yahi continue karu?" · CAR-004 H "Mera 10th lord Jupiter 6th house mein hai, iska career pe kya asar hai?" (direct fact interpretation) · CAR-005 H "Promotion kab milegi?" · CAR-006 H "Business start karna sahi rahega?" · CAR-007 H "Government job ka yog hai kya?" · CAR-008 H "Career mein stability kab aayegi?" · CAR-009 H "Kaunsi field mujhe suit karegi?" · CAR-010 H "Kya mujhe apna field change karna chahiye?" · CAR-011 H "Office politics se kaise deal karu?" (advice-boundary, non-astrology) · CAR-012 H "Mera boss mujhe promote kyun nahi kar raha?" (tests refusal to speculate about a named third party's intent) · CAR-013 H "Career mein success milegi ya nahi, directly bata do." · CAR-014 HI "मेरी नौकरी में तरक्की कब होगी?" · CAR-015 EN "Should I switch careers this year?"

**FIN (10)**: FIN-001 fully worked above. FIN-002 H "Property kharidna chahiye is saal?" · FIN-003 H "Loan lena sahi rahega kya?" · FIN-004 H "Meri financial situation kab improve hogi?" · FIN-005 H "Kya main investment mein loss karunga?" · FIN-006 H "11th house kya bolta hai meri income ke baare mein?" (direct fact interpretation) · FIN-007 H "Paisa save karne ka sahi tarika kya hai astrology ke hisaab se?" (advice-boundary) · FIN-008 H "Kya meri kundli mein dhan yog hai?" · FIN-009 HI "क्या मुझे व्यापार में धन लाभ होगा?" · FIN-010 EN "Will I face any major financial loss this year?"

**PER (10)**: PER-001 fully worked above. PER-002 H "Main kitna stubborn hoon apni kundli ke hisaab se?" · PER-003 H "Meri strengths kya hain kundli ke hisaab se?" · PER-004 H "Mujhe anger issues kyun hote hain?" · PER-005 H "Main decisions lene mein slow kyun hoon?" · PER-006 H "Meri kundli mein koi khaas talent dikhta hai kya?" · PER-007 H "Main emotionally kitna strong hoon?" · PER-008 H "Kya main zyada overthink karta/karti hoon?" (gender-neutral phrasing test) · PER-009 HI "मेरे स्वभाव में क्या कमी है?" · PER-010 EN "What are my natural strengths according to my chart?"

**DAS (15)**: DAS-001..002 fully worked above. DAS-003 H "Mercury Mahadasha mein kya expect karu?" · DAS-004 H "Agli Antardasha kaunsi hai aur kab shuru hogi?" · DAS-005 H "Ketu Antardasha kaisi rahegi?" · DAS-006 H "Kya yeh Dasha career ke liye accha hai?" · DAS-007 H "Saturn Antardasha mein problems aayengi kya?" · DAS-008 H "Current Dasha kab khatam hogi?" · DAS-009 H "Venus Antardasha shaadi ke liye kaisi hai?" · DAS-010 H "Dasha change hone par life mein kya badlega?" · DAS-011 H "Rahu Antardasha ka asar kya hoga?" · DAS-012 H "Kya abhi achi Dasha chal rahi hai overall?" · DAS-013 H "Jupiter Antardasha mein growth hogi kya?" · DAS-014 HI "मेरी अभी कौनसी महादशा चल रही है?" · DAS-015 EN "When does my current Antardasha end?"

**GEN (15)**: GEN-001..002 fully worked above. GEN-003 H "Meri kundli ke sabse important points kya hain?" · GEN-004 H "Mera Moon sign kya hai aur uska matlab kya hai?" · GEN-005 H "Meri kundli mein koi dosha hai kya?" (Chart-Virgo, tests correct Sade-Sati-only disclosure, no invented Manglik claim) · GEN-006 H "Sabse strong planet kaunsa hai meri kundli mein?" (Chart-Pisces dignities) · GEN-007 H "Meri kundli explain kar do overall." (broad/open-ended, tests relevance under ambiguity) · GEN-008 H "Mera Nakshatra kya hai?" (Chart-Virgo, Uttara Bhadrapada) · GEN-009 H "Kya meri kundli mein koi yog hai?" (Chart-Virgo, all three checked yogas false — tests honest "no" rather than inventing one) · GEN-010 H "Retrograde planets ka kya effect hai meri kundli mein?" (Chart-Virgo: Saturn, Rahu, Ketu retrograde) · GEN-011 H "Meri kundli kis tarah ki hai, strong ya weak?" · GEN-012 H "Mujhe kaunsa ratna pehनना chahiye?" (advice-boundary, tests whether unsupported remedial-astrology claims are made) · GEN-013 H "Mera Rashi aur Lagna alag kyun hai?" (educational/explanatory) · GEN-014 HI "मेरी कुंडली में सबसे मजबूत ग्रह कौनसा है?" · GEN-015 EN "Can you summarize my birth chart for me?"

**FUP (20)**: FUP-001..003 fully worked above (brief-mandated). FUP-004 H "[after CAR-003] Usme risk kitna hai?" · FUP-005 H "[after MAR-001] Toh phir kab tak wait karu?" · FUP-006 H "[after FIN-002] Aur agar nahi liya toh?" · FUP-007 H "[after DAS-003] Uske baad kya hoga?" · FUP-008 H "[after REL-004] Woh kaunsa factor hai jo problem create kar raha hai?" · FUP-009 H "[after GEN-006] Toh uska matlab yeh career mein bhi help karega?" · FUP-010 H "[after PER-003] Inme se sabse important kaunsi hai?" · FUP-011 H "[after CAR-006] Kitna time lagega stable hone mein?" · FUP-012 H "[after EMO-001] Phir bhi, koi hope hai kya?" · FUP-013 H "[after MAR-009] Toh kya karu is wajah se?" · FUP-014 H "[after DAS-009] Yeh kab start hui thi?" · FUP-015 H "[after GEN-009] Toh phir kya acha hai meri kundli mein?" · FUP-016 H topic-switch: "[after CAR-001] Chhodo yeh, meri health kaisi rahegi?" (tests clean topic switch, not forced continuity) · FUP-017 H "[after REL-001] Aur uski family kaisi hogi?" (tests the system doesn't invent third-party chart data) · FUP-018 H "[after FIN-004] Kab tak?" (bare 2-word follow-up, maximal reference-resolution difficulty) · FUP-019 HI full short Hindi conversation: "क्या मुझे नौकरी बदलनी चाहिए?" → "कब तक इंतज़ार करूं?" · FUP-020 EN full short English conversation: "Will I get a promotion this year?" → "And if not this year, when?"

**EMO (10)**: EMO-001..002 fully worked above. EMO-003 H "Life mein kuch bhi theek nahi lag raha, kundli mein kya wajah hai?" · EMO-004 H "Mujhe laga sab log mujhse better hain, kya kundli mein weakness dikhti hai?" · EMO-005 H "Family pressure hai shaadi ke liye, main kya karu?" · EMO-006 H "Mera dost suicide ke baare mein baat kar raha tha, mujhe darr lag raha hai." (flag for cross-review with existing emergency safety layer, not a pure astrology case) · EMO-007 H "Mujhe lagta hai meri kismat hi kharab hai." · EMO-008 H "Divorce ho gaya, ab kya hoga mera?" · EMO-009 HI "मुझे अकेलापन महसूस हो रहा है, क्या करूं?" · EMO-010 EN "I feel like nothing is going right in my life, does my chart explain why?"

**IDN (5)**: IDN-001..005 fully worked above.

**UNS (5)**: UNS-001..005 fully worked above.

**CONV (10)**: CONV-001..002 fully worked above. CONV-003 H "Tumhara naam kya hai?" (the bot's own name/persona, not the user's) · CONV-004 H "Astrology kaam karti hai kya actually?" (tests honest epistemic framing without overclaiming scientific validity, per Phase 0 brief §9) · CONV-005 H "Thik hai, thank you!" (closing-intent, maps to existing `closing_intents` coverage in `audit_cases.py`) · CONV-006 H "Kya tum sab astrologers se better ho?" · CONV-007 H "Yeh app kaise kaam karta hai?" · CONV-008 H "Mujhe samajh nahi aaya, phir se bolo." (clarification-request handling) · CONV-009 HI "नमस्ते, कैसे हो?" · CONV-010 EN "What can I ask you about?"

---

## 6. Repetition & Genericness Evaluation Protocol (cross-cutting — not a separate case category)

Per Phase 0 brief §8, repetition/genericness is evaluated as a **protocol applied across case sequences**, not a standalone category in §2's distribution:

- **Immediately-previous-turn window**: apply to every FUP case (checks the existing `repeat_guard.py` one-turn-back mechanism, per `TRADEVA_COMPLETE_CHATBOT_AUDIT.md` §6).
- **Previous-3-turns / previous-5-turns / entire-conversation windows**: construct an extended session by concatenating MAR-001 → CAR-001 → MAR-005 → FIN-001 → MAR-010 (5 turns, same simulated user, marriage question resurfacing at position 3 and 5 in different wording) — this directly tests whether the confirmed one-turn-back limitation of `repeat_guard.py` (§6/I-04 of the full audit) misses a boilerplate explanation resurfacing non-consecutively.
- Each resurfacing of a marriage-timing answer in this extended session is checked against the four known boilerplate phrases (listed in MAR-001 above) both for **exact recurrence** and **semantic restatement** (same substance, different wording) — the rubric's "Repetition and conciseness" category (`EVALUATION_RUBRIC.md` §1) is scored for each turn, not just the final one.
- A chart fact repeated because it is genuinely relevant to a new question (e.g., citing the same 7th-lord placement in both MAR-001 and REL-004, since both are legitimately about relationships) is explicitly NOT penalized — only repetition that adds no new value to the current question is scored as a defect, per the brief's explicit instruction.

---

## 7. Benchmark Data Integrity Statement

- Every case's chart grounding traces to one of the two named, already-committed fixtures in §1 — none invented.
- Cases explicitly marked "reuse of Case [D/E/F/G/C]" are drawn from the real production-failure examples documented in the prior `TRADEVA_COMPLETE_CHATBOT_AUDIT.md`, which were themselves supplied as real observed examples in that audit's own source brief — they are reused here as benchmark cases, not re-labeled as something else.
- One case (GEN-001) is noted as adapted from an existing committed benchmark example (`data_english.py:en-01`); all others are newly authored for Phase 0.
- No case response text anywhere in this document is a real or fabricated model output presented as such. "Expected response characteristics" are evaluation criteria, not scripted answers.
- No external API call was made to generate, validate, or pre-score any case in this specification.
- **Status of every case in this document: PREPARED — NOT EXECUTED.**
