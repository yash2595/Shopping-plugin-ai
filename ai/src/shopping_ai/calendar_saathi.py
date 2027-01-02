"""Calendar saathi: Hinglish reminder/bill samajh, Asia/Calcutta ghadi.

Niyam pakke hain:
- Samay wahi jo user ne bola. Adhura/uljha/galat samay ho to
  clarification sawaal, andaza kabhi nahi ("kal 9 baje" me subah ya
  shaam saaf nahi, isliye poochhenge; "kal subah 25 baje" galat hai).
- Rakam/tareekh invent nahi hoti. Bill query me amount slot khaali
  rehta hai — asal rakam backend record se aayegi, yahan se nahi.
- Ye module sirf samajhta hai aur structured slots deta hai.
  "Maine suna ye, sahi hai?" confirmation ke baad frontend asal
  API bulata hai; yahan koi reminder/bill banta nahi, payment to
  bilkul nahi.
"""

import calendar as _calendar
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo


def _ist_zone():
    # Asia/Calcutta (IST, +05:30). Kuch machine par tzdata nahi hota;
    # IST me DST nahi hai, isliye fixed offset imaandaar fallback hai.
    for key in ("Asia/Kolkata", "Asia/Calcutta"):
        try:
            return ZoneInfo(key)
        except Exception:
            continue
    return timezone(timedelta(hours=5, minutes=30), "IST")


IST = _ist_zone()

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
    "brihaspativaar": 3,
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
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "sept": 9,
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
_PERIODS = {
    "subah": "subah",
    "morning": "subah",
    "dopahar": "dopahar",
    "noon": "dopahar",
    "afternoon": "dopahar",
    "shaam": "shaam",
    "sham": "shaam",
    "evening": "shaam",
    "raat": "raat",
    "night": "raat",
}

_REMINDER_CUE = re.compile(
    r"\b(yaad\s+(?:bhi\s+)?dila\w*|yaad\s+dilana|remind\s+kar\w*|reminder\s+(?:laga\w*|set|bana\w*|"
    r"rakh\w*)|"
    # "dawai ki yaad bhi laga do" — yaad lagana bhi reminder hai
    r"yaad\s+(?:bhi\s+)?laga\w*|"
    # Aam aadmi ki bhasha: "yaad karwa dena / yaad kara dena /
    # yaad dilaya karo" bhi wahi reminder maang hai.
    r"yaad\s+(?:kara|karwa|karva)\w*|yaad\s+dilaya\s+karo|"
    r"yaad\s+rakhna)\b"
)
_BILL_WORD = re.compile(r"\b(bill|recharge)\b")
_NEGATED = re.compile(r"\b(mat|nahi|nahin|nhi|don't|dont)\b")


@dataclass
class CalendarUnderstanding:
    intent: str  # reminder_create|reminder_list|bill_create|bill_query|bill_mark_paid
    negated: bool = False
    slots: dict = field(default_factory=dict)
    understood: str = "Samajh gaya."
    clarification: str | None = None
    complete: bool = False  # confirmation ke liye tayyar proposal hai
    blocked: bool = False  # galat/uljha samay: proposal bhi nahi, pehle sawaal


def _norm(message: str) -> str:
    # Devanagari/spelling ek roop me: calendar bhi wahi bhasha
    # samjhe jo brain samajhta hai, warna "माँ को फ़ोन करना है"
    # reminder banta hi nahi tha.
    from shopping_ai.brain import normalize_hinglish

    text = normalize_hinglish(message).strip(" .!?।")
    variants = {
        "remaindar": "reminder",
        "remindar": "reminder",
        "remider": "reminder",
        "bil": "bill",
        "rupya": "rupaye",
        "rupaya": "rupaye",
        "bhookh": "bhookh",
        "kardo": "kar do",
        "doo": "do",
        "plzz": "please",
        "plz": "please",
    }
    for old, new in variants.items():
        text = re.sub(rf"\b{old}\b", new, text)
    return text


def _num(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token)


@dataclass
class _When:
    day: date | None = None
    hour: int | None = None
    minute: int = 0
    recurrence: str = "none"
    relative: timedelta | None = None
    problem: str | None = None  # clarification ki wajah
    explicit_day: bool = False


def _next_weekday(today: date, weekday: int, *, strict: bool = False) -> date:
    delta = (weekday - today.weekday()) % 7
    if strict and delta == 0:
        delta = 7
    return today + timedelta(days=delta)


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


