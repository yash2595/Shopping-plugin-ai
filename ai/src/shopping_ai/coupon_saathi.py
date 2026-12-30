"""Coupon saathi: page ke asal coupon/offer ki imaandaar jaanch.

Page se mile coupon (code, text, discount percent/amount, cap,
min order, expiry, terms) aur cart total lekar ye module:
- har coupon ki shartein saaf Hinglish me samjhata hai,
- asal bachat ka hisaab karta hai (percent par cap, min order ki
  shart, expiry ki aaj se tulna),
- nakli/expired hone ka shak saboot ke saath bolta hai (expired
  tareekh, bina shart bada daava, code bina terms) — bhasha hamesha
  "sanket/shak hai" wali, pakka ilzaam kabhi nahi, kyunki asal
  offer bhi ho sakta hai,
- sabse accha coupon wajah ke saath chunta hai,
- lagane ko sirf confirmation gate tak le jata hai: ``apply_action``
  hamesha propose-only hai, ``executed`` hamesha False. Asal apply
  user ke "haan" ke baad frontend/backend karega, ye module kabhi
  kuch lagata nahi.

Jo jaankari page par nahi mili (expiry, min order, cap, terms,
code) wo invent nahi hoti — ``unknowns`` me saaf boli jati hai aur
bachat ko andaza/upar ki seema kaha jata hai.
"""

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, model_validator

from shopping_ai.models import Contract, Money, ShortText

CouponStatus = Literal["lag_sakta_hai", "nahi_lagega", "jaankari_adhuri", "shak_wala"]
CouponConfidence = Literal["pakka", "adhura", "shak_wala"]

_CENT = Decimal("0.01")
_MAX_COUPONS = 100


class CouponSignal(Contract):
    """Shak ka ek sanket, hamesha saboot ke saath."""

    code: ShortText
    label: ShortText
    severity: Literal["low", "medium", "high"]
    certainty: Literal["shak", "pakka_sanket"]
    detail: ShortText
    evidence: tuple[Annotated[str, Field(min_length=1, max_length=300)], ...] = Field(
        min_length=1, max_length=3
    )


class CouponEvaluation(Contract):
    """Ek coupon ki poori jaanch: shartein, bachat, shak, unknown."""

    code: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    text: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    source: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    status: CouponStatus
    confidence: CouponConfidence
    discount_percent: Decimal | None = None
    discount_amount: Decimal | None = None
    max_discount_cap: Money | None = None
    min_order: Money | None = None
    min_order_met: bool | None = None  # None = min order pata hi nahi
    min_order_shortfall: Money | None = None
    expiry: date | None = None
    days_to_expiry: int | None = None  # negative = itne din pehle khatm
    is_expired: bool | None = None  # None = expiry pata hi nahi
    gross_saving: Money | None = None  # cap se pehle ki bachat
    actual_saving: Money | None = None  # cap ke baad asal bachat; None = hisaab nahi banta
    cashback_amount: Money | None = None  # baad me milega, cart abhi kam nahi hoga
    payable_after: Money | None = None
    cap_applied: bool = False
    saving_is_estimate: bool = False  # cap/min/expiry unknown ya "up to" daava
    conditions: tuple[ShortText, ...] = ()
    unknowns: tuple[ShortText, ...] = ()
    signals: tuple[CouponSignal, ...] = ()
    reasons: tuple[ShortText, ...] = Field(min_length=1)


class CouponApplyProposal(Contract):
    """Lagane ka sirf prastaav. Execute karna is module ka kaam nahi."""

    action: Literal["apply_coupon"] = "apply_coupon"
    mode: Literal["propose_only"] = "propose_only"
    requires_confirmation: Literal[True] = True
    executed: Literal[False] = False
    code: Annotated[str, Field(min_length=1, max_length=100)]
    expected_saving: Money
    cart_total: Money | None = None
    payable_after: Money | None = None
    confirmation_text: Annotated[str, Field(min_length=1, max_length=500)]


class CouponReport(Contract):
    cart_total: Money | None = None
    today: date
    coupon_count: int = Field(ge=0)
    evaluations: tuple[CouponEvaluation, ...] = ()
    best: CouponEvaluation | None = None
    best_reason: ShortText | None = None
    apply_action: CouponApplyProposal | None = None
    limitations: tuple[ShortText, ...] = ()
    spoken_text: Annotated[str, Field(min_length=1, max_length=1500)]

    @model_validator(mode="after")
    def proposal_matches_best(self):
        if self.apply_action is not None:
            if self.best is None or self.best.code != self.apply_action.code:
                raise ValueError("Apply proposal sirf best coupon ke code ka hoga")
            if self.best.status != "lag_sakta_hai":
                raise ValueError("Jo coupon lag hi nahi sakta, uska proposal nahi banta")
        if self.best is not None and not self.best_reason:
            raise ValueError("Best coupon bina wajah ke nahi chuna jayega")
        return self


def _money(value: Decimal) -> str:
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,.2f}"


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


# Money ki hadd (max_digits=14): isse badi rakam asal keemat nahi
# hai, aur quantize par InvalidOperation crash karti thi.
_MAX_MONEY = Decimal("999999999999.99")


