"""Travel saathi (YATRA): Hinglish yatra samajh + on-the-spot page study.

Niyam pakke hain:
- Samajh wahi jo user ne bola. Route/tareekh/mode adhura ho to
  clarification sawaal, andaza kabhi nahi ("5000 ke andar flight" me
  kahan se/kahan/kab khaali rahega, guess nahi hoga).
- Ye module sirf samajhta hai aur structured slots deta hai. Complete
  proposal par bhi sirf yatra plan/options search ka proposal banta
  hai (brain me ``create_travel_plan`` + confirmation); booking ya
  payment yahan se kabhi nahi hota.
- Page study generic hai: kisi fixed site ki list par nirbhar nahi.
  Anjaane dhanche wale train/flight/hotel page ke HTML se wahi
  options nikalte hain jo page par asal me likhe hain — naam, samay,
  duration, daam, rating invent kabhi nahi hote; jo page par nahi hai
  wo khaali (None) rehta hai aur compare me seema saaf boli jati hai.
- Emergency yahan nahi dekhi jati — wo hamesha isse pehle chalti hai.
"""

import calendar as _calendar
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from shopping_ai.calendar_saathi import IST

TRAVEL_MODES = ("train", "flight", "hotel")

_MODE_WORDS = {
    "train": ("train", "rail"),
    "flight": ("flight", "plane", "udaan", "hawai jahaz", "hawai jahaaz"),
    # Layman hotel: "Goa me rukne ki jagah chahiye" hotel hi hai.
    "hotel": ("hotel", "resort", "hostel", "rukne ki jagah", "thaharne ki jagah"),
}
_WEEKDAYS = {
    "somvaar": 0,
    "somwar": 0,
    "monday": 0,
    "mangalvaar": 1,
    "mangalwar": 1,
    "tuesday": 1,
    "budhvaar": 2,
    "budhwar": 2,
    "wednesday": 2,
    "guruvaar": 3,
    "guruwar": 3,
    "thursday": 3,
    "shukravaar": 4,
    "shukrawar": 4,
    "friday": 4,
    "shanivaar": 5,
    "shaniwar": 5,
    "saturday": 5,
    "ravivaar": 6,
    "raviwar": 6,
    "itvaar": 6,
    "itwar": 6,
    "sunday": 6,
}
_MONTHS = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sept": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}
_NUMBER_WORDS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "char": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "chhah": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "barah": 12,
}
# Shahar ke naam me ye shabd nahi hote; route capture se hataye jate hain.
_CITY_STOP = (
    {
        "aaj",
        "kal",
        "parso",
        "parson",
        "narso",
        "subah",
        "dopahar",
        "shaam",
        "sham",
        "raat",
        "train",
        "flight",
        "hotel",
        "resort",
        "hostel",
        "plane",
        "rail",
        "chahiye",
        "chaiye",
        "dikhao",
        "dikhaoo",
        "batao",
        "jana",
        "jaana",
        "hai",
        "hoga",
        "ke",
        "liye",
        "me",
        "mein",
        "tak",
        "se",
        "log",
        "aadmi",
        "yatri",
        "budget",
        "andar",
        "rupaye",
        "rupay",
        "bus",
        "taxi",
        "cab",
        "saath",
        "parivaar",
        "aayega",
        "aayegi",
        "kharcha",
        "safar",
        "plan",
        "banao",
        "bana",
        "karni",
        "karna",
        "dekh",
        "do",
        "ghumana",
        "ghumane",
        "le",
        "bacchon",
        "bacche",
        "mummy",
        "papa",
        "rukna",
        "rukenge",
        "kab",
        "padegi",
        "sasti",
        "sasta",
        "book",
        "nahi",
        "bas",
        "daam",
        "please",
        "plz",
        "bhai",
        "mujhe",
        "hum",
        "main",
        "mera",
        "meri",
        "wala",
        "wali",
        "wale",
        "accha",
        "achha",
        "best",
        "tareekh",
        "tarikh",
        "din",
        "wapas",
        "wapsi",
        "return",
        "karo",
        "kar",
        "dena",
        "search",
        "yatra",
        "ghoomne",
        "ghumne",
        "stay",
        "ticket",
        "koi",
        "aur",
        "ya",
        "to",
        "phir",
        "pehle",
        "baad",
        "ghar",
        "yahan",
        "yaha",
        "wahan",
        "waha",
        "arre",
        "are",
        "nahin",
        "mat",
        "ko",
        "ka",
        "ki",
        "ek",
        "teen",
        "chaar",
        "paanch",
        "chhe",
        "saat",
        "aath",
        "nau",
        "das",
        "agle",
        "is",
        "iss",
        "hafte",
        "hafta",
        "mahine",
        "mahina",
        "kam",
        "zyada",
        "upar",
        "neeche",
        "max",
        "maximum",
        "sirf",
        "abhi",
        "jaldi",
        "dhoondho",
        "dhundo",
        "check",
        "in",
        "out",
        "lena",
        "leni",
        "milegi",
        # Roz ke kaam/jagah shahar nahi hain: "daudne jaana hai" yatra nahi.
        "daudne",
        "khane",
        "peene",
        "padhne",
        "sone",
        "khelne",
        "nahane",
        "bazaar",
        "school",
        "college",
        "kaam",
        "dukaan",
        "market",
        "gym",
        "park",
        "par",
        "running",
        "jogging",
        "walking",
        "swimming",
        "shopping",
        "workout",
        "exercise",
        "office",
        "milega",
        "hogi",
        "walaa",
        "paas",
        "doctor",
        "hospital",
        "rukega",
        "kaise",
        "jaun",
        "jaau",
        "station",
        "door",
        "jaane",
        "tum",
        "kitni",
        "mann",
        "aas",
        "samjhao",
        "tareeka",
        "dhund",
        "sakte",
        "wahi",
        "usi",
        "yehi",
        "wohi",
        "pakka",
        "ab",
        "options",
        "time",
        "chhodo",
        "baat",
        "bill",
        "yaar",
        "suno",
        "dekho",
        # Shart/kriya shabd shahar nahi: "agar hotel Jaipur me",
        # "hotel dekhna Jaipur me", "party me jaana hai",
        # "4 log jaayenge, Delhi se Agra".
        "agar",
        "jab",
        "dekhna",
        "dekhni",
        "party",
        "shaadi",
        "shadi",
        "interview",
        "meeting",
        "jaayenge",
        "jayenge",
        "jaunga",
        "jaungi",
        "jayegi",
        "jayega",
        "mile",
        "bhi",
        "class",
        "dawai",
        # Aam jagah shahar ka naam nahi hai: "gaon jana hai" par
        # destination "Gaon" invent nahi hoga, sawaal poochhenge.
        "gaon",
        "ganv",
        "village",
        "shehar",
        "shahar",
        "jagah",
        "rukne",
        "thaharne",
    }
    | set(_WEEKDAYS)
    | set(_MONTHS)
)


@dataclass
class TravelUnderstanding:
    intent: str = "travel_search"
    negated: bool = False
    correction: bool = False
    slots: dict = field(default_factory=dict)
    understood: str = "Samajh gaya."
    clarification: str | None = None
    complete: bool = False  # confirmation ke liye tayyar plan proposal hai


def _norm(message: str) -> str:
    from shopping_ai.brain import normalize_hinglish

    # Normalize shahar ka naam bade akshar se deta hai (दिल्ली ->
    # Delhi); casefold bina _clean_city ka [a-z] pehla akshar
    # kha jata tha aur origin "Elhi" ban jata tha.
    return normalize_hinglish(message).casefold().strip(" .!?।")


def _num(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)


def _clean_city(raw: str, *, from_end: bool) -> str | None:
    """Capture hue shabdon se shahar ka naam; stopword kinare se hatao."""
    words = [w.casefold() for w in re.findall(r"[a-zA-Z]+", raw)]
    if from_end:
        while words and words[-1] in _CITY_STOP:
            words.pop()
        words = words[-2:]
        while words and words[0] in _CITY_STOP:
            words.pop(0)
    else:
        kept = []
        for word in words:
            if word in _CITY_STOP:
                if kept:
                    break
                continue
            kept.append(word)
            if len(kept) == 2:
                break
        words = kept
    if not words or any(w in _CITY_STOP for w in words):
        return None
    return " ".join(w[:1].upper() + w[1:] for w in words)


def _mode_mentions(text: str) -> list[tuple[int, str]]:
    found = []
    for mode, words in _MODE_WORDS.items():
        for word in words:
            for match in re.finditer(rf"\b{re.escape(word)}\b", text):
                found.append((match.start(), mode))
    return sorted(found)


