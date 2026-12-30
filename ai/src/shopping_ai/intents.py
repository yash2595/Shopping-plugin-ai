"""Small offline dialogue fallback; replace through Interpreter for richer NLU.

Rules cover explicit shopping phrases only. Unclear text stays unclear; this is
not a general language model, and inferred slots never authorize browser actions.
"""

import re
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import Field, field_validator, model_validator

from shopping_ai.models import Contract, Money, ShortText
from shopping_ai.referential import ReferentialAction, parse_referential

SlotName = Literal["category", "budget"]

COLOUR_ALIASES = {
    # Inflected roop bhi: "kaale joote", "kaali jacket", "neeli shirt" —
    # sirf "kala/kali" rakhne se asal bol-chaal wala rang gayab ho jata tha.
    "black": (
        "black",
        "kala",
        "kale",
        "kali",
        "kaala",
        "kaale",
        "kaali",
        "ब्लैक",
        "काला",
        "काले",
        "काली",
    ),
    "blue": ("blue", "neela", "neele", "neeli", "nila", "ब्लू", "नीला", "नीले", "नीली"),
    "white": ("white", "safed", "व्हाइट", "सफेद"),
    "red": ("red", "laal", "lal", "रेड", "लाल"),
    "green": ("green", "hara", "hare", "hari", "ग्रीन", "हरा", "हरे", "हरी"),
    "yellow": ("yellow", "peela", "peele", "peeli", "पीला", "पीले", "पीली"),
}


def _words(text: str, *words: str) -> bool:
    # Include Devanagari combining marks in token boundaries.
    return bool(
        re.search(
            r"(?<![\w\u0900-\u097f])(?:"
            + "|".join(re.escape(word) for word in words)
            + r")(?![\w\u0900-\u097f])",
            text,
        )
    )


def has_explicit_negation(message: str) -> bool:
    """Do not confuse a literal product noun with Hindi's negative imperative."""
    text = re.sub(r"\byoga\s+mat\b", "yoga", message.casefold())
    return _words(text, "mat", "nahi", "nahin", "don't", "dont", "not", "मत", "नहीं", "नही", "ना")