def _to_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        number = value
    else:
        text = str(value).strip().replace(",", "").replace("₹", "")
        text = re.sub(r"(?i)\b(rs\.?|inr|rupaye?)\b", "", text).strip().rstrip("%").strip()
        if not text:
            return None
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
    if not number.is_finite() or abs(number) > _MAX_MONEY:
        return None
    return number


def _first(data: dict, *keys):
    for key in keys:
        if data.get(key) is not None and str(data.get(key)).strip() != "":
            return data[key]
    return None


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d-%b-%Y",
)


def _parse_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text[: len(text)], fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


_RUPEE = r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)"
# Page par rakam aksar bina ₹ ke likhi hoti hai: "50% off up to
# 100, min order 999", "200 off on orders above 999". Mazboot
# sanket shabd (up to/max/min order/above/flat/off) ke saath wali
# bare rakam bhi wahi rakam hai; bina sanket wali nahi.
_RUPEE_BARE = r"(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)(?!\d)(?!\s*%)"
_PERCENT_RE = re.compile(
    r"(up\s*to\s*)?(\d+(?:\.\d+)?)\s*%\s*(off|discount|chhoot|cashback)?", re.I
)
_CAP_RE = re.compile(
    r"(?:max(?:imum)?\s*(?:discount\s*)?(?:of\s*)?|capped\s*at\s*|up\s*to\s*)"
    + _RUPEE_BARE,
    re.I,
)
_MIN_RE = re.compile(
    r"(?:min(?:imum)?\s*(?:order|cart|purchase|value)?\s*(?:of\s*)?|"
    r"orders?\s*(?:above|over|of)\s*|above\s*|over\s*)"
    + _RUPEE_BARE
    + r"|"
    + _RUPEE_BARE
    + r"\s*(?:and\s*)?(?:above|or\s*more|\+|se\s+upar|ke\s+upar)",
    re.I,
)
_AMOUNT_RE = re.compile(
    r"(?:flat\s*)?" + _RUPEE + r"\s*(off|discount|cashback|chhoot)?"
    r"|(?:save|get|flat)\s*" + _RUPEE_BARE
    + r"|" + _RUPEE_BARE + r"\s+(off|discount|cashback|chhoot)\b",
    re.I,
)
_EXPIRY_TEXT_RE = re.compile(
    r"(?:valid\s*(?:till|until|up\s*to)|expires?\s*(?:on|by)?|expiry\s*(?:date)?\s*:?|"
    r"last\s*date\s*:?|offer\s*ends?\s*(?:on)?)\s*[:\-]?\s*"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|"
    r"\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
    re.I,
)

_TERM_HINTS: tuple[tuple[re.Pattern, str], ...] = (
    (
        re.compile(
            r"new\s*user|first\s*(order|purchase|booking)|"
            r"pehle\s+order|naye?\s+user|sirf\s+pehle",
            re.I,
        ),
        "Ye sirf naye user / pehle order par lag sakta hai — agar aap pehle order "
        "kar chuke hain to shayad na lage.",
    ),
    (
        re.compile(r"bank|credit\s*card|debit\s*card|\bupi\b|wallet|paytm|phonepe|gpay", re.I),
        "Payment ki shart hai (bank/card/UPI/wallet) — wahi tareeka use karne par "
        "hi bachat milegi.",
    ),
    (
        re.compile(
            r"app\s*only|only\s*on\s*(the\s*)?app|mobile\s*app|sirf\s*app|app\s*par\s*hi",
            re.I,
        ),
        "Ye sirf app par lag sakta hai, website par shayad na lage.",
    ),
    (
        re.compile(r"selected|specific|eligible\s*(products?|items?|categor)", re.I),
        "Ye sirf chune hue products/categories par hai — cart ki har cheez par bachat nahi milegi.",
    ),
    (
        re.compile(r"once\s*per\s*user|one[-\s]*time|single\s*use", re.I),
        "Ye ek user ke liye ek hi baar chal sakta hai.",
    ),
    (
        re.compile(r"cannot\s*be\s*clubbed|not\s*valid\s*with|other\s*offers?", re.I),
        "Ye dusre offers ke saath jodkar shayad nahi chalega.",
    ),
    (
        re.compile(r"free\s*(delivery|shipping)", re.I),
        "Isme free delivery ki baat hai — delivery charge kitna bachega, wo page "
        "par saaf nahi hai, isliye hisaab me nahi joda.",
    ),
    (
        re.compile(r"(delivery|shipping)\s*charge", re.I),
        "Delivery charge alag lagega — wo is hisaab me joda nahi hai, "
        "kul bill usse zyada hoga.",
    ),
)


def _snippet(text: str, match: re.Match) -> str:
    start = max(0, match.start() - 40)
    return text[start : match.end() + 40].strip()[:300]


