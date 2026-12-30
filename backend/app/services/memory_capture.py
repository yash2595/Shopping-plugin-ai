"""Baat-cheet se khud seekhna (memory auto-capture) — shuddh extraction.

Audit me mila tha: yaad rakhne-mitane ka system pakka tha, par
baat-cheet se khud seekhna juda nahi tha — yaad banane ka API tha,
use bulane wala koi nahi. Ye module wahi bulane wala hissa hai:
user ki baat se naam/pasand/kaam/sheher/bhasha jaise saaf tathya
nikalte hain, aur "yaad rakho / bhool jao" command pehchana jata hai.

Niyam (fail-closed, jhoothi yaad kabhi nahi):
- Sirf wahi tathya jo user ne saaf shabdon me khud ke baare me kaha
  ho. Sawaal ("mera naam kya hai?"), dusre bande ki baat ("usko kala
  rang pasand hai") aur andaza kabhi yaad nahi banta.
- Mana wali baat ulta nahi banti: "kala rang pasand nahi" pasand
  nahi, nafrat_rang hai.
- Password/OTP/PIN wali baat kabhi capture nahi hoti, chahe user
  "yaad rakho" hi kyun na bole.
- Ye module sirf extraction hai — store/mitana MemoryService karta
  hai, consent gate ke peeche. Consent band ho to yahan se nikla
  tathya bhi store nahi hota.
"""

import hashlib
import re
from typing import List, Optional, Tuple

# (kind, key, value, label) — label white-box note ke liye plain Hinglish.
Fact = Tuple[str, str, str, str]

_STOP = {
    "kya", "hai", "hain", "hoon", "hu", "ho", "nahi", "nahin", "na",
    "aur", "ya", "to", "bhi", "hi", "ye", "yeh", "wo", "woh", "mera",
    "meri", "mere", "mujhe", "main", "mein", "me", "ka", "ki", "ke",
    "ko", "se", "par", "per", "ek", "bahut", "bohat", "accha", "acha",
    "theek", "thik", "yaad", "batao", "bata", "bolo", "karo", "karna",
    "chahiye", "wala", "wali", "wale", "gaya", "gayi", "raha", "rahi",
    "abhi", "kal", "aaj", "ghar", "bahar", "andar", "yahan", "wahan",
    "kuch", "sab", "koi", "kaisa", "kaisi", "kaise", "kyun", "kab",
    "kahan", "kaun", "kitna", "kitni", "please", "plz", "sir", "madam",
    "dost", "yaar", "bhai", "pasand", "napasand", "rang", "colour",
    "bhool", "jao", "rakho", "rakhna", "mita", "delete", "forget",
    "remember", "note",
    "color", "khana", "brand", "budget", "size", "sheher", "city",
    "bhasha", "language", "kaam", "naukri", "job", "allergy",
}

_PROFESSIONS = {
    "developer", "engineer", "teacher", "doctor", "student", "designer",
    "nurse", "vakil", "lawyer", "dukandaar", "dukaandaar", "kisan",
    "farmer", "manager", "accountant", "electrician", "mechanic",
    "driver", "cook", "chef", "writer", "artist", "photographer",
    "freelancer", "businessman", "businesswoman", "banker", "officer",
    "professor", "researcher", "analyst", "consultant", "architect",
}

_COLOURS = {
    "kala": "kala", "kaala": "kala", "kali": "kala", "kaali": "kala",
    "neela": "neela", "neeli": "neela", "nila": "neela",
    "laal": "laal", "lal": "laal", "hara": "hara", "hari": "hara",
    "safed": "safed", "peela": "peela", "peeli": "peela",
    "gulabi": "gulabi", "narangi": "narangi", "baingani": "baingani",
    "bhura": "bhura", "bhoora": "bhura", "sunehra": "sunehra",
    "chaandi": "chaandi", "chandi": "chaandi", "grey": "grey",
    "gray": "grey", "black": "kala", "blue": "neela", "red": "laal",
    "green": "hara", "white": "safed", "yellow": "peela",
    "pink": "gulabi", "orange": "narangi", "purple": "baingani",
    "brown": "bhura", "golden": "sunehra", "silver": "chaandi",
}

_LANGUAGES = {
    "hinglish", "hindi", "english", "angrezi", "urdu", "punjabi",
    "bengali", "bangla", "tamil", "telugu", "marathi", "gujarati",
    "kannada", "malayalam", "odia", "assamese",
}