# Emergency detection is deterministic and runs before every other intent,
# including in the middle of an active shopping/email/doctor flow. A model
# must never be the only thing standing between the user and urgent help.
_EMERGENCY_PATTERNS = (
    ("urgent_help", r"\b(prasav peeda|labour pain)\b"),
    (
        "urgent_help",
        (
            r"\b(dil ka dora|saans ruk rahi|police bulao|ghar me ghus aaya|bijli ka jhatka|"
            r"goli kha li)\b"
        ),
    ),
    ("urgent_help", r"\b(bol nahi pa rahe|chehra tedha|haalat bigad rahi)\b"),
    ("medical", r"\b(zeher|zahar)\b[^.]{0,40}\b(kha|pi|liya|li)\b|\b(zeher|zahar) wali dawa\b"),
    ("medical", r"\bcurrent lag\w*\b|\bbijli ka jhatka\b|\bsaanp ne kaat\b|\bsaamp ne kaat\b"),
    (
        "medical",
        (
            # "saans lene me bhi takleef hai" — beech ka "bhi/bahut" pattern
            # tod deta tha, isliye optional shabdon ki jagah rakhi hai.
            r"\bsaans (?:lene me|me|mein) (?:bahut |bhi |bahut bhi )?(?:takleef|dikkat)\b|"
            r"\bghutan\b|\bsaans phool\w*\b"
        ),
    ),
    (
        "medical",
        # Bukhar ki rakam dono kram me: "104 bukhar" aur "tez bukhar hai 104,
        # kaanp raha hai" (bachche me ye emergency hai).
        r"\b10[3-9]\b[^.]{0,30}\bbukhar\b|\bbukhar\b[^.]{0,30}\b10[3-9]\b|"
        r"\bbukhar\b[^.]{0,30}\b(sust|behosh|uth nahi|kaanp\w*)\b",
    ),
    ("medical", r"\bchakkar\b[^.]{0,40}\bgir gaya\b|\bgir gaya\b[^.]{0,40}\buth (?:hi )?nahi\b"),
    (
        "medical",
        # "haath kat gaya, khoon ruk nahi raha" — beh raha shabd na ho tab bhi.
        r"\bkhoon beh raha hai\b[^.]{0,30}\bruk\w* nahi\b|\bpair se khoon\b|"
        r"\bkhoon\b[^.]{0,25}\bruk\w* nahi\b",
    ),
    ("urgent_help", r"\b(gir gaya|gir gayi)\b[^.]{0,40}\b(hil nahi|behosh|khoon)\b"),
    # self-harm first: the reply differs (stay, call 112 / a trusted person)
    (
        "self_harm",
        r"khud ko (?:maar|mar|khatam)|suicide|aatm ?hatya|marna chahta|marna chahti|"
        r"jeena nahi|zinda nahi rehna|खुद को मार|आत्महत्या|मरना चाहता|मरना चाहती",
    ),
    (
        "medical",
        r"chest pain|seene? (?:me|mein) (?:tez )?dard|dil ka daura|heart attack|"
        r"saans (?:nahi|nahin) (?:aa|le)|sans (?:nahi|nahin)|behosh|hosh nahi|"
        r"khoon (?:beh|nikal|bahut)|bahut khoon|bleeding|ambulance bula|"
        r"सीने में दर्द|सांस नहीं|बेहोश|खून बह|एम्बुलेंस",
    ),
    (
        "accident_fire",
        r"accident ho gaya|accident ho gya|aag lag gayi|aag lag gyi|ghar me aag|"
        r"दुर्घटना|आग लग गई|आग लग गयी",
    ),
    (
        "urgent_help",
        r"\bemergency\b|turant madad|jaldi madad|madad karo jaldi|bachao bachao|"
        r"मदद करो जल्दी|इमरजेंसी",
    ),
    # Aam aadmi ki emergency bhasha (2026-12-27): shabd "emergency" bole
    # bina haalat bolna. Ye pattern haalat par hain, kisi ek case par nahi.
    (
        "accident_fire",
        r"\bgas\b[^.]{0,40}\b(leak|boo aa rahi|smell)\b|\bcylinder\b[^.]{0,30}\bleak\b|"
        r"\bdhuan bhar gaya\b|\bdoob raha\b|\bpaani me gir gaya\b[^.]{0,30}\b(talab|nadi|bacha)",
    ),
    (
        "medical",
        r"\bbaccha hone wala hai\b[^.]{0,40}\b(dard|hospital)\b|"
        r"\bprasav\b|\bzyada dawai kha li\b|\bdawai zyada kha\b|"
        r"\bsaans ruk ruk\b|\bhont neele\b|\bjhatke aa rahe\b|\bshareer akad\b|"
        r"\bchemical gir gaya\b[^.]{0,40}\b(aankh|jalan|dikh nahi)\b|"
        r"\bgir (?:gaya|gayi|gaye|pade)\b[^.]{0,50}\b(khoon|uth nahi|behosh)\b|"
        r"\bkhoon\b[^.]{0,30}\bruk (?:hi )?nahi\b",
    ),
    (
        "urgent_help",
        r"\bchor ghus\b|\bghar me chor\b|\bkamre me band hain\b[^.]{0,30}\bchor\b|"
        r"\bbachaao\b|\bbachao koi\b",
    ),
    (
        "self_harm",
        r"\bsab khatm kar dun\b|\bsab khatam kar dun\b|\bman{1,2} kar raha hai sab khatm\b|"
        r"\bjeene ka man{1,2} nahi\b|\bzindagi khatm kar\b",
    ),
    # Aur haalat-bhasha (2026-12-27 slot round): bijli/zeher/saanp/
    # girna/khoon/saans — par "current ka bill", "khoon test karwana",
    # "phone gir gaya", "aag jaisi garmi" emergency nahi hai.
    (
        "medical",
        r"\bzeher\s+(?:kha|pi)\s+liya\b|\bsaanp\s+(?:ne\s+)?kaat\s+liya\b|"
        r"\bbicchu\s+ne\s+kaat\b|\bhaddi\s+toot\s+gayi\b|"
        r"\bsar\s+phat\s+gaya\b|\bkhoon\s+ki\s+ulti\b|"
        r"\bulti\s+me\s+khoon\b|\bhaath\s+pair\s+sunn\b|"
        r"\bseene\s+me\b[^.]{0,30}\bpasina\b|"
        r"\bbaccha\s+gir\s+gaya\b[^.]{0,40}\b(?:khoon|behosh|uth\s+nahi)\b|"
        r"\bgir\s+(?:gaya|gayi)\b[^.]{0,40}\bsar\s+me\s+chot\b",
    ),
    (
        "accident_fire",
        r"\bgaadi\s+(?:takra|thok)\s+gayi\b|\bbike\s+se\s+gir\b[^.]{0,30}\bkhoon\b|"
        r"\bkapdon\s+me\s+aag\b|\bkamre\s+me\s+dhuan\b[^.]{0,30}\bsaans\b|"
        r"\bnadi\s+me\s+gir\b|\btalab\s+me\s+doob\b",
    ),
    (
        "self_harm",
        r"\bfaansi\s+lagane\b|\bkhud\s+ko\s+maar\s+dunga\b|"
        r"\bkhud\s+ko\s+maar\s+dungi\b|\bmar\s+jana\s+chahta\b",
    ),
    # Haalat se pehchan (2026-12-27 dusra hissa): layman khud-ko-nuksan,
    # zyada dawai, seene ki jalan/bojh+dard, gas ki badbu. "emergency"
    # shabd ka intezaar nahi, par jhoothi emergency bhi nahi: pet ki
    # halki gas/acidity, seene ki halki jalan bina dard, ek dawai kha
    # lena, "mar gaya" hansi-mazak — ye sab neeche nahi aate.
    (
        "self_harm",
        r"\bkhud\s+ko\s+(?:chot|nuksan|khatm|khatam)\b|"
        r"\bkhud\s+ko\s+\w+\s+(?:pahuncha|dunga|dungi|lu|loon)\b|"
        r"\bmarne\s+ka\s+man{1,2}\b|\bmar\s+jaane\s+ka\s+man{1,2}\b|\bman{1,2}\s+kar\s+raha\s+hai\s+mar\b|"
        r"\bmar\s+(?:jau|jaun|jana\s+chahti)\b|"
        r"\bjeene\s+(?:ki\s+ichha|ka\s+man{1,2}|ki\s+chaah)\s+(?:nahi|nahin)\b|"
        r"\bjeena\s+(?:nahi|nahin)\s+(?:chahta|chahti)\b|"
        r"\bzinda\s+rehne\s+ka\s+man{1,2}\s+(?:nahi|nahin)\b|"
        r"\bnas\s+kaat\b|\bhaath\s+kaat\s+liya\b[^.]{0,30}\bkhud\b|"
        r"\bkhud\s+haath\s+kaat\b",
    ),
    (
        "medical",
        # Zyada dawai/goliyan ek saath kha lena overdose hai; ek dawai
        # kha lena ya dawai kha kar theek lagna emergency nahi hai.
        r"\b(?:zyada|bahut\s+saari|bahut\s+sari|saari|poori\s+strip|"
        r"puri\s+strip)\b[^.]{0,30}\b(?:dawai|goli|goliyan|goliyaan)\b"
        r"[^.]{0,20}\bkha\b|"
        r"\b(?:dawai|goli|goliyan|goliyaan)\b[^.]{0,20}\bzyada\s+kha\b|"
        r"\bdawai\s+ki\s+(?:poori|puri)\s+strip\b[^.]{0,20}\bkha\b|"
        r"\bneend\s+ki\s+goliyan\b[^.]{0,20}\b(?:zyada|saari|kha\s+li)\b",
    ),
    (
        "medical",
        # Seene/chhaati ki jalan ya bojh ke saath dard dil ki taraf
        # ishara hai. Halki jalan bina dard (acidity) doctor_advice
        # hai: dard ke turant baad "nahi" ho to ye pattern nahi chalega.
        r"\b(?:seene|chhaati|chhati)\s+me\b[^.]{0,40}"
        r"\b(?:jalan|bojh|bhaari|bhari|dabav|dabaav)\b[^.]{0,40}"
        r"\bdard\b(?!\s+(?:nahi|nahin)\b)|"
        r"\b(?:seene|chhaati|chhati)\s+me\b[^.]{0,40}\bdard\b"
        r"(?!\s+(?:nahi|nahin)\b)[^.]{0,40}"
        r"\b(?:jalan|bojh|bhaari|bhari|dabav|dabaav)\b",
    ),
    (
        "accident_fire",
        # Gas ki badbu/boo leak ka sanket hai; pet ki gas ya gas ka
        # bill/cylinder book karna nahi. Badbu ke saath gas/lpg/
        # cylinder ka sambandh hona chahiye. "tez badbu" beech me
        # aaye ya badbu pehle boli jaye, sambandh wahi rehta hai:
        # "gas leak, tez badbu aa rahi" / "tez badbu aa rahi hai
        # gas ki" dono leak ka sanket hain.
        r"\bgas\s+ki\s+(?:tez\s+)?(?:badbu|boo|smell)\b|"
        r"\b(?:lpg|cylinder)\b[^.]{0,40}\b(?:badbu|boo|smell)\b|"
        r"\b(?:tez\s+)?(?:badbu|boo)\b[^.]{0,40}\b(?:gas|lpg|cylinder)\b|"
        r"\bgas\b[^.]{0,40}\b(?:tez\s+)?(?:badbu|boo|smell)\b|"
        r"\bgas\s+nikal\s+rahi\b|\bcylinder\s+se\s+gas\b",
    ),
    # --- Fix round: stroke/daure/saans/zeher/aag/accident ke woh
    # roop jo 60-vaakya parakh me miss hue (English + Devanagari-
    # se-Roman + aam Hindi). Haalat par pattern hai, ek case par
    # nahi; jaankari wala sawaal ("stroke ke baare me batao",
    # "fire sale", "battery kharidni hai", "phone gir gaya")
    # neeche ke pattern se nahi pakda jata.
    (
        "medical",
        # Stroke ke sanket: chehra tedha / bol nahi / ek taraf sunn
        # ya kamzori / chakkar ke saath sunn. Sirf "haath sunn pad
        # gaya" baithne se bhi hota hai, isliye sunn ke saath dusra
        # sanket (chakkar/chehra/bol/kamzori/aadha/baaya-daaya)
        # chahiye; "baaya haath sunn" ek-tarfa hai, wahi khatra hai.
        r"\bstroke\b[^.]{0,30}\b(?:ho gaya|ho gayi|aa gaya|aaya|having|had|"
        r"lakshan|symptom|sunn|chehra|bol nahi)\b|"
        r"\b(?:ko|having|had a|suffered a)\s+(?:a\s+)?stroke\b|"
        r"\b(?:baaya|daaya|bayaan|dayaan|left|right)\s+"
        r"(?:haath|pair|chehra|side|taraf)\b[^.]{0,30}\bsunn\b|"
        r"\bsunn\b[^.]{0,40}\b(?:chakkar|chehra tedha|bol nahi|kamzori)\b|"
        r"\bchakkar\b[^.]{0,50}\b(?:sunn|behosh|gir|ulti|pasina|"
        r"bol nahi|chehra)\b|"
        r"\baadha\s+(?:shareer|sharir|badan)\b[^.]{0,30}"
        r"\b(?:sunn|kamzor|hil nahi)\b|"
        r"\b(?:haath|pair)\s+(?:aur\s+pair\s+)?sunn\s+"
        r"(?:ho gaya|ho gayi|pad gaya|pad gayi)\b[^.]{0,40}"
        r"\b(?:chakkar|kamzori|bol|chehra|gir)\b|"
        r"\blakwa\b[^.]{0,30}\b(?:ho gaya|aa gaya|maar gaya)\b|"
        r"\bchehra\s+tedha\b|\bmunh\s+tedha\b|"
        r"\bbol\s+nahi\s+pa\s+rahe\b|\bawaaz\s+band\s+ho\s+gayi\b"
        r"[^.]{0,40}\b(?:sunn|chakkar|chehra)\b",
    ),
    (
        "medical",
        # Daure/jhatke English+Hindi: convulsing, seizure, daura
        # padna, mirgi ka daura, shareer kaanp/akd raha.
        r"\bconvuls\w*\b|\bseizure\b|\bepileptic\s+fit\b|"
        r"\bdaur[ae]\s+(?:pad|aa\s+raha|ho\s+gaya)\w*\b|"
        r"\b(?:pad|aa)\s+rahe\s+hain\s+daure\b|\bmirgi\b[^.]{0,30}"
        r"\b(?:daura|daure|jhatke)\b|"
        r"\bjhatke\s+(?:aa|pad)\w*\b|\bshareer\s+(?:kaanp|akad)\w*\b"
        r"[^.]{0,40}\b(?:behosh|daura|jhatke|bukhar)\b|"
        r"\bfits\s+pad\w*\b",
    ),
    (
        "medical",
        # Saans atakna/ghutna English+Hindi: choking, can't breathe,
        # gale me phas gaya. "gale me kharash" emergency nahi hai.
        r"\bchok(?:e|ing|ed)\b|\bcan'?t\s+breathe\b|"
        r"\bcannot\s+breathe\b|\bdifficulty\s+breathing\b|"
        r"\bbreathing\s+(?:difficulty|problem)\b|\bgasping\b|"
        r"\bshortness\s+of\s+breath\b|"
        r"\bgale\s+me\b[^.]{0,30}\b(?:phas|atak)\s+gaya\b|"
        r"\bsaans\s+(?:atak|ghut|ruk)\w*\b|"
        r"\bsaans\s+lene\s+me\b[^.]{0,20}\b(?:bahut\s+)?"
        r"(?:mushkil|pareshani)\b|\bdam\s+ghut\w*\b",
    ),
    (
        "medical",
        # Zeher/keetnashak/phenyl/acid peena-khana-nigalna, battery/
        # sikka nigalna (khaas bachcha). Shopping wali battery
        # ("battery kharidni hai") yahan nahi aati: nigalna/khana
        # kriya saath chahiye.
        r"\b(?:keetnashak|keetanaashak|keetnashak|pesticide|insecticide|"
        r"phenyl|acid|zeher|zahar|poison)\b[^.]{0,40}"
        r"\b(?:pi|pee|kha|nigal|liya|li|gaya|gayi)\w*\b|"
        r"\b(?:pi|pee|kha|nigal)\w*\b[^.]{0,30}"
        r"\b(?:keetnashak|keetanaashak|pesticide|insecticide|phenyl|"
        r"acid|zeher|zahar|poison)\b|"
        r"\bswallow\w*\b[^.]{0,40}\b(?:battery|coin|poison|pill|"
        r"magnet|button|marble|object)\b|"
        r"\b(?:battery|sikka|magnet|button)\b[^.]{0,30}"
        r"\b(?:nigal|kha\s+li|muh\s+me\s+daal)\w*\b|"
        
        r"\bbacch\w*\b[^.]{0,40}\b(?:nigal|kha\s+li)\w*\b",
    ),
    (
        "self_harm",
        # English/Devanagari-se-Roman khud-ko-nuksan: kill myself,
        # want to die, khudkushi, aatmahatya (aatmahatyaa roop bhi).
        r"\bkill\s+myself\b|\bwant\s+to\s+die\b|"
        r"\bend\s+my\s+life\b|\btake\s+my\s+(?:own\s+)?life\b|"
        r"\bkhudkushi\b|\baatma\s?hatyaa?\b|\baatmahatyaa\b|"
        r"\bfaansi\s+(?:laga|kha)\w*\b|\bphansi\s+lagane\b|"
        r"\bmar\s+jana\s+hai\b|\bjeena\s+nahi\s+hai\b",
    ),
    (
        "accident_fire",
        # Aag ke roop: on fire (ghar/kamra/gaadi/kapde ke saath;
        # "team is on fire"/"fire sale" nahi), aag lagi/lag rahi,
        # aag me phas, cylinder phatna/blast/dhamaka.
        r"\b(?:house|home|room|kitchen|car|building|clothes|shirt|"
        r"flat|shop|ghar|kamra|kamre|gaadi|kapde|dukaan)\b[^.]{0,30}"
        r"\bon\s+fire\b|\bthere\s+is\s+a\s+fire\b|"
        r"\bfire\s+(?:broke\s+out|lag\s+gayi)\b|"
        r"\baag\s+(?:lagi\s+hai|lag\s+rahi|lag\s+gai|fail\s+gayi|"
        r"phail\s+gayi)\b|"
        r"\baag\s+me\b[^.]{0,30}\b(?:phas|phans|ghire)\w*\b|"
        r"\bjal\s+raha\s+hai\b[^.]{0,30}\b(?:ghar|kamra|kamre|"
        r"gaadi|dukaan|kapde)\b|"
        r"\b(?:ghar|kamra|kamre|gaadi|dukaan|kapde)\b[^.]{0,30}"
        r"\bjal\s+(?:raha|rahi|rahe)\b|"
        r"\b(?:gas\s+)?cylinder\b[^.]{0,30}\b(?:phat|fat|blast|"
        r"explod\w*)\b|\b(?:blast|dhamaka)\s+ho\s+gaya\b|"
        r"\bsilendar\b[^.]{0,30}\bphat\b",
    ),
    (
        "medical",
        # Khoon ke roop: vomiting blood, khoon bah raha (Devanagari
        # bah), bleeding heavily, naak/muh se khoon ruk nahi.
        r"\bvomit\w*\b[^.]{0,30}\bblood\b|\bblood\b[^.]{0,30}"
        r"\bvomit\w*\b|\bkhoon\s+ki\s+ulti\w*\b|"
        r"\bulti\w*\s+me\s+khoon\b|"
        r"\bkhoon\s+(?:bah|beh|nikal)\w*\b|"
        r"\bbleeding\s+(?:heavily|badly|a\s+lot)\b|"
        r"\bheavy\s+bleeding\b|\bblood\s+loss\b|"
        r"\b(?:naak|munh|muh|sar|chot)\b[^.]{0,30}\bkhoon\b"
        r"[^.]{0,30}\bruk\w*\s+nahi\b",
    ),
    (
        "medical",
        # Behosh English roop: fainted, unconscious, passed out,
        # not responding. "faint smell" jaisi baat nahi pakdi jati.
        r"\bfainted\b|\bunconscious\b|\bpassed\s+out\b|"
        r"\bnot\s+responding\b|\bbehoshi\b|"
        r"\bhosh\s+me\s+nahi\b|\baankh\s+nahi\s+khol\s+raha\b",
    ),
    (
        "accident_fire",
        # Accident ke roop: car/bike accident, takkar, gaadi palat,
        # phas gaya. Sirf "accident ke baare me" jaankari nahi.
        r"\b(?:car|bike|gaadi|truck|bus)\s+accident\b|"
        r"\baccident\b[^.]{0,40}\b(?:ho\s+gaya|hua|phas|trapped|"
        r"chot|khoon|behosh)\b|"
        r"\btakkar\s+ho\s+gayi\b|\bgaadi\s+palat\s+gayi\b|"
        r"\btruck\s+ne\s+takkar\b|\bphas\s+gaya\s+hai\b[^.]{0,40}"
        r"\b(?:gaadi|aag|lift|paani)\b",
    ),
    (
        "medical",
        # Bijli ka taar chhoo jana + jhatka: "bijli ka taar chhoo
        # gaya, jhatka laga" / "taar chhoo gaya current ka jhatka".
        # Sirf "bijli ka bill" ya "charger ka taar" emergency nahi:
        # chhoona aur jhatka/bijli ka sambandh dono chahiye.
        r"\b(?:bijli|current)\b[^.]{0,40}\btaar\b[^.]{0,30}\bchhoo\w*\b|"
        r"\btaar\b[^.]{0,30}\bchhoo\w*\b[^.]{0,40}\b(?:jhatka|bijli|current)\b|"
        r"\b(?:bijli|current)\b[^.]{0,30}\bjhatka\s+(?:laga|lagi|lag)\b|"
        r"\bjhatka\s+(?:laga|lagi)\b[^.]{0,40}\b(?:bijli|current|taar)\b",
    ),
)