def _parse_when(text: str, now: datetime) -> _When:
    """Tareekh + samay + recurrence nikalo; uljhan par problem batao."""
    when = _When()
    today = now.date()

    # Relative: "aadhe ghante baad", "2 ghante baad", "30 minute baad",
    # "1.5 ghante baad" (decimal bhi asal samay hai, "1" nahi).
    rel = re.search(
        r"\b(aadhe|aadha|dedh|dhai)\s+(?:ghante|ghanta)\s+baad\b"
        r"|\b((\d+(?:\.\d+)?|ek|do|teen|chaar|paanch)\s*(ghante|ghanta|hour|hours|"
        r"minute|minutes|min))\s+baad\b",
        text,
    )
    if rel:
        if rel.group(1) in ("aadhe", "aadha", "dedh", "dhai"):
            when.relative = timedelta(
                minutes={"aadhe": 30, "aadha": 30, "dedh": 90, "dhai": 150}[rel.group(1)]
            )
        else:
            token = rel.group(3)
            try:
                amount = float(token) if token[0].isdigit() else _num(token)
            except (TypeError, ValueError):
                amount = None
            if amount is None or amount <= 0 or amount > 10000:
                when.problem = "Kitni der baad yaad dilau, saaf batao?"
                return when
            unit = rel.group(4)
            minutes = amount * 60 if unit.startswith(("ghant", "hour")) else amount
            if minutes < 1:
                when.problem = "Kitni der baad yaad dilau, saaf batao?"
                return when
            when.relative = timedelta(minutes=round(minutes))
        return when

    # Din ke hisse ki uljhan: "subah ya shaam" me pehla wala guess
    # nahi hoga, sawaal banta hai aur proposal rukta hai.
    if re.search(
        r"\b(?:subah|dopahar|shaam|sham|raat)\s+ya\s+"
        r"(?:subah|dopahar|shaam|sham|raat)\b",
        text,
    ):
        when.problem = (
            "Subah ya shaam — kaunsa samay pakka karun? Ek samay bata do, andaza nahi lagaunga."
        )
        return when

    # Beeta kal aane wala kal nahi hai: "pichhle kal" par kal ki
    # tareekh lagana galat tha.
    if re.search(r"\b(?:pichhle|pichle|beete|beeta|guzre|guzra)\s+kal\b", text):
        when.problem = (
            "Ye beeta hua kal hai, us par reminder nahi lagega. Aane wali tareekh aur samay batao?"
        )
        return when

    # Ghante ki uljhan: "9 baje ya 10 baje" / "9 ya 10 baje" me
    # ek samay guess nahi hoga, dono bolkar sawaal banta hai.
    hour_ambiguity = re.search(r"\b(\d{1,2})\s*(?:baje\s+)?ya\s+(\d{1,2})\s*baje\b", text)
    if hour_ambiguity:
        when.problem = (
            f"{hour_ambiguity.group(1)} baje ya {hour_ambiguity.group(2)} "
            "baje — kaunsa wala samay pakka karun? "
            "Ek samay bata do, andaza nahi lagaunga."
        )
        return when

    # Recurrence pehle: har roz / har somvaar / har mahine ki 5 tareekh.
    weekday_match = None
    for name, weekday in _WEEKDAYS.items():
        if re.search(rf"\b{name}\b", text):
            weekday_match = (name, weekday)
            break
    # Correction me dusri recurrence jeet-ti hai: "har roz nahi, har hafte
    # somvaar ko" daily nahi, weekly hai. Mana wala hissa pehle hatao.
    rec_text = re.sub(
        r"\bhar\s+(?:roz|din|hafte|mahine)\s+(?:nahi|nahin)\s*,?\s*"
        r"(?=har\s+(?:roz|din|hafte|mahine|somvaar|mangalvaar|budhvaar|"
        r"guruvaar|shukravaar|shanivaar|ravivaar)\b)",
        " ",
        text,
    )
    if re.search(r"\bhar\s+(roz|din)\b|\bdaily\b|\broz\b", rec_text):
        when.recurrence = "daily"
    elif weekday_match and re.search(rf"\bhar\s+{weekday_match[0]}\b", rec_text):
        when.recurrence = "weekly"
        when.day = _next_weekday(today, weekday_match[1])
        when.explicit_day = True
    elif re.search(r"\bhar\s+hafte\b|\bweekly\b", rec_text):
        when.recurrence = "weekly"
    elif re.search(r"\bhar\s+mahine\b|\bmonthly\b", rec_text):
        when.recurrence = "monthly"

    # Tareekh: ISO tareekh sabse saaf hai, wahi pehle.
    iso = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", text)
    if iso:
        try:
            when.day = date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            when.explicit_day = True
        except ValueError:
            when.problem = "Ye tareekh sahi nahi lagti. Sahi tareekh batao?"
            return when
    tareekh = re.search(r"\b(\d{1,2})\s*(?:tareekh|tarikh|date)\b", text)
    month_day = None
    for name, month in _MONTHS.items():
        found = re.search(rf"\b(\d{{1,2}})\s+{name}\b", text) or re.search(
            rf"\b{name}\s+(?:ki\s+)?(\d{{1,2}})\b", text
        )
        if found:
            month_day = (int(found.group(1)), month)
            break
    if month_day and when.day is None:
        day_num, month = month_day
        try:
            candidate = date(today.year, month, day_num)
        except ValueError:
            when.problem = f"{day_num} tareekh us mahine me hoti hi nahi. Sahi tareekh batao?"
            return when
        if candidate < today:
            try:
                candidate = date(today.year + 1, month, day_num)
            except ValueError:
                when.problem = "Sahi tareekh batao?"
                return when
        when.day = candidate
        when.explicit_day = True
    elif tareekh and when.day is None:
        day_num = int(tareekh.group(1))
        if day_num < 1 or day_num > 31:
            when.problem = f"{day_num} tareekh hoti hi nahi. Sahi tareekh batao?"
            return when
        if re.search(r"\bagle\s+mahine\b", text):
            year = today.year + (1 if today.month == 12 else 0)
            month = 1 if today.month == 12 else today.month + 1
            if day_num > _calendar.monthrange(year, month)[1]:
                when.problem = "Us mahine me ye tareekh nahi hai. Sahi tareekh batao?"
                return when
            when.day = date(year, month, day_num)
        else:
            when.day = _upcoming_day_of_month(today, day_num)
            if when.day is None:
                when.problem = "Sahi tareekh batao?"
                return when
        when.explicit_day = True
    elif re.search(r"\bparso\b|\bparson\b", text):
        when.day = today + timedelta(days=2)
        when.explicit_day = True
    elif re.search(r"\bnarso\b", text):
        when.day = today + timedelta(days=3)
        when.explicit_day = True
    elif re.search(r"\bkal\b", text):
        when.day = today + timedelta(days=1)
        when.explicit_day = True
    elif re.search(r"\baaj\b", text):
        when.day = today
        when.explicit_day = True
    elif weekday_match:
        name, weekday = weekday_match
        strict = bool(re.search(rf"\bagle\s+{name}\b", text))
        when.day = _next_weekday(today, weekday, strict=strict)
        when.explicit_day = True
    elif re.search(r"\bagle\s+hafte\b", text):
        when.day = today + timedelta(days=7)
        when.explicit_day = True

    # Samay: "subah 9 baje", "shaam 7:30", "saadhe 9", "13 baje".
    period = None
    for word, name in _PERIODS.items():
        if re.search(rf"\b{word}\b", text):
            period = name
            break
    time_match = re.search(
        r"\b(?:(saadhe|sava|paune)\s+)?(\d{1,2}|ek|do|teen|chaar|paanch|chhe|"
        r"saat|aath|nau|das|gyarah|barah)(?:\s*[:.]\s*(\d{1,2}))?\s*"
        r"(?:baje|bajkar|o'clock|am|pm)\b",
        text,
    ) or re.search(
        r"\b(?:(saadhe|sava|paune)\s+)(\d{1,2}|ek|do|teen|chaar|paanch|chhe|"
        r"saat|aath|nau|das|gyarah|barah)\b",
        text,
    )
    if not time_match:
        return when
    fraction = time_match.group(1)
    hour = _num(time_match.group(2))
    minute = int(time_match.group(3)) if time_match.re.groups >= 3 and time_match.group(3) else 0
    if hour is None:
        when.problem = "Samay saaf nahi hua. Kitne baje yaad dilau?"
        return when
    if fraction == "saadhe":
        minute = 30
    elif fraction == "sava":
        minute = 15
    elif fraction == "paune":
        hour -= 1
        minute = 45
        if hour < 0:
            hour = 23
    if minute > 59:
        when.problem = "Minute galat hai. Sahi samay batao, jaise subah 9:30?"
        return when
    am_pm = re.search(r"\b(am|pm)\b", text)
    if am_pm:
        if hour < 1 or hour > 12:
            when.problem = "Samay galat lag raha hai. Sahi samay batao?"
            return when
        if am_pm.group(1) == "pm" and hour != 12:
            hour += 12
        if am_pm.group(1) == "am" and hour == 12:
            hour = 0
        when.hour, when.minute = hour, minute
        return when
    if hour > 23:
        when.problem = f"{hour} baje hota hi nahi. Sahi samay batao, jaise subah 9 baje?"
        return when
    if hour >= 13 or hour == 0:
        # 24-ghante wala samay saaf hai.
        when.hour, when.minute = hour, minute
        return when
    # 1-12: din ka hissa (subah/dopahar/shaam/raat) zaroori hai.
    if period is None:
        when.problem = (
            f"{hour} baje subah, dopahar, shaam ya raat — kaunsa wala? "
            "Saaf bata do, andaza nahi lagaunga."
        )
        return when
    mapped = _period_hour(period, hour)
    if mapped is None:
        when.problem = (
            f"{period} {hour} baje saaf nahi hai. Samay dusre shabdon me batao, jaise shaam 7 baje?"
        )
        return when
    when.hour, when.minute = mapped, minute
    return when