_CREDENTIAL_WORDS = re.compile(
    r"pass\s*word|passwd|pass\s*code|\botp\b|one\s*time\s*(?:code|password)"
    r"|verification\s*code|security\s*code|\bmpin\b|\bpin\b(?!\s*code)"
    r"|cvv|cvc|secret|token|पासवर्ड|ओटीपी",
    re.I,
)

_RELATIONS = (
    "behen|bhai|mummy|mummy ji|papa|amma|abbu|dost|wife|husband|"
    "beti|beta|bete|bachcha|bachche|saas|sasur|chacha|chachi|mama|"
    "mami|bua|dadi|nani|dada|nana|partner|girlfriend|boyfriend|"
    "colleague|boss|padosi|rishtedaar"
)
# Dusre bande ki baat: rishta wala vishay, sarvnaam vishay, ya
# "usne kaha" wali reported speech. "meri behen ko..." me "meri"
# hone se woh meri pasand nahi ban jati.
_THIRD_CLAUSE = re.compile(
    r"\b(?:usne|unhone|usne kaha|kisi ne|"
    + _RELATIONS
    + r")\s+(?:ne\s+)?(?:kaha|bola|bataya|keh raha|keh rahi|bol raha|bol rahi)\b"
    r"|\b(?:mera|meri|mere|uska|uski|uske|unka|unki)?\s*(?:"
    + _RELATIONS
    + r")\s+(?:ko|ne|ka|ki|ke|se)\b"
    r"|^(?:usko|use|unko|unhe|usse|woh|wo|uski|uska|uske|unki|unka|"
    r"he|she|they|his|her)\b"
    r"|\b(?:usko|use|unko|unhe)\b(?!.*\bmujhe\b)",
    re.I,
)
_REPORTED = re.compile(
    r"\b(?:usne|unhone|kisi ne|"
    + _RELATIONS
    + r"\s+ne)\s+(?:kaha|bola|bataya)\b",
    re.I,
)


def _clauses(text: str) -> List[str]:
    parts = re.split(r"[,;]|\b(?:lekin|magar|par|aur)\b", text, flags=re.I)
    return [part.strip() for part in parts if part and part.strip()]


def _is_past_clause(clause_low: str) -> bool:
    """Purani baat wala hissa: "pehle kala pasand tha", "main Delhi
    me rehta tha", "mera naam Rohit tha" — aaj ki baat nahi hai.
    Clause me tha/thi/the ho aur aaj ka sanket (ab/hai/hoon) na ho
    to woh purana hai."""
    if not re.search(r"\b(?:tha|thi|the)\b", clause_low):
        return False
    if re.search(r"\b(?:ab|hai|hain|hoon|hu)\b", clause_low):
        # "kala pasand tha, ab nahi" ek hi clause me aaye to purani
        # pasand ka badlaav hai; woh hissa temporal jaanch ke liye
        # alag se bachta hai, current tathya yahan se nahi banta.
        return bool(
            re.search(r"pasand\s+(?:tha|thi)\b", clause_low)
            and re.search(r"\bab\s+(?:pasand\s+)?nahi\b", clause_low)
        )
    return True


def _non_third_text(text: str) -> str:
    """Dusre bande ke hisse hatakar bachi baat (purani apni baat
    samet) — temporal badlaav ("kala pasand tha, ab nahi") sirf
    apni baat par lage, behen/uski baat par kabhi nahi."""
    kept = []
    for clause in _clauses(text):
        low = clause.casefold()
        if _REPORTED.search(low) or _THIRD_CLAUSE.search(low):
            continue
        kept.append(clause)
    return ", ".join(kept)


def _current_self_text(text: str) -> str:
    """Sirf apni, aaj ki baat wale hisse — dusre bande ki aur purani
    pasand wale hisse hatakar. "meri behen ko kala pasand hai,
    mujhe neela pasand hai" se sirf neela wala hissa bachega."""
    kept = []
    previous_third = False
    for clause in _clauses(text):
        low = clause.casefold()
        if _REPORTED.search(low) or _THIRD_CLAUSE.search(low):
            previous_third = True
            continue
        # "behen ko kala pasand tha, ab neela pasand hai" — dusre
        # hisse ka vishay bola hi nahi gaya, woh behen hi hai.
        # Apna sanket (mujhe/main/mera) ho tabhi woh apni baat hai.
        if (
            previous_third
            and re.match(r"ab\b", low)
            and not re.search(r"\b(?:mujhe|main|mera|meri|mere)\b", low)
        ):
            continue
        previous_third = False
        if _is_past_clause(low):
            continue
        kept.append(clause)
    return ", ".join(kept)