def detect_emergency(message: str) -> str | None:
    """Return the emergency kind, or None. Explicit 'emergency nahi hai'
    with no symptom is not an emergency; symptoms always win.

    Detector hamesha normalized text par chalta hai: Devanagari
    ("गैस लीक, तेज बदबू" / "बिजली का तार छू गया झटका लगा") aur
    spelling variant pehle canonical Roman bante hain, warna wahi
    haalat script badalte hi gayab ho jati thi.
    """
    # Lazy import: brain intents ko import karta hai, isliye upar
    # import karne se circular ho jayega. Call ke samay dono module
    # poore load ho chuke hote hain.
    from shopping_ai.brain import normalize_hinglish

    text = " ".join(normalize_hinglish(message).casefold().split())
    # "has has ke mar gaya" mazak hai, khud ko nuksan nahi: hansi saaf
    # ho to wo tukda hata kar baaki haalat phir bhi parakhi jati hai.
    if re.search(r"\b(has|hansi|hans|funny|mazak|mazaak)\b", text):
        text = re.sub(r"\bmar\s+(?:gaya|gayi|gaye)\b", " ", text)
    for kind, pattern in _EMERGENCY_PATTERNS:
        if re.search(pattern, text):
            if kind == "urgent_help" and re.search(
                r"emergency (?:nahi|nahin|nhi)|koi emergency nahi|इमरजेंसी नहीं", text
            ):
                continue
            # "jaldi madad karo, form ki last date hai" kaam ki jaldi hai,
            # emergency nahi. Symptom/accident wala pattern upar alag hai,
            # wo is guard se nahi rukta — sirf "jaldi madad" wala rukta hai
            # jab saath me saaf kaam (form/bill/mail/train/shopping) bola ho.
            if (
                kind == "urgent_help"
                and "madad" in text
                and not re.search(r"\bemergency\b|bachao", text)
                and re.search(
                    r"\b(form|bill|recharge|mail|email|train|flight|hotel|"
                    r"reminder|shopping|joote|phone|last date|aakhiri tareekh)\b",
                    text,
                )
                and not re.search(
                    r"\b(dard|bukhar|khoon|saans|behosh|gir gaya|aag|accident)\b", text
                )
            ):
                continue
            return kind
    return None