def _apply_corrections(text: str) -> tuple[str, bool]:
    """ "X nahi Y" me X wala hissa hatao, Y jeet-ta hai.

    Sirf tab jab badlaav saaf hai (dusri value asal me boli gayi ho);
    warna text waisa hi rehta hai aur negation wala raasta chalta hai.
    """
    correction = bool(
        re.search(r"\b(arre nahi|are nahi|nahi nahi|mera matlab|galat|badal do)\b", text)
    )
    mode_alt = r"(?:train|flight|hotel|resort|hostel|plane|rail)"
    # "train nahi flight chahiye" / "train nahi chahiye, flight dikhao"
    fixed = re.sub(
        rf"\b{mode_alt}\s+(?:nahi|nahin)\s*,?\s*(?:chahiye\s*,?\s*)?(?={mode_alt}\b)",
        " ",
        text,
    )
    fixed = re.sub(
        rf"\b{mode_alt}\s+(?:nahi|nahin)\s+chahiye\s*,?\s*(?=[^,]*\b{mode_alt}\b)",
        " ",
        fixed,
    )
    # "agra nahi jaana, lucknow se nagpur jaana hai" — pehla shahar
    # mana hai, dusra route jeet-ta hai.
    fixed = re.sub(
        r"\b[a-z]+(?:\s+[a-z]+)?\s+(?:nahi|nahin)\s+(?:jaana|jana)\s*,\s*"
        r"(?=[a-z]+(?:\s+[a-z]+)?\s+se\s+[a-z]+)",
        " ",
        fixed,
    )
    # "delhi se nahi, mumbai se jaipur" — dusra route ho tabhi pehla hatao.
    fixed = re.sub(
        r"\b[a-z]+(?:\s+[a-z]+)?\s+se\s+(?:nahi|nahin)\s*,?\s*"
        r"(?=[a-z]+(?:\s+[a-z]+)?\s+se\s+[a-z]+)",
        " ",
        fixed,
    )
    # "kal nahi parso" / "kal nahi 28 tareekh"
    fixed = re.sub(
        r"\b(?:aaj|kal|parso|parson|narso)\s+(?:nahi|nahin)\s*,?\s*"
        r"(?=(?:aaj|kal|parso|parson|narso)\b|\d)",
        " ",
        fixed,
    )
    # "2 log nahi 3 log"
    fixed = re.sub(
        r"\b(?:\d+|ek|do|teen|chaar|paanch)\s+(?:log|aadmi|yatri|passengers?)\s+"
        r"(?:nahi|nahin)\s*,?\s*(?=(?:\d+|ek|do|teen|chaar|paanch)\s+"
        r"(?:log|aadmi|yatri|passengers?)\b)",
        " ",
        fixed,
    )
    # "train ki jagah flight dekho" — pehla mode hatao, dusra jeet-ta hai.
    fixed = re.sub(
        rf"\b{mode_alt}\s+ki\s+jagah\s+(?={mode_alt}\b)",
        " ",
        fixed,
    )
    # "Jaipur nahi Udaipur jaana hai" / "Jaipur nahi, Udaipur jana
    # hai" — pehla shahar mana, dusra destination. Comma wala roop
    # pehle ulta route bana deta tha.
    fixed = re.sub(
        r"\b[a-z]+\s+(?:nahi|nahin)\s*,?\s*(?=[a-z]+\s+(?:jaana|jana)\s+hai\b)",
        " ",
        fixed,
    )
    # "nahi Jaipur nahi, Udaipur jana hai Delhi se" — shuru wala
    # mana shahar bhi hatao.
    fixed = re.sub(
        r"^\s*(?:nahi|nahin)\s+[a-z]+\s+(?:nahi|nahin)\s*,?\s*"
        r"(?=[a-z]+\s+(?:jaana|jana)\s+hai\b)",
        " ",
        fixed,
    )
    # "5000 nahi 8000 tak"
    fixed = re.sub(r"\b\d[\d,]*\s+(?:nahi|nahin)\s*,?\s*(?=\d)", " ", fixed)
    # "2 din nahi 3 din" (hotel nights)
    fixed = re.sub(
        r"\b(?:\d+|ek|do|teen|chaar|paanch)\s+(?:din|raat|nights?)\s+"
        r"(?:nahi|nahin)\s*,?\s*(?=(?:\d+|ek|do|teen|chaar|paanch)\s+"
        r"(?:din|raat|nights?)\b)",
        " ",
        fixed,
    )
    if fixed != text:
        correction = True
    return " ".join(fixed.split()), correction


def _negated_mode(text: str) -> str | None:
    """Mana kiya gaya mode: "train mat dikhao" / "hotel nahi chahiye".

    Budget wali "nahi" ("5000 se zyada nahi") mana karna nahi hai —
    isliye mode ke saath dikhao/chahiye/book jaisa kriya shabd chahiye.
    """
    mode_alt = r"(train|flight|hotel|resort|hostel|plane|rail)"
    match = re.search(
        rf"\b{mode_alt}\b\s*(?:mat|nahi|nahin)\b\s*"
        r"(?:dikhao|dikhaoo|chahiye|chaiye|book|karna|lena|leni|karni)?\b",
        text,
    ) or re.search(
        rf"\b(?:mat|nahi|nahin)\s+(?:dikhao|dikhaoo|book\s+karo|lena)\s+{mode_alt}\b",
        text,
    )
    if not match:
        return None
    word = match.group(1)
    for mode, words in _MODE_WORDS.items():
        if word in words:
            return mode
    return None


@dataclass
class _DateHit:
    day: date
    start: int
    end: int


def _upcoming_day_of_month(today: date, day: int) -> date | None:
    for offset in range(0, 14):
        year = today.year + (today.month - 1 + offset) // 12
        month = (today.month - 1 + offset) % 12 + 1
        if day > _calendar.monthrange(year, month)[1]:
            continue
        candidate = date(year, month, day)
        if candidate >= today:
            return candidate
    return None


def _parse_dates(text: str, today: date) -> tuple[list[_DateHit], str | None]:
    """Saari tareekh mentions (position ke saath); galat par problem."""
    hits: list[_DateHit] = []
    problem = None
    spans: list[tuple[int, int]] = []

    def add(day: date, start: int, end: int) -> None:
        if any(start < e and end > s for s, e in spans):
            return
        spans.append((start, end))
        hits.append(_DateHit(day, start, end))

    # ISO / numeric: 2026-12-28, 28/12/2026, 28-12-2026
    for match in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            problem = "Ye tareekh sahi nahi lag rahi. Sahi tareekh batao?"
            continue
        if day < today:
            problem = f"{day.strftime('%d %b %Y')} beet chuka hai. Aane wali tareekh batao?"
            continue
        add(day, match.start(), match.end())
    for match in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", text):
        try:
            day = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        except ValueError:
            problem = "Ye tareekh sahi nahi lag rahi. Sahi tareekh batao?"
            continue
        if day < today:
            problem = f"{day.strftime('%d %b %Y')} beet chuka hai. Aane wali tareekh batao?"
            continue
        add(day, match.start(), match.end())
    # "28 december (2026)" / "december 28"
    for name, month in _MONTHS.items():
        for match in re.finditer(rf"\b(\d{{1,2}})\s+{name}(?:\s+(\d{{4}}))?\b", text):
            day_num = int(match.group(1))
            year = int(match.group(2)) if match.group(2) else today.year
            try:
                day = date(year, month, day_num)
            except ValueError:
                problem = f"{day_num} tareekh us mahine me hoti hi nahi. Sahi tareekh batao?"
                continue
            if day < today:
                if match.group(2):
                    problem = f"{day.strftime('%d %b %Y')} beet chuka hai. Aane wali tareekh batao?"
                    continue
                try:
                    day = date(year + 1, month, day_num)
                except ValueError:
                    problem = "Sahi tareekh batao?"
                    continue
            add(day, match.start(), match.end())
        for match in re.finditer(rf"\b{name}\s+(?:ki\s+)?(\d{{1,2}})\b", text):
            day_num = int(match.group(1))
            try:
                day = date(today.year, month, day_num)
            except ValueError:
                problem = f"{day_num} tareekh us mahine me hoti hi nahi. Sahi tareekh batao?"
                continue
            if day < today:
                try:
                    day = date(today.year + 1, month, day_num)
                except ValueError:
                    problem = "Sahi tareekh batao?"
                    continue
            add(day, match.start(), match.end())
    # "28 tareekh"
    for match in re.finditer(r"\b(\d{1,2})\s*(?:tareekh|tarikh)\b", text):
        day_num = int(match.group(1))
        if day_num < 1 or day_num > 31:
            problem = f"{day_num} tareekh hoti hi nahi. Sahi tareekh batao?"
            continue
        if re.search(r"\bagle\s+mahine\b", text):
            year = today.year + (1 if today.month == 12 else 0)
            month = 1 if today.month == 12 else today.month + 1
            if day_num > _calendar.monthrange(year, month)[1]:
                problem = "Us mahine me ye tareekh nahi hai. Sahi tareekh batao?"
                continue
            add(date(year, month, day_num), match.start(), match.end())
        else:
            day = _upcoming_day_of_month(today, day_num)
            if day is None:
                problem = "Sahi tareekh batao?"
                continue
            add(day, match.start(), match.end())
    # Beeta kal aane wala kal nahi hai.
    if re.search(r"\b(?:pichhle|pichle|beete|beeta|guzre|guzra)\s+kal\b", text):
        problem = "Ye beeta hua kal hai. Aane wali tareekh batao, jaise kal ya parso?"
    # aaj / kal / parso / narso (beete kal wala kal chhodkar)
    for word, offset in (("narso", 3), ("parso", 2), ("parson", 2), ("kal", 1), ("aaj", 0)):
        for match in re.finditer(rf"\b{word}\b", text):
            if word == "kal" and re.search(
                r"\b(?:pichhle|pichle|beete|beeta|guzre|guzra)\s+$",
                text[: match.start()],
            ):
                continue
            add(today + timedelta(days=offset), match.start(), match.end())
    # Hafta ke din: "somvaar ko", "agle shukravaar"
    for name, weekday in _WEEKDAYS.items():
        for match in re.finditer(rf"\b(?:(agle)\s+)?{name}\b", text):
            delta = (weekday - today.weekday()) % 7
            if match.group(1) and delta == 0:
                delta = 7
            add(today + timedelta(days=delta), match.start(), match.end())
    if not hits and problem is None and re.search(r"\bagle\s+(hafte|mahine)\b", text):
        problem = (
            "Agle hafte/mahine me kis din jana hai? Pakki tareekh batao, "
            "jaise kal, parso ya 28 tareekh."
        )
    hits.sort(key=lambda hit: hit.start)
    # Ek hi tareekh do baar boli gayi ho to ek hi rakho.
    unique: list[_DateHit] = []
    for hit in hits:
        if all(hit.day != kept.day for kept in unique):
            unique.append(hit)
    return unique, problem


