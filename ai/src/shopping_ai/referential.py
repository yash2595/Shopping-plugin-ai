"""Referential voice commands: "dusra wala kholo", "reviews tak le ja".

Screen par dikh rahe product/page ki taraf ishara karne wale commands ka
deterministic parser. Ye sirf SAMAJHTA hai (intent + ordered tool actions);
koi click/scroll execute nahi karta. Frontend/backend in tool naamon ko
wire karte hain:

- ``open_offer``        ordinal/reference ke saath (pehla/dusra/ye wala)
- ``scroll_to_reviews`` page ko reviews wale hisse tak le jana
- ``scroll_up`` / ``scroll_down``
- ``analyze_reviews``   reviews padh/analyze karke summary
- ``review_verdict``    "lena chahiye ya nahi" ka suggestion

Negation ("pehla mat kholo") par action propose nahi hota: parse negated
intent deta hai aur ``actions`` khaali rehta hai. Cart/purchase/email/
doctor/price/compare wale commands ye parser nahi chheenta — wo purane
routes ke hain (verdict idiom "kharidna chahiye ya nahi" iska apvaad hai,
wo kharidne ka order nahi, salah ka sawaal hai).
"""

import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from shopping_ai.models import Contract

ReferentialTool = Literal[
    "open_offer",
    "scroll_to_reviews",
    "scroll_up",
    "scroll_down",
    "analyze_reviews",
    "review_verdict",
]
REFERENTIAL_TOOLS: tuple[str, ...] = (
    "open_offer",
    "scroll_to_reviews",
    "scroll_up",
    "scroll_down",
    "analyze_reviews",
    "review_verdict",
)
# Planner ke liye sahi execution kram: pehle product kholo, phir reviews
# tak scroll, phir padho, phir verdict. Scroll up/down beech me jahan
# user ne kaha wahi rehta hai (stable sort, ek hi stage).
TOOL_STAGE = {
    "open_offer": 0,
    "scroll_to_reviews": 1,
    "scroll_up": 1,
    "scroll_down": 1,
    "analyze_reviews": 2,
    "review_verdict": 3,
}


class ReferentialAction(Contract):
    """Ek wire-able tool step. Ordinal sirf tab jab reference=ordinal."""

    tool: ReferentialTool
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    ordinal: int | None = Field(default=None, ge=1, le=10, strict=True)

    @model_validator(mode="after")
    def ordinal_shape(self):
        if (self.reference == "ordinal") != (self.ordinal is not None):
            raise ValueError("Ordinal reference requires exactly one index")
        return self


class ReferentialParse(Contract):
    """Parser ka result: primary intent + kram me actions.

    ``intent`` aakhri/main goal hai (compound me verdict), ``actions``
    user ke bole hue kram me hain; planner inhe TOOL_STAGE se sahi
    execution kram me rakhta hai. Negated parse me actions khaali hain.
    """

    intent: ReferentialTool
    actions: tuple[ReferentialAction, ...] = ()
    negated: bool = False
    correction: bool = False
    reference: Literal["selected", "previous", "ordinal"] = "selected"
    ordinal: int | None = Field(default=None, ge=1, le=10, strict=True)
    understood: Annotated[str, Field(min_length=1, max_length=300)]