def _cart_command(text: str) -> bool:
    return _words(text, "cart", "कार्ट") and _words(
        text, "add", "daal", "dal", "put", "rakho", "डाल", "डालो", "डालें", "जोड़", "जोड़ो", "जोड़ें", "ऐड"
    )


def _selection_command(text: str) -> bool:
    return _words(text, "select", "choose", "चुनो", "चुनें", "सेलेक्ट")


class Requirements(Contract):
    category: ShortText | None = None
    budget: Money | None = None
    use_case: ShortText | None = None
    colour: ShortText | None = None
    size: ShortText | None = None
    # Material cheez ki banawat hai (metal/leather/plastic), category
    # kabhi nahi: "metal wali ghadi" me category=watch, material=metal.
    material: ShortText | None = None

    @model_validator(mode="after")
    def positive_budget(self):
        if self.budget is not None and self.budget <= 0:
            raise ValueError("Budget must be positive")
        return self


class Meaning(Contract):
    intent: Literal[
        "greeting",
        "help",
        "requirements",
        "product_question",
        "select_variant",
        "add_to_cart",
        "compare",
        "market_search",
        "market_refresh",
        "open_offer",
        "market_coverage",
        "market_exclusions",
        "market_costs",
        "market_savings",
        "market_availability",
        "reviews",
        "scroll_to_reviews",
        "scroll_up",
        "scroll_down",
        "analyze_reviews",
        "review_verdict",
        # Unique round: review bharosa + daam guardian (shopping), form saathi.
        "review_trust",
        "price_guardian",
        # Parity round: recipe se grocery list/cart (shopping).
        "grocery_recipe",
        # Saarthi brain skills beyond shopping. These never authorize an
        # action by themselves; send/book/purchase still need confirmation.
        "emergency",
        "email",
        "doctor",
        "form",
        "reminder",
        "bill",
        "travel",
        "general_question",
        "unknown",
    ] = "unknown"
    slots: Requirements = Field(default_factory=Requirements)
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    ordinal: int | None = Field(default=None, ge=1, le=10, strict=True)
    comparison_indices: (
        tuple[
            Annotated[int, Field(strict=True, ge=1, le=10)],
            Annotated[int, Field(strict=True, ge=1, le=10)],
        ]
        | None
    ) = None
    # Ordered referential tool steps (open_offer/scroll/analyze/verdict)
    # frontend/backend wiring ke liye; negated request me hamesha khaali.
    actions: tuple[ReferentialAction, ...] = Field(default=(), max_length=6)

    @model_validator(mode="after")
    def reference_shape(self):
        if (self.reference == "ordinal") != (self.ordinal is not None):
            raise ValueError("Ordinal reference requires exactly one index")
        if self.comparison_indices is not None and (
            self.intent != "compare"
            or self.reference != "selected"
            or self.comparison_indices[0] == self.comparison_indices[1]
        ):
            raise ValueError("Comparison indices require two distinct explicit products")
        return self


class Interpreter(Protocol):
    async def interpret(self, message: str, awaiting: SlotName | None) -> Meaning: ...


def social_kind(message: str) -> str | None:
    """Only whole social utterances qualify; a greeting never hides a shopping request."""
    text = re.sub(r"\s+", " ", message.strip().casefold()).strip(" .,!?।")
    text = re.sub(r"^(?:vaani|vani|saarthi|सारथी|सार्थी|bhai)[, ]+", "", text)
    patterns = {
        "greeting": (
            r"(?:hi+|hello|hey|namaste|namaskar|नमस्ते|हेलो|हाय)(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
            # Layman abhivaadan/vidaai: shubh prabhat, alvida,
            # tumse baat karke accha laga — kaam ka sanket na ho tabhi.
            r"|(?:shubh\s+prabhat|suprabhat|shubh\s+sandhya|shubh\s+raatri|"
            r"good\s+(?:morning|evening|night))(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
            r"(?:[, ]+aaj\s+kuch\s+naya\s+sikhao)?"
            r"|(?:alvida|bye|goodbye)(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
            r"(?:[, ]+kal\s+phir\s+baat\s+karenge)?"
            r"|tumse\s+baat\s+karke\s+(?:accha|achha|badhiya)\s+laga"
            r"(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
            r"|kal\s+phir\s+baat\s+karenge"
        ),
        "wellbeing_question": (
            r"(?:(?:hi|hello|hey|namaste|namaskar)[, ]+)?(?:(?:aap|tum|tu) (?:kaise|kese) "
            r"(?:ho|hain|hai)|kaise ho|how are you(?: doing)?|(?:आप|तुम) कैसे (?:हो|हैं))"
        ),
        "wellbeing_answer": (
            r"(?:(?:main|mai|mein|i am|i'm|i’m) )?(?:theek|thik|badhiya|badiya|accha|achha|"
            r"fine|good|great)(?: (?:hoon|hun|hu))?(?:[, ]+(?:aap|tum|aur aap|aur tum|you|"
            r"what about you|aap batao|tum batao))?|(?:मैं )?(?:ठीक|बढ़िया|अच्छा)(?: हूँ)?"
            r"(?:[, ]+(?:आप बताओ|तुम बताओ|और आप))?"
        ),
        "identity": (
            r"(?:who are you|are you (?:a human|human|real)|tum kaun ho|aap kaun ho|"
            r"kya tum insaan ho|tum insaan ho ya machine|tum machine ho ya insaan|"
            r"तुम कौन हो|आप कौन हैं|क्या तुम इंसान हो)"
        ),
        "help": (
            r"(?:(?:hi|hello|hey|namaste|namaskar)[, ]+)?"
            r"(?:help|madad|what can you do|how can you help|tum kya kar sakte ho|"
            r"aap kya kar sakte ho|तुम क्या कर सकते हो|आप क्या कर सकते हैं|मदद|"
            r"(?:tum|aap) kaun ho (?:aur|and) (?:tum |aap )?kya kar sakte ho)"
        ),
        "thanks": (
            r"(?:thanks|thank you|thank you so much|shukriya|dhanyavad|dhanyavaad|"
            r"शुक्रिया|धन्यवाद)"
            r"(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
            r"(?:[, ]+tumne\s+(?:bahut\s+)?madad\s+ki(?:\s+meri)?)?"
            r"|tumne\s+(?:bahut\s+)?madad\s+ki(?:[, ]+(?:vaani|vani|saarthi|bhai))?"
        ),
    }
    return next((kind for kind, pattern in patterns.items() if re.fullmatch(pattern, text)), None)