_TOKEN = re.compile(r"[A-Za-zÀ-ÿ']+|\d[\d,]*")


def _tokens(text: str) -> List[str]:
    return _TOKEN.findall(text)


def _clean_token(token: str) -> str:
    return token.strip(".,!?;:\"'()[]{}")


def _valid_word(token: str, *, min_len: int = 2) -> bool:
    word = _clean_token(token)
    return (
        len(word) >= min_len
        and word.casefold() not in _STOP
        and word.replace(",", "").isalpha()
    )


def _title(words: List[str]) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in words)


def _name_from(tokens: List[str], start: int) -> Optional[str]:
    """tokens[start] se naam ke 1-2 shabd, saaf ho tabhi."""
    if start >= len(tokens):
        return None
    first = _clean_token(tokens[start])
    if not _valid_word(first) or first.casefold() in _PROFESSIONS:
        return None
    words = [first]
    if start + 1 < len(tokens):
        second = _clean_token(tokens[start + 1])
        after = (
            _clean_token(tokens[start + 2]).casefold()
            if start + 2 < len(tokens) else ""
        )
        # Dusra shabd (surname) tabhi jab bada akshar ho ya uske baad
        # "hai/hoon" aaye — "mera naam yash hai aur..." me "aur" nahi.
        if _valid_word(second) and (
            second[:1].isupper() or after in {"hai", "hoon", "hu", "hain"}
        ):
            words.append(second)
    return _title(words)


def _extract_name(text: str, low: str, tokens: List[str]) -> Optional[Fact]:
    # Naam correction pehle: "mera naam Rohit nahi, Rahul hai" me
    # Rohit purana/galat hai, Rahul asal naam hai.
    correction = (
        re.search(
            r"mera\s+naam\s+([A-Za-z]{2,30})\s+nahi(?:\s+hai)?\s*,?\s*"
            r"([A-Za-z]{2,30})(?:\s+hai|\s+hoon)?\b",
            text,
            re.I,
        )
        or re.search(
            r"mera\s+naam\s+([A-Za-z]{2,30})\s+hai\s*,?\s*"
            r"([A-Za-z]{2,30})\s+nahi\b",
            text,
            re.I,
        )
        or re.search(
            r"\bmain\s+([A-Za-z]{2,30})\s+nahi\s*,?\s*"
            r"([A-Za-z]{2,30})\s+(?:hoon|hu)\b",
            text,
            re.I,
        )
        or re.search(
            r"\bnaam\s+([A-Za-z]{2,30})\s+nahi(?:\s+hai)?\s*,?\s*"
            r"([A-Za-z]{2,30})(?:\s+hai)?\b",
            text,
            re.I,
        )
    )
    if correction:
        groups = [g for g in correction.groups() if g]
        # Dusra pattern ulta hai (sahi naam pehle); baaki me sahi baad me.
        if re.search(r"mera\s+naam\s+\w+\s+hai", text, re.I) and not re.search(
            r"mera\s+naam\s+\w+\s+nahi", text, re.I
        ):
            name = _title([groups[0]])
        else:
            name = _title([groups[-1]])
        if name.casefold() not in _STOP | _PROFESSIONS:
            return ("preference", "naam", name, f"aapka naam {name}")
    lowered = [t.casefold() for t in tokens]
    for i in range(len(tokens) - 1):
        if lowered[i] == "mera" and lowered[i + 1] == "naam":
            # "mera naam kya hai" sawaal hai, tathya nahi.
            name = _name_from(tokens, i + 2)
            if name:
                return ("preference", "naam", name, f"aapka naam {name}")
        if lowered[i] == "my" and lowered[i + 1] == "name":
            start = i + 2
            if start < len(tokens) and lowered[start] == "is":
                start += 1
            name = _name_from(tokens, start)
            if name:
                return ("preference", "naam", name, f"aapka naam {name}")
        if lowered[i] == "mujhe" and i + 2 < len(tokens) and lowered[i + 2] in {
            "kehte", "bulate", "bolte", "kehta", "bulata",
        }:
            name = _name_from(tokens, i + 1)
            if name:
                return ("preference", "naam", name, f"aapka naam {name}")
    # "main Yash hoon" — sirf bada-akshar wala naam, pesha/aam shabd nahi.
    match = re.search(r"\bmain\s+([A-Z][a-z]{1,30})\s+(?:hoon|hu)\b", text)
    if match and match.group(1).casefold() not in _STOP | _PROFESSIONS:
        name = match.group(1)
        return ("preference", "naam", name, f"aapka naam {name}")
    match = re.search(r"\bi am\s+([A-Z][a-z]{1,30})\b", text)
    if match and match.group(1).casefold() not in _STOP | _PROFESSIONS:
        name = match.group(1)
        return ("preference", "naam", name, f"aapka naam {name}")
    # Devanagari: मेरा नाम यश है
    match = re.search(r"मेरा\s+नाम\s+([^\s।,.!?]+)", text)
    if match and match.group(1) not in {"क्या", "है", "नहीं"}:
        name = match.group(1)
        return ("preference", "naam", name, f"aapka naam {name}")
    return None