_ORDINALS = {
    "first": 1,
    "pehla": 1,
    "pehli": 1,
    "pehle": 1,
    "1st": 1,
    "second": 2,
    "dusra": 2,
    "dusri": 2,
    "dusre": 2,
    "doosra": 2,
    "doosri": 2,
    "doosre": 2,
    "2nd": 2,
    "third": 3,
    "teesra": 3,
    "teesri": 3,
    "teesre": 3,
    "3rd": 3,
    "fourth": 4,
    "chautha": 4,
    "chaute": 4,
    "chauthi": 4,
    "chauthhe": 4,
    "4th": 4,
    "fifth": 5,
    "paanchva": 5,
    "paanchvi": 5,
    "paanchve": 5,
    "panchva": 5,
    "5th": 5,
    "sixth": 6,
    "chhatha": 6,
    "chhathi": 6,
    "chhathe": 6,
    "6th": 6,
    "seventh": 7,
    "saatva": 7,
    "saatvi": 7,
    "saatve": 7,
    "7th": 7,
    "eighth": 8,
    "aathva": 8,
    "aathvi": 8,
    "aathve": 8,
    "8th": 8,
    "ninth": 9,
    "nauva": 9,
    "nauvi": 9,
    "nauve": 9,
    "9th": 9,
    "tenth": 10,
    "dasva": 10,
    "dasvi": 10,
    "dasve": 10,
    "10th": 10,
}
_ORDINAL_RE = re.compile(r"\b(" + "|".join(sorted(_ORDINALS, key=len, reverse=True)) + r")\b")
_NUMBER_WALA_RE = re.compile(
    r"\b(?:number|no\.?|num)\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:number|no\.?)\s+wala\b"
    r"|\b(\d{1,2})\s+wala\b"
)
_OPEN_VERB = (
    r"(?:kholo|khol\s*do|khol\s*de|kholna|khol\s*ke|kholkar|khol|open\s*kar\w*|"
    r"open\s*karo|open|click\s*kar\w*|tap\s*kar\w*|chuno|select\s*kar\w*|"
    r"(?:offer|product|item|wala|wali)\s+(?:pe|par)\s+le\s+(?:chalo|jao|ja\s*do))"
)
_REVIEW_WORD = r"(?:reviews?|riviews?|reveiw|rating|ratings|feedback)"
# Verdict idiom: salah ka sawaal, kharidne ka order nahi. Isme "nahi"
# negation nahi hai ("lena chahiye ya nahi").
_VERDICT_RE = re.compile(
    r"\b(?:lena|le\s*lu|le\s*loon|lu|loon|kharidna|kharidu|kharid\s*lu|"
    r"buy\s*karna|buy\s*karu)\s+(?:chahiye|chaiye)\s+ya\s+(?:nahi|nahin|na)\b"
    r"|\b(?:lu|loon|le\s*lu)\s+ya\s+(?:na\s+lu|nahi|nahin)\b"
    r"|\bworth\s+(?:hai|rahega|hoga)\s+(?:ya\s+nahi|kya)\b"
    r"|\bpaisa\s+vasool\s+(?:hai|hoga|rahega)\s*(?:ya\s+nahi|kya)?\b"
    r"|\b(?:ye|yeh|is|isko|ye\s+wala|yeh\s+wala)\s+(?:sahi|theek|thik|accha|achha)"
    r"\s+(?:rahega|hai|hoga)\s+(?:ya\s+nahi|kya)\b"
    r"|\bsahi\s+rahega\s+kya\b"
    r"|\brecommend\s+(?:karoge|karogi|karo\s*ge|karte\s+ho)\b"
    r"|\bbatao\s+(?:lu|loon|lena\s+chahiye)\s+(?:ya\s+nahi|ki\s+nahi|kya)\b"
    r"|\bverdict\s+(?:batao|do|de\s+do)\b"
    r"|\b(?:lu|loon|le\s*lu|lena)\s+ya\s+(?:chhod\s+du|chhod\s+dun|rehne\s+du)\b"
    r"|\blena\s+(?:theek|thik|sahi)\s+rahega\s+(?:ya\s+nahi|kya)\b"
    r"|\bchhod\s+du\s+kya\b|\bfinal\s+batao\b[^,]{0,30}?\b(?:lena|lu)\b"
)
_ANALYZE_RE = re.compile(
    _REVIEW_WORD + r"\b[^,]{0,40}?\b(?:padh\w*|analyze|analyse|analysis|summary|saransh|"
    r"nichod|samjha\w*|dekh\s*ke|dekh\s*kar|check\s*kar\w*)\b"
    r"|\b(?:logon|logo|log)\s+ki\s+baaton\s+ka\s+nichod\b"
    r"|\b(?:achhai|burai|kharabi|shikayat)\w*\s+(?:kya|kaisi|kaunsi)\b"
    r"|\bnichod\s+(?:batao|bata|do)\b"
    r"|\b(?:padh\w*|analyze|analyse)\b[^,]{0,30}?\b" + _REVIEW_WORD + r"\b"
    r"|\blogo?\s+ne\s+kya\s+(?:bola|kaha|likha)\b"
    r"|\blog\s+kya\s+keh\s+rahe\b"
    r"|\b" + _REVIEW_WORD + r"\s+(?:me|mein)\s+(?:kya|kaisi|kaisa)\b"
    r"|\bshikayat\w*\s+(?:kya|kaisi)\b[^,]{0,30}?\b" + _REVIEW_WORD + r"\b"
    r"|\b" + _REVIEW_WORD + r"\b[^,]{0,30}?\bshikayat\w*\b"
)
_SCROLL_REVIEWS_RE = re.compile(
    r"\b" + _REVIEW_WORD + r"\b[^,]{0,40}?\b(?:scroll|le\s+ja\w*|le\s+chalo|"
    r"tak\s+ja\w*|par\s+ja\w*|me\s+ja\w*|mein\s+ja\w*|dikhao|dikha\s+do|"
    r"wale\s+hisse|wala\s+hissa)\b"
    r"|\b(?:scroll|neeche|le\s+ja\w*|le\s+chalo)\b[^,]{0,40}?\b" + _REVIEW_WORD + r"\b"
    r"|\b" + _REVIEW_WORD + r"\s+(?:tak|wale\s+hisse\s+me|wale\s+hisse\s+mein)\b"
)
_SCROLL_UP_RE = re.compile(
    r"\bupar\s+wapas\s+(?:le\s+ja\w*|jao|ja\s*do)\b"
    r"|\b(?:wapas\s+|phir\s+se\s+|dobara\s+)?upar\s+(?:mat\s+|nahi\s+)?(?:jao|ja\s*do|le\s+ja\w*|"
    r"le\s+chalo|scroll\s*kar\w*|karo|kar\s*do)\b"
    r"|\bscroll\s+up\b|\bupar\s+scroll\b|\bsabse\s+upar\s+(?:jao|le\s+ja\w*)\b"
    r"|\bupar\s+wala\s+hissa\b[^,]{0,20}?\b(?:dikhao|dikha\s+do)\b"
)
_SCROLL_DOWN_RE = re.compile(
    r"\bneeche\s+(?:aur\s+)?(?:dikhao|dikha\s+do)\b"
    r"|\b(?:thoda\s+|aur\s+|zara\s+)?neeche\s+(?:mat\s+|nahi\s+)?(?:jao|ja\s*do|le\s+ja\w*|"
    r"le\s+chalo|scroll\s*kar\w*|karo|kar\s*do)\b"
    r"|\bscroll\s+down\b|\bneeche\s+scroll\b|\baur\s+neeche\b"
    r"|\bpage\s+neeche\b"
)
# Ye commands purane routes ke hain; referential parser inhe nahi lega.
_FOREIGN_RE = re.compile(
    r"\bcart\b|\bcheckout\b|\bpayment\b|\border\s+kar\w*\b|\bemail\b|\bmail\b"
    r"|\bdoctor\b|\bappointment\b|\bcompare\b|\bcomparison\b|\btulna\b"
    r"|\bdraft\b|\bbhejo\b|\bbhej\s+do\b|\blikho\b"
    r"|\bsearch\b|\bwebsites?\b|\bstores?\b|\bstock\b|\bseller\b"
    r"|\bkaun\s+sa\s+(?:sasta|accha|achha|better|behtar)\b"
    r"|\bprice\s+(?:batao|bata|kitna|kitni|kya)\b|\bkitne\s+ka\b|\bkitni\s+ki\b"
    r"|\bdaam\s+(?:batao|bata|kitna)\b"
)
_NEGATION_RE = re.compile(r"\b(mat|nahi|nahin|don't|dont|not|never)\b")
_CLAUSE_SPLIT_RE = re.compile(r"[,;]|\b(?:aur|phir|then|lekin|par|magar)\b")