def _parse_budget(text: str) -> tuple[Decimal | None, str | None]:
    """Budget sirf bole hue sanket ke saath; tareekh/log ki sankhya nahi."""
    # Negative budget chup-chaap gayab nahi hoga: sawaal banta hai.
    if re.search(
        r"\b(?:budget|max|maximum)\s*(?:hai\s*)?(?:₹|rs\.?|inr)?\s*-\s*\d"
        r"|(?:^|[\s,])-\s*\d[\d,]*\s*(?:rupaye|rupay|tak|ke\s+andar)\b",
        text,
    ):
        return None, "Budget negative nahi hota. Kitne rupaye ke andar chahiye?"
    patterns = (
        # "5 hazar ke andar", "2 lakh tak", "ek hazar"
        (
            r"\b(\d+(?:\.\d+)?|ek|do|teen|chaar|paanch)\s*(hazar|hazaar|thousand|lakh|lac)\b"
            r"(?:\s*(?:rupaye|rupay|ke\s+andar|tak|se\s+kam))?",
            True,
        ),
        # "budget 5000", "max 8000"
        (
            r"\b(?:budget|max|maximum|zyada\s+se\s+zyada)\s*(?:hai\s*)?"
            r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d{1,2})?)",
            False,
        ),
        # "5000 ke andar", "8000 tak", "5000 se kam/neeche/sasti"
        (
            r"\b(\d[\d,]*(?:\.\d{1,2})?)\s*(?:rupaye|rupay)?\s*"
            r"(?:ke\s+andar|tak|se\s+kam|se\s+neeche|se\s+zyada\s+nahi|"
            r"se\s+sasti|se\s+sasta)\b",
            False,
        ),
        # "₹5000", "rs 5000", "5000 rupaye"
        (
            r"(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d{1,2})?)"
            r"|\b(\d[\d,]*(?:\.\d{1,2})?)\s*(?:₹|rupaye|rupay)\b",
            False,
        ),
    )
    for pattern, scaled in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        raw = match.group(1) or (match.group(2) if match.re.groups >= 2 else None)
        if raw is None:
            continue
        try:
            if raw in _NUMBER_WORDS:
                value = Decimal(_NUMBER_WORDS[raw])
            else:
                value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if scaled:
            unit = match.group(2)
            value *= Decimal(100000) if unit in ("lakh", "lac") else Decimal(1000)
        if value <= 0:
            return None, "Budget sahi nahi lag raha. Kitne rupaye ke andar chahiye?"
        return value, None
    return None, None


def _parse_travellers(text: str) -> tuple[int | None, str | None]:
    # "2.5 log" / "-2 log": aadha ya negative aadmi nahi hota,
    # "5" uthakar travellers banana galat tha.
    if re.search(
        r"-?\d+\.\d+\s*(?:logon|logo|log|aadmi|yatri|passengers?|adults?|bande|seats?)\b"
        r"|-\d+\s*(?:logon|logo|log|aadmi|yatri|passengers?|adults?|bande|seats?)\b",
        text,
    ):
        return None, "Kitne log jayenge, sahi sankhya batao?"
    match = re.search(
        r"\b(\d+|ek|do|teen|chaar|paanch|chhe|saat|aath|nau|das)\s+"
        r"(?:logon|logo|log|aadmi|yatri|passengers?|adults?|bande|seat|seats)\b",
        text,
    ) or re.search(r"\bhum\s+(\d+|do|teen|chaar|paanch)\s+(?:hain|hai|log)\b", text)
    if not match:
        kul = re.search(r"\bkul\s+(\d+|ek|do|teen|chaar|paanch|chhe|saat|aath)\b", text)
        if kul:
            count = _num(kul.group(1))
            if count and 1 <= count <= 50:
                return count, None
        return None, None
    count = _num(match.group(1))
    if count is None or count < 1 or count > 50:
        return None, "Kitne log jayenge, sahi sankhya batao?"
    return count, None


def _parse_nights(text: str) -> tuple[int | None, str | None]:
    # "2.5 raat" / "-2 raat": aadhi ya negative raat nahi hoti.
    if re.search(
        r"-?\d+\.\d+\s*(?:din|raat|raatein|nights?)\b"
        r"|-\d+\s*(?:din|raat|raatein|nights?)\b",
        text,
    ):
        return None, "Kitni raat rukna hai, sahi sankhya batao?"
    match = re.search(
        r"\b(\d+|ek|do|teen|chaar|paanch|chhe|saat|aath|nau|das)\s+"
        r"(?:din|raat|raatein|nights?)\b",
        text,
    )
    if match:
        count = _num(match.group(1))
        if count is None or count < 1 or count > 90:
            return None, "Kitni raat rukna hai, sahi sankhya batao?"
        return count, None
    if re.search(r"\b(?:ek|1)\s+(?:hafte|hafta)\b", text):
        return 7, None
    return None, None


def _route(text: str) -> tuple[str | None, str | None]:
    """ "Delhi se Jaipur" wala route; budget wala "se kam" route nahi.

    Har "se" ko alag se dekho: "flight se jaana hai Mumbai se Pune" me
    pehla "se" mode ka hai, dusra asal route hai. Greedy capture pehle
    match me dusra route nigal jata tha, isliye overlapping scan hai.
    """
    for match in re.finditer(r"\bse\s+", text):
        # "flight miss ho jayegi, Mumbai se Delhi" me origin comma ke
        # baad hai; pehle wale clause ka kriya shabd shahar nahi banta.
        before = text[: match.start()].rsplit(",", 1)[-1]
        origin = _clean_city(before, from_end=True)
        destination = _clean_city(text[match.end() :], from_end=False)
        if origin and destination:
            return origin, destination
    return None, None