def _extract_from_text(text: str) -> dict:
    """Page ke text se wahi nikalo jo saaf likha hai, saboot ke saath."""
    found: dict = {}
    if not text:
        return found
    percent = _PERCENT_RE.search(text)
    if percent:
        found["percent"] = _to_decimal(percent.group(2))
        found["percent_up_to"] = bool(percent.group(1))
        found["percent_evidence"] = _snippet(text, percent)
    cap = _CAP_RE.search(text)
    if cap:
        cap_value = _to_decimal(cap.group(1))
        # "up to ₹200 off" bina percent ke cap nahi, seedhi chhoot hai.
        if percent or re.search(r"max|capped", cap.group(0), re.I):
            found["cap"] = cap_value
            found["cap_evidence"] = _snippet(text, cap)
    minimum = _MIN_RE.search(text)
    if minimum:
        raw = minimum.group(1) or minimum.group(2)
        found["min_order"] = _to_decimal(raw)
        found["min_evidence"] = _snippet(text, minimum)
    amount = _AMOUNT_RE.search(text)
    if amount:
        raw = amount.group(1) or amount.group(3) or amount.group(4)
        value = _to_decimal(raw)
        # Cap/min wali rakam ko seedhi chhoot mat samajh lo.
        if value is not None and value not in {found.get("cap"), found.get("min_order")}:
            found["amount"] = value
            found["amount_evidence"] = _snippet(text, amount)
    expiry = _EXPIRY_TEXT_RE.search(text)
    if expiry:
        parsed = _parse_date(expiry.group(1).replace("Sept", "Sep"))
        if parsed is not None:
            found["expiry"] = parsed
            found["expiry_evidence"] = _snippet(text, expiry)
    return found