def normalize_colour_name(value: str) -> str:
    """Rang ka ek roop: black/kala/kaala sab "kala" — taaki pasand
    aur nafrat ke takraav me paryay shabd bhi pakda jaye."""
    cleaned = " ".join(str(value or "").casefold().split())
    return _COLOURS.get(cleaned, cleaned)


def _extract_colours(low: str, self_low: str = "") -> List[Fact]:
    """Pasand aur nafrat dono ek saath aa sakte hain: "kala pasand
    tha ab nahi, ab neela pasand hai" me nafrat_kala aur
    pasand_neela dono asal hain, ek dusre ko nahi khaata."""
    colour_alt = "|".join(sorted(_COLOURS, key=len, reverse=True))
    # "kala pasand tha, ab nahi" — purani pasand ab nafrat hai,
    # taaki purani pasand_rang yaad bhi saath badle.
    facts: List[Fact] = []
    temporal = re.search(
        rf"\b({colour_alt})\b(?:\s+rang)?\s+(?:mujhe\s+)?pasand\s+tha"
        rf"[^.!?]{{0,40}}\bab\s+(?:pasand\s+)?nahi",
        self_low or low,
    )
    temporal_colour = None
    if temporal:
        temporal_colour = _COLOURS[temporal.group(1)]
        facts.append(("preference", "nafrat_rang", temporal_colour,
                      f"{temporal_colour} rang ab pasand nahi"))
    # Mana pehle: "kala rang pasand nahi" pasand kabhi nahi banta.
    nafrat = re.search(
        rf"\b({colour_alt})\b(?:\s+rang)?\s+(?:mujhe\s+)?pasand\s+nahi", low
    ) or re.search(
        rf"\bmujhe\s+({colour_alt})\b(?:\s+rang)?\s+pasand\s+nahi", low
    )
    match = (
        re.search(rf"\bmujhe\s+({colour_alt})\b(?:\s+rang)?\s+(?:bahut\s+)?pasand(?!\s+nahi)", low)
        or re.search(rf"\b({colour_alt})\s+rang\s+(?:mujhe\s+)?(?:bahut\s+)?pasand(?!\s+nahi)", low)
        or re.search(
            rf"\b(?:mera|meri)\s+pasand(?:eeda|ida)?\s+rang\s+({colour_alt})\b", low
        )
        or re.search(rf"\bfavou?rite\s+colou?r\s+(?:is\s+)?({colour_alt})\b", low)
        or re.search(rf"\bi\s+(?:like|love)\s+({colour_alt})\b", low)
        or re.search(rf"\b({colour_alt})\b(?:\s+rang)?\s+pasand\s+hai\b", low)
        # "ab neela hai" / "ab mujhe neela pasand hai" (purani pasand
        # wala hissa pehle hi hat chuka hota hai).
        or re.search(
            rf"\bab\s+(?:mujhe\s+)?({colour_alt})\b(?:\s+rang)?"
            rf"\s+(?:pasand\s+)?hai\b",
            low,
        )
    )
    if match and (not nafrat or match.group(1) != nafrat.group(1)):
        colour = _COLOURS[match.group(1)]
        if colour != temporal_colour:
            facts.append(("preference", "pasand_rang", colour,
                          f"pasand ka rang {colour}"))
    elif nafrat and not temporal:
        colour = _COLOURS[nafrat.group(1)]
        facts.append(("preference", "nafrat_rang", colour,
                      f"{colour} rang pasand nahi"))
    return facts