def _destination_only(text: str, mode: str | None) -> str | None:
    patterns = (
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+me(?:in)?\s+"
        r"(?:\w+\s+){0,4}?(?:hotel|resort|hostel|rukna|rukne|thaharna|stay)\b",
        r"\b(?:hotel|resort|hostel)\s+(?:in|me|mein)\s+([a-z]+(?:\s+[a-z]+){0,2})",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+ke\s+liye\s+"
        r"(?:train|flight|hotel|ticket|hawai\s+jahaz|hawai\s+jahaaz|rail)\b",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:hotel|resort|hostel)\s+"
        r"(?:chahiye|chaiye|dikhao|book)\b",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:jana|jaana)\s+hai\b",
        # Ulta kram: "parso jana hai Delhi" — shahar baad me hai.
        r"\b(?:jana|jaana)\s+hai\s+([a-z]+(?:\s+[a-z]+){0,2})",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:ghoomne|ghumne)\b",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:hotel|resort|hostel)\b",
        # "Goa ki flight" / "Jaipur ki train": shahar hi destination hai.
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:ki|ka)\s+(?:train|flight|ticket)\b",
        # "Jaipur train dekhni hai" — shahar destination hai.
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+(?:train|flight)\s+"
        r"(?:dekhni|dekhna|dikhao|chahiye)\b",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+ka\s+plan\b",
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+ghumana\b",
        r"\b(?:taxi|cab|bus)\b[^,]{0,30}?\b([a-z]+(?:\s+[a-z]+){0,2})\s+ke\s+liye\b",
        # "hotel book kar do Jaipur me kal se": hotel pehle, shahar baad me.
        r"\b(?:hotel|resort|hostel)\b[^,]{0,30}?\b([a-z]+(?:\s+[a-z]+){0,2})\s+me(?:in)?\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            city = _clean_city(match.group(1), from_end=True)
            if city:
                return city
    return None


def _origin_only(text: str) -> str | None:
    match = re.search(
        r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+se\s+"
        r"(?:train|flight|jana|jaana|hotel|ticket|kaise)\b",
        text,
    )
    if match:
        return _clean_city(match.group(1), from_end=True)
    # Aakhir me bola origin: "Udaipur jana hai Delhi se" — peeche
    # chipka "Delhi se" bhi origin hai, gayab nahi hoga.
    match = re.search(r"\b([a-z]+(?:\s+[a-z]+){0,2})\s+se\s*$", text.strip())
    if match:
        return _clean_city(match.group(1), from_end=True)
    return None


def _fmt_day(day: date, today: date) -> str:
    label = day.strftime("%d %b %Y")
    diff = (day - today).days
    if diff == 0:
        return f"aaj ({label})"
    if diff == 1:
        return f"kal ({label})"
    if diff == 2:
        return f"parso ({label})"
    return label


def _summary(slots: dict, today: date) -> str:
    parts = []
    mode = slots.get("travel_mode")
    if mode:
        parts.append({"train": "train", "flight": "flight", "hotel": "hotel"}[mode])
    if slots.get("origin") and slots.get("destination"):
        parts.append(f"{slots['origin']} se {slots['destination']}")
    elif slots.get("destination"):
        parts.append(slots["destination"])
    elif slots.get("origin"):
        parts.append(f"{slots['origin']} se")
    if slots.get("travel_date"):
        parts.append(_fmt_day(date.fromisoformat(slots["travel_date"]), today))
    if slots.get("return_date"):
        parts.append("wapsi " + _fmt_day(date.fromisoformat(slots["return_date"]), today))
    if slots.get("nights"):
        parts.append(f"{slots['nights']} raat")
    if slots.get("travellers"):
        parts.append(f"{slots['travellers']} log")
    if slots.get("budget_inr") is not None:
        parts.append(f"budget {slots['budget_inr']} INR ke andar")
    return ", ".join(parts)


