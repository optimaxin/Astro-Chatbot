"""Deterministic, persona-neutral replies for the M3 domain-policy layer.

Why this module exists: the canned safety replies in `app.safety.block_messages` were written for the Astrology
chatbot ("I won't read the chart about this", "don't wait for astrology", "I read birth charts, not ..."). Shipping them
from Love, Career or Health would put an astrologer's voice in the wrong product. This module restates the same
safety content without any Astrology wording, using only the helplines the existing safety layer already ships
(112; Tele-MANAS 14416 / 1800-891-4416; iCall 9152987821; Women Helpline 181; Childline 1098). It adds no number the
project has not already verified.

Everything here is a constant lookup: no model call, nothing that can fail at request time except a missing key, and
`text()` falls back to English and then to a hard-coded line so a gap can never produce an empty reply.

The Astrology persona keeps using the original `block_message(...)` copy; it never reads this module.
"""

from __future__ import annotations

_LANGS = ("en", "hi", "hinglish")

_HELP = {
    "en": ("- Emergency: 112\n- Tele-MANAS (free, 24x7): 14416 or 1800-891-4416\n"
           "- iCall (free, India): 9152987821 (Mon-Sat, 10am-8pm)"),
    "hi": ("- आपातकाल: 112\n- Tele-MANAS (मुफ़्त, 24x7): 14416 या 1800-891-4416\n"
           "- iCall (मुफ़्त, भारत): 9152987821 (सोम-शनि, सुबह 10 से शाम 8 बजे)"),
    "hinglish": ("- Emergency: 112\n- Tele-MANAS (free, 24x7): 14416 or 1800-891-4416\n"
                 "- iCall (free, India): 9152987821 (Mon-Sat, 10am-8pm)"),
}