def _period_hour(period: str, hour: int) -> int | None:
    if period == "subah":
        return hour if 1 <= hour <= 11 else None
    if period == "dopahar":
        if hour == 12:
            return 12
        return hour + 12 if 1 <= hour <= 4 else None
    if period == "shaam":
        return hour + 12 if 4 <= hour <= 8 else None
    if period == "raat":
        return hour + 12 if 8 <= hour <= 11 else None
    return None


_STRIP_PHRASES = (
    (
        r"\b(yaad\s+dila\w*|yaad\s+dilana|yaad\s+(?:kara|karwa|karva)\w*|"
        r"yaad\s+dilaya\s+karo|remind\s+kar\w*|reminder\s+(?:laga\w*|set|bana\w*|"
        r"rakh\w*))\b"
    ),
    # "kal subah uthte hi dawai ki yaad karwa dena" me uthte hi samay
    # ka ishara hai, title ka hissa nahi.
    r"\b(uthte\s+hi|uthne\s+par|sone\s+se\s+pehle)\b",
    r"\b(aaj|kal|parso|parson|narso)\b",
    r"\b(?:subah|dopahar|shaam|sham|raat)\s+ya\s+(?:subah|dopahar|shaam|sham|raat)\b",
    r"\b\d{1,2}\s*(?:baje\s+)?ya\s+\d{1,2}\s*baje\b",
    r"\b(?:pichhle|pichle|beete|beeta|guzre|guzra)\s+kal\b",
    r"\b(subah|dopahar|shaam|sham|raat|morning|afternoon|evening|night)\b",
    r"\bhar\s+(roz|din|hafte|mahine)\b",
    r"\broz\s+(?:raat|subah|shaam|dopahar)(?:\s+ko)?\b",
    r"\broz\s+wali\b|\broz\b",
    r"\b(agle|is|iss)\s+(hafte|mahine)\b",
    r"\b\d{1,2}\s*(?:tareekh|tarikh|date)\b(?:\s+ko)?",
    (
        r"\b(?:(?:saadhe|sava|paune)\s+)?(?:\d{1,2}|ek|do|teen|chaar|paanch|chhe|saat|aath|nau|das|"
        r"gyarah|barah)"
        r"(?:\s*[:.]\s*\d{1,2})?\s*(?:baje|bajkar|am|pm)\b"
    ),
    (
        r"\b(?:(?:aadhe|aadha|dedh|dhai)\s+(?:ghante|ghanta)|\d+(?:\.\d+)?\s*"
        r"(?:ghante|ghanta|minute|minutes|min|hour|hours))\s+baad\b"
    ),
    r"\b(mujhe|please|plz|bhai|saarthi|do|karo|hai|hoga|wala|wali|reminder|mat|lagao|nahi)\b",
    # Topic-switch ka kachra title me nahi: "form baad me, pehle kal
    # subah dawai ka reminder" ka title sirf "Dawai" hai.
    r"\b(?:form|shoes|email|travel|shopping)\s+(?:baad\s+me|rehne\s+do|chhodo)\b",
    r"\b(pehle|baad\s+me|arre|are)\b",
    r"\b(main\s+bhool\s+jaunga|main\s+bhool\s+jaungi|bhool\s+jaunga)\b",
    r"\b(kya\s+tum|kya\s+aap|tum|aap)\b",
    r"\b(ke\s+liye\s+mujhe|ke\s+liye|sakte\s+ho|sakti\s+ho|sakta\s+hoon)\b",
    r"\b(set\s+kar|set|laga\s+do|lagao|pakka)\b",
    r"\bbhool\s+gaya\s+to\b.*$",
    r"\bmain\s+khud\s+yaad\s+rakhunga\b.*$",
    r"\bka\s+reminder\b",
    r"\bka\s+(?:kar|laga)\b",
    r"\bse\s+roz\b",
    r"\bhar\s+din\s+wala\b",
    r"\b(?:chahiye|monthly|weekly)\b",
    r"\byaad\s+dila(?:na)?\s+dena\b",
    r"\bse\s+har\s+(?:hafte|mahine)\b",
)