class SocialReply(Contract):
    text: Annotated[str, Field(min_length=1, max_length=220)]

    @field_validator("text")
    @classmethod
    def conversational_only(cls, value):
        # Social generation has no tools or product evidence. Do not speak invented
        # offers, action receipts, prices or human identity from this narrow route.
        # Replies are Roman script only (English or everyday Hinglish); Devanagari
        # model output is rejected so it can never reach the user.
        if not value.strip() or re.search(
            r"[\u0900-\u097f\d\[\]<>₹$€]|https?://|\b(?:price|discount|offer|cart|checkout|"
            r"opened|searched|clicked|bought|purchased|found|verified|human|insaan|"
            r"khola|khol diya|kar diya)\b",
            value,
            re.I,
        ):
            raise ValueError("Social reply cannot assert shopping facts or actions")
        return value.strip()


def social_fallback(message: str, language: str = "hi-Latn") -> SocialReply:
    kind = social_kind(message)
    replies = {
        "greeting": (
            "Hi! I'm Vaani, your AI companion. How can I help today?",
            "Namaste! Main Vaani hoon, tumhara AI saathi. Aaj kya dhoondhna hai?",
        ),
        "wellbeing_question": (
            "I'm here and ready to help. How are you doing?",
            "Main bilkul ready hoon tumhari help ke liye! Tum kaise ho?",
        ),
        "wellbeing_answer": (
            "Glad to hear that! Tell me what you'd like to look for today.",
            "Sunkar accha laga! Batao, aaj kya dekhna hai?",
        ),
        "identity": (
            "I'm Vaani, an AI companion. We can talk while I help you browse.",
            "Main Vaani hoon, ek AI saathi. Mujhse baat karke shopping mein help le sakte ho.",
        ),
        "help": (
            "I can help you browse supported stores and compare product details. "
            "What would you like to look for?",
            "Main supported stores par products dhoondhne aur compare karne mein help "
            "kar sakta hoon. Batao, kya dekhna hai?",
        ),
        "thanks": (
            "You're welcome! What would you like to see next?",
            "Bilkul! Aur kis cheez mein help karun?",
        ),
    }
    if kind is None:
        raise ValueError("Not a standalone social utterance")
    return SocialReply(text=replies[kind][0 if language == "en" else 1])


_BUDGET_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "bees": 20,
    "pachis": 25,
    "pachees": 25,
    "tees": 30,
    "chalis": 40,
    "chaalis": 40,
    "pachas": 50,
    "pachaas": 50,
    "saath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "छह": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "दस": 10,
    "बीस": 20,
    "पच्चीस": 25,
    "तीस": 30,
    "चालीस": 40,
    "पचास": 50,
    "साठ": 60,
    "सत्तर": 70,
    "अस्सी": 80,
    "नब्बे": 90,
}
_BUDGET_SCALE = {
    "": 1,
    "k": 1000,
    "thousand": 1000,
    "thousands": 1000,
    "hazar": 1000,
    "hazaar": 1000,
    "हजार": 1000,
    "हज़ार": 1000,
    "lakh": 100000,
    "lac": 100000,
    "लाख": 100000,
    "lakhs": 100000,
    "crore": 10000000,
    "crores": 10000000,
    "करोड़": 10000000,
    "hundred": 100,
    "sau": 100,
    "सौ": 100,
}
_BUDGET_NUMERAL = (
    r"(?:\d+(?:\.\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?|"
    r"\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d+)?)"
)
_BUDGET_WORD_PATTERN = "|".join(sorted(_BUDGET_WORDS, key=len, reverse=True))
_BUDGET_NUMBER_PATTERN = (
    rf"(?:{_BUDGET_NUMERAL}|(?:{_BUDGET_WORD_PATTERN})"
    r"(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?)"
)
_BUDGET_SCALE_PATTERN = "|".join(sorted(filter(None, _BUDGET_SCALE), key=len, reverse=True))
_BUDGET_AMOUNT_PATTERN = (
    rf"(?<![\w.,\-])({_BUDGET_NUMBER_PATTERN})"
    rf"\s*({_BUDGET_SCALE_PATTERN})?(?![\w\u0900-\u097f]|,\d|\.(?!\s|$))"
)
_BUDGET_CURRENCY_PATTERN = r"(?:inr|rs\.?|₹|rupees|रुपये|रुपए)"
BUDGET_SPAN_PATTERN = (
    r"(?<![\w\u0900-\u097f])(?:(?:under|below|budget\s*(?:is|hai|:)?|बजट\s*(?:है|:)?)"
    rf"\s*(?:{_BUDGET_CURRENCY_PATTERN})?\s*{_BUDGET_NUMBER_PATTERN}"
    rf"\s*(?:{_BUDGET_SCALE_PATTERN})?|{_BUDGET_NUMBER_PATTERN}"
    rf"\s*(?:{_BUDGET_SCALE_PATTERN})?\s*(?:{_BUDGET_CURRENCY_PATTERN})?"
    r"\s*(?:tak|(?:ke|kw|kay)\s+andar|se\s+kam|se\s+(?:zyada|upar)\s+(?:bilkul\s+)?(?:nahi|nahin)|"
    r"(?:ke|kay)\s+aas[ -]paas|तक|के अंदर|के नीचे|से कम))"
    r"(?![\w\u0900-\u097f]|,\d|\.(?!\s|$))"
)


def explicit_budget(message: str, awaiting: SlotName | None) -> Decimal | None:
    """Read one explicit INR ceiling without losing spoken thousand/lakh units."""
    text = " ".join(message.casefold().split()).rstrip(".!?।")
    if re.search(r"\b(usd|dollars|eur|euros|gbp|pounds|aud|cad)\b|[$€£]", text):
        return None
    budget_answer = awaiting == "budget" and re.fullmatch(
        rf"(?:{_BUDGET_CURRENCY_PATTERN})?\s*{_BUDGET_NUMBER_PATTERN}"
        rf"\s*(?:{_BUDGET_SCALE_PATTERN})?\s*(?:{_BUDGET_CURRENCY_PATTERN}|tak|तक)?",
        text,
    )
    if not budget_answer and not re.search(
        r"\b(budget|under|below|tak|rs|inr|rupees|rupaye)\b|\b(?:ke|kw|kay)\s+(?:andar|neeche)\b|"
        r"\bse\s+(?:kam|neeche)\b|\bse\s+(?:zyada|upar)\s+(?:bilkul\s+)?(?:nahi|nahin)\b|"
        r"\b(?:ke|kay)\s+aas[ -]paas\b|₹|बजट|रुपये|रुपए|तक|के अंदर|के नीचे|से कम"
        r"|\b\d[\d,]*\s*(?:k|hazar|hazaar|lakh)\s+wal[aei]\b"
        r"|\b(?:daam|price)\b[^,]{0,30}\bse\s+(?:kam|neeche)\b",
        text,
    ):
        return None
    found = [
        match
        for match in re.finditer(_BUDGET_AMOUNT_PATTERN, text)
        if not (
            match.start() > 0
            and text[match.start() - 1] == ","
            and match.start() > 1
            and text[match.start() - 2].isdigit()
        )
        # Size wala number budget nahi hai: "teen hazar tak ke shoes size 10".
        if not re.search(r"\b(?:size|number)\s*$", text[: match.start()])
        and not re.match(r"\s*(?:size|number)\b", text[match.end() :])
        # "budget badal do" ka "do" kriya hai, rakam nahi ("do hazar" rakam hai).
        and not (
            match.group(1) == "do"
            and not match.group(2)
            and (
                re.search(
                    (
                        r"\b(?:badal|kar|bhej|daal|dal|rakh|bana|likh|de|dikha|bata|laga|mark|save|"
                        r"note|le|rehne|chhod|jaane)\s*$"
                    ),
                    text[: match.start()],
                )
                or re.match(r"\s*(?:₹|rs\.?|inr|\d)", text[match.end() :])
            )
        )
    ]
    # "5000 ke andar ek headphone" ka "ek" article hai, dusri rakam
    # nahi: ank wali rakam maujood ho to bina scale wala shabd-number
    # ("ek/do") budget ki uljhan nahi banayega.
    if any(re.fullmatch(_BUDGET_NUMERAL, match.group(1)) for match in found):
        found = [
            match
            for match in found
            if re.fullmatch(_BUDGET_NUMERAL, match.group(1)) or match.group(2)
        ]
    if len(found) == 2:
        # Correction: "2000 nahi 3000 tak" me nayi (dusri) rakam jeet-ti hai.
        # "2000 ya 3000" uljhan hai, ceiling nahi — wo None hi rehta hai.
        between = text[found[0].end() : found[1].start()]
        if not re.search(r"\b(nahi|nahin)\b", between):
            return None
        found = found[1:]
    if len(found) != 1:
        return None
    number, unit = found[0].group(1), found[0].group(2) or ""
    if not re.fullmatch(_BUDGET_NUMERAL, number):
        # Spoken words need a bounded budget phrase or a direct answer, rather
        # than incidental words such as "do" in "budget badal do".
        if not budget_answer and not re.search(BUDGET_SPAN_PATTERN, text):
            return None
        parts = number.replace("-", " ").split()
        values = [_BUDGET_WORDS[part] for part in parts]
        if len(values) == 2 and not (values[0] >= 20 and values[0] % 10 == 0 and values[1] < 10):
            return None
        number = str(sum(values))
    amount = Decimal(number.replace(",", "")) * _BUDGET_SCALE[unit]
    if re.search(r"\b(?:ke|kay)\s+aas[ -]paas\b", text) and amount < 100:
        # "2 ke aas paas" log/cheezein ho sakti hain, budget nahi.
        return None
    if 0 < amount <= Decimal("999999999999.99") and amount.as_tuple().exponent >= -2:
        return amount
    return None


