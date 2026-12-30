"""PII masking: phone/email/Aadhaar/card jaisi cheez memory ya feedback
me plain kabhi store nahi hoti.

Wajah: lambi yaad user ke baare me hoti hai, isliye galti se bola gaya
phone number ya email hamesha ke liye plain pada rahe to leak ka risk
badh jata hai. Mask karne se yaad ka matlab bacha rehta hai
("mera number [phone chhupaya] hai") par asli number store nahi hota.
"""

import re

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
# 13-19 digit card (space/dash ke saath bhi), Aadhaar 4-4-4 se pehle check.
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_AADHAAR = re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b|\b\d{12}\b")
# Indian mobile: +91 / 91 / 0 prefix ke saath ya bina, 6-9 se shuru 10 digit.
_PHONE = re.compile(r"(?<!\d)(?:\+91[ -]?|91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")
# Koi bhi bacha hua 10+ digit ka lamba number bhi plain nahi rakhenge.
_LONG_NUMBER = re.compile(r"(?<!\d)\d{10,}(?!\d)")

# Label ke saath bola gaya credential: "mera password hunter2 hai",
# "OTP 482913", "otp code 482913", "verification code 482913",
# "pin: 1234". Label bacha rehta hai, value chhupti hai — bina value
# wala aam jumla (jaise "password bhool gaya", "pin code 110001"
# wala pincode) nahi chhedte. Label aur value ke beech "code /
# number / hai / ka" jaise bharav shabd aa sakte hain.
_CREDENTIAL = re.compile(
    r"(?i)\b(password|pass\s*word|passwd|passcode|pass\s*code|otp"
    r"|one\s*time\s*(?:code|password|pin)|verification\s*code"
    r"|security\s*code|authentication\s*code|authenticator\s*code"
    r"|mpin|pin(?!\s*code\b)|cvv|cvc|secret|token|पासवर्ड|ओटीपी)"
    r"((?:\s*(?:ka|ki|ke|code|number|hai|is|:|=|-)\s*|\s+)+)"
    r"(?!(?:hai|nahi|nahin|bhool|mat|kya|kaise|chahiye|code|number|"
    r"galat|sahi|aaya|aya|bhejo|bhej|do|dena|mila|expire)\b)"
    r"(\S{3,64})"
)

_PATTERNS = (
    ("credential", _CREDENTIAL, r"\1\2[credential chhupaya]"),
    ("email", _EMAIL, "[email chhupaya]"),
    ("card", _CARD, "[card number chhupaya]"),
    ("aadhaar", _AADHAAR, "[aadhaar number chhupaya]"),
    ("phone", _PHONE, "[phone chhupaya]"),
    ("long_number", _LONG_NUMBER, "[number chhupaya]"),
)


def mask_pii(text: str) -> tuple[str, list[str]]:
    """Text me PII mask karo; (masked_text, mile_hue_kinds) wapas do."""
    masked = text
    found: list[str] = []
    for kind, pattern, replacement in _PATTERNS:
        masked, count = pattern.subn(replacement, masked)
        if count:
            found.append(kind)
    return masked, found


def mask_secrets(text: str) -> tuple[str, list[str]]:
    """Sirf credential secret mask karo (password/OTP/CVV/PIN/token).

    Email draft / heard-goal jaisi jagah ke liye hai jahan recipient
    email ya phone kaam ki cheez hai aur mask karne se kaam tootega,
    par bola gaya password/OTP plain DB me kabhi nahi padna chahiye.
    Card number bhi secret hai, woh bhi chhupta hai.
    """
    if not text:
        return text, []
    masked, found = text, []
    for kind, pattern, replacement in _PATTERNS:
        if kind not in ("credential", "card"):
            continue
        masked, count = pattern.subn(replacement, masked)
        if count:
            found.append(kind)
    return masked, found


def contains_pii(text: str) -> bool:
    return bool(mask_pii(text)[1])