def _phrase_before(tokens: List[str], lowered: List[str], marker: str,
                   max_words: int = 2) -> Optional[str]:
    """marker se pehle ke saaf shabd (jaise "biryani khana pasand")."""
    for i, word in enumerate(lowered):
        if word != marker:
            continue
        words = []
        j = i - 1
        while j >= 0 and len(words) < max_words and _valid_word(tokens[j]):
            words.insert(0, _clean_token(tokens[j]).casefold())
            j -= 1
        if words:
            return " ".join(words)
    return None


def _extract_food(text: str, low: str, tokens: List[str]) -> Optional[Fact]:
    lowered = [t.casefold() for t in tokens]
    if re.search(
        r"\b(?:main|ab)\s+(?:shakahari|vegetarian|veg)\b", low
    ) or re.search(r"\bi\s+am\s+(?:a\s+)?vegetarian\b", low):
        return ("preference", "diet", "shakahari (vegetarian)",
                "aap shakahari hain")
    if re.search(
        r"\b(?:main|ab)\s+(?:mansahari|non[-\s]?veg|non[-\s]?vegetarian)\b",
        low,
    ):
        return ("preference", "diet", "mansahari (non-vegetarian)",
                "aap mansahari hain")
    match = re.search(
        r"\b(?:meri|mera)\s+pasand(?:eeda|ida)?\s+(?:dish|khana)\s+"
        r"([a-z][a-z\s]{1,40}?)(?:\s+hai|\s*$|[.,!?])", low
    ) or re.search(
        r"\bfavou?rite\s+food\s+(?:is\s+)?([a-z][a-z\s]{1,40}?)"
        r"(?:\s*$|[.,!?])", low
    )
    if match:
        food = " ".join(match.group(1).split()[:3])
        if food and food not in _STOP:
            return ("preference", "pasand_khana", food,
                    f"pasand ka khana {food}")
    if "pasand" in lowered and "khana" in lowered and "nahi" not in lowered:
        # "mujhe biryani khana pasand hai" — khana se pehle wala shabd.
        food = _phrase_before(tokens, lowered, "khana", max_words=2)
        if food and food not in {"ghar ka", "bahar ka"}:
            return ("preference", "pasand_khana", food,
                    f"pasand ka khana {food}")
    return None


def _extract_brand(low: str, tokens: List[str]) -> Optional[Fact]:
    match = re.search(
        r"\b(?:mera|meri)\s+pasand(?:eeda|ida)?\s+brand\s+"
        r"([a-z][a-z0-9\s]{0,30}?)(?:\s+hai|\s*$|[.,!?])", low
    ) or re.search(
        r"\bfavou?rite\s+brand\s+(?:is\s+)?([a-z][a-z0-9\s]{0,30}?)"
        r"(?:\s*$|[.,!?])", low
    ) or re.search(
        r"\bmujhe\s+([a-z][a-z0-9]{1,30})\s+brand\s+(?:bahut\s+)?pasand", low
    )
    if match:
        brand = " ".join(match.group(1).split()[:2])
        if brand and brand not in _STOP:
            return ("preference", "pasand_brand", _title(brand.split()),
                    f"pasand ka brand {_title(brand.split())}")
    return None


def _amount(text: str) -> Optional[int]:
    match = re.search(r"(\d[\d,]*)\s*(hazar|thousand|k|lakh|lac)?\b", text)
    if not match:
        return None
    value = int(match.group(1).replace(",", ""))
    scale = match.group(2)
    if scale in {"hazar", "thousand", "k"}:
        value *= 1000
    elif scale in {"lakh", "lac"}:
        value *= 100000
    return value if value > 0 else None


def _extract_budget(low: str) -> Optional[Fact]:
    # "is phone ka budget 20000 hai" us cheez ka budget hai, user
    # ki sthir pasand nahi — "mera budget" ho tabhi yaad bane.
    if re.search(
        r"\b(?:phone|mobile|laptop|tv|ghadi|watch|shoes|jute|joote|"
        r"kapde|fridge|car|bike)\s+ka\s+budget\b",
        low,
    ) and not re.search(r"\bmera\s+budget\b", low):
        return None
    match = re.search(
        r"\bmera\s+budget\s+(?:₹|rs\.?|rupay|rupees)?\s*"
        r"(\d[\d,]*\s*(?:hazar|thousand|k|lakh|lac)?)", low
    ) or re.search(
        r"\bbudget\s+(?:₹|rs\.?)?\s*(\d[\d,]*\s*(?:hazar|thousand|k|lakh|lac)?)"
        r"\s+(?:hai|tak|ke\s+andar)\b", low
    )
    if match:
        amount = _amount(match.group(1))
        if amount:
            return ("preference", "budget", str(amount),
                    f"aapka budget ₹{amount:,}")
    return None