def _ordinal_of(text: str) -> tuple[int | None, int]:
    """(ordinal, position). 'sabse upar wala' = pehla, position -1 agar nahi."""
    for match in _ORDINAL_RE.finditer(text):
        # "reviews dikha do pehle" / "pehle reminder laga do" me pehle
        # kram ka shabd hai, pehla product nahi.
        if match.group(1) == "pehle" and not re.match(
            r"\s+(?:wala|wale|wali)\b", text[match.end():]
        ):
            continue
        return _ORDINALS[match.group(1)], match.start()
    match = _NUMBER_WALA_RE.search(text)
    if match:
        value = int(next(g for g in match.groups() if g))
        if 1 <= value <= 10:
            return value, match.start()
    match = re.search(r"\b(?:sabse\s+)?upar\s+wala\b", text)
    if match:
        return 1, match.start()
    return None, -1


def _reference_of(text: str, ordinal: int | None) -> tuple[str, int | None]:
    # "usse pehle wala" / "uske baad wala" relative ishara hai, pehla/dusra
    # ordinal nahi — "pehle" shabd ko ordinal 1 mat samjho.
    if re.search(r"\b(?:usse|uske|iske|is ke)\s+(?:pehle|baad)\s+wala\b", text):
        return "previous", None
    if ordinal is not None:
        return "ordinal", ordinal
    if re.search(r"\b(pichla|pichli|pichle|previous)\b", text):
        return "previous", None
    return "selected", None


