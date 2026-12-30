"""Price Guardian: daam ki history dekhkar sahi samay ki imaandaar salah.

Points (taareekh + daam) se trend, sabse kam/zyada/beech wala daam,
aur salah (abhi_lo / ruko / soch_kar / data_kam) saboot ke saath banti
hai. Nakli discount ke sanket bhi saboot ke saath: daam pehle badha
phir katauti, ya claimed discount asal history se bemel. Bhasha hamesha
"sanket hai" wali hai, ilzaam wali kabhi nahi — sale ke asal kaaran bhi
ho sakte hain. Data kam ya purana ho to seema saaf boli jati hai aur
salah naram pad jati hai. Bhavishya ka daava kabhi nahi: "gir sakta
hai", "girega hi" kabhi nahi.
"""

import statistics
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, model_validator

from shopping_ai.models import Contract, Money, ShortText

Advice = Literal["abhi_lo", "ruko", "soch_kar", "data_kam"]
Trend = Literal["gir_raha", "badh_raha", "sthir", "mila_jula", "data_kam"]


class PricePoint(Contract):
    point_date: date
    price: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class DiscountSignal(Contract):
    code: ShortText
    label: ShortText
    severity: Literal["low", "medium", "high"]
    certainty: Literal["shak", "pakka_sanket"]
    detail: ShortText
    evidence: tuple[Annotated[str, Field(min_length=1, max_length=300)], ...] = Field(
        min_length=1, max_length=3
    )


class PriceGuardian(Contract):
    point_count: int = Field(ge=0)
    first_date: date | None = None
    last_date: date | None = None
    span_days: int = Field(ge=0)
    current_price: Money | None = None
    min_price: Money | None = None
    min_date: date | None = None
    max_price: Money | None = None
    max_date: date | None = None
    median_price: Money | None = None
    change_percent: float | None = None  # pehle se ab tak
    trend: Trend
    advice: Advice
    reasons: tuple[ShortText, ...] = Field(min_length=1)
    discount_signals: tuple[DiscountSignal, ...] = ()
    limitations: tuple[ShortText, ...] = ()
    spoken_text: Annotated[str, Field(min_length=1, max_length=1500)]

    @model_validator(mode="after")
    def honest_advice(self):
        if self.point_count < 3 and self.advice != "data_kam":
            raise ValueError("3 se kam points par salah data_kam hi hogi")
        if self.point_count == 0 and self.current_price is not None:
            raise ValueError("Bina point ke daam invent nahi hoga")
        return self


def _money(value: Decimal) -> str:
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,.2f}"


def _parse_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return datetime.fromisoformat(text.replace("Z", "+00:00")).date()


def _normalize(points) -> tuple[list[PricePoint], int]:
    """Points saaf karo: kram me, ek taareekh ek daam (aakhri wala)."""
    raw: list[PricePoint] = []
    for item in list(points)[:1000]:
        if isinstance(item, PricePoint):
            raw.append(item)
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            raw.append(PricePoint(point_date=_parse_date(item[0]), price=Decimal(str(item[1]))))
        else:
            data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            raw_date = data.get("point_date") or data.get("date") or data.get("day")
            raw_price = data.get("price") if data.get("price") is not None else data.get("amount")
            if raw_date is None or raw_price is None:
                raise ValueError("Har point me taareekh aur daam dono zaroori hain")
            raw.append(PricePoint(point_date=_parse_date(raw_date), price=Decimal(str(raw_price))))
    by_date: dict[date, PricePoint] = {}
    merged = 0
    for point in raw:
        if point.point_date in by_date:
            merged += 1
        by_date[point.point_date] = point
    return [by_date[day] for day in sorted(by_date)], merged


def _percent(part: Decimal, whole: Decimal) -> float:
    return round(float(part / whole * 100), 1) if whole else 0.0