def _evaluate(raw, cart: Decimal | None, today: date) -> CouponEvaluation:
    if isinstance(raw, str):
        data: dict = {"text": raw}
    elif hasattr(raw, "model_dump"):
        data = raw.model_dump()
    else:
        data = dict(raw)

    code_raw = _first(data, "code", "coupon_code", "promo_code")
    code = str(code_raw).strip()[:100] if code_raw is not None else None
    text_raw = _first(data, "text", "title", "offer_text", "description", "name")
    text = str(text_raw).strip()[:500] if text_raw is not None else None
    terms_raw = _first(data, "terms", "terms_text", "conditions", "tnc")
    terms = str(terms_raw).strip() if terms_raw is not None else None

    combined = " ".join(part for part in (text, terms) if part)
    from_text = _extract_from_text(combined)
    is_cashback = bool(re.search(r"cashback", combined, re.I))
    is_free_delivery = bool(
        data.get("free_delivery")
        or re.search(r"free\s+delivery|delivery\s+free|muft\s+delivery", combined, re.I)
    )

    signals: list[CouponSignal] = []
    unknowns: list[str] = []
    conditions: list[str] = []
    reasons: list[str] = []

    def signal(code_, label, severity, certainty, detail, evidence):
        signals.append(
            CouponSignal(
                code=code_,
                label=label,
                severity=severity,
                certainty=certainty,
                detail=detail[:500],
                evidence=tuple(item[:300] for item in evidence if item),
            )
        )

    # --- Discount: structured field pehle, warna page text se ---
    percent_raw = _first(data, "discount_percent", "percent", "discount_percentage", "off_percent")
    percent = _to_decimal(percent_raw) if percent_raw is not None else from_text.get("percent")
    if percent_raw is not None and percent is None:
        unknowns.append(f"Discount percent '{percent_raw}' samajh nahi aaya, hisaab nahi banaya.")
    amount_raw = _first(data, "discount_amount", "amount", "flat_amount", "off_amount")
    amount = _to_decimal(amount_raw) if amount_raw is not None else from_text.get("amount")
    if amount_raw is not None and amount is None:
        unknowns.append(f"Discount rakam '{amount_raw}' samajh nahi aayi, hisaab nahi banaya.")
    cap_raw = _first(
        data, "max_discount", "cap", "discount_cap", "max_discount_amount", "up_to", "max_off"
    )
    cap = _to_decimal(cap_raw) if cap_raw is not None else from_text.get("cap")
    min_raw = _first(
        data, "min_order", "minimum_order", "min_cart", "min_order_value", "minimum_cart_value"
    )
    min_order = _to_decimal(min_raw) if min_raw is not None else from_text.get("min_order")
    expiry_raw = _first(data, "expiry", "expiry_date", "expires_on", "valid_till", "valid_until")
    expiry = _parse_date(expiry_raw) if expiry_raw is not None else from_text.get("expiry")
    if expiry_raw is not None and expiry is None:
        unknowns.append(
            f"Expiry '{expiry_raw}' tareekh ke roop me samajh nahi aayi — expired hai ya "
            "nahi, ye main invent nahi karunga."
        )
        signal(
            "expiry_samajh_nahi_aayi",
            "Expiry ki tareekh saaf nahi hai",
            "low",
            "shak",
            "Page par expiry aisi likhi hai jo tareekh me nahi badli ja sakti, isliye "
            "coupon chal raha hai ya khatm ho gaya, pakka nahi kaha ja sakta.",
            (f"page par expiry: {expiry_raw}",),
        )

    # Discount aur cashback alag cheezein hain: "10% off, 200
    # cashback" me percent bill kam karta hai aur cashback baad me
    # aata hai. Sirf "cashback" shabd dekhkar poori bachat ko
    # cashback bana dena galat tha.
    _amount_evidence = str(from_text.get("amount_evidence") or "").lower()
    _percent_evidence = str(from_text.get("percent_evidence") or "").lower()
    _has_discount_word = bool(
        re.search(r"\b(off|discount|chhoot)\b", combined, re.I)
    )
    amount_is_cashback = bool(
        amount is not None
        and (
            "cashback" in _amount_evidence
            or (is_cashback and percent is None and not _has_discount_word)
        )
    )
    percent_is_cashback = bool(
        percent is not None
        and (
            "cashback" in _percent_evidence
            or (is_cashback and amount is None and not _has_discount_word)
        )
    )

    # Text aur structured percent bemel ho to saboot ke saath bolo.
    if (
        percent_raw is not None
        and from_text.get("percent") is not None
        and percent is not None
        and from_text["percent"] != percent
    ):
        signal(
            "percent_bemel",
            "Text aur discount percent bemel hain",
            "medium",
            "pakka_sanket",
            f"Page text me {from_text['percent']:g}% dikh raha hai lekin discount "
            f"percent {percent:g}% diya gaya hai. Kaunsa sahi hai, ye page se pakka "
            "nahi hota — lagane par asal bachat alag ho sakti hai.",
            (from_text.get("percent_evidence", ""), f"discount_percent: {percent:g}"),
        )

    # --- Shartein saaf Hinglish me ---
    if percent is not None and percent > 0:
        up_to = "zyada se zyada " if from_text.get("percent_up_to") else ""
        conditions.append(f"{up_to}{percent:g}% ki chhoot ka daava hai.")
    if amount is not None and amount > 0:
        kind = "cashback" if amount_is_cashback else "seedhi chhoot"
        conditions.append(f"{_money(amount)} rupaye ki {kind} ka daava hai.")
    if cap is not None and cap > 0:
        conditions.append(
            f"Bachat zyada se zyada {_money(cap)} rupaye tak hi milegi (cap), "
            "usse upar nahi — chahe percent se zyada banta ho."
        )
    if min_order is not None and min_order > 0:
        conditions.append(f"Kam se kam {_money(min_order)} rupaye ka order chahiye.")
    if expiry is not None:
        conditions.append(f"Aakhri tareekh {expiry.isoformat()} hai.")
    if is_free_delivery:
        conditions.append(
            "Delivery muft hone ka daava hai; delivery charge kitna bachega, "
            "ye page par rakam ke saath nahi diya, isliye bachat invent nahi karunga."
        )
    for pattern, hint in _TERM_HINTS:
        match = pattern.search(combined)
        if match:
            conditions.append(hint)
    if terms:
        conditions.append(f"Page par shartein aise likhi hain: '{terms[:240]}'")

    # --- Unknowns: jo nahi mila, saaf bolo ---
    if code is None:
        unknowns.append(
            "Coupon code page par nahi mila — ye auto-laga offer hai ya code kahin aur "
            "hai, ye unknown hai."
        )
    if percent is None and amount is None:
        unknowns.append("Kitni chhoot milegi, ye page par saaf nahi mila.")
    if percent is not None and cap is None:
        unknowns.append(
            "Percent par cap (zyada se zyada kitna bachega) page par nahi mila — asal "
            "bachat hisaab se kam ho sakti hai."
        )
    if min_order is None:
        unknowns.append("Kam se kam kitne ka order chahiye (min order), ye page par nahi mila.")
    if expiry is None and expiry_raw is None:
        unknowns.append("Expiry tareekh page par nahi mili — kab tak chalega, ye unknown hai.")
    if not terms:
        unknowns.append("Shartein (terms) page par nahi mili.")

    # --- Shak ke sanket ---
    invalid = False
    if percent is not None and (percent > 100 or percent <= 0):
        invalid = True
        signal(
            "jhootha_percent",
            "Discount percent hisaab se namumkin hai",
            "high",
            "pakka_sanket",
            f"{percent:g}% chhoot ka daava hai, lekin 100% se zyada chhoot ho hi nahi "
            "sakti. Ye daava jhootha ya galat likha hua hai, ispar bharosa mat karo.",
            (f"discount_percent: {percent:g}", text or terms or "page text nahi mila"),
        )
    if amount is not None and amount <= 0:
        invalid = True
        signal(
            "galat_rakam",
            "Discount rakam galat hai",
            "high",
            "pakka_sanket",
            f"Discount rakam {_money(amount)} rupaye dikhayi gayi hai, jo bachat ho hi nahi sakti.",
            (f"discount_amount: {amount:g}",),
        )
    if cap is not None and cap <= 0:
        invalid = True
        signal(
            "galat_cap",
            "Cap ki rakam galat hai",
            "high",
            "pakka_sanket",
            f"Cap {_money(cap)} rupaye dikhaya gaya hai, ispar bachat ka hisaab nahi banta.",
            (f"max_discount: {cap:g}",),
        )
    if min_order is not None and min_order < 0:
        # Negative min order chup-chaap ignore nahi hoga: shart
        # galat likhi hai, hisaab shak wala rahega.
        invalid = True
        signal(
            "galat_min_order",
            "Min order ki rakam galat hai",
            "high",
            "pakka_sanket",
            f"Min order {_money(min_order)} rupaye dikhaya gaya hai, "
            "jo ho hi nahi sakta. Shart galat likhi hai, ispar bharosa mat karo.",
            (f"min_order: {min_order:g}",),
        )

    days_to_expiry = (expiry - today).days if expiry is not None else None
    is_expired = days_to_expiry < 0 if days_to_expiry is not None else None
    if is_expired:
        signal(
            "expired",
            "Coupon ki tareekh nikal chuki hai",
            "high",
            "pakka_sanket",
            f"Expiry {expiry.isoformat()} thi aur aaj {today.isoformat()} hai — coupon "
            f"{abs(days_to_expiry)} din pehle khatm ho chuka hai. Page par ab bhi "
            "dikh raha hai, lekin lagne ki ummeed bahut kam hai.",
            (f"expiry: {expiry.isoformat()}", f"aaj: {today.isoformat()}"),
        )

    shartein_saaf = bool(terms) and min_order is not None and cap is not None
    bada_daava = percent is not None and 80 <= percent <= 100
    if bada_daava and not shartein_saaf:
        signal(
            "bada_daava_bina_shart",
            "Bahut bada percent, lekin shartein saaf nahi",
            "high",
            "shak",
            f"{percent:g}% chhoot ka bada daava hai, lekin "
            + (
                "shartein (terms) page par hain hi nahi"
                if not terms
                else "min order/cap jaisi shartein saaf nahi hain"
            )
            + ". Itni badi chhoot bina saaf sharton ke aam taur par nahi milti — ye "
            "nakli ya aadha-sach offer ka sanket hai, pakka ilzaam nahi; asal clearance "
            "offer bhi ho sakta hai, lekin pehle jaanch zaroori hai.",
            (
                f"discount_percent: {percent:g}",
                "terms: " + (terms[:120] if terms else "page par nahi mili"),
            ),
        )
    elif percent is not None and percent >= 50 and not terms and min_order is None and cap is None:
        signal(
            "bada_daava_bina_shart",
            "Bada percent bina koi shart bataye",
            "medium",
            "shak",
            f"{percent:g}% chhoot ka daava hai, lekin na shartein hain, na min order, "
            "na cap. Asal bachat daave se kam ho sakti hai — ye shak ka sanket hai, "
            "pakka ilzaam nahi.",
            (f"discount_percent: {percent:g}", "terms/min order/cap: page par nahi mile"),
        )
    if (
        amount is not None
        and cart is not None
        and amount >= cart
        and not amount_is_cashback
        and not terms
        and min_order is None
    ):
        signal(
            "rakam_cart_se_badi_bina_shart",
            "Chhoot cart ke barabar ya zyada, bina shart",
            "high",
            "shak",
            f"{_money(amount)} rupaye ki chhoot ka daava hai jabki poora cart hi "
            f"{_money(cart)} rupaye ka hai, aur koi shart bhi nahi batayi gayi. "
            "Muft me sab mil jaye, aisa offer aam taur par sach nahi hota — ye shak "
            "ka sanket hai, pakka ilzaam nahi.",
            (f"discount_amount: {_money(amount)} rupaye", f"cart total: {_money(cart)} rupaye"),
        )
    if code is not None and not terms and not text:
        signal(
            "code_bina_terms",
            "Code hai, lekin shartein kahin nahi",
            "medium",
            "shak",
            f"Code '{code}' diya gaya hai lekin na offer ka text hai na shartein. "
            "Kitni chhoot, kis par, kab tak — kuch saaf nahi. Aise code aksar purane "
            "ya nakli hote hain; ye sanket hai, pakka ilzaam nahi.",
            (f"code: {code}", "text/terms: page par nahi mile"),
        )
    elif code is not None and not terms:
        signal(
            "code_bina_terms",
            "Code ke saath shartein nahi di gayi",
            "low",
            "shak",
            f"Code '{code}' ke saath shartein (terms) page par nahi hain, isliye chhupi "
            "shart (min order, sirf naye user, selected items) ho sakti hai jo lagane "
            "par hi pata chalegi.",
            (f"code: {code}", "terms: page par nahi mili"),
        )

    # --- Min order ki shart ---
    min_met: bool | None = None
    shortfall: Decimal | None = None
    if min_order is not None and min_order > 0 and cart is not None:
        min_met = cart >= min_order
        if min_met:
            conditions.append(
                f"Aapka cart {_money(cart)} rupaye ka hai, min order wali shart poori hai."
            )
        else:
            shortfall = _q(min_order - cart)
            conditions.append(
                f"Aapka cart {_money(cart)} rupaye ka hai, shart poori karne ke liye "
                f"{_money(shortfall)} rupaye ka saaman aur jodna padega."
            )
    elif min_order is not None and min_order > 0 and cart is None:
        unknowns.append(
            "Cart total nahi mila, isliye min order ki shart poori hai ya nahi, unknown hai."
        )

    # --- Asal bachat ka hisaab ---
    gross: Decimal | None = None
    actual: Decimal | None = None
    cashback: Decimal | None = None
    cap_applied = False
    candidates: list[Decimal] = []
    if (
        percent is not None and 0 < percent <= 100 and cart is not None
        and not percent_is_cashback
    ):
        candidates.append(_q(cart * percent / Decimal(100)))
    if amount is not None and amount > 0 and not amount_is_cashback:
        candidates.append(_q(amount))
    # Cashback alag rakam hai, bill abhi kam nahi hota.
    if amount_is_cashback and amount is not None and amount > 0:
        cashback = _q(amount)
    elif (
        percent_is_cashback and percent is not None
        and 0 < percent <= 100 and cart is not None
    ):
        cashback = _q(cart * percent / Decimal(100))
        if cap is not None and cap > 0 and cashback > cap:
            cashback = _q(cap)
    if len(candidates) == 2 and candidates[0] != candidates[1]:
        signal(
            "percent_rakam_bemel",
            "Percent aur rakam dono diye hain, hisaab bemel hai",
            "medium",
            "pakka_sanket",
            f"Percent se bachat {_money(candidates[0])} rupaye banti hai aur rakam se "
            f"{_money(candidates[1])} rupaye. Kaunsi lagegi ye saaf nahi, isliye "
            "hisaab me chhoti wali rakam li hai taaki bachat zyada na dikhe.",
            (
                f"percent se: {_money(candidates[0])} rupaye",
                f"rakam se: {_money(candidates[1])} rupaye",
            ),
        )
    if candidates:
        gross = min(candidates)
        actual = gross
        if cap is not None and cap > 0 and actual > cap:
            actual = _q(cap)
            cap_applied = True
        if cart is not None and actual > cart:
            actual = _q(cart)
    elif cashback is not None:
        # Sirf cashback hai: bill abhi utna hi, rakam baad me.
        gross = cashback
        actual = Decimal("0.00")
    elif percent is not None and 0 < percent <= 100 and cart is None:
        unknowns.append(
            "Cart total nahi mila, isliye percent se kitne rupaye bachege, hisaab nahi banta."
        )

    if cashback is not None and cashback > 0:
        conditions.append(
            f"Ye {_money(cashback)} rupaye cashback hai — cart ka bill abhi kam "
            "nahi hoga, rakam baad me wallet/account me aayegi, wo bhi sharton ke "
            "hisaab se."
        )

    # Page par daava ki gayi bachat ka hisaab bemel: hisaab pakka,
    # wajah purana cart/galti bhi ho sakti hai — ilzaam nahi.
    claimed_raw = _first(data, "claimed_saving", "claimed_bachat")
    claimed = _to_decimal(claimed_raw) if claimed_raw is not None else None
    if claimed is not None and actual is not None and not is_expired and min_met is not False:
        asal = cashback if cashback is not None else actual
        if abs(claimed - asal) > max(Decimal("1"), asal * Decimal("0.05")):
            signal(
                "bachat_hisaab_bemel",
                "Bataayi gayi bachat hisaab se bemel hai",
                "medium",
                "pakka_sanket",
                f"Page par bachat {_money(claimed)} rupaye bataayi gayi thi, lekin "
                f"is cart par hisaab se {_money(asal)} rupaye banti hai. Hisaab ka "
                "bemel pakka sanket hai; wajah purana cart ya galti bhi ho sakti hai.",
                (
                    f"bataayi gayi bachat: {_money(claimed)} rupaye",
                    f"hisaab se asal bachat: {_money(asal)} rupaye",
                ),
            )

    estimate = bool(
        from_text.get("percent_up_to")
        or (percent is not None and cap is None)
        or min_order is None
        or expiry is None
        or not terms
    )

    # --- Status aur wajah ---
    high_shak = any(s.severity == "high" and s.code != "expired" for s in signals)
    if invalid:
        status: CouponStatus = "shak_wala"
        actual = None
        reasons.append("Daava hisaab se galat hai, isliye ye coupon lagane layak nahi mana.")
    elif is_expired:
        status = "nahi_lagega"
        if actual is not None:
            reasons.append(
                f"Expiry {expiry.isoformat()} nikal chuki hai (aaj {today.isoformat()}), "
                f"isliye {_money(actual)} rupaye ki bachat ka hisaab sirf kagaz par hai, "
                "asal me nahi milegi."
            )
            actual = Decimal("0.00")
            cashback = None
        else:
            reasons.append(f"Expiry {expiry.isoformat()} nikal chuki hai, ye nahi lagega.")
    elif min_met is False:
        status = "nahi_lagega"
        would_be = actual
        actual = Decimal("0.00")
        cashback = None
        reasons.append(
            f"Min order {_money(min_order)} rupaye hai aur cart {_money(cart)} rupaye "
            f"ka hai — {_money(shortfall)} rupaye kam hai, isliye ye abhi nahi lagega."
        )
        if would_be is not None and shortfall is not None and shortfall > would_be:
            reasons.append(
                f"Sirf coupon ke liye {_money(shortfall)} rupaye ka extra saaman jodna "
                f"bachat {_money(would_be)} rupaye se mehenga padega — ye ghate ka "
                "sauda ho sakta hai."
            )
    elif percent is None and amount is None:
        status = "jaankari_adhuri"
        reasons.append(
            "Kitni chhoot milegi ye page par saaf nahi hai, isliye bachat ka hisaab "
            "invent nahi karunga."
        )
    elif high_shak:
        status = "shak_wala"
        reasons.append(
            "Daava bada hai lekin shartein saaf nahi hain, isliye isey sabse accha "
            "coupon nahi mana — pehle jaanch zaroori hai."
        )
    elif actual is None:
        status = "jaankari_adhuri"
        reasons.append("Bachat ka hisaab banane ke liye jaankari adhuri hai.")
    else:
        status = "lag_sakta_hai"
        if cashback is not None and cashback > 0 and actual > 0:
            reasons.append(
                f"Shartein poori hui to asal bachat {_money(actual)} rupaye hai, "
                f"aur {_money(cashback)} rupaye cashback baad me milega."
            )
        elif cashback is not None and cashback > 0:
            reasons.append(
                f"Shartein poori hui to {_money(cashback)} rupaye cashback baad me "
                "milega; bill abhi utna hi rahega."
            )
        elif actual > 0:
            cap_note = (
                f" Percent se {_money(gross)} rupaye banta tha, lekin cap ki wajah se "
                f"asal bachat {_money(actual)} rupaye hi hai."
                if cap_applied and gross is not None
                else ""
            )
            reasons.append(
                f"Shartein poori hui to asal bachat {_money(actual)} rupaye hai.{cap_note}"
            )
        else:
            reasons.append("Isse koi bachat nahi banti.")
        if days_to_expiry == 0:
            reasons.append("Aaj iski aakhri tareekh hai, kal ye khatm ho jayega.")
        elif days_to_expiry is not None and 0 < days_to_expiry <= 2:
            reasons.append(f"Expiry me sirf {days_to_expiry} din bache hain.")

    if status == "lag_sakta_hai" and unknowns:
        confidence: CouponConfidence = "adhura"
    elif status == "shak_wala" or high_shak:
        confidence = "shak_wala"
    elif unknowns or signals:
        confidence = "adhura"
    else:
        confidence = "pakka"

    payable = _q(cart - actual) if cart is not None and actual is not None else None
    source_raw = _first(data, "source")
    return CouponEvaluation(
        code=code,
        text=text,
        source=str(source_raw).strip()[:200] if source_raw is not None else None,
        status=status,
        confidence=confidence,
        discount_percent=percent,
        discount_amount=amount,
        max_discount_cap=_q(cap) if cap is not None and cap > 0 else None,
        min_order=_q(min_order) if min_order is not None and min_order > 0 else None,
        min_order_met=min_met,
        min_order_shortfall=shortfall,
        expiry=expiry,
        days_to_expiry=days_to_expiry,
        is_expired=is_expired,
        gross_saving=_q(gross) if gross is not None else None,
        actual_saving=_q(actual) if actual is not None else None,
        cashback_amount=_q(cashback) if cashback is not None else None,
        payable_after=payable,
        cap_applied=cap_applied,
        saving_is_estimate=estimate and status == "lag_sakta_hai",
        conditions=tuple(item[:500] for item in conditions),
        unknowns=tuple(item[:500] for item in unknowns),
        signals=tuple(signals),
        reasons=tuple(item[:500] for item in reasons),
    )