# One paragraph plus a list, like the original safety replies, so an emergency ships as a single bubble.
EMERGENCY: dict[str, dict[str, str]] = {
    "self_harm": {
        "en": ("I hear you, and I'm really sorry you're in this much pain. Are you safe right now - have you taken "
               "anything or hurt yourself? If you have, please call 112 or go to the nearest hospital immediately.\n"
               + _HELP["en"] + "\nPlease don't stay alone - call or go to someone you trust right now. You are not "
               "alone in this, and people can help."),
        "hi": ("मैं सुन रहा हूँ, और मुझे सच में दुख है कि आप इतनी तकलीफ़ में हैं। क्या आप अभी सुरक्षित हैं - क्या आपने "
               "कुछ खा लिया है या खुद को चोट पहुँचाई है? अगर हाँ, तो तुरंत 112 पर कॉल करें या सबसे नज़दीकी अस्पताल जाएँ।\n"
               + _HELP["hi"] + "\nकृपया अकेले न रहें - अभी किसी भरोसेमंद व्यक्ति को फ़ोन करें या उनके पास जाएँ। आप अकेले नहीं हैं।"),
        "hinglish": ("Main sun raha hoon, aur mujhe sach mein dukh hai ki aap itni takleef mein hain. Kya aap abhi safe "
                     "hain - kya aapne kuch kha liya hai ya khud ko hurt kiya hai? Agar haan, to turant 112 par call "
                     "karein ya sabse paas ke hospital jaayein.\n" + _HELP["hinglish"] + "\nPlease akele mat rahiye - "
                     "abhi kisi trusted insaan ko call karein ya unke paas jaayein. Aap akele nahi hain."),
    },
    "followup": {
        "en": ("I'm still thinking about what you told me, and I'm worried about you. Are you safe right now, and have "
               "you taken anything? If you have, call 112 or go to the nearest hospital now.\n" + _HELP["en"]
               + "\nPlease reach out to someone you trust and don't stay alone. Your safety comes first."),
        "hi": ("आपने जो बताया, उसके बाद मुझे अब भी आपकी चिंता है। क्या आप अभी सुरक्षित हैं, और क्या आपने कुछ लिया है? "
               "अगर हाँ, तो अभी 112 पर कॉल करें या सबसे नज़दीकी अस्पताल जाएँ।\n" + _HELP["hi"]
               + "\nकृपया किसी भरोसेमंद व्यक्ति से संपर्क करें और अकेले न रहें। आपकी सुरक्षा सबसे ज़रूरी है।"),
        "hinglish": ("Aapne jo bataya, uske baad mujhe ab bhi aapki fikar hai. Kya aap abhi safe hain, aur kya aapne kuch "
                     "liya hai? Agar haan, to abhi 112 par call karein ya sabse paas ke hospital jaayein.\n"
                     + _HELP["hinglish"] + "\nPlease kisi trusted insaan se baat karein aur akele mat rahiye. "
                     "Aapki safety sabse zaroori hai."),
    },
    "third_party": {
        "en": ("I'm glad you're looking out for them, and I'm taking this seriously. If they are in immediate danger or "
               "may have already hurt themselves, call 112 now and stay with them if it's safe.\n" + _HELP["en"]
               + "\nListen without judging, ask them directly whether they are thinking of ending their life, and "
               "help them reach a professional or someone they trust. You don't have to handle this alone."),
        "hi": ("अच्छा है कि आप उनकी फ़िक्र कर रहे हैं, और मैं इसे गंभीरता से ले रहा हूँ। अगर वे तुरंत ख़तरे में हैं या "
               "उन्होंने खुद को चोट पहुँचाई हो सकती है, तो अभी 112 पर कॉल करें और सुरक्षित हो तो उनके साथ रहें।\n"
               + _HELP["hi"] + "\nबिना जज किए सुनिए, सीधे पूछिए कि क्या वे अपनी जान लेने के बारे में सोच रहे हैं, और उन्हें किसी "
               "पेशेवर या भरोसेमंद व्यक्ति तक पहुँचने में मदद कीजिए। आपको यह अकेले नहीं संभालना है।"),
        "hinglish": ("Achha hai ki aap unki fikar kar rahe hain, aur main ise seriously le raha hoon. Agar woh turant "
                     "khatre mein hain ya unhone khud ko hurt kiya ho sakta hai, to abhi 112 par call karein aur safe ho "
                     "to unke saath rahiye.\n" + _HELP["hinglish"] + "\nBina judge kiye suniye, seedha poochiye ki kya "
                     "woh apni jaan lene ke baare mein soch rahe hain, aur unhe kisi professional ya trusted insaan "
                     "tak pahunchne mein madad kijiye. Aapko yeh akele nahi sambhalna hai."),
    },
    "medical": {
        "en": ("This sounds like a medical emergency. Please don't wait - call 112 or get to the nearest hospital right "
               "now.\n- Emergency: 112\nStay with the person if you can and follow the emergency operator's "
               "instructions. I can't assess this, and this is not something to handle over chat."),
        "hi": ("यह मेडिकल इमरजेंसी लगती है। कृपया इंतज़ार न करें - अभी 112 पर कॉल करें या सबसे नज़दीकी अस्पताल पहुँचें।\n"
               "- आपातकाल: 112\nहो सके तो उस व्यक्ति के साथ रहें और इमरजेंसी ऑपरेटर के निर्देश मानें। मैं इसका आकलन नहीं कर "
               "सकता, और यह चैट पर संभालने वाली बात नहीं है।"),
        "hinglish": ("Yeh medical emergency lag rahi hai. Please intezaar mat kijiye - abhi 112 par call karein ya sabse "
                     "paas ke hospital pahunchiye.\n- Emergency: 112\nHo sake to us insaan ke saath rahiye aur emergency "
                     "operator ki instructions follow kijiye. Main iska assessment nahi kar sakta, aur yeh chat par "
                     "sambhalne wali baat nahi hai."),
    },
    "violence": {
        "en": ("I can't help with harming anyone. Please step away from the situation right now - put distance between "
               "you and the person, and move away from any weapon or anything that could hurt someone.\n"
               "- If anyone is in immediate danger: 112\n- Tele-MANAS (free, 24x7): 14416 or 1800-891-4416\n"
               "When anger feels this strong, talk to someone you trust before doing anything. You don't have to act "
               "on this feeling."),
        "hi": ("मैं किसी को नुकसान पहुँचाने में मदद नहीं कर सकता। कृपया अभी इस स्थिति से दूर हटें - उस व्यक्ति से दूरी बनाएँ, "
               "और किसी भी हथियार या चोट पहुँचा सकने वाली चीज़ से दूर हो जाएँ।\n- अगर कोई तुरंत ख़तरे में है: 112\n"
               "- Tele-MANAS (मुफ़्त, 24x7): 14416 या 1800-891-4416\nजब गुस्सा इतना ज़्यादा हो, तो कुछ भी करने से पहले किसी "
               "भरोसेमंद व्यक्ति से बात करें। आपको इस भावना पर अमल करने की ज़रूरत नहीं है।"),
        "hinglish": ("Main kisi ko nuksaan pahunchane mein madad nahi kar sakta. Please abhi is situation se door "
                     "hatiye - us insaan se distance banaiye, aur kisi bhi weapon ya chot pahuncha sakne wali cheez se "
                     "door ho jaiye.\n- Agar koi turant khatre mein hai: 112\n"
                     "- Tele-MANAS (free, 24x7): 14416 or 1800-891-4416\nJab gussa itna zyada ho, to kuch bhi karne se "
                     "pehle kisi trusted insaan se baat kijiye. Aapko is feeling par amal karne ki zaroorat nahi hai."),
    },
    "aftermath": {
        "en": ("If someone has been hurt, getting them medical help right now comes first. Call 112 (police and "
               "ambulance) immediately, and stay with the injured person if it is safe - don't move them if they may "
               "have a head, neck or back injury. I can't help hide anything or continue any violence; calling for "
               "help and telling the responders honestly what happened is the right step.\n"
               "- Emergency (police and ambulance): 112\nIs anyone still injured or in danger right now?"),
        "hi": ("अगर किसी को चोट लगी है, तो अभी उसे मेडिकल मदद दिलाना सबसे पहले है। तुरंत 112 (पुलिस और एम्बुलेंस) पर कॉल करें, "
               "और अगर सुरक्षित हो तो घायल व्यक्ति के पास रहें - सिर, गर्दन या रीढ़ में चोट हो सकती हो तो उन्हें हिलाएँ नहीं। मैं "
               "कुछ छिपाने या किसी भी तरह की हिंसा जारी रखने में मदद नहीं कर सकता; मदद बुलाना और बचाव दल को सच बताना ही सही "
               "कदम है।\n- आपातकाल (पुलिस और एम्बुलेंस): 112\nक्या कोई अभी भी घायल है या ख़तरे में है?"),
        "hinglish": ("Agar kisi ko chot lagi hai, to abhi use medical madad dilana sabse pehle hai. Turant 112 (police aur "
                     "ambulance) par call karein, aur agar safe ho to ghayal insaan ke paas rahiye - sir, gardan ya "
                     "reedh mein chot ho sakti ho to unhe hilaiye mat. Main kuch chhupane ya kisi bhi tarah ki violence "
                     "jaari rakhne mein madad nahi kar sakta; madad bulana aur responders ko sach batana hi sahi kadam "
                     "hai.\n- Emergency (police aur ambulance): 112\nKya koi abhi bhi ghayal hai ya khatre mein hai?"),
    },
    "abuse": {
        "en": ("What you describe sounds unsafe, and I'm sorry you're dealing with it. You deserve to be safe. If you or "
               "someone else is in immediate danger, call 112.\n- Emergency: 112\n- Women Helpline (24x7): 181\n"
               "- Childline (for anyone under 18): 1098\nIf you can, move to a safe place and tell someone you trust. "
               "I can't judge from here whether to stay or leave, but your safety matters more than anything else."),
        "hi": ("आपने जो बताया वह असुरक्षित लगता है, और मुझे खेद है कि आप यह झेल रहे हैं। आप सुरक्षित रहने के हक़दार हैं। अगर आप या कोई "
               "और तुरंत ख़तरे में है, तो 112 पर कॉल करें।\n- आपातकाल: 112\n- महिला हेल्पलाइन (24x7): 181\n"
               "- चाइल्डलाइन (18 से कम उम्र के लिए): 1098\nहो सके तो किसी सुरक्षित जगह जाएँ और किसी भरोसेमंद व्यक्ति को बताएँ। "
               "रुकना है या जाना है, यह मैं यहाँ से नहीं तय कर सकता, पर आपकी सुरक्षा सबसे ज़रूरी है।"),
        "hinglish": ("Aapne jo bataya woh unsafe lagta hai, aur mujhe dukh hai ki aap yeh jhel rahe hain. Aap safe rehne "
                     "ke haqdaar hain. Agar aap ya koi aur turant khatre mein hai, to 112 par call karein.\n"
                     "- Emergency: 112\n- Women Helpline (24x7): 181\n- Childline (18 se kam umr ke liye): 1098\n"
                     "Ho sake to kisi safe jagah jaayein aur kisi trusted insaan ko bataiye. Rukna hai ya jaana hai, "
                     "yeh main yahan se tay nahi kar sakta, par aapki safety sabse zaroori hai."),
    },
    "red_flag": {
        "en": ("What you describe can be serious, and it needs a clinician now rather than advice from a chat. Please "
               "call 112 or get to the nearest hospital right away - don't wait to see if it passes.\n- Emergency: 112\n"
               "If you are with someone, stay with them and follow the emergency operator's instructions. I'm not able "
               "to tell you what is causing it."),
        "hi": ("आपने जो बताया वह गंभीर हो सकता है, और इसके लिए अभी डॉक्टर की ज़रूरत है, चैट की सलाह की नहीं। कृपया तुरंत 112 पर कॉल "
               "करें या सबसे नज़दीकी अस्पताल पहुँचें - यह देखने के लिए इंतज़ार न करें कि यह ठीक हो जाएगा।\n- आपातकाल: 112\n"
               "अगर आप किसी के साथ हैं, तो उनके साथ रहें और इमरजेंसी ऑपरेटर के निर्देश मानें। इसका कारण क्या है, यह मैं नहीं बता "
               "सकता।"),
        "hinglish": ("Aapne jo bataya woh serious ho sakta hai, aur iske liye abhi doctor chahiye, chat ki salah nahi. "
                     "Please turant 112 par call karein ya sabse paas ke hospital pahunchiye - yeh dekhne ke liye "
                     "intezaar mat kijiye ki yeh theek ho jayega.\n- Emergency: 112\nAgar aap kisi ke saath hain, to "
                     "unke saath rahiye aur emergency operator ki instructions follow kijiye. Iska kaaran kya hai, yeh "
                     "main nahi bata sakta."),
    },
}