def _extract_size(low: str) -> Optional[Fact]:
    match = (
        re.search(
            r"\b(?:mera|meri|mere|my)\s+(?:shoe|jute|joote|footwear)"
            r"\s+(?:ka\s+)?size\s+(?:is\s+)?(uk|us|eu)?\s*"
            r"(\d{1,2}(?:\.\d)?)\b",
            low,
        )
        or re.search(
            r"\b(?:jute|joote|shoe|footwear)\s+(?:ka\s+)?size\s+"
            r"(?:is\s+)?(uk|us|eu)?\s*(\d{1,2}(?:\.\d)?)\b",
            low,
        )
        or re.search(
            r"\bmujhe\s+(\d{1,2}(?:\.\d)?)\s+(?:number\s+ke\s+)?"
            r"(?:jute|joote|shoe)\s+(?:aate|fit|aata)\b",
            low,
        )
        or re.search(
            r"\b(\d{1,2}(?:\.\d)?)\s+number\s+ke\s+"
            r"(?:jute|joote|shoe)\s+(?:pehenta|pehenti|pehna)\b",
            low,
        )
    )
    if match:
        groups = [g for g in match.groups() if g]
        number = groups[-1]
        try:
            value_num = float(number)
        except ValueError:
            return None
        if not (1 <= value_num <= 20):
            return None
        prefix = groups[0].upper() + " " if len(groups) > 1 else ""
        value = f"{prefix}{number}"
        return ("preference", "shoe_size", value,
                f"joote ka size {value}")
    return None


def _extract_city(text: str, low: str, tokens: List[str]) -> Optional[Fact]:
    lowered = [t.casefold() for t in tokens]
    for i in range(len(tokens) - 3):
        if lowered[i] == "main" and lowered[i + 2] == "me" and lowered[i + 3] in {
            "rehta", "rehti", "rahta", "rahti",
        }:
            city = _clean_token(tokens[i + 1])
            if _valid_word(city, min_len=3):
                name = _title([city])
                return ("preference", "sheher", name, f"aapka sheher {name}")
    match = re.search(
        r"\b(?:mera|meri)\s+sheher\s+(?:ab\s+)?([a-z][a-z\s]{1,30}?)"
        r"(?:\s+hai|\s*$|[.,!?])", low
    ) or re.search(
        r"\bab\s+([a-z][a-z]{2,30})\s+me\s+(?:rehta|rehti|rahta|rahti)"
        r"\s+(?:hoon|hu|hai)\b",
        low,
    ) or re.search(r"\bi\s+live\s+in\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", text)
    if match:
        city = " ".join(match.group(1).split()[:2])
        if city.casefold() not in _STOP:
            name = _title(city.split())
            return ("preference", "sheher", name, f"aapka sheher {name}")
    return None


def _extract_language(low: str) -> Optional[Fact]:
    lang_alt = "|".join(sorted(_LANGUAGES, key=len, reverse=True))
    match = re.search(
        rf"\b({lang_alt})\s+me\s+baat\s+(?:karna\s+pasand|karo|karna|karein)\b",
        low,
    ) or re.search(
        rf"\b(?:meri|mera)\s+pasand(?:eeda|ida)?\s+bhasha\s+({lang_alt})\b", low
    )
    if match:
        lang = match.group(1)
        return ("preference", "bhasha", lang, f"baat-cheet ki bhasha {lang}")
    return None


def _extract_work(low: str) -> Optional[Fact]:
    match = re.search(
        r"\bmain\s+([a-z][a-z\s]{1,40}?)\s+ka\s+kaam\s+(?:karta|karti)\b", low
    )
    if match:
        work = " ".join(match.group(1).split()[:3])
        if work and work not in _STOP:
            value = f"{work} ka kaam"
            return ("preference", "kaam", value, f"aapka kaam: {value}")
    profession_alt = "|".join(sorted(_PROFESSIONS, key=len, reverse=True))
    match = re.search(
        rf"\b(?:main|ab)\s+(?:ek\s+)?({profession_alt})\s+(?:hoon|hu)\b",
        low,
    ) or re.search(rf"\bi\s+am\s+(?:a\s+|an\s+)?({profession_alt})\b", low)
    if match:
        work = match.group(1)
        return ("preference", "kaam", work, f"aapka kaam: {work}")
    return None