def analyze_price_guardian(
    points,
    claimed_discount_percent: float | None = None,
    mrp: Decimal | None = None,
    target_price: Decimal | None = None,
    *,
    today: date | None = None,
) -> PriceGuardian:
    """Daam history se salah + nakli-discount sanket, saboot ke saath."""
    if claimed_discount_percent is not None and not 0 <= claimed_discount_percent <= 100:
        raise ValueError("Claimed discount 0-100 ke beech hona chahiye")

    # Page/JSON se rakam int/float/str aati hai; Decimal me badlo,
    # warna _money int par crash karta tha.
    def _as_money(value, label):
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError(f"{label} positive hona chahiye")
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            raise ValueError(f"{label} positive hona chahiye") from None
        if amount <= 0 or not amount.is_finite():
            raise ValueError(f"{label} positive hona chahiye")
        return amount

    mrp = _as_money(mrp, "MRP")
    target_price = _as_money(target_price, "Target price")
    cleaned, merged = _normalize(points)
    today = today or date.today()
    limitations: list[str] = [
        "Ye salah sirf di gayi daam history par hai; aage daam kya hoga, "
        "iski guarantee koi nahi de sakta."
    ]
    # Bhavishya ke points history nahi hain: unpar "abhi lo" salah
    # banna galat tha. Aaj se aage wale hatao, seema saaf bolo.
    future = [point for point in cleaned if point.point_date > today]
    if future:
        cleaned = [point for point in cleaned if point.point_date <= today]
        limitations.append(
            f"{len(future)} points aane wali taareekh ke the, "
            "wo history nahi hain isliye hata diye gaye."
        )
    count = len(cleaned)
    if merged:
        limitations.append(f"Ek hi taareekh ke {merged} dohre points mile, aakhri daam rakha gaya.")
    if count == 0:
        return PriceGuardian(
            point_count=0,
            span_days=0,
            trend="data_kam",
            advice="data_kam",
            reasons=("Ek bhi daam point nahi mila, isliye salah invent nahi karunga.",),
            limitations=tuple(limitations),
            spoken_text=(
                "Is product ki daam history mujhe mili hi nahi, isliye abhi lena "
                "chahiye ya rukna chahiye, ye main invent nahi karunga."
            ),
        )

    first, last = cleaned[0], cleaned[-1]
    current = last.price
    min_point = min(cleaned, key=lambda p: p.price)
    max_point = max(cleaned, key=lambda p: p.price)
    median = Decimal(str(statistics.median([float(p.price) for p in cleaned])))
    median = median.quantize(Decimal("0.01"))
    span_days = (last.point_date - first.point_date).days
    change_percent = _percent(current - first.price, first.price)
    stale_days = (today - last.point_date).days
    stale = stale_days > 30
    if stale:
        limitations.append(
            f"Aakhri daam {last.point_date.isoformat()} ka hai, {stale_days} din purana. "
            "Aaj ka asal daam alag ho sakta hai."
        )
    if count < 3 or span_days < 7:
        limitations.append(
            f"Sirf {count} points aur {span_days} din ka data hai; trend ka pakka "
            "andaza itne kam data par nahi lagta."
        )

    # Trend: pehle teesre hisse ke beech wale daam vs aakhri teesre ke.
    if count < 3:
        trend: Trend = "data_kam"
    else:
        third = max(1, count // 3)
        early = statistics.median([float(p.price) for p in cleaned[:third]])
        late = statistics.median([float(p.price) for p in cleaned[-third:]])
        drift = (late - early) / early * 100 if early else 0
        volatility = float(max_point.price - min_point.price) / float(median) * 100
        if drift <= -5:
            trend = "gir_raha"
        elif drift >= 5:
            trend = "badh_raha"
        elif volatility >= 25:
            trend = "mila_jula"
        else:
            trend = "sthir"

    # --- Nakli discount ke sanket (saboot ke saath, ilzaam nahi) ---
    signals: list[DiscountSignal] = []
    # Daam pehle badha, phir katauti dikhayi gayi.
    if count >= 4:
        # Aakhri girawat se pehle ka sabse uncha daam aur usse pehle ka aam daam.
        peak_index = max(range(count - 1), key=lambda i: cleaned[i].price)
        peak = cleaned[peak_index]
        before = cleaned[:peak_index]
        if before and current < peak.price:
            base = Decimal(str(statistics.median([float(p.price) for p in before])))
            hike_percent = _percent(peak.price - base, base)
            back_near_base = current >= base * Decimal("0.97")
            peak_recent = (last.point_date - peak.point_date).days <= 60
            if hike_percent >= 15 and back_near_base and peak_recent:
                signals.append(
                    DiscountSignal(
                        code="hike_then_discount",
                        label="Daam pehle badha, phir katauti dikhayi gayi",
                        severity="high" if hike_percent >= 30 else "medium",
                        certainty="shak",
                        detail=(
                            f"Pehle daam lagbhag {_money(base)} rupaye ke aas-paas tha, "
                            f"{peak.point_date.isoformat()} ko {_money(peak.price)} rupaye "
                            f"({hike_percent}% upar) gaya, aur ab {_money(current)} rupaye "
                            "hai — matlab katauti ke baad bhi daam purane aam daam ke "
                            "paas hi hai. Ye nakli discount ka sanket hai, pakka ilzaam "
                            "nahi; stock/mausam ki wajah bhi ho sakti hai."
                        ),
                        evidence=(
                            f"aam daam pehle: {_money(base)} rupaye "
                            f"({before[0].point_date.isoformat()} se)",
                            f"uncha daam: {_money(peak.price)} rupaye "
                            f"({peak.point_date.isoformat()})",
                            f"ab ka daam: {_money(current)} rupaye ({last.point_date.isoformat()})",
                        ),
                    )
                )
    # Claimed discount ka hisaab MRP se bemel.
    if claimed_discount_percent is not None and mrp is not None:
        actual_from_mrp = _percent(mrp - current, mrp)
        if abs(actual_from_mrp - claimed_discount_percent) > 3:
            signals.append(
                DiscountSignal(
                    code="claimed_discount_arithmetic_mismatch",
                    label="Bataaya gaya discount hisaab se bemel hai",
                    severity="medium",
                    certainty="pakka_sanket",
                    detail=(
                        f"MRP {_money(mrp)} rupaye aur ab ka daam {_money(current)} "
                        f"rupaye hai, hisaab se katauti {actual_from_mrp}% banti hai, "
                        f"lekin bataaya gaya discount {claimed_discount_percent:g}% hai. "
                        "Hisaab ka bemel pakka sanket hai; wajah galti bhi ho sakti hai."
                    ),
                    evidence=(
                        f"MRP {_money(mrp)} rupaye, ab ka daam {_money(current)} rupaye, "
                        f"hisaab se katauti {actual_from_mrp}%, bataayi gayi "
                        f"{claimed_discount_percent:g}%",
                    ),
                )
            )
        if mrp > max_point.price * Decimal("1.3") and claimed_discount_percent >= 40:
            signals.append(
                DiscountSignal(
                    code="mrp_far_above_history",
                    label="MRP history ke sabse unche daam se bhi bahut upar hai",
                    severity="medium",
                    certainty="shak",
                    detail=(
                        f"MRP {_money(mrp)} rupaye bataaya gaya hai, lekin history me "
                        f"sabse uncha daam {_money(max_point.price)} rupaye "
                        f"({max_point.point_date.isoformat()}) raha hai. Itni badi "
                        "katauti ka daava history se bemel lagta hai; ye sanket hai, "
                        "pakka ilzaam nahi."
                    ),
                    evidence=(
                        f"MRP {_money(mrp)} rupaye",
                        f"history ka sabse uncha daam {_money(max_point.price)} rupaye "
                        f"({max_point.point_date.isoformat()})",
                    ),
                )
            )
    elif claimed_discount_percent is not None and count >= 3:
        actual_from_max = _percent(max_point.price - current, max_point.price)
        if claimed_discount_percent - actual_from_max >= 20:
            signals.append(
                DiscountSignal(
                    code="claimed_vs_history_mismatch",
                    label="Bataaya gaya discount history se bemel hai",
                    severity="medium",
                    certainty="shak",
                    detail=(
                        f"Bataaya gaya discount {claimed_discount_percent:g}% hai, lekin "
                        f"history ke sabse unche daam {_money(max_point.price)} rupaye "
                        f"({max_point.point_date.isoformat()}) se bhi ab ka daam sirf "
                        f"{actual_from_max}% kam hai. Ye bemel ka sanket hai, pakka "
                        "ilzaam nahi."
                    ),
                    evidence=(
                        f"sabse uncha daam {_money(max_point.price)} rupaye "
                        f"({max_point.point_date.isoformat()}), ab ka daam "
                        f"{_money(current)} rupaye, asal katauti {actual_from_max}%",
                    ),
                )
            )

    # --- Salah ---
    reasons: list[str] = []
    near_min = current <= min_point.price * Decimal("1.02")
    below_median = current < median * Decimal("0.95")
    above_median = current >= median * Decimal("1.10")
    if count < 3 or span_days < 7:
        advice: Advice = "data_kam"
        reasons.append(
            f"Sirf {count} daam points mile ({first.point_date.isoformat()} se "
            f"{last.point_date.isoformat()} tak), itne kam data par abhi-lo ya "
            "ruko ki pakki salah nahi banti."
        )
    elif target_price is not None and current <= target_price:
        advice = "abhi_lo"
        reasons.append(
            f"Ab ka daam {_money(current)} rupaye hai, jo aapke target "
            f"{_money(target_price)} rupaye ke andar hai "
            f"({last.point_date.isoformat()} ka daam)."
        )
    elif near_min and below_median:
        advice = "abhi_lo"
        reasons.append(
            f"Ab ka daam {_money(current)} rupaye history ke sabse kam daam "
            f"{_money(min_point.price)} rupaye ({min_point.point_date.isoformat()}) "
            f"ke bahut paas hai aur beech wale daam {_money(median)} rupaye se bhi kam hai."
        )
    elif target_price is not None and current > target_price and trend == "gir_raha":
        advice = "ruko"
        reasons.append(
            f"Daam gir raha hai aur abhi {_money(current)} rupaye hai, aapke target "
            f"{_money(target_price)} rupaye se upar. Thoda rukne se target ke paas "
            "aa sakta hai, guarantee nahi hai."
        )
    elif trend == "gir_raha" and not near_min:
        advice = "ruko"
        reasons.append(
            f"Daam girne ki taraf hai (pehle {_money(first.price)} rupaye "
            f"{first.point_date.isoformat()} ko, ab {_money(current)} rupaye), aur "
            f"sabse kam daam {_money(min_point.price)} rupaye raha hai. Thoda rukna "
            "samajhdari ho sakti hai, lekin daam badh bhi sakta hai."
        )
    elif above_median:
        advice = "ruko"
        reasons.append(
            f"Ab ka daam {_money(current)} rupaye beech wale daam {_money(median)} "
            f"rupaye se zyada hai; sabse kam daam {_money(min_point.price)} rupaye "
            f"({min_point.point_date.isoformat()}) raha hai. Abhi mehenga pad raha hai."
        )
    else:
        advice = "soch_kar"
        reasons.append(
            f"Ab ka daam {_money(current)} rupaye hai, beech wala daam "
            f"{_money(median)} rupaye, sabse kam {_money(min_point.price)} rupaye "
            f"({min_point.point_date.isoformat()}) aur sabse zyada "
            f"{_money(max_point.price)} rupaye ({max_point.point_date.isoformat()}) "
            "raha hai. Daam na khaas sasta hai na khaas mehenga, soch kar lo."
        )
    if signals:
        reasons.append("Discount par sanket hai: " + "; ".join(s.label for s in signals) + ".")
        if advice == "abhi_lo" and any(s.severity == "high" for s in signals):
            advice = "soch_kar"
            reasons.append(
                "Discount ka sanket mazboot hai, isliye abhi-lo ki salah soch-kar me badal di hai."
            )
    if stale and advice in {"abhi_lo", "ruko"}:
        advice = "soch_kar"
        reasons.append(
            "Data purana hai, isliye pakki salah ki jagah soch-kar kaha hai; "
            "aaj ka daam pehle dekh lo."
        )

    trend_text = {
        "gir_raha": "daam girne ki taraf hai",
        "badh_raha": "daam badhne ki taraf hai",
        "sthir": "daam lagbhag sthir hai",
        "mila_jula": "daam upar-neeche hota raha hai",
        "data_kam": "trend ka andaza nahi lagta",
    }[trend]
    advice_text = {
        "abhi_lo": "Meri salah hai: abhi le sakte ho.",
        "ruko": "Meri salah hai: thoda ruko.",
        "soch_kar": "Meri salah hai: soch kar lo.",
        "data_kam": "Data kam hai, pakki salah nahi dunga.",
    }[advice]
    spoken = (
        f"Daam ki history dekhi: {count} points, {first.point_date.isoformat()} se "
        f"{last.point_date.isoformat()} tak. Ab ka daam {_money(current)} rupaye hai, "
        f"sabse kam {_money(min_point.price)} rupaye ({min_point.point_date.isoformat()}) "
        f"aur sabse zyada {_money(max_point.price)} rupaye "
        f"({max_point.point_date.isoformat()}) raha, {trend_text}. {advice_text} "
        + " ".join(reasons)
    )
    if signals:
        spoken += " Discount par ye sanket hai, pakka ilzaam nahi: " + "; ".join(
            s.detail for s in signals
        )
    return PriceGuardian(
        point_count=count,
        first_date=first.point_date,
        last_date=last.point_date,
        span_days=span_days,
        current_price=current,
        min_price=min_point.price,
        min_date=min_point.point_date,
        max_price=max_point.price,
        max_date=max_point.point_date,
        median_price=median,
        change_percent=change_percent,
        trend=trend,
        advice=advice,
        reasons=tuple(reasons),
        discount_signals=tuple(signals),
        limitations=tuple(limitations),
        spoken_text=spoken[:1500],
    )