def understand_travel(message: str, *, now: datetime | None = None) -> TravelUnderstanding | None:
    """Yatra ki baat hai to structured samajh, warna None.

    Emergency yahan nahi dekhi jati — wo hamesha isse pehle chalti hai.
    """
    text = _norm(message)
    if not text:
        return None
    now = (now or datetime.now(IST)).astimezone(IST)
    today = now.date()

    # Dusri skill ki seedhi baat yatra nahi hai.
    if re.search(r"\b(yaad\s+dila\w*|reminder)\b", text):
        return None
    if re.search(r"\b(toy|khilona|game)\b", text) and re.search(r"\b(train|flight|plane)\b", text):
        return None
    if re.search(r"\bflight\s+mode\b", text):
        return None
    if re.search(r"\bhostel\s+(?:fees|form)\b", text):
        return None
    if (
        re.search(r"\bhotel\b", text)
        and re.search(r"\bkhana\b", text)
        and not re.search(r"\b(rukna|stay|kamra|room|check)\b", text)
    ):
        return None
    # Beeti yatra ki kahani search nahi hai.
    past_story = r"\b(gaya\s+tha|gayi\s+thi|aa\s+gaya|ghoom\s+aaya|ghum\s+aaya)\b"
    if re.search(past_story, text) and not re.search(
        r"\b(chahiye|dikhao|jana\s+hai|jaana\s+hai)\b", text
    ):
        return None
    # Train/hotel ki jaankari (status/number) search proposal nahi hai.
    info_cue = r"\b(late|status|kab\s+aayegi|kab\s+aayega|number\s+batao|phone)\b"
    if re.search(info_cue, text) and not re.search(
        r"\b(chahiye|dikhao|book|jana\s+hai|jaana\s+hai)\b", text
    ):
        return None

    # Bina mode ke route: "Mumbai se Pune jaane ka sasta tareeka"
    if not _mode_mentions(text) and re.search(
        r"\b[a-z]+\s+se\s+[a-z]+\s+(?:jaane|jana|jaana)\b", text
    ):
        pass
    elif not _mode_mentions(text) and not re.search(
        r"\b(ghumne|ghoomne|yatra|safar|trip|plan banao)\b", text
    ):
        # Mode/route/yatra ka koi sanket nahi to travel nahi hai;
        # aage ka gate bhi yahi dekhta hai, yahan sirf saaf rakho.
        pass
    text, correction = _apply_corrections(text)
    # Bus/taxi/cab yatra hai par supported mode nahi: mode invent
    # nahi hoga, seema saaf bolkar train/flight/hotel poochhenge.
    unsupported = re.search(r"\b(bus|taxi|cab)\b", text)
    if unsupported and not _mode_mentions(text):
        route_o, route_d = _route(text)
        dest = route_d or _destination_only(text, None)
        slots = {}
        if route_o:
            slots["origin"] = route_o
        if dest:
            slots["destination"] = dest
        hits_u, _ = _parse_dates(text, today)
        if hits_u:
            slots["travel_date"] = hits_u[0].day.isoformat()
        travellers_u, _ = _parse_travellers(text)
        if travellers_u:
            slots["travellers"] = travellers_u
        return TravelUnderstanding(
            correction=correction,
            slots=slots,
            understood=(
                f"Samajh gaya, {unsupported.group(1)} se jana hai. "
                "Main abhi train, flight aur hotel ka plan bana sakta hoon, "
                f"{unsupported.group(1)} ka nahi — ye seema saaf bol raha hoon."
            ),
            clarification=(
                f"{unsupported.group(1).title()} ka plan main nahi bana sakta. "
                "Train, flight ya hotel me se kuch dekhun kya?"
            ),
        )
    if unsupported and _mode_mentions(text):
        # "train nahi, bus se jaana hai": bus haan hai, train mana hai.
        # Supported mode jeetna jhooth hoga; seema wala raasta lo.
        if re.search(r"\b(?:train|flight|hotel)\s+(?:nahi|nahin|mat)\b", text):
            route_o, route_d = _route(text)
            slots = {}
            if route_o:
                slots["origin"] = route_o
            if route_d:
                slots["destination"] = route_d
            hits_u, _ = _parse_dates(text, today)
            if hits_u:
                slots["travel_date"] = hits_u[0].day.isoformat()
            return TravelUnderstanding(
                correction=True,
                slots=slots,
                understood=(
                    "Samajh gaya, train nahi, bus se jana hai. Main abhi "
                    "train, flight aur hotel ka plan bana sakta hoon, bus ka nahi."
                ),
                clarification="Bus ka plan main nahi bana sakta. Train ya flight dekhun kya?",
            )
    mentions = _mode_mentions(text)
    modes = []
    for _pos, mode in mentions:
        if mode not in modes:
            modes.append(mode)
    route_origin, route_destination = _route(text)
    yatra_cue = bool(
        re.search(
            r"\b(yatra|safar|trip|travel|ghoomne|ghumne|jana\s+hai|jaana\s+hai|"
            r"rukna|stay|ticket|jaane ka|tareeka dhund|plan banao)\b",
            text,
        )
    )
    if not modes and not (yatra_cue and (route_origin or _destination_only(text, None))):
        if not re.search(r"\bplan\s+(?:bana\s+do|banao)\b", text):
            return None
    # Bina mode ke doctor/email ki baat unhi skills ki hai.
    if not modes and re.search(r"\b(doctor|hospital|appointment|email|mail)\b", text):
        return None

    # "travel plan abhi mat banao, sirf train ka time bata do": plan
    # mana hai, jaankari haan hai. Route/mode slots rehte hain,
    # proposal nahi banta, sawaal bhi nahi.
    if re.search(r"\b(?:travel\s+)?plan\s+(?:abhi\s+)?(?:mat|nahi)\s+banao\b", text):
        route_o, route_d = _route(text)
        mode_m = _mode_mentions(text)
        slots = {}
        if mode_m:
            slots["travel_mode"] = mode_m[0][1]
        if route_o:
            slots["origin"] = route_o
        if route_d:
            slots["destination"] = route_d
        return TravelUnderstanding(
            negated=True,
            correction=correction,
            slots=slots,
            understood="Samajh gaya, travel plan nahi banana, sirf jaankari batani hai.",
        )
    # Cancel/refund: yahan se kuch cancel nahi hota, action kabhi nahi.
    if re.search(r"\b(cancel|refund)\b", text):
        slots = {"travel_mode": modes[0]} if len(modes) == 1 else {}
        return TravelUnderstanding(
            negated=True,
            correction=correction,
            slots=slots,
            understood=(
                "Samajh gaya, cancel/refund ki baat hai. Main yahan se "
                "booking cancel nahi kar sakta aur koi naya plan bhi "
                "nahi bana raha."
            ),
        )

    negated_mode = _negated_mode(text)
    whole_negated = bool(
        re.search(r"\b(yatra|safar|trip)\s+(?:nahi|nahin)\s+(?:karni|karna)\b", text)
        or re.search(r"\b(?:jana|jaana)\s+(?:nahi|nahin)\s+hai\b", text)
    )
    if negated_mode and len(modes) <= 1 or whole_negated:
        mode = negated_mode or (modes[0] if modes else None)
        slots = {"travel_mode": mode} if mode else {}
        label = {"train": "train", "flight": "flight", "hotel": "hotel"}.get(mode, "yatra")
        return TravelUnderstanding(
            negated=True,
            correction=correction,
            slots=slots,
            understood=f"Samajh gaya, {label} nahi dikhana hai. Koi action nahi hoga.",
        )
    partial_negated = bool(re.search(r"\bbina\s+poochhe\b[^,]*\bbook\s+(?:mat|nahi)\b", text))
    if negated_mode and len(modes) > 1:
        # Ek mode mana, dusra haan: mana wala hatao, haan wala chalta hai.
        # "train nahi flight" direct badlaav correction hai (negated
        # False); "train mat dekho, flight dekho" / "flight nahi leni"
        # kriya-mana partial negation hai (negated True, correction
        # False) aur haan wale ka proposal banta hai.
        modes = [m for m in modes if m != negated_mode]
        if re.search(
            r"\b(?:train|flight|hotel)\s+(?:mat|nahi|nahin)\s+"
            r"(?:dekho|dikhao|dikhaoo|lena|leni|karna|karni|book)\b",
            text,
        ):
            partial_negated = True
            correction = False
        else:
            correction = True

    slots: dict = {}
    problem = None
    if (
        len(modes) > 1
        and re.search(r"\b(agar|jab)\b", text)
        and re.search(r"\b(nahi to|warna)\b", text)
    ):
        # Shart wala pehla mode asal hai, dusra sirf vikalp hai:
        # "agar train me seat mile to plan banao, nahi to flight dekho".
        modes = modes[:1]
    if len(modes) == 1:
        slots["travel_mode"] = modes[0]
    elif len(modes) > 1:
        if set(modes) == {"train", "hotel"} and re.search(
            r"\b(dono ka plan|plan ek saath|hotel bhi)\b", text
        ):
            slots["travel_mode"] = "train"
        else:
            labels = {"train": "train", "flight": "flight", "hotel": "hotel"}
            problem = (
                "Ek baar me ek hi cheez ka plan banega: pehle "
                + " ya ".join(labels[m] for m in modes)
                + "? Saaf bata do."
            )

    origin, destination = route_origin, route_destination
    if destination is None:
        destination = _destination_only(text, slots.get("travel_mode"))
    if origin is None:
        origin = _origin_only(text)
    if origin:
        slots["origin"] = origin
    if destination:
        slots["destination"] = destination
    if origin and destination and origin.casefold() == destination.casefold():
        problem = problem or (
            f"{origin} se {destination} to ek hi shahar hai. Kahan se kahan jana hai, saaf batao?"
        )
        slots.pop("destination", None)

    hits, date_problem = _parse_dates(text, today)
    problem = problem or date_problem
    return_hit = None
    wapsi = re.search(r"\b(wapas|wapsi|return|lautna|lautenge|aana\s+jana)\b", text)
    wapsi_without_date = False
    if wapsi:
        # Wapsi ki tareekh usi clause me ho tabhi return hai. "wapas aane
        # ki train bhi dikhao, Delhi se Jaipur kal jaana hai" me kal
        # jaane ki tareekh hai, wapsi ki nahi — use churao mat.
        clause_end = len(text)
        for sep in (",", ";"):
            idx = text.find(sep, wapsi.start())
            if idx != -1:
                clause_end = min(clause_end, idx)
        after = [hit for hit in hits if wapsi.start() < hit.start < clause_end]
        before = [hit for hit in hits if hit not in after]
        if not after and len(hits) >= 2:
            # "kal jaana parso wapas": wapsi ki tareekh shabd se pehle
            # hai, jaane ki usse pehle wali. Dusri tareekh wapsi hai.
            clause_start = (
                max(
                    text.rfind(",", 0, wapsi.start()),
                    text.rfind(";", 0, wapsi.start()),
                )
                + 1
            )
            near = [hit for hit in hits if clause_start <= hit.start < wapsi.start()]
            if len(near) >= 2:
                after = [near[-1]]
                before = [hit for hit in hits if hit not in after]
        if after:
            return_hit = after[0]
            hits = before
        elif not re.search(r"\b(wapas|wapsi|return)\b[^,]*\b\d", text):
            wapsi_without_date = True
    travel_day = hits[0].day if hits else None
    if return_hit is None and len(hits) > 1:
        if slots.get("travel_mode") == "hotel":
            return_hit = hits[1]
        else:
            problem = problem or (
                "Do tareekh boli hain. Dusri tareekh wapsi ki hai kya? "
                "Saaf bata do, andaza nahi lagaunga."
            )
    if travel_day:
        slots["travel_date"] = travel_day.isoformat()
    if return_hit:
        if travel_day and return_hit.day < travel_day:
            problem = problem or ("Wapsi ki tareekh jane se pehle ki hai. Sahi tareekh batao?")
        elif travel_day and return_hit.day == travel_day and slots.get("travel_mode") == "hotel":
            problem = problem or (
                "Hotel me wapsi/check-out jane wale din hi nahi ho sakta. Kitni raat rukna hai?"
            )
        else:
            slots["return_date"] = return_hit.day.isoformat()

    travellers, travellers_problem = _parse_travellers(text)
    problem = problem or travellers_problem
    if travellers is not None:
        slots["travellers"] = travellers

    if True:
        nights, nights_problem = _parse_nights(text)
        problem = problem or nights_problem
        if (
            nights is None
            and slots.get("travel_mode") == "hotel"
            and travel_day
            and return_hit
            and return_hit.day > travel_day
        ):
            nights = (return_hit.day - travel_day).days
        if (
            nights is not None
            and travel_day
            and return_hit
            and (return_hit.day - travel_day).days != nights
        ):
            problem = problem or (
                f"Tareekh se {(return_hit.day - travel_day).days} raat banti hai, "
                f"par tumne {nights} raat kaha. Kaunsa sahi hai?"
            )
        if nights is not None:
            slots["nights"] = nights

    budget, budget_problem = _parse_budget(text)
    problem = problem or budget_problem
    if budget is not None:
        slots["budget_inr"] = budget
    if wapsi_without_date and slots.get("travel_mode") in ("train", "flight"):
        problem = problem or (
            "Wapsi ki tareekh bhi bata do, jaise parso ya 28 tareekh. "
            "Jaane wali tareekh ko wapsi nahi maanunga."
        )

    mode = slots.get("travel_mode")
    # Hard kami: mode/route hi nahi to sawaal. Tareekh ki kami soft hai
    # jab route+mode saaf ho — options pehle dikh sakte hain, tareekh
    # confirmation par pakki hogi. Hotel-only stay me tareekh hard hai
    # (daam tareekh par hai), journey ke saath hotel ho to soft.
    missing: list[str] = []
    if mode is None and problem is None:
        missing.append("train, flight ya hotel — kis se jana/rukna hai")
    if mode in ("train", "flight"):
        if not slots.get("origin"):
            missing.append("kahan se jana hai")
        if not slots.get("destination"):
            missing.append("kahan jana hai")
    elif mode == "hotel":
        if not slots.get("destination"):
            missing.append("kis shahar me hotel chahiye")
        if not slots.get("origin") and not slots.get("travel_date"):
            missing.append("kis tareekh se rukna hai (jaise kal, parso, 28 tareekh)")
        if not slots.get("nights") and not slots.get("travel_date"):
            missing.append("kitni raat rukna hai")
    elif mode is None:
        if not slots.get("destination"):
            missing.append("kahan jana hai")

    summary = _summary(slots, today)
    # Shart wala travel ("agar seat mile to plan banao") proposal
    # nahi banta: shart poori hone tak sirf samajh record hai,
    # dangerous plan confirmation par bhi aage nahi badhega.
    conditional = bool(
        re.search(r"\b(?:agar|jab)\b[^,]{0,80}?\b(?:to|tab)\b", text)
        or re.search(r"\bseat\s+mile\s+to\b", text)
    )
    if problem:
        return TravelUnderstanding(
            negated=partial_negated,
            correction=correction,
            slots=slots,
            understood=(
                f"Maine suna ye: {summary}. Par ek baat saaf nahi hai."
                if summary
                else "Samajh gaya, yatra ki baat hai, par ek baat saaf nahi hai."
            ),
            clarification=problem,
        )
    if missing:
        return TravelUnderstanding(
            negated=partial_negated,
            correction=correction,
            slots=slots,
            understood=(
                f"Maine suna ye: {summary}. Kuch jaankari baaki hai, andaza nahi lagaunga."
                if summary
                else "Samajh gaya, yatra ka plan banana hai."
            ),
            clarification="Thoda aur batao: " + ", ".join(missing) + "?",
            # Adhuri jaankari par plan proposal nahi banta (slot
            # convention sheet): pehle sawaal, phir proposal.
            complete=False,
        )
    # Correction/partial-negation me route+mode poora ho to proposal
    # banta hai, tareekh confirmation par pakki hogi — nayi value
    # jeet chuki hai, proposal girna gate ki kamzori thi.
    # Proposal tabhi jab jaankari poori ho: train/flight me
    # route+mode+tareekh, hotel me destination+tareekh+nights.
    complete = bool(
        not conditional
        and (
            (
                mode in ("train", "flight")
                and slots.get("origin")
                and slots.get("destination")
                and slots.get("travel_date")
            )
            or (
                mode == "hotel"
                and slots.get("destination")
                and slots.get("travel_date")
                and slots.get("nights")
            )
        )
    )
    return TravelUnderstanding(
        negated=partial_negated,
        correction=correction,
        slots=slots,
        understood=(
            f"Maine suna ye: {summary}. Sahi hai? Confirm karoge to sirf "
            "yatra plan/options search hoga — booking ya payment bilkul nahi."
            if complete
            else f"Maine suna ye: {summary}. Tareekh baaki hai, options "
            "pehle dekh lete hain; booking ya payment bilkul nahi hoga."
        ),
        complete=complete,
    )