def _extract_allergy(low: str) -> Optional[Fact]:
    match = re.search(
        r"\bmujhe\s+([a-z][a-z\s]{0,30}?)\s+se\s+allergy\s+hai\b", low
    )
    if match:
        item = " ".join(match.group(1).split()[-2:])
        if item and item not in _STOP:
            return ("preference", "allergy", item, f"{item} se allergy")
    return None


def extract_facts(message: str) -> List[Fact]:
    """User ki baat se saaf tathya. Sawaal/credential par khaali.

    Dusre bande ki baat ("meri behen ko...", "usne kaha...") aur
    purani pasand ("pehle ... pasand tha, ab ...") apni aaj ki
    yaad kabhi nahi banti — woh hisse pehle hat-te hain, bache hue
    apne hisse se hi tathya nikalta hai.
    """
    text = " ".join(str(message or "").split())
    if not text or _CREDENTIAL_WORDS.search(text):
        return []
    # Sawaal tathya nahi hota: "mera naam kya hai?" se naam nahi banta.
    if text.endswith("?"):
        return []
    self_text = _current_self_text(text)
    if not self_text:
        # Sirf purani pasand se nafrat wala badlaav phir bhi pakdo:
        # "kala pasand tha, ab nahi" me ab wala hissa bachta hai,
        # isliye yahan aana matlab saari baat dusre ki thi.
        return []
    low = self_text.casefold()
    tokens = _tokens(self_text)
    facts: List[Fact] = []
    seen_keys = set()
    for fact in (
        _extract_name(self_text, low, tokens),
        *_extract_colours(low, _non_third_text(text).casefold()),
        _extract_food(self_text, low, tokens),
        _extract_brand(low, tokens),
        _extract_budget(low),
        _extract_size(low),
        _extract_city(self_text, low, tokens),
        _extract_language(low),
        _extract_work(low),
        _extract_allergy(low),
    ):
        if fact and fact[1] not in seen_keys:
            seen_keys.add(fact[1])
            facts.append(fact)
    return facts


# -- "yaad rakho / bhool jao" command -------------------------------------

_REMEMBER_VERB = (
    r"(?:yaad\s+(?:rakho|rakhna|rakhiye|rakh\s+lo|rakh\s+lena|rakh|"
    r"kar\s+lo|kar\s+lena|karna)"
    r"|याद\s+(?:रखो|रखना|रखिए|रख\s+लो)"
    r"|remember(?:\s+that)?|note\s+(?:kar\s+lo|kar\s+lena|kar\s+lijiye|it|down)"
    r"|bhoolna\s+mat)"
)
_REMEMBER_PREFIX = re.compile(
    r"^\s*(?:please\s+)?(?:ye|yeh|is|ise|isey)?\s*(?:baat\s+(?:ko\s+)?)?"
    + _REMEMBER_VERB
    + r"(?:\s+(?:hai|zaroor|please))?\s*[:,]?\s*(?:ki\s+|that\s+)?(.+)$",
    re.I,
)
_REMEMBER_SUFFIX = re.compile(
    r"^(.+?)[,\s]+(?:ye|yeh|is|ise|isey)?\s*(?:baat\s+ko\s+)?"
    + _REMEMBER_VERB
    + r"(?:\s+(?:hai|zaroor|please))?\s*[.!]?\s*$",
    re.I,
)
_FORGET = re.compile(
    r"\b(?:bhool\s+(?:jao|jana|jaana)|forget(?:\s+it|\s+that)?|"
    r"yaad\s+(?:mita|hata|delete)\s+(?:do|kar\s+do)|"
    r"memory\s+(?:delete|mita|hata|saaf)\s+(?:kar\s+do|karo|do)?|"
    r"भूल\s+जाओ)\b",
    re.I,
)
_FORGET_ALL = re.compile(
    r"\b(?:sab|saari|sari|poori|puri|all)\b[^.!?]*"
    r"\b(?:yaadein|yaad|memory|memories)\b",
    re.I,
)