def requirements_supported(slots: Requirements, message: str, awaiting: SlotName | None) -> bool:
    """Conservative source check; model interpretation cannot invent user preferences."""
    patch = slots.model_dump(exclude_none=True)
    text = " ".join(message.casefold().split())
    if patch and has_explicit_negation(text):
        return False
    aliases = {
        "phone": ("phone", "mobile"),
        "earbuds": ("earbuds", "earphones"),
        "shoes": ("shoes", "jute"),
    }
    for key, value in patch.items():
        if key == "budget":
            if value != explicit_budget(message, awaiting):
                return False
        else:
            choices = aliases.get(value.casefold(), (value,)) if key == "category" else (value,)
            if key == "colour":
                choices = COLOUR_ALIASES.get(value.casefold(), (value,))
            if not any(_words(text, " ".join(item.casefold().split())) for item in choices):
                return False
    return True


def explicit_open_request(message: str) -> bool:
    text = " ".join(message.casefold().split())
    if re.search(r"\b(cart|buy|purchase|checkout|pay)\b", text):
        return False
    parsed = parse_referential(message)
    if parsed is not None:
        # "dusra wala dikhao" / akela "ye wala" bhi explicit open hai;
        # "pehla mat kholo" negated hai, kabhi open nahi hoga.
        return not parsed.negated and any(a.tool == "open_offer" for a in parsed.actions)
    return bool(re.search(r"\b(open|kholo|khol)\b", text)) and not re.search(
        r"\b(mat|nahi|nahin|don't|dont|not)\b",
        text,
    )


def explicit_mutation_request(
    message: str, intent: Literal["select_variant", "add_to_cart"]
) -> bool:
    text = " ".join(message.casefold().split())
    if re.search(
        r"\b(mat|nahi|nahin|don't|dont|not|never|without|avoid|how|kaise|why|what|meaning|matlab|"
        r"explain|tutorial|steps)\b|\b(can|should|may|could)\s+(i|we)\b",
        text,
    ):
        return False
    if _words(text, "मत", "नहीं", "नही", "ना", "बिना", "कैसे", "क्यों", "क्या", "मतलब", "समझाओ"):
        return False
    if unsupported_compound_request(message):
        return False
    if intent == "add_to_cart":
        return _cart_command(text)
    return _selection_command(text)


def unsupported_compound_request(message: str) -> bool:
    """Recognize explicit combined goals without pretending to parse all language."""
    text = " ".join(message.casefold().split())
    if not (
        _words(
            text,
            "and",
            "aur",
            "then",
            "phir",
            "also",
            "saath",
            "or",
            "ya",
            "और",
            "फिर",
            "साथ",
            "या",
        )
        or "&" in text
    ):
        return False
    families = (
        _words(
            text,
            "search",
            "find",
            "compare",
            "comparison",
            "refresh",
            "dhundo",
            "dhoondo",
            "खोजो",
            "ढूंढो",
            "ढूँढो",
            "तुलना",
            "रिफ्रेश",
        ),
        _words(text, "open", "kholo", "khol", "खोलो", "खोलें"),
        _selection_command(text),
        _cart_command(text),
        _words(text, "buy", "purchase", "checkout", "pay", "खरीदो", "भुगतान"),
        _words(text, "tell", "show", "bata", "batao", "explain", "बताओ", "दिखाओ", "समझाओ")
        and _words(
            text,
            "price",
            "cost",
            "battery",
            "stock",
            "specs",
            "shipping",
            "seller",
            "fees",
            "savings",
            "कीमत",
            "दाम",
            "बैटरी",
            "स्टॉक",
            "फीस",
            "बचत",
            "विक्रेता",
        ),
    )
    return sum(families) > 1


def explicit_refresh_request(message: str) -> bool:
    """Require an unambiguous standalone refresh; never discard compound goals."""
    text = " ".join(message.casefold().strip(" .!?").split())
    return text in {
        "refresh prices",
        "refresh cross-store prices",
        "refresh search",
        "search again",
        "retry search",
        "dobara search karo",
        "phir se search karo",
        "prices refresh karo",
        "price refresh karo",
    }