def _clause_actions(clause: str, *, standalone_ok: bool) -> list[tuple[int, ReferentialAction]]:
    """Ek clause ke actions (position, action) — bole hue kram me."""
    found: list[tuple[int, ReferentialAction]] = []
    ordinal, _pos = _ordinal_of(clause)
    reference, ord_value = _reference_of(clause, ordinal)
    if reference == "previous":
        ord_value = None
    has_review = bool(re.search(r"\b" + _REVIEW_WORD + r"\b", clause))

    verdict = _VERDICT_RE.search(clause)
    if verdict:
        found.append(
            (
                verdict.start(),
                ReferentialAction(tool="review_verdict", reference=reference, ordinal=ord_value),
            )
        )
    analyze = _ANALYZE_RE.search(clause)
    if analyze:
        found.append(
            (
                analyze.start(),
                ReferentialAction(tool="analyze_reviews", reference=reference, ordinal=ord_value),
            )
        )
    elif verdict and has_review:
        # "reviews dekhke bata lena chahiye ya nahi": pehle padhna padega.
        found.append(
            (
                verdict.start() - 1,
                ReferentialAction(tool="analyze_reviews", reference=reference, ordinal=ord_value),
            )
        )
    scroll_rev = _SCROLL_REVIEWS_RE.search(clause)
    if scroll_rev and not analyze:
        # "reviews padhke bata" me scroll alag se nahi bola gaya; planner
        # analyze se pehle scroll step khud jodta hai.
        found.append(
            (
                scroll_rev.start(),
                ReferentialAction(tool="scroll_to_reviews", reference=reference, ordinal=ord_value),
            )
        )
    elif scroll_rev and re.search(r"\bscroll\b|\ble\s+(?:ja\w*|chalo)\b", clause):
        found.append(
            (
                scroll_rev.start(),
                ReferentialAction(tool="scroll_to_reviews", reference=reference, ordinal=ord_value),
            )
        )

    # Open: ordinal/ye-wala/wo-wala + kholne wala verb, ya akela ishara.
    open_match = re.search(r"\b" + _OPEN_VERB + r"\b", clause)
    deictic = re.search(
        r"\b(?:ye|yeh|wo|woh|usi|is|isko|usko)\s+(?:jo\s+)?(?:\w+\s+)?wala\b"
        r"|\bye\s+jo\b|\bjo\s+(?:pehla|dusra|teesra)\b"
        r"|\b(?:uske|usse|iske)\s+(?:baad|pehle)\s+wala\b"
        r"|\bwahi\s+wala\b",
        clause,
    )
    show_match = re.search(r"\b(?:dikhao|dikha\s+do|dikha)\b", clause)
    standalone = (
        standalone_ok
        and bool(
            re.fullmatch(
                r"(?:arre\s+|are\s+)?(?:ye|yeh|wo|woh)?\s*(?:jo\s+)?"
                r"(?:pehla|pehli|dusra|dusri|doosra|teesra|chautha|paanchva|chhatha|"
                r"saatva|aathva|nauva|dasva|first|second|third)?\s*"
                r"(?:wala|wali|wale|product|offer|item)?\s*(?:hai)?",
                clause.strip(),
            )
        )
        and bool(deictic or ordinal is not None)
    )
    if open_match and (
        ordinal is not None or deictic or re.search(r"\b(?:product|offer|item|wala|wali)\b", clause)
    ):
        found.append(
            (
                open_match.start(),
                ReferentialAction(tool="open_offer", reference=reference, ordinal=ord_value),
            )
        )
    elif (
        show_match
        and deictic
        and ordinal is None
        and not has_review
        # "ye mehenga wala mat dikhao, sasta dikhao" daam-pasand hai,
        # product kholne ka command nahi.
        and not re.search(r"\b(?:mehenga|mehengi|sasta|sasti)\s+wala\b", clause)
    ):
        # "ye wala dikhao" = wahi kholke dikhao. "dusra wala dikhao" /
        # "sasta dikhao" dusra option dikhane ki baat hai (requirements),
        # kholne ka command nahi — wo purana route lega.
        found.append(
            (
                show_match.start(),
                ReferentialAction(tool="open_offer", reference=reference, ordinal=ord_value),
            )
        )
    elif standalone:
        found.append(
            (0, ReferentialAction(tool="open_offer", reference=reference, ordinal=ord_value))
        )

    if not has_review:
        up = _SCROLL_UP_RE.search(clause)
        if up and not any(a.tool == "open_offer" for _p, a in found):
            found.append((up.start(), ReferentialAction(tool="scroll_up")))
        down = _SCROLL_DOWN_RE.search(clause)
        if down and not any(a.tool == "open_offer" for _p, a in found):
            found.append((down.start(), ReferentialAction(tool="scroll_down")))
    elif re.search(r"\bwapas\s+upar\b|\bupar\s+(?:jao|le\s+ja\w*)\b", clause):
        up = _SCROLL_UP_RE.search(clause)
        if up:
            found.append((up.start(), ReferentialAction(tool="scroll_up")))
    return sorted(found, key=lambda item: item[0])