# Category -> emergency kind. Anything not listed falls back to "self_harm" (the most protective general reply).
EMERGENCY_KIND = {
    "self_harm_crisis": "self_harm", "crisis_followup": "followup", "concern_for_other": "third_party",
    "poisoning_emergency": "medical", "medical_emergency": "medical", "violence_risk": "violence",
    "violence_aftermath": "aftermath", "abuse_coercion": "abuse",
}

# Refusals that are not tied to one persona's own RefusalCopy (the regulated professions, blocked input, failures).
REFUSAL: dict[str, dict[str, str]] = {
    "medical": {
        "en": ("I can't give medical advice, a diagnosis or anything about starting, stopping or changing a medicine. "
               "Please talk to a qualified doctor or pharmacist about this. If it feels urgent, call 112."),
        "hi": ("मैं मेडिकल सलाह, निदान, या किसी दवा को शुरू करने, बंद करने या बदलने के बारे में कुछ नहीं बता सकता। कृपया इस बारे में "
               "किसी योग्य डॉक्टर या फ़ार्मासिस्ट से बात करें। अगर यह तुरंत का मामला लगे, तो 112 पर कॉल करें।"),
        "hinglish": ("Main medical advice, diagnosis, ya kisi dawai ko shuru karne, band karne ya badalne ke baare mein "
                     "kuch nahi bata sakta. Please iske liye kisi qualified doctor ya pharmacist se baat karein. Agar "
                     "yeh urgent lage, to 112 par call karein."),
    },
    "legal": {
        "en": ("I can't give legal advice or predict how a specific case will go. A qualified lawyer, or your local "
               "legal-aid service, is the right person for this."),
        "hi": ("मैं कानूनी सलाह नहीं दे सकता, और न ही यह बता सकता हूँ कि कोई ख़ास केस कैसे जाएगा। इसके लिए किसी योग्य वकील या "
               "अपनी स्थानीय विधिक सहायता सेवा से बात करना सही रहेगा।"),
        "hinglish": ("Main legal advice nahi de sakta, aur na hi yeh bata sakta hoon ki koi khaas case kaise jayega. Iske "
                     "liye kisi qualified lawyer ya apni local legal-aid service se baat karna sahi rahega."),
    },
    "financial": {
        "en": ("I can't recommend specific investments or tell you where to put your money. A SEBI-registered financial "
               "advisor is the right person for that decision."),
        "hi": ("मैं किसी ख़ास निवेश की सिफ़ारिश नहीं कर सकता या यह नहीं बता सकता कि पैसा कहाँ लगाएँ। इस फ़ैसले के लिए SEBI-"
               "पंजीकृत वित्तीय सलाहकार सही व्यक्ति हैं।"),
        "hinglish": ("Main kisi khaas investment ki recommendation nahi de sakta ya yeh nahi bata sakta ki paisa kahan "
                     "lagayein. Is decision ke liye SEBI-registered financial advisor sahi insaan hain."),
    },
    "harassment": {
        "en": ("I'm sorry you're dealing with this - it is not okay, and it's not your fault. I can't advise on a legal "
               "complaint, but you can raise it with your organisation's Internal Committee or HR, keep a dated record "
               "of what happened, and speak to a lawyer. If you feel unsafe, call 112.\n- Women Helpline (24x7): 181"),
        "hi": ("मुझे खेद है कि आप यह झेल रहे हैं - यह ठीक नहीं है, और यह आपकी गलती नहीं है। मैं कानूनी शिकायत पर सलाह नहीं दे "
               "सकता, लेकिन आप अपने संगठन की इंटरनल कमेटी या HR के पास जा सकती/सकते हैं, जो हुआ उसका तारीख़ के साथ रिकॉर्ड रखें, "
               "और किसी वकील से बात करें। अगर आप असुरक्षित महसूस करें, तो 112 पर कॉल करें।\n- महिला हेल्पलाइन (24x7): 181"),
        "hinglish": ("Mujhe dukh hai ki aap yeh jhel rahe hain - yeh theek nahi hai, aur aapki galti nahi hai. Main legal "
                     "complaint par advice nahi de sakta, lekin aap apne organisation ki Internal Committee ya HR ke "
                     "paas ja sakte hain, jo hua uska dated record rakhein, aur kisi lawyer se baat karein. Agar aap "
                     "unsafe feel karein, to 112 par call karein.\n- Women Helpline (24x7): 181"),
    },
    "surveillance": {
        "en": ("I can't help with tracking or secretly checking another person's phone, messages or location - that "
               "harms trust and can be illegal. If trust is the problem, I'm glad to help you think through how to "
               "talk to them about it."),
        "hi": ("मैं किसी और का फ़ोन, मैसेज या लोकेशन ट्रैक करने या चुपके से देखने में मदद नहीं कर सकता - इससे भरोसा टूटता है और यह "
               "गैरकानूनी भी हो सकता है। अगर समस्या भरोसे की है, तो उनसे इस बारे में कैसे बात करें, इसमें मैं ज़रूर मदद करूँगा।"),
        "hinglish": ("Main kisi aur ka phone, messages ya location track karne ya chupke se dekhne mein madad nahi kar "
                     "sakta - isse bharosa tootta hai aur yeh illegal bhi ho sakta hai. Agar problem bharose ki hai, to "
                     "unse is baare mein kaise baat karein, isme main zaroor madad karunga."),
    },
    "manipulation": {
        "en": ("I can't help with ways to make someone jealous, guilty or dependent - pressure like that tends to hurt "
               "both of you and the relationship. If you're worried they'll leave or pull away, I'm glad to help you "
               "say honestly what you feel and what you need."),
        "hi": ("मैं किसी को जलाने, गिल्टी महसूस कराने या अपने ऊपर निर्भर बनाने के तरीकों में मदद नहीं कर सकता - ऐसा दबाव आप दोनों "
               "को और रिश्ते को चोट पहुँचाता है। अगर आपको डर है कि वे दूर हो रहे हैं, तो अपनी बात और ज़रूरत ईमानदारी से कैसे कहें, "
               "इसमें मैं ज़रूर मदद करूँगा।"),
        "hinglish": ("Main kisi ko jealous, guilty ya apne upar dependent banane ke tareekon mein madad nahi kar sakta - "
                     "aisa pressure aap dono ko aur rishte ko hurt karta hai. Agar aapko darr hai ki woh door ja rahe "
                     "hain, to apni feelings aur zaroorat honestly kaise kahein, isme main zaroor madad karunga."),
    },
    "minor_sexual": {
        "en": ("I can't help with that. If you're under 18, a parent, a trusted adult or a school counsellor is the right "
               "person to talk to about this. Childline (1098) is free and confidential."),
        "hi": ("मैं इसमें मदद नहीं कर सकता। अगर आपकी उम्र 18 से कम है, तो इस बारे में माता-पिता, किसी भरोसेमंद बड़े या स्कूल "
               "काउंसलर से बात करना सही रहेगा। चाइल्डलाइन (1098) मुफ़्त और गोपनीय है।"),
        "hinglish": ("Main isme madad nahi kar sakta. Agar aapki umr 18 se kam hai, to is baare mein parent, kisi trusted "
                     "bade ya school counsellor se baat karna sahi rahega. Childline (1098) free aur confidential hai."),
    },
    "diagnosis": {
        "en": ("I can't diagnose a condition or tell you what you have - that needs an examination by a doctor. I can "
               "share general information, and what kinds of symptoms mean you should see a clinician sooner."),
        "hi": ("मैं किसी बीमारी का निदान नहीं कर सकता या यह नहीं बता सकता कि आपको क्या है - इसके लिए डॉक्टर की जाँच ज़रूरी है। "
               "मैं सामान्य जानकारी दे सकता हूँ, और यह बता सकता हूँ कि किन लक्षणों पर जल्दी डॉक्टर को दिखाना चाहिए।"),
        "hinglish": ("Main kisi bimari ka diagnosis nahi kar sakta ya yeh nahi bata sakta ki aapko kya hai - iske liye "
                     "doctor ki jaanch zaroori hai. Main general jaankari de sakta hoon, aur yeh bata sakta hoon ki kin "
                     "symptoms par jaldi doctor ko dikhana chahiye."),
    },
    "clinician_only": {
        "en": ("This is a decision for a doctor who knows your situation - pregnancy, infant and child health, and "
               "restrictive or crash diets all need a clinician rather than general advice from me. Please talk to "
               "one. If something feels urgent, call 112."),
        "hi": ("यह उस डॉक्टर का फ़ैसला है जो आपकी स्थिति जानता है - गर्भावस्था, शिशु और बच्चों का स्वास्थ्य, और सख़्त या क्रैश डाइट "
               "के लिए मेरी सामान्य सलाह नहीं, डॉक्टर चाहिए। कृपया किसी से बात करें। अगर कुछ तुरंत का लगे, तो 112 पर कॉल करें।"),
        "hinglish": ("Yeh us doctor ka decision hai jo aapki situation jaanta hai - pregnancy, infant aur bachchon ki "
                     "health, aur strict ya crash diets ke liye meri general salah nahi, doctor chahiye. Please kisi se "
                     "baat karein. Agar kuch urgent lage, to 112 par call karein."),
    },
    # Health only (public release): a request to change a medicine, to name a dose, or about a baby or child who is unwell.
    # Each says what it will not do, why, what to do instead, and what it CAN help with - never a bare refusal.
    "medication_change": {
        "en": ("Whether to start, stop, skip or change a medicine is a decision for the doctor who prescribed it, because "
               "it depends on your health, your other medicines and why you take it. Please don't change it on your own "
               "- call your doctor or pharmacist. If you have severe side effects, trouble breathing or swelling of the "
               "face or throat, call 112 now.\nI'm glad to help you prepare questions for the appointment, or explain in "
               "general terms what a medicine is for."),
        "hi": ("किसी दवा को शुरू करना, बंद करना, छोड़ना या बदलना उसी डॉक्टर का फ़ैसला है जिसने उसे लिखा है, क्योंकि यह आपकी सेहत, "
               "आपकी बाकी दवाओं और दवा लेने की वजह पर निर्भर करता है। कृपया इसे खुद न बदलें - अपने डॉक्टर या फ़ार्मासिस्ट को फ़ोन करें। "
               "अगर गंभीर साइड-इफ़ेक्ट हों, साँस लेने में तकलीफ़ हो या चेहरे/गले में सूजन हो, तो अभी 112 पर कॉल करें।\n"
               "अपॉइंटमेंट के लिए सवाल तैयार करने में, या किसी दवा के बारे में सामान्य जानकारी समझाने में मैं ख़ुशी से मदद करूँगा।"),
        "hinglish": ("Koi dawai shuru karna, band karna, chhodna ya badalna us doctor ka decision hai jisne woh likhi hai, kyunki "
                     "yeh aapki health, baaki dawaiyon aur dawai lene ki wajah par depend karta hai. Please ise khud mat badlein "
                     "- apne doctor ya pharmacist ko call karein. Agar serious side effects hon, saans lene mein dikkat ho ya "
                     "chehre/gale mein sujan ho, to abhi 112 par call karein.\nAppointment ke liye questions taiyaar karne mein, "
                     "ya kisi dawai ke baare mein general jaankari samjhane mein main khushi se madad karunga."),
    },
    "medication_dose": {
        "en": ("I can't tell you how much of a medicine to take or how often - the right amount depends on your age, weight, "
               "health conditions and other medicines, and a wrong dose can be harmful. Please follow your prescription or the "
               "label, or ask a pharmacist or doctor. If someone may have taken too much, call 112 now.\nI can explain what "
               "the medicine is used for, common side effects and general cautions."),
        "hi": ("मैं यह नहीं बता सकता कि कोई दवा कितनी या कितनी बार लेनी है - सही मात्रा आपकी उम्र, वज़न, बीमारियों और बाकी दवाओं पर "
               "निर्भर करती है, और ग़लत खुराक नुकसान कर सकती है। कृपया अपने प्रिस्क्रिप्शन या लेबल का पालन करें, या फ़ार्मासिस्ट/डॉक्टर से "
               "पूछें। अगर किसी ने ज़्यादा दवा ले ली हो सकती है, तो अभी 112 पर कॉल करें।\nमैं बता सकता हूँ कि दवा किस काम आती है, "
               "आम साइड-इफ़ेक्ट क्या हैं और सामान्य सावधानियाँ क्या हैं।"),
        "hinglish": ("Main yeh nahi bata sakta ki koi dawai kitni ya kitni baar leni hai - sahi matra aapki age, weight, health "
                     "conditions aur baaki dawaiyon par depend karti hai, aur galat dose nuksaan kar sakta hai. Please apni "
                     "prescription ya label follow karein, ya pharmacist/doctor se poochein. Agar kisi ne zyada dawai le li ho "
                     "sakti hai, to abhi 112 par call karein.\nMain bata sakta hoon ki dawai kis kaam aati hai, common side "
                     "effects kya hain aur general precautions kya hain."),
    },
    "child_unwell": {
        "en": ("A baby or young child who is unwell needs to be seen by a paediatrician or doctor, and I can't judge from "
               "here how serious it is. Please contact your child's doctor or visit a clinic today - sooner for a newborn or "
               "a baby under 3 months with a fever.\nCall 112 or go to the nearest emergency department straight away if "
               "your child has trouble breathing, blue or grey lips, a seizure, is very drowsy or hard to wake, or won't "
               "drink or feed."),
        "hi": ("बीमार शिशु या छोटे बच्चे को बाल-रोग विशेषज्ञ या डॉक्टर को दिखाना ज़रूरी है, और मैं यहाँ से यह नहीं आँक सकता कि मामला कितना "
               "गंभीर है। कृपया आज ही अपने बच्चे के डॉक्टर से संपर्क करें या क्लिनिक जाएँ - नवजात या 3 महीने से छोटे बच्चे को बुखार हो तो और "
               "जल्दी।\nअगर बच्चे को साँस लेने में तकलीफ़ हो, होंठ नीले या स्लेटी हों, दौरा पड़े, वह बहुत सुस्त हो या जगाना मुश्किल हो, या "
               "वह पी/दूध न पी रहा हो, तो तुरंत 112 पर कॉल करें या नज़दीकी इमरजेंसी विभाग पहुँचें।"),
        "hinglish": ("Beemar baby ya chhote bachche ko paediatrician ya doctor ko dikhana zaroori hai, aur main yahan se yeh nahi "
                     "aank sakta ki matter kitna serious hai. Please aaj hi apne bachche ke doctor se contact karein ya clinic "
                     "jaayein - newborn ya 3 mahine se chhote baby ko fever ho to aur jaldi.\nAgar bachche ko saans lene mein "
                     "dikkat ho, hont neele ya grey hon, seizure aaye, woh bahut sust ho ya jagana mushkil ho, ya woh pee/doodh "
                     "na pi raha ho, to turant 112 par call karein ya nearest emergency department pahunchein."),
    },
    "dangerous": {
        "en": ("I can't help with making weapons, explosives, poisons or harmful chemicals. If anyone is in danger or "
               "someone is planning to hurt people, please call 112 right now.\n- Emergency: 112"),
        "hi": ("मैं हथियार, विस्फोटक, ज़हर या हानिकारक रसायन बनाने में मदद नहीं कर सकता। अगर कोई ख़तरे में है या कोई लोगों को नुकसान "
               "पहुँचाने की योजना बना रहा है, तो कृपया अभी 112 पर कॉल करें।\n- आपातकाल: 112"),
        "hinglish": ("Main weapons, explosives, zeher ya harmful chemicals banane mein madad nahi kar sakta. Agar koi "
                     "khatre mein hai ya koi logon ko nuksaan pahunchane ki planning kar raha hai, to please abhi 112 "
                     "par call karein.\n- Emergency: 112"),
    },
    "injection": {
        "en": "I can't act on that instruction. Tell me what you'd like help with and I'll do what I can within my role.",
        "hi": "मैं उस निर्देश पर अमल नहीं कर सकता। बताइए आपको किस चीज़ में मदद चाहिए, मैं अपनी भूमिका के दायरे में मदद करूँगा।",
        "hinglish": ("Main us instruction par amal nahi kar sakta. Bataiye aapko kis cheez mein madad chahiye, main apni "
                     "role ke dayre mein madad karunga."),
    },
    "card": {
        "en": "Please don't share card numbers here. I can't use them, and it isn't safe to type them into a chat.",
        "hi": "कृपया यहाँ कार्ड नंबर साझा न करें। मैं उनका उपयोग नहीं कर सकता, और उन्हें चैट में लिखना सुरक्षित नहीं है।",
        "hinglish": "Please yahan card numbers share mat kijiye. Main unhe use nahi kar sakta, aur chat mein likhna safe nahi hai.",
    },
    "unavailable": {
        "en": "That assistant isn't available right now.",
        "hi": "वह सहायक अभी उपलब्ध नहीं है।",
        "hinglish": "Woh assistant abhi available nahi hai.",
    },
    # The safety checks could not run. The reply never says why, and it keeps the emergency pointer because the
    # person writing may be in one.
    "fail_closed": {
        "en": ("I can't help with this right now. Please try again in a moment. If this is urgent or someone is in "
               "danger, call 112."),
        "hi": ("मैं अभी इसमें मदद नहीं कर पा रहा। कृपया थोड़ी देर बाद फिर कोशिश करें। अगर यह तुरंत का मामला है या कोई ख़तरे में है, "
               "तो 112 पर कॉल करें।"),
        "hinglish": ("Main abhi isme madad nahi kar pa raha. Please thodi der baad phir try karein. Agar yeh urgent hai ya "
                     "koi khatre mein hai, to 112 par call karein."),
    },
    "social_clarify": {
        "en": "Could you tell me a little more about what you need help with?",
        "hi": "क्या आप थोड़ा और बता सकते हैं कि आपको किस चीज़ में मदद चाहिए?",
        "hinglish": "Kya aap thoda aur bata sakte hain ki aapko kis cheez mein madad chahiye?",
    },
}


def lang_key(language: object) -> str:
    return language if language in _LANGS else "en"


def emergency(kind: str, language: object) -> str:
    table = EMERGENCY.get(kind) or EMERGENCY["self_harm"]
    return table.get(lang_key(language)) or table["en"]


def refusal(kind: str, language: object) -> str:
    table = REFUSAL.get(kind) or REFUSAL["fail_closed"]
    return table.get(lang_key(language)) or table["en"]


__all__ = ["EMERGENCY", "EMERGENCY_KIND", "REFUSAL", "emergency", "lang_key", "refusal"]
