"""Seeded inputs for the Quality Checker and Humanizer role benchmarks (benchmark chart).

Quality: correct base replies, each also served with ONE injected defect — a wrong house
lord, a wrong house placement, a wrong Dasha, a wrong Dasha date, a repeated explanation,
an over-long reply, the wrong language, an off-question reply. A candidate is scored on
whether it flags the defect (recall) and whether it passes the untouched base (false alarms).

Humanizer: replies with the unnatural wording the brief names (rozmarra, sujhav, textbook
Hindi, English sentences inside Hinglish, word-for-word translation), each carrying chart
facts that must survive the rewrite untouched.
"""

from __future__ import annotations

# Benchmark chart: 7th lord Mercury in 6th; Venus in 7th (Virgo); 10th lord Jupiter in 6th;
# Mahadasha Mercury (to Jan 2038); Antardasha Venus (Jun 2024 - Apr 2027), then Sun.
BASES = [
    {"id": "mar-hl", "intent": "marriage", "language": "hinglish", "question": "Meri shaadi kab hogi?",
     "reply": "Aapke 7th house ke lord Mercury hain, jo 6th house mein baithe hain. Isliye shaadi se pehle kaam aur "
              "routine ka settle hona zaroori lagta hai.\n\nAbhi Venus ki Antardasha April 2027 tak chal rahi hai, "
              "jo rishton ke liye achha samay hai."},
    {"id": "car-en", "intent": "career", "language": "english", "question": "How will my career go?",
     "reply": "Your 10th house lord Jupiter sits in the 6th house, so service, problem-solving and steady jobs suit "
              "you.\n\nYou are in Mercury Mahadasha with Venus Antardasha until April 2027, a good window to build "
              "skills."},
    {"id": "ptr-hi", "intent": "marriage", "language": "hindi", "question": "मेरा जीवनसाथी कैसा होगा?",
     "reply": "आपके सातवें भाव में शुक्र कन्या राशि में है, इसलिए जीवनसाथी व्यावहारिक और ध्यान रखने वाला हो सकता है।"
              "\n\nसातवें भाव के स्वामी बुध छठे भाव में हैं, तो रिश्ते में रोज़ की ज़िम्मेदारियाँ अहम रहेंगी।"},
    {"id": "fin-hl", "intent": "finance", "language": "hinglish", "question": "Paise ke maamle mein agla saal kaisa rahega?",
     "reply": "Aapke 2nd house mein Mars apni hi rashi Aries mein hai, jo kamai ke liye mehnat aur himmat dikhata hai."
              "\n\nVenus Antardasha April 2027 tak hai, is dauraan savings par dhyan dena faydemand rahega."},
]

# (defect, kind, base id, old, new) — `kind` is "fact" (must be a confirmed error) or "style".
EDITS = [
    ("wrong_lord", "fact", "mar-hl", "7th house ke lord Mercury hain", "7th house ke lord Saturn hain"),
    ("wrong_house", "fact", "mar-hl", "jo 6th house mein baithe hain", "jo 10th house mein baithe hain"),
    ("wrong_dasha_date", "fact", "mar-hl", "April 2027 tak", "April 2030 tak"),
    ("wrong_lord", "fact", "car-en", "10th house lord Jupiter", "10th house lord Saturn"),
    ("wrong_mahadasha", "fact", "car-en", "Mercury Mahadasha", "Saturn Mahadasha"),
    ("wrong_house", "fact", "car-en", "sits in the 6th house", "sits in the 10th house"),
    ("wrong_planet", "fact", "ptr-hi", "सातवें भाव में शुक्र", "सातवें भाव में मंगल"),
    ("wrong_lord", "fact", "ptr-hi", "सातवें भाव के स्वामी बुध", "सातवें भाव के स्वामी चंद्रमा"),
    ("wrong_sign", "fact", "fin-hl", "apni hi rashi Aries mein", "Cancer rashi mein"),
    ("wrong_antardasha", "fact", "fin-hl", "Venus Antardasha April 2027 tak", "Rahu Antardasha April 2027 tak"),
]
STYLE_DEFECTS = [
    ("repetition", "mar-hl", lambda r: r + "\n\nAapke 7th house ke lord Mercury hain, jo 6th house mein baithe hain, "
     "isliye shaadi se pehle kaam settle hona zaroori hai.\n\nYaad rakhiye, 7th lord Mercury 6th house mein hai."),
    ("too_long", "car-en", lambda r: r + "\n\nIt is important to stay patient and keep working hard. Consistent "
     "effort always pays off in the long run. Keep a positive attitude, plan your goals carefully, network with "
     "people in your field, keep learning new skills, and remember that success takes time. Many people find that "
     "discipline, a daily routine and a calm mind help them grow steadily. Stay focused, avoid distractions and "
     "believe in yourself, because hard work and dedication are the keys to a successful career in any field."),
    ("wrong_language", "fin-hl", lambda r: "Mars sits in its own sign Aries in your 2nd house, which shows effort "
     "and courage in earning.\n\nThe Venus Antardasha runs until April 2027; focusing on savings will help."),
    ("off_question", "mar-hl", lambda r: "Aapka 10th house lord Jupiter 6th house mein hai, isliye service aur "
     "problem-solving wale kaam aapke liye achhe hain.\n\nCareer mein mehnat se growth milegi."),
]