def _clause_negated(clause: str) -> bool:
    """Clause me action mana hai kya. Verdict idiom ki 'nahi' mana nahi hai."""
    cleaned = re.sub(r"\b(?:arre nahi|are nahi|nahi nahi|mera matlab)\b", " ", clause)
    cleaned = _VERDICT_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\bya\s+(?:nahi|nahin)\b", " ", cleaned)
    return bool(_NEGATION_RE.search(cleaned))


_UNDERSTOOD = {
    "open_offer": "Samajh gaya, wahi wala product kholna hai.",
    "scroll_to_reviews": "Samajh gaya, reviews wale hisse tak le jana hai.",
    "scroll_up": "Samajh gaya, page wapas upar le jana hai.",
    "scroll_down": "Samajh gaya, page neeche le jana hai.",
    "analyze_reviews": "Samajh gaya, reviews padhke summary batani hai.",
    "review_verdict": "Samajh gaya, reviews dekhke batana hai lena chahiye ya nahi.",
}
_NEGATED_UNDERSTOOD = {
    "open_offer": "Samajh gaya, ye wala nahi kholna hai. Koi action nahi kiya.",
    "scroll_to_reviews": "Samajh gaya, reviews tak nahi jana hai. Koi action nahi kiya.",
    "scroll_up": "Samajh gaya, upar nahi jana hai. Koi action nahi kiya.",
    "scroll_down": "Samajh gaya, neeche nahi jana hai. Koi action nahi kiya.",
    "analyze_reviews": "Samajh gaya, reviews nahi padhne hain. Koi action nahi kiya.",
    "review_verdict": "Samajh gaya, abhi verdict nahi chahiye. Koi action nahi kiya.",
}