# ---------------------------------------------------------------------------
# On-the-spot page study: anjaane dhanche se options, sirf jo page par hai.
# ---------------------------------------------------------------------------

_MAX_HTML_CHARS = 2_000_000
_MAX_NODES = 20_000
_PRICE_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d{1,2})?)"
    # "06:00 ₹500" me samay ke "00" ko daam na samjho: ₹ ke baad
    # ank ho to wo agle daam ka chinh hai, peeche wale ka nahi.
    r"|(?<![\d:])(\d[\d,]*(?:\.\d{1,2})?)\s*(?:₹(?!\d)|/-)",
    re.IGNORECASE,
)
_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", re.IGNORECASE)
_RATING_RE = re.compile(
    r"\b(\d(?:\.\d)?)\s*/\s*(5|10)\b"
    r"|\b(\d(?:\.\d)?)\s*(?:★|stars?\b)"
    r"|\brating[:\s]+(\d(?:\.\d)?)\b"
    r"|\b(\d(?:\.\d)?)\s+rating\b",
    re.IGNORECASE,
)
_DURATION_RES = (
    re.compile(
        r"\b(\d{1,2})\s*(?:h|hr|hrs|hour|hours|ghante|ghanta)\s*"
        r"(?:(\d{1,2})\s*(?:m|min|mins|minutes?|minute))?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(\d{2,4})\s*(?:min|mins|minutes?)\b", re.IGNORECASE),
)
_SKIP_TAGS = {"script", "style", "noscript", "svg", "header", "footer", "nav"}
_VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
_GENERIC_CHUNKS = {
    "book now",
    "book",
    "select",
    "view deal",
    "view details",
    "details",
    "choose",
    "reserve",
    "per night",
    "per person",
    "total",
    "fare",
    "price",
    "from",
    "onwards",
    "free cancellation",
    "non refundable",
    "refundable",
    "check availability",
    "see availability",
}


@dataclass
class TravelOption:
    """Page par asal me mila ek option. Jo nahi mila wo None hai."""

    name: str | None = None
    mode: str | None = None
    departure_time: str | None = None  # "HH:MM" 24-ghante, page se
    arrival_time: str | None = None
    duration_minutes: int | None = None
    price_inr: Decimal | None = None
    rating: float | None = None
    rating_out_of: int | None = None
    source_text: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "mode": self.mode,
            "departure_time": self.departure_time,
            "arrival_time": self.arrival_time,
            "duration_minutes": self.duration_minutes,
            "price_inr": str(self.price_inr) if self.price_inr is not None else None,
            "rating": self.rating,
            "rating_out_of": self.rating_out_of,
            "source_text": self.source_text,
        }


class _Node:
    __slots__ = ("tag", "attrs", "children", "order", "parent", "_text")

    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = attrs
        self.children = []
        self.order = []  # chunks aur children, page wale kram me
        self.parent = parent
        self._text = None

    def add_child(self, node):
        self.children.append(node)
        self.order.append(node)

    def text(self) -> str:
        if self._text is None:
            parts = [item if isinstance(item, str) else item.text() for item in self.order]
            self._text = " ".join(" ".join(parts).split())[:4000]
        return self._text

    def all_chunks(self) -> list[str]:
        chunks = []
        for item in self.order:
            if isinstance(item, str):
                chunks.append(item)
            else:
                chunks.extend(item.all_chunks())
        return chunks

    def headings(self) -> list[str]:
        found = []
        if self.tag in ("h1", "h2", "h3", "h4", "strong", "b", "a"):
            text = self.text()
            if text:
                found.append(text)
        for child in self.children:
            found.extend(child.headings())
        return found


class _TreeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {}, None)
        self.stack = [self.root]
        self.nodes = [self.root]
        self.json_ld: list[str] = []
        self._script_type = None
        self._script_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if len(self.nodes) >= _MAX_NODES:
            return
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "script":
            self._script_type = attr_map.get("type", "")
            self._script_parts = []
        node = _Node(tag, attr_map, self.stack[-1])
        self.stack[-1].add_child(node)
        self.nodes.append(node)
        if tag not in _VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        if len(self.nodes) >= _MAX_NODES:
            return
        node = _Node(tag, {k: (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].add_child(node)
        self.nodes.append(node)

    def handle_endtag(self, tag):
        if tag == "script" and self._script_type is not None:
            if "ld+json" in self._script_type:
                self.json_ld.append("".join(self._script_parts))
            self._script_type = None
            self._script_parts = []
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self._script_type is not None:
            self._script_parts.append(data)
            return
        chunk = " ".join(data.split())
        if chunk:
            self.stack[-1].order.append(chunk)


def _price_values(text: str) -> list[Decimal]:
    values = []
    for match in _PRICE_RE.finditer(text):
        raw = match.group(1) or match.group(2)
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        if value > 0:
            values.append(value)
    return values


def _pick_price(text: str, chunks: list[str]) -> Decimal | None:
    # Label wala daam (total/fare/price) pehle; warna aakhiri daam —
    # page par aam taur par kata hua daam pehle, asal daam baad me hota hai.
    for chunk in chunks:
        if re.search(r"\b(total|fare|price|kiraya|amount|pay)\b", chunk, re.I):
            values = _price_values(chunk)
            if values:
                return values[-1]
    values = _price_values(text)
    return values[-1] if values else None


def _pick_times(text: str) -> tuple[str | None, str | None]:
    found: list[tuple[int, str]] = []
    for match in _TIME_RE.finditer(text):
        hour, minute = int(match.group(1)), int(match.group(2))
        meridiem = (match.group(3) or "").casefold()
        if minute > 59:
            continue
        if meridiem:
            if hour < 1 or hour > 12:
                continue
            if meridiem == "pm" and hour != 12:
                hour += 12
            if meridiem == "am" and hour == 12:
                hour = 0
        elif hour > 23:
            continue
        found.append((match.start(), f"{hour:02d}:{minute:02d}"))
    if not found:
        return None, None
    lowered = text.casefold()
    departure = arrival = None
    for start, value in found:
        window = lowered[max(0, start - 40) : start]
        if re.search(r"\b(dep|departure|rawana|ravana|check[-\s]?in|chalta|chalti)\b", window):
            departure = departure or value
        elif re.search(r"\b(arr|arrival|pahunch|pahunchega|check[-\s]?out)\b", window):
            arrival = arrival or value
    if departure is None and arrival is None:
        departure = found[0][1]
        if len(found) > 1:
            arrival = found[1][1]
    elif departure is None and len(found) > 1:
        departure = next((v for _s, v in found if v != arrival), None)
    elif arrival is None and len(found) > 1:
        arrival = next((v for _s, v in found if v != departure), None)
    return departure, arrival


def _pick_duration(text: str) -> int | None:
    match = _DURATION_RES[0].search(text)
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2)) if match.group(2) else 0
        total = hours * 60 + minutes
        return total if 0 < total <= 7 * 24 * 60 else None
    match = _DURATION_RES[1].search(text)
    if match:
        total = int(match.group(1))
        return total if 0 < total <= 7 * 24 * 60 else None
    return None