def _clean_title(text: str) -> str:
    # "mummy ko nahi papa ko call karne ki yaad dilana": mana wala
    # recipient title me nahi ghusega, haan wala jeet-ta hai.
    text = re.sub(r"\b\w+\s+ko\s+(?:nahi|nahin)\s+(?=\w+\s+ko\b)", " ", text)
    # "kal ki yaad mat dilana, parso subah dawai ki yaad dilana":
    # mana clause hatao, haan clause ka title/time jeet-ta hai.
    text = re.sub(
        r"^(?:kal|aaj|parso|parson)\b[^,]*\b(?:mat|nahi|nahin)\s+"
        r"(?:dilana|dilao|dila)\b[^,]*,\s*",
        "",
        text,
    )
    # Correction: "reminder gym jaana ka nahi, kal mummy ko call karna ka
    # lagana hai" — dusra (haan wala) title jeet-ta hai.
    correction = re.search(
        r"\bnahi\s*,\s*(?:kal\s+|aaj\s+)?(?:subah\s+|shaam\s+)?"
        r"(.+?)\s+ka\s+(?:lagana|reminder|lagao|laga)\b",
        text,
    )
    if correction and "reminder" in text:
        text = correction.group(1)
    else:
        # Clause chuno jisme reminder cue hai; pehle wala clause bhaav/
        # topic-switch ho sakta hai ("thak gaya hu, kal bank jaana yaad
        # dila dena warna bhool jaunga").
        clauses = [c.strip() for c in re.split(r"[,;]", text) if c.strip()]
        if len(clauses) > 1:
            cue = [c for c in clauses if _REMINDER_CUE.search(c) or re.search(r"\breminder\b", c)]
            if cue:
                # "kal subah 7 baje yaad dilana, dawai leni hai papa ko":
                # kaam dusre clause me hai. Cue clause me samay/cue ke
                # alawa kaam ke shabd hon tabhi wahi kaafi hai, warna
                # saare clause jodo — title gayab nahi hona chahiye.
                cue_words = [
                    w
                    for w in cue[-1].split()
                    if w
                    not in {
                        "yaad",
                        "dilana",
                        "dilao",
                        "dila",
                        "dena",
                        "kal",
                        "aaj",
                        "parso",
                        "subah",
                        "shaam",
                        "raat",
                        "dopahar",
                        "baje",
                        "reminder",
                        "arre",
                        "are",
                        "mujhe",
                        "dilate",
                        "rehna",
                        "bhai",
                        "suno",
                        "roz",
                        "har",
                    }
                    and not w.isdigit()
                ]
                text = cue[-1] if len(cue_words) >= 2 else " ".join(clauses)
    # Mana wala hissa aur uske baad ki wajah title nahi hai.
    text = re.sub(r"\bka\s+reminder\s+mat\s+lagao\b.*$", " ", text)
    text = re.sub(r"\breminder\s+mat\s+lagao\b.*$", " ", text)
    text = re.sub(r"\bwarna\b.*$", " ", text)
    text = re.sub(r"^\s*bhej\s+ke\s+", " ", text)
    text = re.sub(
        r"\byaad\s+(?:bhi\s+)?(?:dila|kara|karwa|karva)(?:\s+dena)?\b"
        r"|\byaad\s+dilaya\s+karo\b",
        " ",
        text,
    )
    text = re.sub(r"\bka\s+(?:reminder\s+)?(?:laga\s+dena|lagana\s+hai|dena)\b", " ", text)
    text = re.sub(r"\bbhoolna\s+mat\b", " ", text)
    text = re.sub(r"\byaad\s+dilate\s+rehna\b|\byaad\s+dilate\s+rehna\b", " ", text)
    # Sambodhan title nahi hai: "yaar kal reminder..." ka title
    # "yaar dawai" nahi, sirf "dawai" hai. "yaar ko call" me yaar
    # vishay hai, wo nahi katega.
    text = re.sub(r"^\s*(?:arre|are|suno|bhai|yaar)\s+(?!(?:ko|se)\b)", " ", text)
    # "dawai leni hai papa ko" title dawai leni hai, papa recipient hai.
    text = re.sub(r"\s+(?:papa|mummy|maa|beti|beta|dost|behen|bhai)\s+ko\s*$", " ", text)
    text = re.sub(r"\bmain\s+khud\s+yaad\s+rakh\w*\b.*$", " ", text)
    text = re.sub(r"\b(?:bhool\s+jaata\s+hoon|bhool\s+jaati\s+hoon|bhool\s+jata\s+hu)\b", " ", text)
    text = re.sub(r"\byaad\s+dilate\s+rehna\b", " ", text)
    cleaned = re.sub(r"\byaad\s+dila(?:na)?\s+dena\b", " ", text)
    cleaned = re.sub(r"\b(?:weekly\s+reminder\s+banao|reminder\s+banao)\b.*$", " ", cleaned)
    for name in _WEEKDAYS:
        cleaned = re.sub(rf"\b(?:har\s+|agle\s+|is\s+)?{name}\b", " ", cleaned)
    for name in _MONTHS:
        cleaned = re.sub(rf"\b\d{{1,2}}\s+{name}\b|\b{name}\b", " ", cleaned)
    for pattern in _STRIP_PHRASES:
        cleaned = re.sub(pattern, " ", cleaned)
    cleaned = re.sub(
        r"\b(mera|meri|haan|ha|pakka wala|pakka|bhi|zara|thoda|ek minute ruko|"
        r"ruk jao|form ruk jao|bhool jaunga|bhool jaungi)\b",
        " ",
        cleaned,
    )
    # "shaam ko kuch tha, yaad dilana tha" title nahi hai, uljhan hai.
    cleaned = re.sub(r"\bkuch\s+(?:tha|thi|hai)\b", " ", cleaned)
    cleaned = re.sub(r"\b(?:tumhe|mujhe|tha|thi)\b", " ", cleaned)
    cleaned = re.sub(r"\bka\s+lagana\s+hai\b", " ", cleaned)
    # "draft ke saath ... ka reminder bhi laga do" me draft saath wala
    # dusra kaam hai, reminder ka title nahi.
    cleaned = re.sub(r"^\s*draft\s+ke\s+saath\b", " ", cleaned)
    cleaned = re.sub(r"\bka\s+(?:laga|lagao)\s*$", " ", cleaned.strip())
    cleaned = re.sub(r"[,.!?।—-]", " ", cleaned)
    words = cleaned.split()
    while words and words[-1] in {"ki", "ka", "ke", "ko", "se", "me", "mein", "hai"}:
        # "train pakadni hai" ka hai title ka hissa lagta hai, par baaki
        # jagah hai kriya hai; equivalence matches me hai, yahan saaf rakho.
        words.pop()
    while words and words[0] in {"ki", "ka", "ke", "ko", "se", "aur", "haan"}:
        words.pop(0)
    title = " ".join(words).strip()
    # "uthne ka reminder" ka title "uthna" hai, kriya ka mool roop.
    title = re.sub(r"^uthne$", "uthna", title, flags=re.IGNORECASE)
    if title.casefold() in {"mera", "meri", "haan", "reminder", "yaad"}:
        return ""
    # Slot sheet: reminder_title user ke saaf shabd lowercase.
    return title[:1].lower() + title[1:] if title else title


def _fmt_moment(moment: datetime) -> str:
    return moment.astimezone(IST).strftime("%d %b %Y, %I:%M %p")


def _reminder(
    text: str, now: datetime, negated: bool, *, partial_negated: bool = False
) -> CalendarUnderstanding:
    when = _parse_when(text, now)
    title = _clean_title(text)
    slots: dict = {"recurrence": when.recurrence}
    if title:
        slots["reminder_title"] = title
    if negated:
        return CalendarUnderstanding(
            intent="reminder_create",
            negated=True,
            slots=slots,
            understood="Samajh gaya, reminder nahi lagana hai.",
        )
    if when.problem:
        # Uljha samay (subah/shaam) par proposal record rehta hai,
        # sawaal use rokta hai. Galat samay (25 baje) blocked hai.
        ambiguous = "kaunsa wala" in when.problem or "saaf nahi hai" in when.problem
        return CalendarUnderstanding(
            intent="reminder_create",
            slots=slots,
            understood="Samajh gaya, reminder lagana hai, par samay saaf nahi hai.",
            clarification=when.problem,
            blocked=not ambiguous,
            complete=ambiguous,
        )
    if not title:
        return CalendarUnderstanding(
            intent="reminder_create",
            slots=slots,
            understood="Samajh gaya, reminder lagana hai.",
            clarification="Kis cheez ki yaad dilau? Ek chhota naam bata do.",
        )
    moment = None
    if when.relative is not None:
        moment = now + when.relative
    elif when.hour is not None:
        day = when.day or now.date()
        moment = datetime(day.year, day.month, day.day, when.hour, when.minute, tzinfo=IST)
        if moment <= now:
            if when.recurrence == "daily":
                moment += timedelta(days=1)
            elif when.recurrence == "weekly" and when.day is not None:
                moment += timedelta(days=7)
            elif when.recurrence == "monthly" and when.day is not None:
                year = day.year + (1 if day.month == 12 else 0)
                month = 1 if day.month == 12 else day.month + 1
                anchor = min(day.day, _calendar.monthrange(year, month)[1])
                moment = moment.replace(year=year, month=month, day=anchor)
            else:
                return CalendarUnderstanding(
                    intent="reminder_create",
                    slots=slots,
                    understood="Samajh gaya, reminder lagana hai.",
                    clarification=(
                        f"Ye samay ({_fmt_moment(moment)} IST) beet chuka hai. "
                        "Kal ke liye karun, ya koi aur samay batao?"
                    ),
                    blocked=True,
                )
    if moment is not None:
        slots["remind_at"] = moment.isoformat()
        when_text = f"{_fmt_moment(moment)} IST par"
    elif when.day is not None:
        period = next(
            (name for word, name in _PERIODS.items() if re.search(rf"\b{word}\b", text)),
            None,
        )
        when_text = when.day.strftime("%d %b %Y") + (f" {period}" if period else "")
        when_text += " (exact samay confirmation par pakka karenge)"
    else:
        when_text = "samay confirmation par pakka karenge"
    repeat = {
        "none": "ek baar",
        "daily": "har roz",
        "weekly": "har hafte",
        "monthly": "har mahine",
    }[when.recurrence]
    # "uthte hi / sone se pehle" ghadi ka samay nahi hai: proposal
    # record rehta hai, par exact samay ka sawaal compulsory hai —
    # andaze se subah 7 baje invent nahi hoga.
    vague_time = bool(
        moment is None
        and re.search(
            r"\b(uthte\s+hi|uthne\s+par|sone\s+se\s+pehle|khana\s+khane\s+ke\s+baad)\b",
            text,
        )
    )
    # Din/period bola par ghadi ka samay nahi ("parso yaad dila
    # dena", "kal shaam ko"): proposal record rehta hai, exact
    # samay ka sawaal compulsory hai — subah 9 andaze se nahi.
    no_clock_time = bool(moment is None and when.relative is None and when.recurrence == "none")
    return CalendarUnderstanding(
        intent="reminder_create",
        negated=partial_negated,
        slots=slots,
        understood=(f"Maine suna: {when_text} '{title}' ka reminder, {repeat}. Sahi hai?"),
        clarification=(
            "Uthte hi matlab lagbhag kitne baje? Samay bata do, andaza nahi lagaunga."
            if vague_time
            else "Kitne baje yaad dilau? Samay bata do, andaza nahi lagaunga."
            if no_clock_time
            else None
        ),
        complete=True,
    )


