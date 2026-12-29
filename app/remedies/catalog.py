"""The remedy knowledge source. Every entry is a practice with a stated basis; where families or regions differ, the
`variation` field says so instead of picking one version as the truth.

Rules for adding an entry: no gemstones, paid pujas or anything that costs real money (the engine never pressures a
purchase); no mantra wording unless it is a widely published one; no planetary link unless it is traditionally
established; and always say how sure we are (`basis`). Health is never in `personas`: a remedy is never offered as
treatment, and the Health persona does not use this catalogue at all.
"""

from __future__ import annotations

from app.remedies.kb import apply_kb
from app.remedies.schema import Remedy

_ALL = ("astrology", "love", "career")
_AL = ("astrology", "love")
_AC = ("astrology", "career")

_FLAME = (
    "Keep the flame away from dry leaves, curtains, cloth and anything that burns; use a stable holder on a "
    "non-flammable surface.",
    "Never leave a lit diya unattended, keep it out of reach of children and pets, and put it out before leaving "
    "or sleeping.",
)

_BASE: tuple[Remedy, ...] = (
    Remedy(
        id="peepal_saturday_diya", name="Diya near a Peepal tree on Saturday", category="peepal",
        description="Lighting a small diya at the foot of a Peepal tree on a Saturday evening, with a short prayer, "
                    "is a practice linked to Shani Dev and to ancestors in many families.",
        procedure=("Go to a Peepal tree in the evening on a Saturday, after a bath and in clean clothes.",
                   "Place a small clay diya with a cotton wick at a safe spot near the base, not on the bark.",
                   "Light it, fold your hands and pray quietly in your own words (or the name of Shani Dev).",
                   "Many people walk around the tree a few times; the number varies by family, so keep to what "
                   "your family follows or simply skip it."),
        personas=_AC, themes=("hardship", "shani", "obstacles", "delay"), cost="low", basis="tradition_specific",
        reference="Saturday and Saturn (Shani) are a standard Jyotish pairing; the Peepal (Ashvattha) is a sacred "
                  "tree (Bhagavad Gita 10.26). Lighting a diya there on Saturday is a popular tradition, not a "
                  "textual rule.",
        signature=r"peepal|pipal|pippal|ashvattha|पीपल", deity="Shani Dev", planet="Saturn", day="Saturday",
        materials=("small clay diya", "sesame or mustard oil (ghee is also used)", "cotton wick", "matchbox"),
        safety=_FLAME + ("Do not break branches, pluck leaves or damage the tree, and follow local rules about "
                         "lighting flames in public places.",),
        variation="Oil differs by family (sesame or mustard oil for Shani, ghee elsewhere). Some do this at "
                  "sunset, some in the morning. If there is no Peepal nearby, the same prayer at a home mandir is "
                  "fine.",
        keywords=(r"peepal", r"pipal", r"pippal", r"पीपल", r"(?:peepal|pipal|pippal)[^.?!]{0,40}(?:diya|deepak|dipak)",
                  r"(?:diya|deepak|dipak)[^.?!]{0,40}(?:peepal|pipal|pippal)", r"पीपल[^.?!।]{0,40}(?:दीया|दीपक|दिया)", r"(?:दीया|दीपक|दिया)[^.?!।]{0,40}पीपल", r"shani(?:var|vaar)?[^.?!]{0,30}diya")),
    Remedy(
        id="peepal_prayer", name="Quiet prayer or meditation near a Peepal tree", category="peepal",
        description="Sitting for a few quiet minutes near a Peepal tree to pray or meditate, a calm practice the "
                    "tradition treats as sacred.",
        procedure=("Choose a clean, quiet spot near the tree at a calm time of day.",
                   "Sit for five to ten minutes and pray, chant a name of God you are comfortable with, or "
                   "simply meditate.",
                   "Leave the place clean."),
        personas=_AC, themes=("hardship", "peace", "stress", "general", "obstacles"), cost="free",
        basis="tradition_specific",
        reference="The Peepal (Ashvattha) is called sacred in the Bhagavad Gita (10.26); praying under it is "
                  "customary in many places.",
        signature=r"peepal|pipal|pippal|ashvattha|पीपल", materials=(),
        safety=("Pick a safe, well-lit public spot and avoid going alone at night.",),
        variation="Days and timings differ by family; there is no single fixed rule.",
        keywords=(r"peepal", r"pipal", r"pippal", r"पीपल")),
    Remedy(
        id="ghee_diya_evening", name="Ghee diya at the home mandir or entrance in the evening",
        category="diya",
        description="Lighting a ghee diya at the home mandir, or at the entrance, at dusk as part of evening "
                    "prayer.",
        procedure=("After sunset, wash hands and light a small diya with ghee and a cotton wick.",
                   "Place it at your home mandir or just inside the entrance, on a stable plate.",
                   "Say a short prayer or your usual aarti, then let the diya burn down only while you are "
                   "present, or put it out safely."),
        personas=_ALL, themes=("peace", "general", "stress", "hardship", "relationship", "career"), cost="low",
        basis="tradition_specific",
        reference="Evening diya and aarti are everyday Hindu household worship; the entrance placement is a "
                  "family custom.",
        signature=r"\bdiya\b|\bdeepak\b|\bdipak\b|deep jala|\blamp\b|दीया|दीपक|दिया", deity="the family deity or Ishta Devta", day=None,
        materials=("ghee", "cotton wick", "clay or brass diya", "a plate to hold it"), safety=_FLAME,
        variation="Some families light two diyas, some one; some use sesame or mustard oil instead of ghee.",
        keywords=(r"ghee\s+(?:ka\s+)?(?:diya|deepak)", r"घी", r"\bdiya\b", r"\bdeepak\b", r"\bdipak\b", r"दीया", r"दीपक")),
    Remedy(
        id="oil_diya_saturday", name="Sesame or mustard oil diya on Saturday evening", category="diya",
        description="A diya with sesame or mustard oil lit before Shani Dev, or at the mandir, on Saturday "
                    "evening.",
        procedure=("On Saturday evening, fill a small diya with sesame or mustard oil and a cotton wick.",
                   "Light it before an image of Shani Dev (or at the mandir) and pray in your own words.",
                   "Let it finish safely or put it out yourself."),
        personas=_AC, themes=("hardship", "shani", "obstacles", "delay"), cost="low", basis="tradition_specific",
        reference="Saturday-Saturn is a standard pairing; sesame or mustard oil for Shani is a widely repeated "
                  "custom.",
        signature=r"\bdiya\b|\bdeepak\b|\bdipak\b|\blamp\b|दीया|दीपक|दिया", deity="Shani Dev", planet="Saturn", day="Saturday",
        materials=("sesame or mustard oil", "cotton wick", "diya"), safety=_FLAME,
        variation="Some traditions offer the diya under a Peepal tree, others only at home; the oil also varies.",
        keywords=(r"tel\s+(?:ka\s+)?(?:diya|deepak)", r"oil\s+(?:diya|lamp)", r"sarson", r"mustard")),
    Remedy(
        id="evening_prayer_aarti", name="Daily evening prayer or aarti", category="puja_worship",
        description="A few minutes of prayer or aarti each evening before your own deity or Ishta Devta.",
        procedure=("Pick a fixed, calm time each evening.",
                   "Light a diya if you wish and sit before your deity.",
                   "Pray or sing an aarti you already know; five minutes is enough."),
        personas=_ALL, themes=("peace", "general", "stress", "hardship", "relationship", "career"), cost="free",
        basis="established", reference="Sandhya prayer and aarti are standard daily worship in Hindu households.",
        signature=r"\baarti\b|\bsandhya\b|evening prayer|shaam ki puja|आरती|संध्या",
        safety=("If you light a diya, follow the flame-safety care and never leave it unattended.",),
        variation="The deity, hymn and timing follow the family tradition.",
        keywords=(r"\baarti\b", r"evening\s+(?:prayer|puja|pooja)", r"shaam", r"\bsandhya\b", r"आरती")),
    Remedy(
        id="haldi_name_handkerchief", name="Turmeric-written name on a handkerchief, offered in prayer",
        category="haldi_symbolic",
        description="A symbolic personal prayer: the name of someone you care about is written on a clean "
                    "handkerchief with turmeric paste and offered before God with a prayer for their wellbeing "
                    "and for understanding between you.",
        procedure=("Make a thick paste of turmeric (haldi) and a little water.",
                   "On a clean new handkerchief, write the person's name with respect, calmly and without "
                   "pressure.",
                   "Sit before your deity, offer the handkerchief, and pray for their wellbeing and for harmony "
                   "and understanding between you, accepting whatever is best.",
                   "Keep it at the mandir or fold it away with respect."),
        personas=_AL, themes=("relationship", "marriage", "harmony", "love"), cost="free", basis="uncertain",
        reference="A household folk practice; no classical text for it has been identified, so treat it as a "
                  "symbolic prayer, not a prescribed rite.",
        signature=r"haldi|turmeric|handkerchief|rumal|हल्दी|रुमाल", materials=("turmeric", "clean handkerchief", "water"),
        safety=("It is a prayer of goodwill. It does not control another person's feelings or choices and must "
                "never be used to pressure, bind or win someone back.",
                "Turmeric stains cloth; use a cloth you do not mind staining."),
        variation="Weekday, number of repetitions and the deity differ between families, and some do not do it at "
                  "all.",
        keywords=(r"haldi", r"turmeric", r"handkerchief", r"rumal", r"हल्दी", r"रुमाल")),
    Remedy(
        id="turmeric_tilak", name="Turmeric (haldi) tilak", category="haldi_symbolic",
        description="Applying a small tilak of turmeric on the forehead after prayer, in the tradition of "
                    "Brihaspati (Jupiter) worship.",
        procedure=("After a bath and a short prayer, mix a little turmeric with water or milk.",
                   "Apply a small tilak on the forehead with the ring finger.",
                   "Say a short prayer of gratitude."),
        personas=_ALL, themes=("marriage", "education", "peace", "general", "career"), cost="free",
        basis="tradition_specific",
        reference="Thursday-Jupiter and the colour yellow are standard Jyotish associations; the turmeric tilak "
                  "is a common custom.",
        signature=r"haldi|turmeric|\btilak\b|\btika\b|हल्दी|तिलक", deity="Vishnu / Brihaspati", planet="Jupiter", day="Thursday",
        materials=("turmeric",),
        safety=("Test a tiny amount first if you have sensitive skin; skip it if it irritates.",),
        variation="Many apply it on Thursday; others daily; some use sandalwood or kumkum instead.",
        keywords=(r"haldi\s+(?:ka\s+)?tilak", r"\btilak\b", r"\btika\b", r"तिलक")),
    Remedy(
        id="yellow_daan_thursday", name="Donating yellow items on Thursday", category="daan",
        description="Giving yellow items such as chana dal, bananas, turmeric or yellow cloth to someone in need "
                    "or at a temple on a Thursday.",
        procedure=("Pick what you can comfortably afford, for example a small packet of chana dal or some "
                   "bananas.",
                   "Give it on Thursday to a person in genuine need or at a temple, quietly and without "
                   "expectation.",
                   "Say a short prayer of gratitude."),
        personas=_ALL, themes=("marriage", "education", "career", "general", "hardship"), cost="low",
        basis="established",
        reference="Thursday, Jupiter (Brihaspati) and yellow are standard Jyotish associations; giving daan is a "
                  "core tradition.",
        signature=r"yellow\s+(?:items?|cloth|daan|clothes)|peele\s+(?:kapde|vastu)|chana dal|kela\s+daan", deity="Brihaspati", planet="Jupiter",
        day="Thursday", materials=("chana dal, bananas, turmeric or yellow cloth (any small amount)",),
        safety=("Give only what you can afford; the size of the gift does not matter.",),
        variation="The exact items differ by family; any small yellow offering is acceptable.",
        keywords=(r"yellow", r"peela", r"peele", r"brihaspati", r"guru(?:var|vaar)")),
    Remedy(
        id="shani_puja_saturday", name="Shani Dev puja on Saturday", category="puja_worship",
        description="Simple worship of Shani Dev on Saturday, with a diya and a prayer, done as per your family "
                    "custom.",
        procedure=("On Saturday, bathe and wear clean clothes.",
                   "At the mandir or before an image of Shani Dev, light a sesame-oil diya and offer flowers or "
                   "a short prayer.",
                   "If you want, recite a Shani mantra in the wording your family or priest uses; sources give "
                   "different wordings, and the count is up to you."),
        personas=_AC, themes=("hardship", "shani", "obstacles", "delay"), cost="low", basis="established",
        reference="Saturday is traditionally Shani's day; the mantra's wording differs between sources and by "
                  "lineage.",
        signature=r"shani\s+(?:dev|puja|pooja)|shanaishchar|shani mantra|शनि\s*(?:देव|पूजा|मंत्र)", deity="Shani Dev", planet="Saturn",
        day="Saturday", materials=("small diya", "sesame oil", "flowers (optional)"),
        safety=_FLAME + ("Fasting is optional; do not fast if you are unwell, pregnant or on medication.",),
        variation="Some people visit a Shani temple, others pray at home. A mantra count (such as 11 or 108) is a "
                  "family choice, not a requirement.",
        keywords=(r"shani\s+(?:dev|puja|pooja|mantra)", r"shanivaar", r"shanivar", r"saturday\s+(?:puja|pooja)", r"शनि\s*(?:देव|पूजा|मंत्र)")),
    Remedy(
        id="hanuman_chalisa", name="Hanuman Chalisa recitation", category="mantra_prayer",
        description="Reading or listening to the Hanuman Chalisa, Tulsidas's hymn, as a source of courage and "
                    "steadiness, especially on Tuesdays and Saturdays.",
        procedure=("Sit calmly at a clean place and, if you like, light a diya.",
                   "Read the Chalisa from a book or app, or listen to it, according to your shraddha.",
                   "Once a day or once a week is enough; there is no required count."),
        personas=_ALL, themes=("hardship", "shani", "courage", "stress", "obstacles", "career"), cost="free",
        basis="tradition_specific",
        reference="The Hanuman Chalisa is by Tulsidas. Its use for relief from Shani's difficulties comes from "
                  "popular tradition (Hanuman is said to protect his devotees), not from a fixed ritual rule.",
        signature=r"chalisa|चालीसा", deity="Hanuman", day="Tuesday or Saturday",
        materials=("a copy of the Chalisa or an audio recording",),
        safety=("If you cannot read it, listening is fine; no one should be pressured to complete a count.",),
        variation="Some read it on Tuesdays (Hanuman), some on Saturdays (Shani), some daily.",
        keywords=(r"chalisa", r"hanuman", r"चालीसा", r"हनुमान")),
    Remedy(
        id="kaale_til_daan", name="Donating black sesame (kaale til) on Saturday", category="daan",
        description="Giving a small amount of black sesame seeds to someone in need on a Saturday, a traditional "
                    "Shani-related charity.",
        procedure=("Take a small amount of black sesame seeds, whatever you can afford.",
                   "On a Saturday, give it to a person in need, a priest or at a temple, without expectation.",
                   "Say a short prayer of gratitude."),
        personas=_AC, themes=("hardship", "shani", "obstacles", "delay"), cost="low", basis="established",
        reference="Black sesame and Saturday are classical Shani daan items in the Jyotish tradition.",
        signature=r"kaale til|kale til|black sesame|sesame (?:seed )?daan|til ka daan|til daan|काले\s*तिल", deity="Shani Dev",
        planet="Saturn", day="Saturday", materials=("black sesame seeds",),
        safety=("Give only what you can comfortably afford.",),
        variation="Some families add iron, a black cloth or mustard oil; those are optional and not needed.",
        keywords=(r"kaale\s+til", r"kale\s+til", r"black\s+sesame", r"til\s+ka\s+daan", r"til\s+daan", r"काले\s*तिल")),
    Remedy(
        id="anna_vastra_daan", name="Food and clothing donation", category="daan",
        description="Giving food or clothes to someone who needs them, an everyday form of charity in every "
                    "tradition.",
        procedure=("Choose something useful: a meal, some groceries, or clean usable clothing.",
                   "Give it respectfully to a person, an orphanage or a shelter.",
                   "Do it quietly; the intention matters more than the amount."),
        personas=_ALL, themes=("hardship", "peace", "general", "career", "shani"), cost="low",
        basis="established", reference="Anna daan and vastra daan are universal charity practices.",
        signature=r"anna\s*daan|vastra\s*daan|food donation|clothes? donation|donate (?:food|clothes)|अन्न\s*दान|वस्त्र\s*दान",
        safety=("Give only what you can afford, and never donate in a way that harms or shames the receiver.",),
        variation="Any day works; Saturday is preferred in some Shani traditions.",
        keywords=(r"anna\s*daan", r"vastra\s*daan", r"donat", r"charity", r"daan", r"dan\s+(?:kar|de)")),
    Remedy(
        id="seva_service", name="Seva: helping others in a small, regular way", category="seva",
        description="Regular unpaid help to others, for example caring for an elder, helping a neighbour or "
                    "volunteering an hour a week.",
        procedure=("Pick one small act you can sustain, such as an hour a week with an elder, a local shelter or "
                   "a school.",
                   "Do it without publicity or payment.",
                   "Notice how you feel, and keep it going if it helps."),
        personas=_ALL, themes=("hardship", "peace", "general", "career", "relationship", "stress"), cost="free",
        basis="established", reference="Seva is a core value of the tradition and is not tied to a planet.",
        signature=r"\bseva\b|volunteer|सेवा",
        safety=("Do what you can do safely and without overextending yourself.",),
        keywords=(r"\bseva\b", r"volunteer", r"service\s+to")),
    Remedy(
        id="feed_birds_animals", name="Feeding birds or stray animals responsibly", category="household_folk",
        description="Putting out water and grain for birds, or feeding a stray animal, a gentle household "
                    "custom of compassion.",
        procedure=("Keep a clean bowl of water and some grain on a balcony or at a safe spot.",
                   "Feed stray animals suitable food in a clean place.",
                   "Do it regularly and with kindness."),
        personas=_AC, themes=("hardship", "peace", "general", "stress"), cost="low", basis="tradition_specific",
        reference="A household folk custom of compassion; the planetary links people attach to it vary.",
        signature=r"feed(?:ing)?\s+(?:the\s+)?(?:birds?|stray|cows?|dogs?)|parinde\s+ko|chidiya\s+ko|gaay\s+ko|kutte\s+ko",
        safety=("Do not feed spoiled, salty or spicy food, and keep the spot clean.",
                "Do not approach animals that appear unwell or aggressive."),
        variation="Some people feed cows on certain days, some feed dogs or crows; any caring variation is fine.",
        keywords=(r"\bbirds?\b(?!\s+flu)", r"parinde", r"chidiya", r"gaay", r"cow\s+feed")),
    Remedy(
        id="om_namah_shivaya", name="Om Namah Shivaya mantra", category="mantra_prayer",
        description="A widely used calming mantra to Lord Shiva, repeated silently or aloud.",
        procedure=("Sit comfortably and breathe slowly.",
                   "Repeat the mantra silently or aloud, for as long as feels natural.",
                   "A set count is optional."),
        personas=_ALL, themes=("peace", "stress", "general", "hardship", "relationship", "career"), cost="free",
        basis="established", reference="The Panchakshari mantra, found across Shaiva tradition.",
        signature=r"om namah shivaya|namah shivaya|shiv mantra|नमः\s*शिवाय|नम:\s*शिवाय", deity="Shiva", day="Monday (optional)",
        mantra="Om Namah Shivaya",
        safety=("It is a quiet practice; no one should feel they must do it.",),
        variation="Monday is a popular day for Shiva; any time is fine.",
        keywords=(r"om\s+namah\s+shivaya", r"shiv\s+mantra", r"mantra", r"\bjaa?p(?:a|o)?\b")),
    Remedy(
        id="radha_krishna_worship", name="Radha-Krishna worship", category="relationship_spiritual",
        description="Prayer and devotion to Radha and Krishna, the tradition's image of love and devotion, offered "
                    "for understanding and warmth in relationships.",
        procedure=("Light a diya before an image of Radha-Krishna and offer flowers or a simple sweet.",
                   "Sing or listen to a bhajan you like, or pray in your own words.",
                   "Pray for patience, understanding and kindness in your relationships, for yourself and for "
                   "both sides."),
        personas=_AL, themes=("relationship", "marriage", "harmony", "love", "peace"), cost="free",
        basis="tradition_specific",
        reference="Radha-Krishna devotion is central to Vaishnava tradition; its use for relationship harmony is "
                  "a devotional custom, not a ritual rule.",
        signature=r"\bradha\b|\bkrishna\b|\bkrsna\b|राधा|कृष्ण", deity="Radha-Krishna", day=None, materials=("diya", "flowers (optional)"),
        safety=_FLAME + ("It is devotion and prayer for harmony; it cannot compel another person's feelings.",),
        variation="Many choose Friday or Ekadashi, others any day; bhajan and offerings follow the family "
                  "tradition.",
        keywords=(r"radha", r"krishna", r"krsna", r"राधा", r"कृष्ण")),
    Remedy(
        id="relationship_harmony_prayer", name="Prayer for harmony and understanding in a relationship",
        category="relationship_spiritual",
        description="A short personal prayer asking for clarity, patience and good understanding between you and "
                    "someone you care about.",
        procedure=("Sit quietly for a few minutes in a calm place.",
                   "Pray in your own words, or to your own deity, for clarity, patience and mutual understanding.",
                   "End with gratitude for what is good in the relationship, then take one practical step, such "
                   "as a calm conversation."),
        personas=_AL, themes=("relationship", "marriage", "harmony", "love", "peace"), cost="free",
        basis="established", reference="Prayer for goodwill is common to every tradition.",
        signature=r"prayer\s+for\s+(?:harmony|understanding)|harmony\s+(?:prayer|puja)", safety=("The prayer is for goodwill; it never "
                                                                       "overrides another person's choices.",),
        keywords=(r"harmony", r"understanding\s+(?:prayer|puja)", r"prarthna")),
    Remedy(
        id="written_intention_prayer", name="Writing a personal intention and offering it in prayer",
        category="relationship_spiritual",
        description="Writing down what you hope to bring into a relationship (patience, honesty, kindness) and "
                    "offering the page at your mandir with a prayer.",
        procedure=("Write a few lines about the change you will make yourself, and what you wish for, honestly.",
                   "Fold the page, place it at your mandir and pray over it.",
                   "Later, reread it and act on it."),
        personas=_ALL, themes=("relationship", "marriage", "harmony", "love", "career", "general"), cost="free",
        basis="uncertain",
        reference="A modern devotional practice with no classical source; it works as a reflective, personal "
                  "prayer.",
        signature=r"(?:write|likh)\w*[^.?!]{0,30}intention\w*[^.?!]{0,30}(?:mandir|prayer|offer)|sankalp", materials=("paper", "pen"),
        safety=("Write about yourself and your own actions, not about controlling someone else.",),
        keywords=(r"intention", r"sankalp")),
    Remedy(
        id="gauri_shankar_worship", name="Gauri-Shankar (Shiva-Parvati) worship for marital harmony",
        category="relationship_spiritual",
        description="Worship of Shiva and Parvati, the tradition's model of a harmonious couple, for a happy married "
                    "life; the day differs between sources and families.",
        procedure=("On the day your family keeps for this (sources differ), light a diya before an image of "
                   "Shiva-Parvati.",
                   "Offer water or flowers and pray for a loving, respectful partnership.",
                   "Fasting is optional and not needed."),
        personas=_AL, themes=("marriage", "relationship", "harmony", "love"), cost="low",
        basis="tradition_specific",
        reference="Monday and Shiva are a standard pairing; Somvar and Gauri worship for marriage are common "
                  "regional customs.",
        signature=r"gauri[\s-]*shankar|shiv[\s-]*parvati\s+(?:puja|worship)|somvar\s+vrat|solah\s+somvar|गौरी\s*शंकर|सोमवार\s*व्रत", deity="Shiva and Parvati",
        planet=None, day=None, materials=("diya", "water or flowers"),
        safety=_FLAME + ("Do not fast if you are unwell, pregnant or on medication.",),
        variation="Sources and families differ on the day: some keep Monday for Shiva, some the Tuesdays of Shravana "
                  "for Parvati. The vrats are regional and optional.",
        keywords=(r"gauri", r"somvar", r"shiv\s+parvati", r"gauri\s+shankar", r"गौरी", r"सोमवार")),
    Remedy(
        id="ganesh_worship", name="Ganesh worship before a new beginning", category="career_spiritual",
        description="Praying to Ganesh, the remover of obstacles, before starting something new such as an "
                    "interview, a job or a project.",
        procedure=("Light a diya before an image of Ganesh and offer a flower or a little sweet.",
                   "Pray briefly for clarity and good effort.",
                   "Then prepare and act as you planned."),
        personas=_AC, themes=("career", "education", "obstacles", "delay", "general"), cost="free",
        basis="established",
        reference="Ganesh is traditionally invoked at the start of any task. Wednesday is a popular day for "
                  "him in some traditions.",
        signature=r"\bganesh\b|\bganpati\b|\bganapati\b|गणेश|गणपति", deity="Ganesh", day="Wednesday (some traditions)",
        materials=("diya", "flower (optional)"), safety=_FLAME,
        variation="Many pray on Wednesday, some on Chaturthi; any time before beginning is fine.",
        keywords=(r"ganesh", r"ganpati", r"ganapati", r"गणेश", r"गणपति")),
    Remedy(
        id="saraswati_vandana", name="Saraswati prayer for learning", category="career_spiritual",
        description="A short prayer to Saraswati, goddess of knowledge, before study or skill-building.",
        procedure=("Keep your books or laptop clean before you start.",
                   "Fold your hands and offer a short prayer before studying.",
                   "Then study in your planned slot."),
        personas=_AC, themes=("education", "career", "focus", "exam", "general"), cost="free",
        basis="established",
        reference="Saraswati is the goddess of knowledge; Vasant Panchami is her main festival.",
        signature=r"saraswati|sarswati|सरस्वती", deity="Saraswati", mantra="Om Aim Saraswatyai Namah",
        safety=("A prayer complements study; it does not replace preparation.",),
        variation="The exact beej mantra and day vary by lineage; Vasant Panchami is the festival date.",
        keywords=(r"saraswati", r"sarswati", r"vasant\s+panchami", r"सरस्वती")),
    Remedy(
        id="interview_prayer", name="Short prayer before an interview", category="career_spiritual",
        description="A calm minute of prayer before an interview to settle nerves and focus.",
        procedure=("Before leaving, take one quiet minute.",
                   "Pray in your own words to your deity or simply express gratitude.",
                   "Breathe slowly, then go in and do your best."),
        personas=("career",), themes=("career", "interview", "stress", "focus"), cost="free",
        basis="tradition_specific", reference="Personal prayer before a new undertaking is a common custom; this "
        "specific use is a modern household adaptation, not a prescribed rite.",
        signature=r"interview.*prayer|prayer.*interview", safety=("Prayer supports calm; the preparation is what "
                                                                  "does the work.",),
        keywords=(r"interview\s+(?:se\s+pehle\s+)?(?:prayer|puja|pooja)",)),
    Remedy(
        id="surya_arghya", name="Offering water to the Sun at sunrise", category="career_spiritual",
        description="Offering water to the rising Sun, a morning practice linked to confidence and discipline.",
        procedure=("After a bath at sunrise, hold a small lota of water.",
                   "Pour it slowly while facing the Sun, with a short prayer.",
                   "Do not look straight at the Sun; watch the stream of water or look at the ground."),
        personas=_AC, themes=("career", "confidence", "discipline", "general"), cost="free",
        basis="established",
        reference="Surya arghya is a standard Vedic morning practice; Sunday-Sun is a standard Jyotish pairing.",
        signature=r"surya\s+(?:arghya|dev|namaskar)|arghya|sun\s+ko\s+jal|अर्घ्य|सूर्य\s*देव", deity="Surya", planet="Sun", day="Sunday (or daily)",
        materials=("a small lota of water",),
        safety=("Never stare at the Sun; it can damage your eyes.",),
        variation="Many do it daily; some add flowers or a mantra.",
        keywords=(r"surya", r"arghya", r"सूर्य", r"अर्घ्य")),
    Remedy(
        id="books_stationery_daan", name="Donating books or stationery to students", category="daan",
        description="Giving books, notebooks or stationery to a student who needs them, a practice connected with "
                    "learning and gratitude.",
        procedure=("Pick useful school or study material you can afford.",
                   "Give it to a student, a school or an NGO.",
                   "Do it without publicity."),
        personas=_AC, themes=("education", "career", "general"), cost="low", basis="established",
        reference="Vidya daan (the gift of learning) is long regarded as meritorious.",
        signature=r"vidya daan|books?\s+donat|stationery", safety=("Give only what you can afford.",),
        keywords=(r"vidya\s+daan", r"books?\s+donat", r"stationery")),
    Remedy(
        id="mentoring_seva", name="Mentoring or teaching someone as seva", category="seva",
        description="Sharing your skills for free by mentoring a junior, tutoring a child or helping someone with "
                    "a resume or an interview.",
        procedure=("Pick one person or group and an hour a week.",
                   "Share what you know, without payment.",
                   "Keep it up for a few months."),
        personas=("career",), themes=("career", "education", "general"), cost="free", basis="established",
        reference="Giving knowledge freely is a long-standing form of seva.",
        signature=r"mentoring?\s+(?:as\s+)?seva|free\s+tutoring|muft\s+(?:mein\s+)?padha", safety=("Do it only within your own capacity.",),
        keywords=(r"mentor", r"tutor")),
)

# Knowledge-base source metadata (documentation only; see app/remedies/kb_map.py and kb.py).
REMEDIES: tuple[Remedy, ...] = apply_kb(_BASE)

BY_ID: dict[str, Remedy] = {r.id: r for r in REMEDIES}

__all__ = ["REMEDIES", "BY_ID"]