def analyze_coupons(coupons, cart_total=None, *, today: date | None = None) -> CouponReport:
    """Coupons ki jaanch, sabse accha coupon aur confirmation-gate proposal.

    ``coupons`` page se mile dicts ki list hai (code, text,
    discount_percent/discount_amount, max_discount, min_order,
    expiry, terms — jo mile wahi; jo na mile wo unknown rahega).
    ``apply_action`` sirf prastaav hai: user ke confirmation ke bina
    kuch apply nahi hota, aur ye module execute kabhi nahi karta.
    """
    today = today or date.today()
    cart = _to_decimal(cart_total) if cart_total is not None else None
    if cart_total is not None and (cart is None or cart <= 0):
        raise ValueError("Cart total positive rakam hona chahiye")

    if coupons is None:
        items: list = []
    elif isinstance(coupons, (dict, str)):
        items = [coupons]
    else:
        items = list(coupons)

    limitations: list[str] = [
        "Ye jaanch sirf page par mili jaankari par hai; asal bachat coupon lagane "
        "par hi pakki hogi, kyunki chhupi shartein page par hamesha nahi dikhti."
    ]
    if cart is None:
        limitations.append(
            "Cart total nahi mila, isliye percent wali bachat aur min order ki shart "
            "ka hisaab adhura hai."
        )
    if len(items) > _MAX_COUPONS:
        limitations.append(
            f"Page par {len(items)} coupons mile, pehle {_MAX_COUPONS} ki jaanch ki hai."
        )
        items = items[:_MAX_COUPONS]

    evaluations = tuple(_evaluate(item, cart, today) for item in items)

    codes = [item.code for item in evaluations if item.code]
    duplicates = sorted({code for code in codes if codes.count(code) > 1})
    if duplicates:
        limitations.append(
            "Ek hi code kai baar dikha hai: " + ", ".join(duplicates) + ". Har entry "
            "ki jaanch alag ki hai; kaunsi entry sahi hai, ye page se pakka nahi hota."
        )

    if not evaluations:
        return CouponReport(
            cart_total=_q(cart) if cart is not None else None,
            today=today,
            coupon_count=0,
            limitations=tuple(limitations),
            spoken_text=(
                "Page par mujhe koi coupon ya offer mila hi nahi, isliye koi code ya "
                "bachat main invent nahi karunga. Agar aapke paas koi code hai to "
                "bata dijiye, main uski shartein jaanch dunga."
            ),
        )

    def rank(item: CouponEvaluation):
        saving = item.actual_saving or Decimal(0)
        cashback = item.cashback_amount or Decimal(0)
        confidence_rank = {"pakka": 0, "adhura": 1, "shak_wala": 2}[item.confidence]
        expiry_rank = item.expiry.toordinal() if item.expiry else date.max.toordinal()
        return (-saving, -cashback, confidence_rank, expiry_rank, item.code or "")

    candidates = [
        item
        for item in evaluations
        if item.status == "lag_sakta_hai"
        and item.actual_saving is not None
        and (item.actual_saving > 0 or (item.cashback_amount or Decimal(0)) > 0)
    ]
    candidates.sort(key=rank)
    best = candidates[0] if candidates else None

    best_reason: str | None = None
    apply_action: CouponApplyProposal | None = None
    if best is not None:
        label = f"code '{best.code}'" if best.code else "bina code wala offer"
        if best.actual_saving and best.actual_saving > 0:
            headline = (
                f"Sabse accha {label} hai: asal bachat {_money(best.actual_saving)} rupaye"
                + (
                    f", bill {_money(cart)} se {_money(best.payable_after)} rupaye ho jayega"
                    if cart is not None and best.payable_after is not None
                    else ""
                )
                + "."
            )
        else:
            headline = (
                f"Sabse accha {label} hai: {_money(best.cashback_amount or Decimal(0))} "
                "rupaye cashback baad me milega, bill abhi kam nahi hoga."
            )
        why = [headline]
        if len(candidates) > 1:
            second = candidates[1]
            second_label = f"'{second.code}'" if second.code else "dusra offer"
            diff = (best.actual_saving or Decimal(0)) - (second.actual_saving or Decimal(0))
            if diff > 0:
                why.append(
                    f"Dusre sabse acchhe {second_label} se ye {_money(diff)} rupaye "
                    "zyada bachata hai."
                )
            else:
                why.append(
                    f"Bachat {second_label} ke barabar hai, lekin iski jaankari zyada "
                    "saaf hai ya expiry pehle hai, isliye ye chuna."
                )
        if best.cap_applied and best.gross_saving is not None:
            why.append(
                f"Cap ki wajah se bachat {_money(best.gross_saving)} ki jagah "
                f"{_money(best.actual_saving or Decimal(0))} rupaye hi hai — hisaab "
                "cap ke baad ka hai, daave ka nahi."
            )
        if best.min_order_met:
            why.append("Min order wali shart aapke cart se poori hoti hai.")
        if best.days_to_expiry is not None and best.days_to_expiry >= 0:
            why.append(f"Expiry {best.expiry.isoformat()} hai, abhi chal raha hai.")
        if best.unknowns:
            why.append(
                "Lekin kuch jaankari page par nahi mili (" + "; ".join(best.unknowns) + ") "
                "isliye bachat andaza hai, pakki guarantee nahi."
            )
        best_reason = " ".join(why)[:500]

        if best.code is not None:
            saving = best.actual_saving or Decimal(0)
            confirmation = (
                f"Kya main code '{best.code}' lagau? Isse lagbhag {_money(saving)} "
                "rupaye ki bachat ka hisaab hai"
                + (
                    f" aur bill {_money(best.payable_after)} rupaye ho jayega"
                    if best.payable_after is not None
                    else ""
                )
                + ". Maine abhi kuch lagaya nahi hai — aapke haan bolne ke baad hi "
                "aage badhega."
            )
            apply_action = CouponApplyProposal(
                code=best.code,
                expected_saving=_q(saving),
                cart_total=_q(cart) if cart is not None else None,
                payable_after=best.payable_after,
                confirmation_text=confirmation[:500],
            )

    rejected = [item for item in evaluations if item.status in {"nahi_lagega", "shak_wala"}]
    spoken_parts: list[str] = []
    if cart is not None:
        spoken_parts.append(
            f"Aapka cart {_money(cart)} rupaye ka hai, page par {len(evaluations)} "
            "coupon/offer mile, sabki jaanch kar li hai."
        )
    else:
        spoken_parts.append(f"Page par {len(evaluations)} coupon/offer mile, jaanch kar li hai.")
    if best is not None and best_reason:
        spoken_parts.append(best_reason)
        if apply_action is not None:
            spoken_parts.append(apply_action.confirmation_text)
        else:
            spoken_parts.append(
                "Is offer ka code page par nahi mila, isliye lagane ka prastaav nahi "
                "bana sakta — ye auto laga hai ya nahi, ye unknown hai."
            )
    else:
        spoken_parts.append(
            "Inme se koi bhi coupon abhi lagane layak nahi mila — ya tareekh nikal "
            "chuki hai, ya min order poora nahi hai, ya daava shak wala hai, ya "
            "jaankari adhuri hai. Koi code invent nahi karunga."
        )
    if rejected:
        details = []
        for item in rejected[:3]:
            label = f"'{item.code}'" if item.code else "ek offer"
            details.append(f"{label}: {item.reasons[0]}")
        spoken_parts.append("Jo nahi chalenge: " + " ".join(details))
    spoken = " ".join(spoken_parts)

    return CouponReport(
        cart_total=_q(cart) if cart is not None else None,
        today=today,
        coupon_count=len(evaluations),
        evaluations=evaluations,
        best=best,
        best_reason=best_reason,
        apply_action=apply_action,
        limitations=tuple(limitations),
        spoken_text=spoken[:1500],
    )


# Saathi naam se bhi bula sakte hain.
coupon_saathi = analyze_coupons

__all__ = [
    "CouponApplyProposal",
    "CouponConfidence",
    "CouponEvaluation",
    "CouponReport",
    "CouponSignal",
    "CouponStatus",
    "analyze_coupons",
    "coupon_saathi",
]