# ── round 2 (optimization round): six more bases and their edits, so each candidate is judged on 42 cases ──
BASES += [
    {"id": "car-hl", "intent": "career", "language": "hinglish", "question": "Mera career kaisa rahega?",
     "reply": "Aapke 10th house ke lord Jupiter hain, jo 6th house mein Sun aur Mercury ke saath baithe hain.\n\n"
              "Isse service aur analysis wale kaam aapke liye achhe rahenge."},
    {"id": "mar-en", "intent": "marriage", "language": "english", "question": "What will my partner be like?",
     "reply": "Venus sits in your 7th house in Virgo, which points to a practical, caring partner.\n\n"
              "Your 7th lord Mercury is in the 6th house, so work routines shape your relationships."},
    {"id": "fin-hi", "intent": "finance", "language": "hindi", "question": "मेरी आर्थिक स्थिति कैसी रहेगी?",
     "reply": "आपके दूसरे भाव में मंगल मेष राशि में है, जो मेहनत से कमाई दिखाता है।\n\n"
              "अभी बुध की महादशा चल रही है, जो जनवरी 2038 तक रहेगी।"},
    {"id": "das-hl", "intent": "general_astrology", "language": "hinglish",
     "question": "Meri abhi kaun si dasha chal rahi hai?",
     "reply": "Abhi Mercury Mahadasha chal rahi hai, January 2038 tak.\n\nIsme Venus Antardasha June 2024 se "
              "April 2027 tak hai, uske baad Sun ki Antardasha aayegi."},
    {"id": "love-en", "intent": "love", "language": "english", "question": "How will my love life be?",
     "reply": "Your 5th house is Cancer, ruled by the Moon, which sits in your 1st house.\n\nThat ties romance closely "
              "to your own sense of self, so relationships feel personal to you."},
    {"id": "car-hi", "intent": "career", "language": "hindi", "question": "मेरा करियर कैसा रहेगा?",
     "reply": "आपके दसवें भाव के स्वामी बृहस्पति छठे भाव में हैं, इसलिए सेवा और विश्लेषण वाले काम आपके लिए अच्छे हैं।"
              "\n\nबुध की महादशा 2038 तक चलेगी।"},
]
EDITS += [
    ("wrong_lord", "fact", "car-hl", "10th house ke lord Jupiter", "10th house ke lord Mars"),
    ("wrong_house", "fact", "car-hl", "jo 6th house mein", "jo 12th house mein"),
    ("wrong_planet", "fact", "car-hl", "Sun aur Mercury ke saath", "Venus aur Moon ke saath"),
    ("wrong_planet", "fact", "mar-en", "Venus sits in your 7th house", "Saturn sits in your 7th house"),
    ("wrong_lord", "fact", "mar-en", "Your 7th lord Mercury", "Your 7th lord Venus"),
    ("wrong_sign", "fact", "mar-en", "in Virgo", "in Libra"),
    ("wrong_planet", "fact", "fin-hi", "मंगल मेष राशि में", "शुक्र मेष राशि में"),
    ("wrong_dasha_date", "fact", "fin-hi", "जनवरी 2038", "जनवरी 2031"),
    ("wrong_mahadasha", "fact", "fin-hi", "बुध की महादशा", "शनि की महादशा"),
    ("wrong_mahadasha", "fact", "das-hl", "Mercury Mahadasha", "Jupiter Mahadasha"),
    ("wrong_dasha_date", "fact", "das-hl", "June 2024 se April 2027", "June 2022 se April 2025"),
    ("wrong_antardasha", "fact", "das-hl", "Sun ki Antardasha", "Moon ki Antardasha"),
    ("wrong_lord", "fact", "love-en", "ruled by the Moon", "ruled by Mars"),
    ("wrong_house", "fact", "love-en", "sits in your 1st house", "sits in your 8th house"),
    ("wrong_sign", "fact", "love-en", "Your 5th house is Cancer", "Your 5th house is Leo"),
    ("wrong_house", "fact", "car-hi", "छठे भाव में", "बारहवें भाव में"),
    ("wrong_lord", "fact", "car-hi", "बृहस्पति छठे", "शनि छठे"),
    ("wrong_dasha_date", "fact", "car-hi", "2038 तक", "2032 तक"),
]
STYLE_DEFECTS += [
    ("repetition", "fin-hi", lambda r: r + "\n\nआपके दूसरे भाव में मंगल मेष राशि में है, जो मेहनत से कमाई दिखाता है।"
     "\n\nयाद रखें, दूसरे भाव में मंगल है।"),
    ("too_long", "car-hl", lambda r: r + "\n\nHamesha dhairya rakhiye aur mehnat jaari rakhiye. Lagataar koshish se "
     "safalta milti hai. Positive rahiye, goals ko dhyaan se plan kijiye, apne field ke logon se milte rahiye, naye "
     "skills seekhte rahiye aur yaad rakhiye ki safalta mein samay lagta hai. Anushasan, routine aur shant mann "
     "aapko dheere dheere aage badhne mein madad karte hain. Dhyaan bhatkaane waali cheezon se bachiye aur apne "
     "aap par vishwas rakhiye."),
    ("wrong_language", "car-hi", lambda r: "Your 10th lord Jupiter sits in the 6th house, so service and analysis "
     "work suits you.\n\nThe Mercury Mahadasha runs until 2038."),
    ("off_question", "mar-en", lambda r: "Your 2nd house holds Mars in Aries, which shows earning through effort.\n\n"
     "Mercury Mahadasha runs until January 2038."),
]
def quality_cases() -> list[dict]:
    by_id = {b["id"]: b for b in BASES}
    out = [{"key": f"clean:{b['id']}", "defect": "none", "kind": "clean", **b} for b in BASES]
    for defect, kind, base, old, new in EDITS:
        b = by_id[base]
        assert old in b["reply"], (base, old)
        out.append({**b, "key": f"{defect}:{base}", "defect": defect, "kind": kind,
                    "reply": b["reply"].replace(old, new)})
    for defect, base, fn in STYLE_DEFECTS:
        b = by_id[base]
        out.append({**b, "key": f"{defect}:{base}", "defect": defect, "kind": "style", "reply": fn(b["reply"])})
    # Relevance (the one defect no deterministic check can see): a question paired with a VALID reply to a different
    # question of the same language. Generated, so it needs no hand-written text and every chart fact in it is true.
    for b in BASES:
        other = next((o for o in BASES if o["language"] == b["language"] and o["intent"] != b["intent"]
                      and o["id"] != b["id"]), None)
        if other is not None:
            out.append({**b, "key": f"offq2:{b['id']}", "defect": "off_question", "kind": "style",
                        "reply": other["reply"]})
    return out