def _pick_rating(text: str) -> tuple[float | None, int | None]:
    match = _RATING_RE.search(text)
    if not match:
        return None, None
    if match.group(1):
        return float(match.group(1)), int(match.group(2))
    if match.group(3):
        return float(match.group(3)), 5
    value = match.group(4) or match.group(5)
    return float(value), None


def _pick_name(node: _Node, chunks: list[str]) -> str | None:
    for candidate in node.headings():
        cleaned = " ".join(candidate.split())
        if (
            2 <= len(cleaned) <= 80
            and not _PRICE_RE.search(cleaned)
            and not _TIME_RE.search(cleaned)
            and cleaned.casefold() not in _GENERIC_CHUNKS
        ):
            return cleaned
    for chunk in chunks:
        cleaned = " ".join(chunk.split())
        lowered = cleaned.casefold()
        if (
            2 <= len(cleaned) <= 80
            and lowered not in _GENERIC_CHUNKS
            and not _PRICE_RE.search(cleaned)
            and not _TIME_RE.search(cleaned)
            and not _RATING_RE.search(cleaned)
            and "→" not in cleaned
            and "->" not in cleaned
            and re.search(r"[a-zA-Z]", cleaned)
            and not re.fullmatch(r"[\d\s.,/-]+", cleaned)
        ):
            return cleaned
    return None


def _in_skipped(node: _Node) -> bool:
    current: _Node | None = node
    while current is not None:
        if current.tag in _SKIP_TAGS:
            return True
        current = current.parent
    return False


def _json_ld_options(parser: _TreeParser, mode: str) -> list[TravelOption]:
    options = []
    for raw in parser.json_ld:
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        stack = [data]
        seen = 0
        while stack and seen < 500:
            item = stack.pop()
            seen += 1
            if isinstance(item, list):
                stack.extend(item)
                continue
            if not isinstance(item, dict):
                continue
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
            item_type = str(item.get("@type", "")).casefold()
            type_mode = (
                "hotel"
                if any(k in item_type for k in ("hotel", "lodging", "hostel", "resort"))
                else "flight"
                if "flight" in item_type
                else "train"
                if "train" in item_type
                else None
            )
            if type_mode is not None and type_mode != mode:
                continue
            name = item.get("name")
            offers = item.get("offers")
            price = None
            if isinstance(offers, dict):
                price = offers.get("price") or offers.get("lowPrice")
            elif isinstance(offers, list) and offers and isinstance(offers[0], dict):
                price = offers[0].get("price") or offers[0].get("lowPrice")
            if price is None:
                price = item.get("price")
            if not isinstance(name, str) or price is None:
                continue
            try:
                price_value = Decimal(str(price).replace(",", ""))
            except InvalidOperation:
                continue
            if price_value <= 0:
                continue
            rating = rating_out_of = None
            aggregate = item.get("aggregateRating")
            if isinstance(aggregate, dict):
                try:
                    rating = float(aggregate.get("ratingValue"))
                    best = aggregate.get("bestRating")
                    rating_out_of = int(float(best)) if best is not None else None
                except (TypeError, ValueError):
                    rating = rating_out_of = None
            options.append(
                TravelOption(
                    name=" ".join(name.split())[:80],
                    mode=mode,
                    price_inr=price_value,
                    rating=rating,
                    rating_out_of=rating_out_of,
                    source_text=f"{name} ₹{price_value}"[:300],
                )
            )
    return options


def parse_travel_options(html: str, mode: str, *, max_options: int = 30) -> list[TravelOption]:
    """Anjaane page HTML se travel options nikalo — sirf jo page par hai.

    Fixed site list nahi hai: daam wala sabse chhota block dhoondhkar
    card tak upar chadha jata hai jab tak dusre option ka daam na aa
    jaye. Naam/samay/duration/rating page par na ho to None rehta hai,
    invent kabhi nahi. Bounded: zyada se zyada ``max_options`` (≤30).
    """
    if mode not in TRAVEL_MODES:
        raise ValueError(f"mode must be one of {TRAVEL_MODES}")
    if not html or not html.strip():
        return []
    limit = max(1, min(max_options, 30))
    parser = _TreeParser()
    try:
        parser.feed(html[:_MAX_HTML_CHARS])
        parser.close()
    except Exception:
        # Toota HTML bhi jitna parse hua, usi se kaam chalega.
        pass

    def eligible(node: _Node) -> bool:
        if node.tag in ("root", "html", "body") or _in_skipped(node):
            return False
        text = node.text()
        if not (10 <= len(text) <= 800):
            return False
        if not _price_values(text) and not (
            node.attrs.get("data-price") or node.attrs.get("data-fare")
        ):
            return False
        # Card wahi jisme daam ke saath kuch aur pehchan bhi ho.
        return bool(
            _TIME_RE.search(text)
            or _RATING_RE.search(text)
            or _pick_duration(text)
            or node.headings()
        )

    cards: list[_Node] = []
    seen_ids: set[int] = set()
    for node in parser.nodes:
        if not eligible(node):
            continue
        text = node.text()
        prices = _price_values(text)
        # Minimal block: bachcha khud card-eligible ho to wahi asal card
        # hai; sirf daam wala chhota tukda card ko nahi rokta.
        if any(eligible(child) for child in node.children):
            continue
        card = node
        price_count = len(prices)
        while card.parent is not None and card.parent.tag not in ("root", "html", "body"):
            parent = card.parent
            if _in_skipped(parent):
                break
            parent_text = parent.text()
            if len(parent_text) > 800:
                break
            if len(_price_values(parent_text)) > price_count:
                break
            card = parent
        if id(card) not in seen_ids:
            seen_ids.add(id(card))
            cards.append(card)

    options: list[TravelOption] = []
    seen_keys: set[tuple] = set()

    def add(option: TravelOption) -> None:
        key = (
            (option.name or "").casefold(),
            option.departure_time,
            option.arrival_time,
            str(option.price_inr) if option.price_inr is not None else None,
        )
        if key in seen_keys or len(options) >= limit:
            return
        seen_keys.add(key)
        options.append(option)

    for card in cards:
        text = card.text()
        chunks = card.all_chunks()
        price = _pick_price(text, chunks)
        if price is None:
            for descendant in [card, *card.children]:
                raw = descendant.attrs.get("data-price") or descendant.attrs.get("data-fare")
                if raw:
                    try:
                        price = Decimal(str(raw).replace(",", ""))
                    except InvalidOperation:
                        price = None
                    break
        departure, arrival = _pick_times(text)
        rating, rating_out_of = _pick_rating(text)
        add(
            TravelOption(
                name=_pick_name(card, chunks),
                mode=mode,
                departure_time=departure,
                arrival_time=arrival,
                duration_minutes=_pick_duration(text),
                price_inr=price,
                rating=rating,
                rating_out_of=rating_out_of,
                source_text=text[:300],
            )
        )
    for option in _json_ld_options(parser, mode):
        add(option)
    return options[:limit]


# ---------------------------------------------------------------------------
# Compare: sasta / tez / aaramdayak, wajah ke saath, imaandaar seema ke saath.
# ---------------------------------------------------------------------------


@dataclass
class TravelComparison:
    cheapest: TravelOption | None = None
    cheapest_index: int | None = None  # 1-based, diye gaye options me
    fastest: TravelOption | None = None
    fastest_index: int | None = None
    most_comfortable: TravelOption | None = None
    most_comfortable_index: int | None = None
    within_budget: tuple[TravelOption, ...] = ()
    over_budget: tuple[TravelOption, ...] = ()
    unknown_price: tuple[TravelOption, ...] = ()
    budget_inr: Decimal | None = None
    recommendation: str = ""
    limitations: tuple[str, ...] = ()