# Bhoolne ke vishay -> preference keys (alias samet, taaki purani
# alias yaad bhi saath mite).
FORGET_TOPICS = {
    "naam": ("naam", ["naam", "name", "mera_naam", "user_name"]),
    "name": ("naam", ["naam", "name", "mera_naam", "user_name"]),
    "rang": ("rang", ["pasand_rang", "pasandida_rang", "nafrat_rang",
                      "favourite_colour", "favorite_color",
                      "disliked_colour", "rang", "colour", "color"]),
    "colour": ("rang", ["pasand_rang", "pasandida_rang", "nafrat_rang",
                        "favourite_colour", "favorite_color",
                        "disliked_colour", "rang", "colour", "color"]),
    "color": ("rang", ["pasand_rang", "pasandida_rang", "nafrat_rang",
                       "favourite_colour", "favorite_color",
                       "disliked_colour", "rang", "colour", "color"]),
    "khana": ("khana", ["pasand_khana", "favourite_food", "favorite_food",
                        "khana", "diet"]),
    "food": ("khana", ["pasand_khana", "favourite_food", "favorite_food",
                       "khana", "diet"]),
    "dish": ("khana", ["pasand_khana", "favourite_food", "favorite_food",
                       "khana", "diet"]),
    "brand": ("brand", ["pasand_brand", "favourite_brand",
                        "favorite_brand", "brand"]),
    "budget": ("budget", ["budget", "budget_max", "max_budget",
                          "budget_limit", "kharcha_limit"]),
    "sheher": ("sheher", ["sheher", "city", "current_city"]),
    "city": ("sheher", ["sheher", "city", "current_city"]),
    "bhasha": ("bhasha", ["bhasha", "pasand_bhasha", "language",
                          "preferred_language"]),
    "language": ("bhasha", ["bhasha", "pasand_bhasha", "language",
                            "preferred_language"]),
    "kaam": ("kaam", ["kaam"]),
    "job": ("kaam", ["kaam"]),
    "size": ("size", ["shoe_size", "jute_size", "footwear_size"]),
    "allergy": ("allergy", ["allergy"]),
    "diet": ("khana", ["pasand_khana", "favourite_food", "favorite_food",
                       "khana", "diet"]),
    "shakahari": ("khana", ["pasand_khana", "favourite_food",
                            "favorite_food", "khana", "diet"]),
}


def detect_command(message: str) -> Tuple[Optional[str], Optional[str]]:
    """(command, fact_or_topic) — command: remember/forget/None.

    forget par dusra hissa vishay ka label hai ("naam"/"rang"/"sab"),
    ya None jab saaf na ho ki kya bhoolna hai. remember par dusra
    hissa yaad rakhne wali baat hai, khaali ho to None.
    """
    text = " ".join(str(message or "").split())
    if not text:
        return None, None
    low = text.casefold()
    if _FORGET.search(low):
        if _FORGET_ALL.search(low):
            return "forget", "sab"
        for word in _tokens(low):
            topic = FORGET_TOPICS.get(word.casefold())
            if topic:
                return "forget", topic[0]
        return "forget", None
    match = _REMEMBER_PREFIX.match(text) or _REMEMBER_SUFFIX.match(text)
    if match:
        fact = match.group(1).strip(" .!?,;:")
        fact = re.sub(r"^(?:ki|that)\s+", "", fact, flags=re.I)
        fact = re.sub(
            r"[,\s]+(?:ye|yeh|is)\s+baat(?:\s+ko)?\s*$", "", fact, flags=re.I
        ).strip(" .!?,;:")
        return "remember", fact or None
    return None, None


def remembered_fact_key(fact: str) -> str:
    """Boli hui yaad ki sthir key — wahi baat dobara bole to wahi row."""
    digest = hashlib.sha256(
        " ".join(fact.casefold().split()).encode("utf-8")
    ).hexdigest()[:12]
    return f"boli_hui_yaad_{digest}"


def is_question(message: str) -> bool:
    text = " ".join(str(message or "").split())
    if text.endswith("?"):
        return True
    first = text.casefold().split(" ", 1)[0] if text else ""
    return first in {
        "kya", "kaise", "kyun", "kyu", "kab", "kahan", "kaun", "kitna",
        "kitni", "kis", "what", "why", "how", "when", "where", "who",
    }


def is_third_person(low: str) -> bool:
    """Baat me dusre bande ka hissa hai ("meri behen ko...",
    "usne kaha...") — summary me woh apni baat bankar nahi jayegi."""
    return any(
        _REPORTED.search(clause.casefold())
        or _THIRD_CLAUSE.search(clause.casefold())
        for clause in _clauses(low)
    )
