"""Emergency shabdon ki pehchan, knowledge/memory jaise ghair-routing
raaston ke liye.

Asli routing ka detector ``brain_routing_service.detect_emergency`` hai;
wahi reuse hota hai taaki do jagah do alag sach na banein. Agar woh
module kisi wajah se import na ho paye to yahan ka chhota deterministic
fallback chalta hai (fail-safe: symptom shabd mile to emergency mano).

Iska kaam sirf itna hai: knowledge search ya memory context jaisi
suvidha emergency ko shopping/memory jawab ke peeche na chhupaye.
"""

import re

_FALLBACK_SYMPTOMS = (
    r"chest pain|seene me dard|seena dard|छाती में दर्द|सीने में दर्द",
    r"saans (?:nahi|nhi) aa|saans phool|breathing (?:problem|difficulty)|सांस नहीं",
    r"saans (?:ruk|band|atak)|सांस (?:रुक|बंद|अटक)",
    r"(?:muh|munh|mooh) (?:tedha|tedhi|terha|teda)|मुंह टेढ़ा"
    r"|bol (?:nahi|nhi) pa (?:raha|rahi|rahe)|बोल नहीं पा",
    r"daura (?:pad|pada|aaya|aa gaya|aa raha)|mirgi (?:ka daura|aa|pad)|seizure|दौरा (?:पड़|पड़ा|आया)",
    r"(?:saap|saanp|naag) (?:ne )?(?:kaat|kata|das)|snake ?bite|सांप (?:ने )?(?:काट|काटा)",
    r"(?:sikka|coin|button|battery) nigal|gale me (?:kuch )?atak gaya|सिक्का निगल",
    r"dil (?:bahut )?tez.{0,40}(?:dard|paseena)"
    r"|seene me (?:tez )?dard.{0,40}paseena|दिल तेज़.{0,40}(?:दर्द|पसीना)",
    r"behosh|unconscious|बेहोश",
    r"khoon (?:beh|nikal|aa)|bleeding|खून",
    r"heart attack|dil ka daura|हार्ट अटैक",
    r"accident ho|takkar ho|एक्सीडेंट|दुर्घटना",
    r"aag lag|jal gaya|jal gayi|आग लग|जल गया",
    r"zeher|poison|ज़हर|जहर",
    r"ambulance|एम्बुलेंस|एंबुलेंस",
    r"khud ko nuksan|suicide|आत्महत्या",
    r"bachao|बचाओ",
)
_FALLBACK_GENERIC_FALL = r"gir gaya|gir gayi|gir gaye|गिर गया|गिर गई"
_FALLBACK_OBJECT_FALL = re.compile(
    r"\b(?:phone|mobile|screen|glass|sheesha|botal|ghadi|laptop)\b"
    r"[^.!?]{0,30}(?:gir|toot|phoot)"
    r"|(?:gir|toot) (?:gaya|gayi)[^.!?]{0,30}"
    r"\b(?:phone|mobile|screen|glass|sheesha|botal|ghadi|laptop)\b"
)
_FALLBACK_INJURY = re.compile(
    r"chot|khoon|behosh|dard|hospital|ambulance|saans|seene|चोट|खून|दर्द"
)
_FALLBACK_WORD = r"\bemergency\b|इमरजेंसी|आपातकाल"
_FALLBACK_NEGATED = r"emergency (?:nahi|nahin|nhi)|koi emergency nahi|इमरजेंसी नहीं"

EMERGENCY_GUIDANCE = (
    "Ye emergency lagti hai. Turant 112 par call karo; "
    "ambulance ke liye 108 par bhi call kar sakte ho. "
    "Shopping ya memory ka jawab iske baad hi milega."
)


def looks_like_emergency(text: str) -> bool:
    """True jab text me emergency ke saaf lakshan/shabd hon.

    Sirf 'emergency' shabd ke saath saaf naa ("koi emergency nahi hai")
    ho aur koi symptom na ho to False.
    """
    if not text or not text.strip():
        return False
    try:
        from app.services.brain_routing_service import detect_emergency

        return bool(detect_emergency(text))
    except Exception:
        pass
    lowered = " ".join(text.casefold().split())
    # Asal lakshan pehle; cheez-girne ka veto sirf aam girne par.
    if any(re.search(pattern, lowered) for pattern in _FALLBACK_SYMPTOMS):
        return True
    if re.search(_FALLBACK_WORD, lowered) and not re.search(
        _FALLBACK_NEGATED, lowered
    ):
        return True
    if _FALLBACK_OBJECT_FALL.search(lowered) and not _FALLBACK_INJURY.search(
        lowered
    ):
        return False
    if re.search(_FALLBACK_GENERIC_FALL, lowered):
        return True
    if re.search(_FALLBACK_WORD, lowered):
        return not re.search(_FALLBACK_NEGATED, lowered)
    return False