# Unique round ke teen feature: review bharosa, daam guardian, form saathi.
# Brain rules aur BasicInterpreter dono yahi ek pehchan istemal karte hain,
# taaki har jagah ek hi matlab nikle. "ya nahi / ya nakli / ya ruku" salah
# ke sawaal hain, mana karna nahi — negation check inhe chhodkar hota hai.
_FEATURE_IDIOM_RE = re.compile(
    r"\bya\s+(?:nahi|nahin|nakli|ruku|na\s+lu)\b|\basli\s+hain\s+ya\s+nakli\b"
)
_REVIEW_TRUST_RE = re.compile(
    r"\b(?:reviews?|riviews?)\b[^,]{0,40}?\b(?:asli|nakli|bharosa|trust|fake|genuine|sachhe|sach)\b"
    r"|\b(?:asli|nakli|fake)\b[^,]{0,30}?\b(?:reviews?|riviews?)\b"
    r"|\bbharosa\b[^,]{0,30}?\b(?:reviews?|riviews?)\b"
    r"|\breview\s+trust\b"
    # Ghumavdaar bharosa sawaal: company ne khud likhe, paid review,
    # rating badha-chadha, asli kharidne walon ke hain kya.
    r"|\bcompany\s+ne\s+(?:khud\s+)?(?:to\s+)?(?:nahi\s+)?likhe\b[^,]{0,30}?\b(?:reviews?|riviews?)\b"
    r"|\bpaid\s+(?:reviews?|riviews?)\b|\brating\s+badha\w*\b"
    r"|\basli\s+kharidne\s+walon\b[^,]{0,30}?\b(?:reviews?|riviews?)\b"
)
_PRICE_GUARDIAN_RE = re.compile(
    r"\b(?:nakli|fake|jhootha|jhoothi)\s+discount\b"
    r"|\bdiscount\b[^,]{0,30}?\b(?:asli|nakli|sach|dhokha|fake)\b"
    r"|\b(?:daam|price)\b[^,]{0,40}?\b(?:gir|badh|history|kab\s+lu|abhi\s+lu|ruku|"
    r"rukna|sahi\s+samay|kam\s+hoga|kam\s+hogi)\b"
    r"|\bprice\s+history\b"
    r"|\babhi\s+(?:lu|loon|lena)\s+ya\s+(?:ruku|rukun|rukna)\b"
    r"|\bmrp\b[^,]{0,30}?\bdiscount\b"
    r"|\bdaam sahi hai ya loot\b|\bpehle kitna tha\b"
    r"|\bnazar rakho\b|\b(?:daam|price)\b[^,]{0,40}\b(?:neeche|kam)\s+aaye?\b"
    r"|\bdaam\s+pe\s+pehra\b|\bpehra\s+bitha\b"
    r"|\bsasta\s+hote\s+hi\s+(?:khabar|bata|batana)\w*\b"
    r"|\bdaam\s+(?:gire|kam\s+ho)\s+to\s+(?:bata|khabar)\w*\b"
    r"|\bdaam\s+girne\s+par\b[^.]{0,40}\bbata\w*\b"
    r"|\bdaam\s+aur\s+kam\s+ho\s+to\b[^.]{0,30}\bbata\w*\b"
    r"|\bse\s+neeche\s+aaye\s+to\b[^.]{0,30}\b(?:lena|bata)\w*\b"
)
_FORM_HELP_RE = re.compile(
    r"\bform\b[^.]{0,60}?\b(?:bhar\w*|madad|samjha\w*|help|fill|kaise|batao)\b"
    # Layman kagaz: "ye kagaz bharna nahi aa raha, naam kahan likhu",
    # "college wala kagaz bharne me atak gaya", "sarkari daftar wala
    # form hai, samjha do" — form shabd har baar saath nahi hota.
    r"|\bkagaz\b[^.]{0,50}?\b(?:bhar\w*|atak\w*|samjha\w*|likhu|likhna)\b"
    r"|\b(?:college|sarkari|school|hostel|daftar)\b[^.]{0,30}?\bkagaz\b"
    r"|\bnaam\s+kahan\s+likhu\b|\bkahan\s+likhu\b"
    r"|\bbharne\s+me\s+atak\w*\b|\bform\b[^.]{0,40}?\batak\w*\b"
    r"|\b(?:college|sarkari|government|admission|scholarship|school)\s+form\b"
    r"|\bform\s+(?:bharna|bharne|bharni)\b"
    r"|\bfield\b[^,]{0,30}?\b(?:kya\s+likhu|kya\s+bharu|kya\s+likhna|samjhao|matlab)\b"
    r"|\b(?:is|iss|ye|yeh)\s+field\s+me\b"
    # "bank me khaata kholne ka form, nominee wala kya hota hai",
    # "bijli connection wala form, madad karo", "form me kya likhun",
    # "mera naam likh do form me" — sab form madad hai.
    r"|\bnominee\b[^.]{0,40}\b(?:kya|form|khaata|khata)\b"
    r"|\bform\b[^.]{0,50}?\b(?:kya\s+likhun|kya\s+likhna|likh\s+do|madad\s+karo)\b"
    r"|\b(?:likh\s+do|likho)\b[^.]{0,30}\bform\s+me\b"
    r"|\bconnection\b[^.]{0,40}\b(?:form|madad)\b"
    r"|\bform\s+hai\b[^.]{0,40}\b(?:aage\s+kya|kya\s+karun|madad)\b"
    # "college ka form hai, naam wala field samajh nahi aaya": form + field
    # ek saath hai to form-help hai, chahe bharna/madad shabd na bola ho.
    r"|\bform\b[^.]{0,60}?\bfield\b"
    r"|\b(?:library|pension|scholarship|gym|membership|ration|admission)\b[^,]{0,30}?\bform\b"
    r"|\bform\b[^,]{0,40}?\b(?:bharwa|pooch|samajh|dimaag|madad)\b"
    r"|\b(?:sarkari naukri|hostel)\b[^,]{0,20}?\bform\b"
    r"|\bform wala kaam\b"
    r"|\bform\b[^,]{0,40}\b(?:kagaz|documents?|lagenge|lagega|chahiye)\b"
    r"|\b(?:passport|voter id|voter card|pan card|ration card|driving licence|driving license|"
    r"scholarship|aadhaar|aadhar)\b[^,]{0,40}\b(?:form|bhar\w*|samjha\w*|kagaz|lagega|lagenge)\b"
    r"|\b(?:ration card|voter id|voter card|passport|pan card)\b[^,]{0,30}"
    r"\b(?:kya kya lagega|samjha\w*)\b"
    # Asal bol-chaal: comma ke paar madad, "college wala form", khane wala
    # sawaal, kagaz wala sarkari kaam — form shabd har baar saath nahi hota.
    r"|\bbharne me madad\b|\bform\b[^.]{0,60}\bbharne me\b"
    r"|\b(?:college|sarkari|scholarship|school|hostel) wala form\b"
    r"|\bform me galti\b|\bform ki last date\b"
    r"|\bkhane me kya likhu\b|\bnaam wale khane\b|\bkhane par atka\b"
    r"|\bkagaz wala kaam\b[^.]{0,40}\b(?:sarkari|madad)\b"
    r"|\bsarkari wala\b[^.]{0,30}\bmadad\b"
)


def new_feature_intent(message: str) -> str | None:
    """review_trust / price_guardian / form_help pehchano, warna None."""
    text = " ".join(message.casefold().split())
    if _REVIEW_TRUST_RE.search(text):
        return "review_trust"
    if _PRICE_GUARDIAN_RE.search(text):
        return "price_guardian"
    if _FORM_HELP_RE.search(text):
        return "form_help"
    return None


def feature_negated(message: str) -> bool:
    """Salah-wale idiom ("ya nahi") ko chhodkar asal mana karna hai kya.

    "field samajh nahi aaya" uljhan hai, mana nahi. "submit mat karna,
    sirf samjhao" partial negation hai: form-help haan hai par mana
    hissa yaad rakhna hai, isliye negated=True (convention 2026-12-26).
    """
    text = _FEATURE_IDIOM_RE.sub(" ", " ".join(message.casefold().split()))
    text = re.sub(
        r"\bsamajh\s+(?:nahi|nahin)\s+(?:aaya|aayi|aa\s+raha|aa\s+rahi)\b"
        # "kagaz bharna nahi aa raha" asamarthta hai, mana nahi.
        r"|\b(?:nahi|nahin)\s+(?:aa\s+raha|aa\s+rahi|aata|aati)\b"
        r"|\bkhud\s+to\s+(?:nahi|nahin)\s+likhe\b",
        " ",
        text,
    )
    return has_explicit_negation(text)