def _bill_name(text: str) -> tuple[str, str]:
    """Naam user ke shabdon se: 'paani ka bill', 'credit card bill',
    'hostel fees', 'internet recharge', 'kiraya', 'car insurance'."""
    # Layman recharge: "phone me paise dalwane hain" / "mobile wala
    # khatm ho gaya, dobara dalwa do" — recharge shabd bole bina bhi
    # wahi kaam hai. Rakam yahan invent nahi hoti.
    if re.search(
        r"\b(?:phone|mobile)\b[^,]{0,40}\b(?:paise|paisa)\s+dalwa\w*\b"
        r"|\b(?:phone|mobile)\s+wala\b[^,]{0,40}\b(?:khatm|dalwa\w*)\b"
        r"|\bdobara\s+dalwa\w*\b",
        text,
    ):
        return "mobile recharge", "recharge"
    kind = "recharge" if "recharge" in text else "bill"
    # Correction: "gas bill nahi, broadband bill" / "paani ka bill nahi,
    # bijli ka bill kitna" — mana wala bill hatao, dusra jeet-ta hai.
    text = re.sub(
        r"\b[a-z]+(?:\s+ka)?\s+bill\s+(?:nahi|nahin)\s*,?\s*"
        r"(?=[a-z]+(?:\s+ka)?\s+bill\b)",
        " ",
        text,
    )
    match = re.search(
        r"\b([a-z][a-z ]{0,40}?)(?:\s+ka|\s+ki|\s+ke)?\s+(bill|recharge|fees)\b",
        text,
    )
    if match:
        head = " ".join(match.group(1).split())
        head = re.sub(r"^.*\bbharne\s+(?:wala|wali)\s+(?:mera|meri)?\s*", "", head)
        head = re.sub(
            (
                r"^(?:bhai|yaar|arre|are|suno|dekho|mera|meri|ye|yeh|wo|is|agle|har|kya|tum|mujhe|wala|"
                r"wali|agar|jab|"
                r"usi|wahi|yehi|jaldi|turant|please)\s+"
            ),
            "",
            head,
        )
        head = re.sub(r"\s+(?:wala|wali)$", "", head)
        head = re.sub(r"\b(?:wala|wali)\s+(?:mera|meri)\s+", "", head)
        head = re.sub(r"^(?:tum|kya)\s+", "", " ".join(head.split()[-3:])).replace("dth", "DTH")
        head = re.sub(
            (
                r"^(?:har\s+)?(?:somvaar|mangalvaar|budhvaar|guruvaar|shukravaar|shanivaar|"
                r"ravivaar)\s*"
            ),
            "",
            head,
        )
        label = match.group(2)
        if head and head not in {
            "har",
            "mera",
            "meri",
            "ye",
            "yeh",
            "wo",
            "is",
            "agle",
            "yaar",
            "arre",
            "are",
            "suno",
            "dekho",
            "bhai",
        }:
            if label == "fees":
                return f"{head} fees", "bill"
            if head.endswith(label):
                return head, label
            if re.search(rf"\b{re.escape(head)}\s+ka\s+{label}\b", text):
                return f"{head} ka {label}", label
            return f"{head} {label}", label
    utility = re.search(
        r"\b(mobile|dth|gas|bijli|paani|internet|broadband|landline)\s+wala\b", text
    ) or re.search(
        # "bijli ka 850 wala paid mark kar do" / "bhara nahi hai bijli ka"
        r"\b(mobile|dth|gas|bijli|paani|internet|broadband|landline)\s+ka"
        r"(?:\s+(?:\d|wala\b)|$)",
        text,
    )
    if utility:
        return f"{utility.group(1).replace('dth', 'DTH')} bill", "bill"
    hisaab = re.search(r"\b([a-z]+)\s+wale\s+ka\s+hisaab\b", text)
    if hisaab:
        return hisaab.group(1), "bill"
    if re.search(r"\bcylinder\b", text):
        return "gas cylinder", "bill"
    if re.search(r"\bemi\b", text):
        return "emi", "bill"
    named = re.search(r"\b([a-z]+\s+insurance|kiraya|\w+\s+fees)\b", text)
    if named:
        return named.group(1), "bill"
    return ("recharge" if kind == "recharge" else "bill"), kind


def _bill_amount(text: str) -> Decimal | None:
    cleaned = re.sub(r"\b\d{1,2}\s*(?:tareekh|tarikh|date)\b", " ", text)
    correction = re.search(
        r"\b\d[\d,]*\s+(?:nahi|nahin)\s+(\d[\d,]*(?:\.\d{1,2})?)\s*(?:rupaye|rupay)?\b",
        cleaned,
    )
    if correction:
        value = Decimal(correction.group(1).replace(",", ""))
        return value if value > 0 else None
    match = re.search(
        r"(?:₹|rs\.?|inr|rupaye|rupay)\s*(\d[\d,]*(?:\.\d{1,2})?)"
        r"|(\d[\d,]*(?:\.\d{1,2})?)\s*(?:₹|rs\.?|inr|rupaye|rupay)\b",
        cleaned,
    )
    if match:
        value = Decimal((match.group(1) or match.group(2)).replace(",", ""))
        return value if value > 0 else None
    # Layman rakam: "350 ka pack", "799 wala", "239 wala plan",
    # "1800 ho gaya hai, dena hai", "299 wala kar do".
    match = (
        re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+ka\s+(?:pack|plan)\b", cleaned)
        or re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+wala\b", cleaned)
        or re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+ho\s+gaya\b", cleaned)
        or re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+ke\s+aas\s+paas\b", cleaned)
        or re.search(
            r"\b(ek|do|teen|chaar|paanch|chhe|saat|aath|nau|das|dedh|dhai)"
            r"\s+(hazaar|hazar|lakh|sau)\b",
            cleaned,
        )
    )
    if match:
        if (
            match.lastindex
            and match.lastindex >= 2
            and match.group(2)
            in (
                "hazaar",
                "hazar",
                "lakh",
                "sau",
            )
        ):
            words = {
                "ek": 1,
                "do": 2,
                "teen": 3,
                "chaar": 4,
                "paanch": 5,
                "chhe": 6,
                "saat": 7,
                "aath": 8,
                "nau": 9,
                "das": 10,
                "dedh": 1.5,
                "dhai": 2.5,
            }
            scale = {"hazaar": 1000, "hazar": 1000, "lakh": 100000, "sau": 100}
            value = Decimal(str(words[match.group(1)] * scale[match.group(2)]))
        else:
            value = Decimal(match.group(1).replace(",", ""))
        return value if value > 0 else None
    # "bill 850 hai / 850 ka bill aaya" — tareekh hata kar bacha number.
    match = (
        re.search(r"\b(?:bill|recharge)\s+(\d[\d,]*(?:\.\d{1,2})?)\b", cleaned)
        or re.search(r"\b(\d[\d,]*(?:\.\d{1,2})?)\s+ka\s+(?:bill|recharge)\b", cleaned)
        or re.search(r"\bbill\b[^,]{0,25}?\b(\d[\d,]*(?:\.\d{1,2})?)\s+ka\b", cleaned)
        or re.search(r"\b(?:bijli|paani|gas|broadband)\s+ka\s+(\d[\d,]*(?:\.\d{1,2})?)\b", cleaned)
    )
    if match:
        value = Decimal(match.group(1).replace(",", ""))
        return value if value > 0 else None
    # Bill context me akeli badi rakam: "EMI 4200 ki", "3200, bharna
    # padega", "kiraya de diya, 8000, likh lo". Tareekh/samay/phone
    # number rakam nahi hai.
    bare = re.search(r"(?<![\d/-])(\d{3,7})(?![\d/-])", cleaned)
    near = cleaned[max(0, bare.start() - 12) : bare.end() + 12] if bare else ""
    if bare and not re.search(r"\b(?:tareekh|baje)\b", near):
        value = Decimal(bare.group(1))
        return value if value > 0 else None
    return None