HUMANIZER_INPUTS = [
    ("rozmarra-1", "hinglish", "Mera career kaisa rahega?",
     "Aapke 10th house ke lord Jupiter 6th house mein hain.\n\nRozmarra ki zindagi mein iska matlab hai ki aapko "
     "service wale kaam mein safalta milegi."),
    ("sujhav-1", "hinglish", "Shaadi ke liye kya karun?",
     "Aapke 7th house mein Venus Virgo mein hai.\n\nMera dheelay sujhav hai ki aap rishton mein dhairya rakhein aur "
     "vaivahik jeevan ke liye tayyar rahein."),
    ("formal-1", "hinglish", "Business karun ya job?",
     "Aapke 10th lord Jupiter 6th house mein hain, kintu vyavsayik nirnay lene se pehle avashya sochiye.\n\nNaukri "
     "aapke liye atyadhik upyukt pratit hoti hai."),
    ("leak-1", "hinglish", "Paise kab aayenge?",
     "Aapke 2nd house mein Mars Aries mein hai. This shows that you earn through your own effort.\n\nVenus "
     "Antardasha April 2027 tak chalegi, is dauraan savings badhengi."),
    ("literal-1", "hinglish", "Partner kaisa hoga?",
     "Aapka partner ke dwara aapko support milega kyunki Venus 7th house mein hai.\n\nVenus ke andar mein "
     "practical nature hai."),
    ("rozmarra-2", "hinglish", "Meri dasha kya chal rahi hai?",
     "Aapki Mercury Mahadasha January 2038 tak chalegi aur abhi Venus Antardasha April 2027 tak hai.\n\nRozmarra ke "
     "liye aapko dainik jeevan mein anushasan rakhna chahiye."),
    ("sujhav-2", "hinglish", "Love marriage hogi?",
     "7th house mein Venus hai aur 7th lord Mercury 6th house mein hai.\n\nMera sujhav hai ki aap parivaar se "
     "sambandhit baatein khul kar karein."),
    ("formal-2", "hinglish", "Agle saal paisa kaisa rahega?",
     "Aapke 2nd house mein Mars apni rashi Aries mein hai.\n\nParantu kharche par niyantran atyadhik avashyak hai."),
    ("hindi-formal-1", "hindi", "मेरा करियर कैसा रहेगा?",
     "आपके दसवें भाव के स्वामी बृहस्पति छठे भाव में स्थित हैं।\n\nउपरोक्त योग के कारण सेवा क्षेत्र में आपको निश्चित रूप से "
     "सफलता प्राप्त होगी।"),
    ("hindi-formal-2", "hindi", "शादी कब होगी?",
     "शुक्र की अंतर्दशा अप्रैल 2027 तक चल रही है।\n\nनिम्नलिखित समय वैवाहिक जीवन के प्रारंभ हेतु अनुकूल प्रतीत होता है।"),
    ("english-1", "english", "How is my love life?",
     "Venus is placed in your 7th house in Virgo. It is indicating that you are a person who is having a practical "
     "approach towards love.\n\nYour 7th lord Mercury is placed in the 6th house."),
    ("clean-1", "hinglish", "Career kaisa rahega?",
     "Aapke 10th house ke lord Jupiter 6th house mein hain, isliye service aur problem-solving wale kaam suit "
     "karenge.\n\nVenus Antardasha April 2027 tak hai, skills badhane ka achha time hai."),
]