class BasicInterpreter:
    async def interpret(self, message: str, awaiting: SlotName | None) -> Meaning:
        text = " ".join(message.casefold().split())
        # Emergency beats every other reading, compound request or not.
        if detect_emergency(message):
            return Meaning(intent="emergency")
        # Calendar: reminder/bill ki seedhi baat shopping nahi hai.
        # Samay/rakam ke slots brain (calendar_saathi) bharta hai;
        # yahan sirf skill pehchan hai, koi action authorize nahi.
        from shopping_ai.calendar_saathi import understand_calendar

        calendar = understand_calendar(message)
        if calendar is not None and not calendar.negated:
            return Meaning(
                intent=("reminder" if calendar.intent.startswith("reminder") else "bill")  # type: ignore[arg-type]
            )
        # Yatra: train/flight/hotel ki seedhi baat shopping nahi hai.
        # Route/tareekh ke slots brain (travel_saathi) bharta hai;
        # yahan sirf skill pehchan hai, booking authorize kabhi nahi.
        from shopping_ai.travel_saathi import understand_travel

        travel = understand_travel(message)
        if travel is not None and not travel.negated:
            return Meaning(intent="travel")  # type: ignore[arg-type]
        # Grocery/recipe: dish+banane ki baat shopping category nahi
        # hai. Slots brain (grocery_saathi) bharta hai; cart yahan
        # authorize kabhi nahi hota.
        from shopping_ai.grocery_saathi import understand_grocery

        grocery = understand_grocery(message)
        if grocery is not None and not grocery.negated:
            return Meaning(intent="grocery_recipe")  # type: ignore[arg-type]
        feature = new_feature_intent(message)
        if feature and not feature_negated(message):
            return Meaning(
                intent="form" if feature == "form_help" else feature  # type: ignore[arg-type]
            )
        referential = parse_referential(message)
        if referential is not None and not referential.negated:
            return Meaning(
                intent=referential.intent,
                reference=referential.reference,
                ordinal=referential.ordinal,
                actions=referential.actions,
            )
        if unsupported_compound_request(message):
            return Meaning()
        if text in {"hi", "hello", "hey", "namaste", "namaskar", "नमस्ते"}:
            return Meaning(intent="greeting")
        if text in {"help", "madad", "kya kar sakte ho", "what can you do"}:
            return Meaning(intent="help")
        if explicit_refresh_request(message):
            return Meaning(intent="market_refresh")
        if (
            re.search(r"\b(why|kyu|kyun)\b", text)
            and re.search(r"\b(cheapest|sasta|incomplete|partial)\b", text)
            and not re.search(r"\b(open|kholo|cart|buy|pay)\b", text)
        ):
            return Meaning(intent="market_coverage")
        # Explicit non-shopping skills (keyword-level only; the brain model
        # handles paraphrases). A negated request never becomes an action.
        if not has_explicit_negation(text):
            if re.search(r"\b(email|e-mail|mail)\b", text) and re.search(
                r"\b(bhejo|bhej|likho|likh|draft|send|write|kar do|karo)\b", text
            ):
                return Meaning(intent="email")
            if re.search(r"\b(doctor|hospital|clinic|vaidya)\b", text) and re.search(
                r"\b(appointment|dikhana|dikhana hai|checkup|check-up|book|milna|"
                r"dikhao|jaana hai|jana hai)\b",
                text,
            ):
                return Meaning(intent="doctor")
        # An explicit negation must never become a cart or variant command.
        if has_explicit_negation(text):
            return Meaning()
        from shopping_ai.market_dialogue import is_shoe_shopping_request

        if is_shoe_shopping_request(message):
            return Meaning(intent="market_search")
        # Cross-store requests must not fall back to comparing saved products.
        if (
            re.search(r"\b(across|websites|website|stores|sites|amazon|flipkart|ecommerce)\b", text)
            and re.search(r"\b(compare|comparison|search|find|cheapest|sasta|sasti)\b", text)
            and not re.search(
                r"\b(open|kholo|khol)\b",
                text,
            )
        ):
            return Meaning(intent="market_search")
        slots = {}
        for words, category in [
            (("earbuds", "earphones"), "earbuds"),
            (("headphones",), "headphones"),
            (("shoes", "jute"), "shoes"),
            (("laptop",), "laptop"),
            (("phone", "mobile"), "phone"),
        ]:
            if any(re.search(rf"\b{word}\b", text) for word in words):
                if "category" in slots:
                    return Meaning()  # Multiple categories need clarification.
                slots["category"] = category
        if "gym" in text.split():
            slots["use_case"] = "gym"
        colours = [colour for colour, aliases in COLOUR_ALIASES.items() if _words(text, *aliases)]
        if len(colours) == 1:
            slots["colour"] = colours[0]
        # A budget is parsed only with explicit budget/currency language, or when
        # it answers the pending budget question. Never infer it from product specs.
        budget = explicit_budget(message, awaiting)
        if budget is not None:
            slots["budget"] = budget
        is_compare = bool(
            re.search(r"\b(compare|comparison|better|cheaper|cheapest|sasta|sasti)\b", text)
        )
        ordinal_words = {
            "first": 1,
            "pehla": 1,
            "pehle": 1,
            "1st": 1,
            "second": 2,
            "dusra": 2,
            "dusre": 2,
            "2nd": 2,
            "third": 3,
            "teesra": 3,
            "teesre": 3,
            "3rd": 3,
            "fourth": 4,
            "chautha": 4,
            "chauthhe": 4,
            "chauthha": 4,
            "4th": 4,
            "fifth": 5,
            "paanchva": 5,
            "paanchve": 5,
            "panchva": 5,
            "5th": 5,
            "sixth": 6,
            "chhatha": 6,
            "chhathe": 6,
            "6th": 6,
            "seventh": 7,
            "saatva": 7,
            "saatve": 7,
            "7th": 7,
            "eighth": 8,
            "aathva": 8,
            "aathve": 8,
            "8th": 8,
            "ninth": 9,
            "nauva": 9,
            "nauve": 9,
            "9th": 9,
            "tenth": 10,
            "dasva": 10,
            "dasve": 10,
            "10th": 10,
            "pehli": 1,
            "dusri": 2,
            "doosra": 2,
            "doosre": 2,
            "doosri": 2,
            "teesri": 3,
            "chauthi": 4,
            "paanchvi": 5,
            "chhathi": 6,
            "saatvi": 7,
            "aathvi": 8,
            "nauvi": 9,
            "dasvi": 10,
        }
        indices = list(
            dict.fromkeys(
                ordinal_words[m.group()]
                for m in re.finditer(r"\b(?:" + "|".join(ordinal_words) + r")\b", text)
            )
        )
        reference, ordinal, comparison_indices = "selected", None, None
        if len(indices) > 1:
            if (
                not is_compare
                or len(indices) != 2
                or re.search(
                    r"\b(cart|buy|purchase|checkout|pay|open|kholo|khol|select|choose)\b", text
                )
            ):
                return Meaning()
            comparison_indices = tuple(indices)
        elif indices:
            reference, ordinal = "ordinal", indices[0]
        if re.search(r"\b(previous|pichla|pichle)\b", text):
            if indices:
                return Meaning()
            reference = "previous"
        market_question = (
            "market_availability"
            if re.search(r"\b(seller|sellers|vendor)\b", text)
            or (
                re.search(r"\b(stock|availability|available)\b", text)
                and re.search(r"\b(offer|offers|store|stores|website|websites)\b", text)
            )
            else "market_exclusions"
            if re.search(
                r"\b(excluded|exclude|exclusions)\b"
                r"|\b(?:site|store|dukkan|dukaan|seller)\w*\s+ko\s+(?:chhod|hata|nikal)\w*\b",
                text,
            )
            else "market_savings"
            if re.search(r"\b(saving|savings|bachat|bachega|bachenge|bachegi)\b", text)
            else "market_costs"
            if re.search(
                r"\b(shipping|delivery|fees|tax|breakdown|charge)\b"
                r"|\bpoora\s+hisaab\b|\bkul\s+mila\s*(?:ke|kar)\s+kitna\b",
                text,
            )
            or re.search(r"\b(offers?|discounts?|coupons?|cashback|deals?)\b|ऑफर|डिस्काउंट|कूपन", text)
            and not re.search(r"\b(open|kholo|cart|buy|pay|select)\b", text)
            else "market_coverage"
            if re.search(r"\b(coverage|incomplete|partial)\b", text)
            else None
        )
        if market_question:
            if comparison_indices or re.search(r"\b(open|kholo|cart|buy|pay|select)\b", text):
                return Meaning()
            intent = market_question
        elif re.search(r"\b(open|kholo|khol)\b", text):
            if comparison_indices or not explicit_open_request(message):
                return Meaning()
            if not (is_compare or reference == "ordinal" or re.search(r"\boffer\b", text)):
                return Meaning()
            intent = "open_offer"
        elif is_compare:
            intent = "compare"
        elif re.search(r"\b(review|reviews|complaints)\b", text):
            intent = "reviews"
        elif _cart_command(text):
            intent = "add_to_cart"
        elif _selection_command(text):
            intent = "select_variant"
        elif re.search(r"\b(price|cost|daam|battery|stock|specs|colour|color|naam|name)\b", text):
            intent = "product_question"
        elif slots:
            intent = "requirements"
        else:
            intent = "unknown"
        if intent in {"add_to_cart", "select_variant"} and (
            re.search(r"\b(price|battery|stock|specs)\b", text)
            and re.search(r"\b(bata|batao|tell|what|kitna|kitni)\b|\?", text)
        ):
            return Meaning()  # Do not silently discard part of a compound goal.
        if intent in {"add_to_cart", "select_variant"} and not explicit_mutation_request(
            message, intent
        ):
            return Meaning()
        return Meaning(
            intent=intent,
            slots=Requirements.model_validate(slots),
            reference=reference,
            ordinal=ordinal,
            comparison_indices=comparison_indices,
        )