def _bill_amount_problem(text: str) -> str | None:
    """Negative ya 2 se zyada decimal wali rakam bill ki nahi hoti.

    "-850 rupaye" ka 850 uthana aur "850.999" ka 999 uthana dono
    galat the; rakam saaf poochhi jayegi, guess nahi hoga.
    """
    if re.search(
        r"(?:^|[\s,])-\s*\d[\d,]*(?:\.\d+)?\s*(?:rupaye|rupay|rs\.?|inr|₹)?\b"
        r"|\b(?:bill|recharge|amount|rakam)\s+-\s*\d",
        text,
    ):
        return "Bill ki rakam negative nahi hoti. Sahi rakam kitni hai, saaf batao?"
    if re.search(r"\b\d[\d,]*\.\d{3,}\b", text):
        return "Rakam me paise se zyada decimal aa raha hai. Sahi rakam kitni hai, saaf batao?"
    # Zero rakam chup-chaap gayab nahi hogi: "bill 0 rupaye" par
    # due tareekh poochhna galat tha, rakam hi saaf nahi hai.
    if re.search(
        r"(?<![\d,])0+(?:\.0+)?\s*(?:rupaye|rupay|rs\.?|inr|₹)\b"
        r"|\b(?:bill|recharge|amount|rakam)\s+0+(?:\.0+)?(?![\d,])",
        text,
    ):
        return "Bill ki rakam zero nahi hoti. Sahi rakam kitni hai, saaf batao?"
    return None