def _clean_option(option: TravelOption) -> TravelOption:
    """Kharab page data tulna nahi jeetega.

    Negative/zero/nan daam sabse sasta, nan rating sabse
    aaramdayak aur negative duration sabse tez ban jata tha.
    Aisi value unknown hai, saboot nahi.
    """
    import math
    from dataclasses import replace

    price = option.price_inr
    if price is not None and (not price.is_finite() or price <= 0):
        price = None
    rating = option.rating
    if rating is not None:
        try:
            rating_value = float(rating)
        except (TypeError, ValueError):
            rating_value = math.nan
        scale = option.rating_out_of or (5 if rating_value <= 5 else 10)
        rating = (
            rating_value if math.isfinite(rating_value) and 0 <= rating_value <= scale else None
        )
    duration = option.duration_minutes
    if duration is not None and (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration <= 0
    ):
        duration = None
    return replace(option, price_inr=price, rating=rating, duration_minutes=duration)


def _as_option(item) -> TravelOption:
    if isinstance(item, TravelOption):
        return _clean_option(item)
    if isinstance(item, dict):
        price = item.get("price_inr", item.get("price"))
        try:
            price_value = (
                Decimal(str(price).replace(",", ""))
                if price is not None and not isinstance(price, bool)
                else None
            )
        except InvalidOperation:
            price_value = None
        return _clean_option(
            TravelOption(
                name=item.get("name"),
                mode=item.get("mode"),
                departure_time=item.get("departure_time"),
                arrival_time=item.get("arrival_time"),
                duration_minutes=item.get("duration_minutes"),
                price_inr=price_value,
                rating=item.get("rating"),
                rating_out_of=item.get("rating_out_of"),
                source_text=item.get("source_text", ""),
            )
        )
    raise TypeError("options TravelOption ya dict hone chahiye")


def _label(option: TravelOption, index: int) -> str:
    return option.name or f"option {index}"


def _fmt_duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return f"{hours} ghante {rest} minute"
    if hours:
        return f"{hours} ghante"
    return f"{rest} minute"


def _normalized_rating(option: TravelOption) -> float | None:
    if option.rating is None:
        return None
    scale = option.rating_out_of or (5 if option.rating <= 5 else 10)
    return option.rating / scale


def compare_travel_options(options, budget_inr=None) -> TravelComparison:
    """Sasta/tez/aaramdayak salah wajah ke saath; data kam ho to seema saaf.

    Booking/payment ki salah kabhi nahi — sirf tulna aur wajah. Budget
    se bahar wale alag rakhe jate hain, chhupaye nahi jate.
    """
    items = [_as_option(item) for item in options]
    budget = None
    if budget_inr is not None:
        try:
            budget = Decimal(str(budget_inr).replace(",", ""))
        except InvalidOperation:
            raise ValueError("budget_inr positive hona chahiye") from None
        if not budget.is_finite() or budget <= 0:
            raise ValueError("budget_inr positive hona chahiye")
    if not items:
        return TravelComparison(
            budget_inr=budget,
            recommendation=(
                "Page par koi option nahi mila, isliye salah nahi de sakta. "
                "Dusra page/source dekhna padega."
            ),
            limitations=("Options khaali hain — tulna ke liye data hi nahi hai.",),
        )

    indexed = list(enumerate(items, start=1))
    priced = [(i, o) for i, o in indexed if o.price_inr is not None]
    timed = [(i, o) for i, o in indexed if o.duration_minutes is not None]
    rated = [(i, o) for i, o in indexed if _normalized_rating(o) is not None]

    cheapest = fastest = comfortable = None
    cheapest_index = fastest_index = comfortable_index = None
    if priced:
        cheapest_index, cheapest = min(
            priced,
            key=lambda pair: (
                pair[1].price_inr,
                -(_normalized_rating(pair[1]) or 0),
                pair[1].duration_minutes or 10**9,
            ),
        )
    if timed:
        fastest_index, fastest = min(
            timed,
            key=lambda pair: (
                pair[1].duration_minutes,
                pair[1].price_inr if pair[1].price_inr is not None else Decimal("Infinity"),
            ),
        )
    if rated:
        comfortable_index, comfortable = max(
            rated,
            key=lambda pair: (
                _normalized_rating(pair[1]),
                -(pair[1].price_inr or Decimal("Infinity")),
            ),
        )

    within = over = unknown = ()
    if budget is not None:
        within = tuple(o for _i, o in priced if o.price_inr <= budget)
        over = tuple(o for _i, o in priced if o.price_inr > budget)
        unknown = tuple(o for _i, o in indexed if o.price_inr is None)

    limitations: list[str] = []
    if len(priced) < len(items):
        limitations.append(
            f"{len(items) - len(priced)} option ka daam page par nahi mila, "
            "wo sasta/budget tulna me nahi hain."
        )
    if not timed:
        limitations.append(
            "Kisi option ka duration page par nahi mila, isliye tez wala nahi bata sakta."
        )
    elif len(timed) < len(items):
        limitations.append(f"Sirf {len(timed)} option ka duration mila; tez wala unhi me se hai.")
    if not rated:
        limitations.append(
            "Kisi option ki rating page par nahi mili, isliye aaramdayak "
            "wala pakka nahi bata sakta."
        )
    elif len(rated) < len(items):
        limitations.append(
            f"Sirf {len(rated)} option ki rating mili; aaramdayak wala unhi me se hai."
        )
    if any(o.rating is not None and o.rating_out_of is None for o in items):
        limitations.append(
            "Kuch rating ke saath scale (5 ya 10) page par nahi tha; "
            "tulna me 5 wala scale mana hai."
        )
    if budget is not None and priced and not within:
        limitations.append(
            f"Budget {budget} INR ke andar ek bhi option nahi hai; "
            "sabse sasta bhi budget se bahar hai."
        )

    lines: list[str] = []
    if cheapest is not None:
        lines.append(
            f"Sabse sasta: {_label(cheapest, cheapest_index)} "
            f"({cheapest.price_inr} INR) — daam sabse kam hai."
        )
    if fastest is not None:
        lines.append(
            f"Sabse tez: {_label(fastest, fastest_index)} "
            f"({_fmt_duration(fastest.duration_minutes)}) — samay sabse kam lagega."
        )
    if comfortable is not None:
        scale = comfortable.rating_out_of or (5 if comfortable.rating <= 5 else 10)
        lines.append(
            f"Sabse aaramdayak: {_label(comfortable, comfortable_index)} "
            f"(rating {comfortable.rating}/{scale}) — rating sabse achhi hai."
        )
    if budget is not None:
        lines.append(
            f"Budget {budget} INR ke andar {len(within)} option hain, "
            f"budget se bahar {len(over)} hain (wo alag rakhe hain, chhupaye nahi)."
        )
    # Salah: budget ke andar sabse sasta; tez wala budget me ho aur
    # kaafi tez ho to tradeoff saaf batao. Booking ki baat kabhi nahi.
    pick = pick_index = None
    if budget is not None and within:
        within_indexed = [(i, o) for i, o in priced if o.price_inr <= budget]
        pick_index, pick = min(within_indexed, key=lambda pair: pair[1].price_inr)
    elif cheapest is not None:
        pick, pick_index = cheapest, cheapest_index
    if pick is not None:
        salah = f"Meri salah: {_label(pick, pick_index)} ({pick.price_inr} INR)" + (
            " budget ke andar sabse sasta hai."
            if budget is not None and within
            else " sabse sasta hai."
        )
        if (
            fastest is not None
            and fastest is not pick
            and fastest.price_inr is not None
            and (budget is None or fastest.price_inr <= budget)
            and pick.duration_minutes is not None
            and pick.duration_minutes - fastest.duration_minutes >= 30
        ):
            salah += (
                f" Agar samay zyada important hai to "
                f"{_label(fastest, fastest_index)} "
                f"{_fmt_duration(pick.duration_minutes - fastest.duration_minutes)} "
                f"tez hai, daam {fastest.price_inr} INR hai."
            )
        salah += " Booking/payment main nahi karunga; ye sirf tulna hai."
        lines.append(salah)
    if limitations:
        lines.append("Seema: " + " ".join(limitations))

    return TravelComparison(
        cheapest=cheapest,
        cheapest_index=cheapest_index,
        fastest=fastest,
        fastest_index=fastest_index,
        most_comfortable=comfortable,
        most_comfortable_index=comfortable_index,
        within_budget=within,
        over_budget=over,
        unknown_price=unknown,
        budget_inr=budget,
        recommendation=" ".join(lines),
        limitations=tuple(limitations),
    )