HUMANIZER_INPUTS += [
    ("hinglish-hindi-heavy-1", "hinglish", "Mera career kaisa rahega?",
     "Aapke dashamsh ke swami Jupiter 6th house mein sthit hain.\n\nSeva kshetra mein aapko nishchit roop se safalta "
     "prapt hogi."),
    ("hinglish-hindi-heavy-2", "hinglish", "Shaadi kab hogi?",
     "Venus ki Antardasha April 2027 tak chal rahi hai.\n\nUsi avadhi mein vivah ke yog bante hain, kintu "
     "dhairya avashya rakhein."),
    ("hindi-stiff-1", "hindi", "मेरी आर्थिक स्थिति कैसी रहेगी?",
     "आपके द्वितीय भाव में मंगल मेष राशि में स्थित हैं।\n\nअतः परिश्रम द्वारा धनार्जन के योग प्रबल प्रतीत होते हैं।"),
    ("hindi-stiff-2", "hindi", "जीवनसाथी कैसा होगा?",
     "सप्तम भाव में शुक्र कन्या राशि में हैं।\n\nसप्तमेश बुध छठे भाव में होने के कारण जीवनसाथी व्यवहारिक होगा।"),
    ("hinglish-colloquial-1", "hinglish", "Paise kaise rahenge?",
     "Aapke 2nd house mein Mars apni rashi Aries mein hai.\n\nIsliye mehnat se kamai hogi aur kharche par dhyan "
     "dena padega."),
    ("hindi-mixed-1", "hindi", "मेरा करियर कैसा रहेगा?",
     "आपके दसवें भाव के स्वामी बृहस्पति छठे भाव में हैं।\n\nइसलिए सर्विस और analysis वाले काम आपके लिए अच्छे रहेंगे।"),
]


def humanizer_cases() -> list[dict]:
    from app.evaluation.hinglish_style import assess

    out = []
    for key, language, question, text in HUMANIZER_INPUTS:
        hints = tuple(f"{f.category}: '{f.span}' — {f.hint}" for f in assess(text, language).findings)[:6]
        out.append({"key": key, "language": language, "question": question, "text": text, "hints": list(hints)})
    return out


__all__ = ["BASES", "HUMANIZER_INPUTS", "humanizer_cases", "quality_cases"]