def _bill(text: str, now: datetime, negated: bool) -> CalendarUnderstanding:
    name, kind = _bill_name(text)
    generic = name in {"bill", "recharge"}
    paid_cue = bool(
        re.search(
            r"\b(bhar\s+diya|bhar\s+di|paid\s+kar|paid\s+(?:mat\s+)?mark|mark\s+(?:kar|karo)|"
            r"payment\s+ho\s+gaya|paid\s+ho\s+gaya|paid\s+hai|bhar\s+diya\s+hai|"
            r"recharge\s+kar\s+diya|recharge\s+ho\s+gaya|jama\s+kar\s+diya|"
            r"paid\s+(?:mat\s+)?dikha\w*|de\s+diye|de\s+diya|"
            r"bhar\s+di\b|kaat\s+do\s+list\s+se|tension\s+khatm)\b",
            text,
        )
    )
    query_cue = bool(
        re.search(
            r"\b(kitna\s+aaya|kitni\s+aayi|kitna\s+hai|kitni\s+hai|amount|"
            # "bijli wala kagaz aaya hai, kitna dena hai is baar"
            r"kitna\s+dena\s+hai|kitne\s+dene\s+hain|kitna\s+bharna\s+padega|"
            r"kab\s+due|due\s+kab|khatm\s+kab|kab\s+khatm|kab\s+bharna|"
            r"khatm\s+hone\s+wala|"
            r"check\s+karke\s+batao|bata\s+dena|bata\s+do|batao|list|dikhao)\b",
            text,
        )
    )
    create_cue = bool(
        re.search(
            r"\b(note\s+kar|save\s+kar|record|add\s+kar|jod\s+do|bill\s+jodo|"
            r"bill\s+bana\s+do|bill\s+banao|"
            # Recharge layman: paise dalwana / dobara dalwa do.
            r"paise\s+dalwa\w*|paisa\s+dalwa\w*|dobara\s+dalwa\w*|"
            r"recharge\s+(?:kar\s+do|karna\s+hai|karo)|"
            r"\d+\s+wala\s+kar\s+do|dena\s+hai|cylinder\s+book|"
            r"bharna\s+hai|bharni\s+hai)\b",
            text,
        )
        # "299 ka recharge har mahine khatm hoga" record hai; sirf
        # "kab khatm hoga" sawaal hai, create nahi.
        or (
            re.search(r"\bkhatm\s+hoga\b", text)
            and not re.search(r"\bkab\b", text)
            and _bill_amount(text) is not None
        )
    )
    base_slots: dict = {"bill_kind": kind}
    if not generic:
        base_slots["bill_name"] = name
    _amount_problem = _bill_amount_problem(text)
    if _amount_problem:
        return CalendarUnderstanding(
            intent="bill_create",
            slots=base_slots,
            understood="Samajh gaya, bill ki baat hai, par rakam saaf nahi hai.",
            clarification=_amount_problem,
            blocked=True,
        )
    _amount = _bill_amount(text)
    if _amount is not None:
        base_slots["amount_inr"] = _amount
    _when0 = _parse_when(text, now)
    if _when0.day is not None:
        base_slots["due_date"] = _when0.day.isoformat()
    # Sawaal paid nahi hai: "bijli bill bhar diya kya maine, check
    # karke batao" jaankari hai, paid mark nahi.
    if re.search(r"\bbhar\s+diya\s+kya\b", text) or re.search(
        r"\b(?:check\s+karke|dekh\s+ke)\s+batao\b", text
    ):
        return CalendarUnderstanding(
            intent="bill_query",
            slots=base_slots,
            understood=(
                f"Samajh gaya, '{name}' bhar diya hai ya nahi, record se check karke batana hai."
            ),
        )
    if re.search(r"\bnaam\s+yaad\s+nahi\b", text) and re.search(r"\bbill\b", text):
        return CalendarUnderstanding(
            intent="bill_query",
            slots=base_slots,
            understood=(
                "Samajh gaya, bill ka naam yaad nahi aa raha. "
                "Record dekhkar batana hai, guess nahi karunga."
            ),
            clarification="Bill kis cheez ka tha, thoda ishara do?",
        )
    if paid_cue:
        if negated:
            return CalendarUnderstanding(
                intent="bill_mark_paid",
                negated=True,
                slots=base_slots,
                understood="Samajh gaya, paid mark nahi karna hai.",
            )
        if generic:
            return CalendarUnderstanding(
                intent="bill_mark_paid",
                slots=base_slots,
                understood="Samajh gaya, bill bhar diya hai aur paid mark karna hai.",
                clarification=(
                    "Kaunsa bill bhar diya hai? Naam bata do, galat wala paid nahi karunga."
                ),
                complete=True,
            )
        return CalendarUnderstanding(
            intent="bill_mark_paid",
            slots=base_slots,
            understood=(
                f"Maine suna: '{name}' bhar diya hai, paid mark kar dun? "
                "Sahi hai? (Payment yahan se nahi hota, sirf record hoga.)"
            ),
            complete=True,
        )
    # "credit card bill kab bharna hai, kitna aaya" sawaal hai,
    # bharna hai shabd ke bawjud create nahi — jab tak note/record
    # jaisa pakka create sanket na ho.
    strong_create = bool(
        re.search(r"\b(note\s+kar|save\s+kar|record|add\s+kar|jod\s+do|bill\s+bana)\b", text)
    )
    if (
        query_cue
        and (not create_cue or not strong_create)
        and re.search(r"\b(kab|kitna|kitni)\b", text)
    ):
        return CalendarUnderstanding(
            intent="bill_query",
            negated=False,
            slots=base_slots,
            understood=f"Samajh gaya, '{name}' ki rakam/due tareekh record se dekhkar batani hai.",
        )
    if query_cue and not create_cue:
        return CalendarUnderstanding(
            intent="bill_query",
            # "recharge abhi mat karo, sirf batao kab khatm hoga" me
            # recharge mana hai, jaankari haan hai.
            negated=bool(negated and re.search(r"\bsirf\s+batao\b", text)),
            slots=base_slots,
            understood=(
                f"Samajh gaya, '{name}' ki rakam/due tareekh record se dekhkar batani hai."
            ),
        )
    # Create: naam ke saath rakam, due tareekh ya recurrence me se ek
    # ho to proposal tayyar hai; sirf "bill add karo" par sawaal.
    when = _parse_when(text, now)
    slots = {**base_slots, "recurrence": when.recurrence}
    amount = _bill_amount(text)
    if amount is not None:
        slots["amount_inr"] = amount
    if negated:
        return CalendarUnderstanding(
            intent="bill_create",
            negated=True,
            slots=slots,
            understood="Samajh gaya, bill add nahi karna hai.",
        )
    if when.recurrence == "daily":
        return CalendarUnderstanding(
            intent="bill_create",
            slots={**slots, "recurrence": "none"},
            understood="Samajh gaya, bill add karna hai.",
            clarification=(
                "Roz wala bill record nahi hota; har hafte hai ya "
                "har mahine? Due tareekh ke saath batao."
            ),
            blocked=True,
        )
    if when.problem:
        return CalendarUnderstanding(
            intent="bill_create",
            slots=slots,
            understood="Samajh gaya, bill add karna hai, par tareekh saaf nahi hai.",
            clarification=when.problem,
            blocked=True,
        )
    due = when.day
    if due is not None:
        slots["due_date"] = due.isoformat()
    if generic and when.recurrence != "none":
        slots["bill_name"] = "Bill" if kind == "bill" else "recharge"
        generic = False
    if generic or (amount is None and due is None and when.recurrence == "none"):
        return CalendarUnderstanding(
            intent="bill_create",
            slots=slots,
            understood="Samajh gaya, bill add karna hai.",
            clarification=(
                "Recharge kitne ka karna hai? Rakam bata do, andaza nahi lagaunga."
                if kind == "recharge" and amount is None
                else "Due tareekh kab hai? Jaise 15 tareekh, kal, ya har somvaar."
                if not generic
                else "Kaunsa bill hai aur due tareekh kab hai? Naam bata do."
            ),
        )
    repeat = {
        "none": "ek baar",
        "weekly": "har hafte",
        "monthly": "har mahine",
        "daily": "har roz",
    }[when.recurrence]
    amount_text = f", rakam {amount} INR" if amount is not None else ", rakam abhi nahi batayi"
    due_text = (
        f", due {due.strftime('%d %b %Y')}"
        if due
        else ", due tareekh confirmation par pakki karenge"
    )
    return CalendarUnderstanding(
        intent="bill_create",
        slots=slots,
        understood=(
            f"Maine suna: '{slots.get('bill_name', name)}' {repeat}{due_text}"
            f"{amount_text}. Sahi hai? "
            "(Payment yahan se nahi hoga, sirf record aur yaad-dihani.)"
        ),
        complete=True,
    )


def parse_schedule_when(message: str, *, now: datetime | None = None) -> dict:
    """Scheduled task ka samay: wahi ghadi jo reminder ki hai.

    Returns {run_at, recurrence, problem}: run_at Asia/Kolkata
    aware ISO ya None, recurrence none/daily/weekly (scheduled
    task monthly nahi chalta, wo problem bankar sawaal banega),
    problem uljhe/beete samay ki wajah ya None. Andaza kabhi nahi:
    "roz subah 8 baje" ka aaj ka 8 beet chuka ho to kal ka 8 hai,
    kyunki roz wala kaam aage ke din se shuru hota hai.
    """
    text = _norm(message)
    now = (now or datetime.now(IST)).astimezone(IST)
    when = _parse_when(text, now)
    if when.problem:
        return {"run_at": None, "recurrence": when.recurrence, "problem": when.problem}
    if when.recurrence == "monthly":
        return {
            "run_at": None,
            "recurrence": "monthly",
            "problem": (
                "Scheduled task roz ya hafte par chal sakta hai, "
                "mahine wala abhi nahi. Roz ya hafte me se kaunsa rakhein?"
            ),
        }
    moment = None
    if when.relative is not None:
        moment = now + when.relative
    elif when.hour is not None:
        day = when.day or now.date()
        moment = datetime(day.year, day.month, day.day, when.hour, when.minute, tzinfo=IST)
        if moment <= now:
            if when.recurrence == "daily":
                moment += timedelta(days=1)
            elif when.recurrence == "weekly":
                moment += timedelta(days=7)
            else:
                return {
                    "run_at": None,
                    "recurrence": when.recurrence,
                    "problem": (
                        f"Ye samay ({_fmt_moment(moment)} IST) beet chuka hai. "
                        "Kal ke liye karun, ya koi aur samay batao?"
                    ),
                }
    return {
        "run_at": moment.isoformat() if moment is not None else None,
        "recurrence": when.recurrence,
        "problem": None,
    }