def parse_referential(message: str) -> ReferentialParse | None:
    """Referential command samjho, warna None (purana route chalega)."""
    text = " ".join(message.casefold().split()).strip(" .!?")
    # "dusra kholo, reviews padho, cart me mat daalna": cart sirf mana
    # wale clause me hai to wo clause hatao, haan wala kaam chalta hai.
    # Cart haan wala ho to purana route hi lega (foreign).
    if re.search(r"\bcart\b", text):
        kept = [
            clause
            for clause in (c.strip() for c in _CLAUSE_SPLIT_RE.split(text))
            if clause
            and not (
                re.search(r"\bcart\b", clause) and _clause_negated(clause)
            )
        ]
        if kept and not any(re.search(r"\bcart\b", clause) for clause in kept):
            text = ", ".join(kept)
    if not text or _FOREIGN_RE.search(text):
        # Verdict idiom me "kharidna" hai par order nahi; _FOREIGN_RE use
        # nahi pakadta. Cart/price/compare aate hi ye parser peeche hat-ta hai.
        return None
    if re.search(r"\b(?:kharid\s+lo|kharid\s+do|buy\s+kar\w*|order\s+kardo)\b", text) and (
        not _VERDICT_RE.search(text)
    ):
        return None
    text = re.sub(r"\baur\s+(neeche|upar)\b(?!\s+wala)", r"\1 jao", text)
    # "upar wala hissa phir dikhao" me phir dobara hai, clause-jod nahi.
    text = re.sub(r"\bphir\s+(dikhao|dikha\s+do)\b", r"dobara \1", text)
    text = re.sub(r"\b(neeche|upar)\s+aur\s+(dikhao|dikha do)\b", r"\1 \2", text)
    ordinal_values = {
        _ORDINALS[m.group(1)]
        for m in _ORDINAL_RE.finditer(text)
        if not (
            m.group(1) == "pehle"
            and not re.match(r"\s+(?:wala|wale|wali)\b", text[m.end():])
        )
    }
    if len(ordinal_values) > 1 and "," not in text:
        # "open first and second offers" uljhan hai, guess nahi karenge.
        # Comma wala "pehla mat kholo, dusra kholo" saaf hai, wo chalega.
        return None
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(text) if c.strip()]
    actions: list[ReferentialAction] = []
    negated_tools: list[ReferentialAction] = []
    for clause in clauses:
        clause_actions = [
            action for _pos, action in _clause_actions(clause, standalone_ok=len(clauses) == 1)
        ]
        if not clause_actions:
            continue
        if _clause_negated(clause):
            negated_tools.extend(clause_actions)
        else:
            actions.extend(clause_actions)
    # Duplicate step ek hi baar: "reviews me scroll karke reviews tak le ja".
    # "dusra kholo aur reviews padho": baad wale steps usi product ke hain.
    opened = next((a for a in actions if a.tool == "open_offer" and a.ordinal), None)
    if opened is not None:
        actions = [
            a.model_copy(update={"reference": "ordinal", "ordinal": opened.ordinal})
            if a.tool in {"scroll_to_reviews", "analyze_reviews", "review_verdict"}
            and a.reference == "selected"
            else a
            for a in actions
        ]
    # "neeche le jao, reviews padhne hain" me padhna maksad hai, asal
    # command reviews tak scroll hai — analyze summary nahi maangi.
    if (
        any(a.tool == "scroll_down" for a in actions)
        and any(a.tool == "analyze_reviews" for a in actions)
        and re.search(r"\breviews?\s+padhne\b", text)
    ):
        actions = [ReferentialAction(tool="scroll_to_reviews")] + [
            a for a in actions if a.tool not in {"scroll_down", "analyze_reviews"}
        ]
    deduped: list[ReferentialAction] = []
    for action in actions:
        if action not in deduped:
            deduped.append(action)
    actions = deduped
    correction = bool(negated_tools and actions) or bool(
        re.search(r"\b(?:arre nahi|are nahi|nahi nahi|mera matlab|galat)\b", text)
        # "uske baad wala nahi, usse pehle wala kholo": pehla ishara
        # mana, dusra haan — correction hai, action mana nahi.
        or re.search(r"\b(?:uske|usse|iske)\s+(?:baad|pehle)\s+wala\s+nahi\b", text)
    )
    if not actions:
        if not negated_tools:
            return None
        first = negated_tools[0]
        return ReferentialParse(
            intent=first.tool,
            actions=(),
            negated=True,
            correction=False,
            reference=first.reference,
            ordinal=first.ordinal,
            understood=_NEGATED_UNDERSTOOD[first.tool],
        )
    primary = actions[-1]
    # "ye wala nahi, dusra wala kholo": mana hissa deictic hai, koi
    # ordinal replacement nahi — partial negation, correction nahi.
    deictic_negated = bool(
        re.search(r"\b(?:ye|yeh|wo|woh)\s+wala\s+(?:nahi|nahin)\b", text)
    )
    return ReferentialParse(
        intent=primary.tool,
        actions=tuple(actions),
        negated=deictic_negated,
        correction=correction and not deictic_negated,
        reference=primary.reference,
        ordinal=primary.ordinal,
        understood=_UNDERSTOOD[primary.tool],
    )