def understand_calendar(
    message: str, *, now: datetime | None = None
) -> CalendarUnderstanding | None:
    """Reminder/bill ki baat hai to structured samajh, warna None.

    Emergency yahan nahi dekhi jati — wo hamesha isse pehle chalti hai.
    """
    text = _norm(message)
    if not text:
        return None
    now = (now or datetime.now(IST)).astimezone(IST)
    # Negation sirf action par: "bhoolna mat", "X nahi Y" correction aur
    # "450 nahi 1850" rakam-badlaav mana karna nahi hai.
    negated = bool(
        re.search(
            r"\b(?:mat|nahi|nahin)\s+(?:lagao|laga|dilana|dilao|dila|add|jodo|mark|"
            r"bharo|karna|karo|chahiye|dikhao|dikhana|banao|bana)\b"
            r"|\byaad\s+(?:mat|nahi|nahin)\s+dilana\b"
            r"|\b(?:reminder|bill|recharge)\s+(?:mat|nahi|nahin)\b"
            # "school fees abhi paid mat dikhao, paisa gaya nahi hai"
            r"|\bpaid\s+mat\s+(?:mark|dikhao|dikhana)\b|\bmat\s+mark\b"
            r"|\bpaisa\s+gaya\s+(?:nahi|nahin)\b"
            r"|\breminder\s+(?:nahi|nahin)\s+(?:chahiye|lagana)\b",
            text,
        )
        # Bill correction me pehla bill mana hai, dusra haan hai:
        # "gas bill nahi broadband bill bhar diya, paid mark kar do".
        and not re.search(
            r"\b[a-z]+(?:\s+ka)?\s+bill\s+(?:nahi|nahin)\s*,?\s*"
            r"[a-z]+(?:\s+ka)?\s+bill\b",
            text,
        )
    )

    if re.search(
        r"\b(?:kya\s+kya\s+yaad\s+dilana\s+hai|kuch\s+yaad\s+dilana\s+tha|"
        r"yaad\s+dilana\s+hai\s+tumhe|list\s+bata\s+do\s+purani|"
        r"purani\s+wali\s+list|us\s+reminder\s+ko\s+hata\s+do)\b",
        text,
    ):
        return CalendarUnderstanding(
            intent="reminder_list",
            negated=False,
            understood="Samajh gaya, tumhare reminders dikhane hain.",
        )
    if re.search(
        r"\b(mere|meri|saare|sare|aaj\s+ke|kal\s+ke)\s+(?:kitne\s+)?reminders?\b"
        r"|\bkitne\s+reminders?\b"
        r"|\breminders?\s+(?:list|batao|dikhao)\b"
        r"|\blist\s+dikhao\b[^,]*\breminders?\b"
        r"|\breminders?\b[^,]*\blist\b"
        # Layman: "meri yaad wali list dikhao" wahi reminder list hai.
        r"|\byaad\s+wali\s+list\b|\byaad\s+ki\s+list\b"
        r"|\bmeri\s+yaad\b[^,]*\b(?:list|dikhao|batao)\b",
        text,
    ) and not re.search(
        r"\b(?:reminder\s+(?:banao|lagao|chahiye)|yaad dilana|reminder banao)\b", text
    ):
        # "reminder mat lagao, sirf batao mere reminders": list haan hai,
        # mana sirf naya reminder lagane ko hai.
        return CalendarUnderstanding(
            intent="reminder_list",
            negated=False,
            understood="Samajh gaya, naya reminder nahi lagana, tumhare reminders dikhane hain.",
        )
    partial_negated = bool(
        negated
        and re.search(
            r"\b(?:mat|nahi|nahin)\s+(?:dilana|dilao|lagana|lagao)\b[^,]*,"
            r"[^,]*\b(?:yaad\s+dilana|reminder)\b",
            text,
        )
    )
    # Pakka bill: bill shabd + rakam + due/bharna/bana-do ho to bill
    # hi jeet-ta hai; saath wala "yaad rakhna" use reminder nahi
    # banata. Explicit "reminder lagao / yaad bhi dila dena" alag
    # dusra kaam hai, wo yahan nahi rukta.
    strong_bill = bool(
        (_BILL_WORD.search(text) or re.search(r"\b\w+\s+fees\b", text))
        and _bill_amount(text) is not None
        and re.search(
            r"\b(?:20\d{2}-\d{2}-\d{2}|\d{1,2}\s+tareekh|due|last\s+date|"
            r"bharna\s+hai|bharni\s+hai|bill\s+bana\s+do|bill\s+banao|add\s+kar|record|"
            r"note\s+kar|jod\s+do)\b",
            text,
        )
        and not re.search(r"\b(?:reminder\s+(?:lagao|laga|banao)|yaad\s+bhi\s+dila\w*)\b", text)
    )
    if strong_bill:
        return _bill(text, now, negated)
    if re.search(r"\breminder\s+(?:lagao|laga|banao|chahiye)\b", text):
        return _reminder(
            text, now, negated and not partial_negated, partial_negated=partial_negated
        )
    if re.search(r"\byaad\s+dilana\b", text) and not re.search(
        r"\b(rupaye|due|last date|paid)\b", text
    ):
        return _reminder(
            text, now, negated and not partial_negated, partial_negated=partial_negated
        )
    # "agar bijli ka bill zyada aaye to yaad dila dena bharne ki" reminder
    # hai, bill sirf vishay hai. Paid/query wala bill isse nahi rukta.
    if _REMINDER_CUE.search(text) and not re.search(r"\b(paid|mark|kitna aaya|bhar diya)\b", text):
        return _reminder(
            text, now, negated and not partial_negated, partial_negated=partial_negated
        )
    # Bill ki baat me "yaad rakhna" aaye to bhi bill hi hai, reminder nahi.
    if (
        _BILL_WORD.search(text)
        or re.search(r"\b\w+\s+fees\b.*\b(rupaye|due|last date|bharna|paid|kitna)\b", text)
        or re.search(r"\b(kiraya|insurance)\b.*\b(kitna|paid|bhar diya|due|mark)\b", text)
        or re.search(
            # "gas wala bhar diya, paid mark karo" — comma ke paar bhi
            r"\b(mobile|dth|gas|bijli|paani|internet|broadband)\s+wala\b[^.]*"
            r"\b(kitna|aaya|mark|paid|bhar\s+diya)\b",
            text,
        )
        or re.search(
            r"\b(mobile|dth|gas|bijli|paani|internet|broadband)\s+ka\s+\d+\s+wala\b",
            text,
        )
        # Layman kagaz/recharge: "bijli wala kagaz aaya, kitna dena
        # hai" aur "phone me paise dalwane hain, khatm hone wala hai".
        or re.search(
            r"\b(?:kiraya|emi|cylinder)\b[^.]*"
            r"\b(?:dena|de\s+diya|note|book|jaani|kat-ti|kat\s+ti|har\s+mahine)\b"
            r"|\b\w+\s+wale\s+ka\s+hisaab\b"
            r"|\bschool\s+fees\b[^.]*\b(?:bharni|bhar\s+di|bharna)\b"
            r"|\b(?:bijli|light|paani|gas)\s+wala\s+kagaz\b"
            r"|\b(?:phone|mobile)\b[^,]{0,40}\b(?:paise|paisa)\s+dalwa\w*\b"
            r"|\b(?:phone|mobile)\s+wala\b[^,]{0,40}\b(?:khatm|dalwa\w*)\b"
            r"|\bdobara\s+dalwa\w*\b",
            text,
        )
    ):
        return _bill(text, now, negated)
    if _REMINDER_CUE.search(text) or re.search(r"\breminder\b", text):
        return _reminder(
            text, now, negated and not partial_negated, partial_negated=partial_negated
        )
    return None
