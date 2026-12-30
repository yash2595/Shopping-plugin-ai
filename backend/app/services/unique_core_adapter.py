"""Unique round ka patla adapter: ai core <-> backend.

Asal core contract (ai/ package, 2026-12-25 ko juda):

1. ``shopping_ai.review_trust.analyze_review_trust(reviews) -> ReviewTrust``
   reviews: [{rating, text, verified, review_date}] (max 500 core me,
   backend 100 par rokta hai). Jawab me trust_score (0..100 ya chhote
   sample par None), level (accha/darmiyana/kam_bharosa, data_kam),
   signals (code/label/severity/certainty/count/share/detail/
   evidence), limitations, spoken_text. Backend level ko
   high/medium/low/insufficient_data me map karta hai, evidence par
   PII masking dobara lagata hai, aur bina evidence ke high ilzaam
   gira deta hai — jhootha trust ilzaam kabhi nahi.

2. ``shopping_ai.price_guardian.analyze_price_guardian(points,
   claimed_discount_percent=None, mrp=None) -> PriceGuardian``
   points: [{date, price}] sirf accepted observations (backend max
   365 bhejta hai). Advice abhi_lo/ruko/soch_kar/data_kam ko backend
   buy_now/wait/watch/insufficient_data me map karta hai; discount
   signals saboot ke saath aate hain. Listing/count/current/min/max/
   avg backend DB se khud bharta hai; core unhe invent nahi kar sakta.

3. ``shopping_ai.form_saathi.template_fields(template) -> tuple[FormField]``
   Template sirf shuruaati example hai: asal form client page se padhe
   generic fields se banta hai aur ek-ek field confirmation state
   machine backend me hai (core ho ya na ho, generic form chalega).
   Core field_type mobile->phone map hota hai; pincode/aadhaar
   backend me bhi samjhe jate hain.

Module/function maujood na ho to CoreUnavailable -> imaandaar 503.
Nakli result, andaze wala score ya "train ho gaya" daava kabhi nahi.
Core galat roop ka jawab de to bhi 503 (contract error), 500 nahi.
"""

import decimal
import importlib
from typing import Any, Callable, Dict


class CoreUnavailable(Exception):
    """Core module/function abhi juda nahi hai."""


class CoreContractError(Exception):
    """Core ne contract se bahar ka jawab diya."""


_MODULES = {
    "review_trust": ("shopping_ai.review_trust", "analyze_review_trust"),
    "price_guardian": (
        "shopping_ai.price_guardian",
        "analyze_price_guardian",
    ),
    "form_saathi_template": ("shopping_ai.form_saathi", "template_fields"),
    "coupon_saathi": ("shopping_ai.coupon_saathi", "analyze_coupons"),
    "grocery_saathi": ("shopping_ai.grocery_saathi", "build_grocery_plan"),
}

_TRUST_LEVELS = {
    "accha_bharosa": "high",
    "darmiyana_bharosa": "medium",
    "kam_bharosa": "low",
    "data_kam": "insufficient_data",
}
_ADVICE = {
    "abhi_lo": "buy_now",
    "ruko": "wait",
    "soch_kar": "watch",
    "data_kam": "insufficient_data",
}
_FIELD_TYPES = {"mobile": "phone"}


def _load(name: str) -> Callable[..., Any]:
    module_name, func_name = _MODULES[name]
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        raise CoreUnavailable(name) from None
    func = getattr(module, func_name, None)
    if not callable(func):
        raise CoreUnavailable(name)
    return func


def availability() -> Dict[str, bool]:
    """Health ke liye: kaunsa core juda hai (secret kabhi nahi)."""
    result: Dict[str, bool] = {}
    for name in _MODULES:
        try:
            _load(name)
            result[name] = True
        except CoreUnavailable:
            result[name] = False
    return result


def _dump(result: Any) -> Dict[str, Any]:
    if hasattr(result, "model_dump"):
        result = result.model_dump()
    if not isinstance(result, dict):
        raise CoreContractError("core result dict/model nahi hai")
    return result


def analyze_review_trust(payload: Dict[str, Any]) -> Dict[str, Any]:
    reviews = [
        {
            "rating": item["rating"],
            "text": item.get("text") or "",
            "verified": item.get("verified_purchase"),
            "review_date": (
                str(item["reviewed_at"])[:10]
                if item.get("reviewed_at")
                else None
            ),
        }
        for item in payload.get("reviews", [])
    ]
    try:
        result = _dump(_load("review_trust")(reviews))
    except CoreUnavailable:
        raise
    except Exception:
        raise CoreContractError("review_trust core fail hua") from None
    signals = []
    for signal in result.get("signals") or []:
        if not isinstance(signal, dict):
            continue
        signals.append(
            {
                "code": signal.get("code", "signal"),
                "label_hi": signal.get("label", ""),
                "severity": signal.get("severity", "info"),
                "certainty": signal.get("certainty"),
                "count": signal.get("count"),
                "share_percent": signal.get("share_percent"),
                "detail_hi": signal.get("detail"),
                "evidence": list(signal.get("evidence") or []),
            }
        )
    limitations = [str(x) for x in (result.get("limitations") or [])]
    return {
        "reviews_analyzed": result.get("total_received"),
        "trust_score": result.get("trust_score"),
        "trust_level": _TRUST_LEVELS.get(
            str(result.get("level")), "insufficient_data"
        ),
        "confidence": result.get("confidence"),
        "verdict_hi": result.get("spoken_text", ""),
        "signals": signals,
        "caveat_hi": " ".join(limitations),
    }


def analyze_price_guardian(payload: Dict[str, Any]) -> Dict[str, Any]:
    points = [
        {
            "date": str(point["captured_at"])[:10],
            "price": str(point["price"]),
        }
        for point in payload.get("history", [])
    ]
    claimed = payload.get("claimed_discount_percent")
    mrp = payload.get("claimed_mrp")
    try:
        result = _dump(
            _load("price_guardian")(
                points,
                claimed_discount_percent=(
                    float(claimed) if claimed is not None else None
                ),
                mrp=(
                    decimal.Decimal(str(mrp)) if mrp is not None else None
                ),
            )
        )
    except CoreUnavailable:
        raise
    except Exception:
        raise CoreContractError("price_guardian core fail hua") from None
    fake_signals = []
    for signal in result.get("discount_signals") or []:
        if not isinstance(signal, dict):
            continue
        parts = [
            str(signal.get("label", "")).strip(),
            str(signal.get("detail", "")).strip(),
        ]
        evidence = [
            str(e).strip() for e in (signal.get("evidence") or [])
        ]
        text = " — ".join(p for p in parts if p)
        if evidence:
            text = f"{text} Saboot: {'; '.join(evidence)}"
        if text.strip():
            fake_signals.append(text)
    return {
        "advice": _ADVICE.get(
            str(result.get("advice")), "insufficient_data"
        ),
        "confidence": None,
        "trend": result.get("trend"),
        "analyzed_point_count": result.get("point_count"),
        "median_price": (
            str(result["median_price"])
            if result.get("median_price") is not None
            else None
        ),
        "change_percent": result.get("change_percent"),
        "fake_discount_suspected": bool(fake_signals),
        "fake_discount_signals": fake_signals,
        "reasons_hi": [str(r) for r in (result.get("reasons") or [])],
        "guardian_note_hi": result.get("spoken_text", ""),
        "limitations_hi": [
            str(x) for x in (result.get("limitations") or [])
        ],
        "suggested_target_price": None,
    }


def get_form_template(template_id: str) -> Dict[str, Any]:
    try:
        raw_fields = _load("form_saathi_template")(template_id)
    except CoreUnavailable:
        raise
    except Exception:
        raise CoreContractError("form template core fail hua") from None
    fields = []
    for item in raw_fields or []:
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        field_type = _FIELD_TYPES.get(
            str(data.get("field_type", "text")),
            str(data.get("field_type", "text")),
        )
        fields.append(
            {
                "field_id": data.get("field_id"),
                "label": data.get("label", ""),
                "field_type": field_type,
                "required": bool(data.get("required", False)),
                "options": list(data.get("options") or []),
                "help_text": data.get("help_text"),
                "sensitive": getattr(item, "sensitive", None),
            }
        )
    if not fields:
        raise CoreContractError("form template me fields nahi aaye")
    titles = {
        "college": "College Admission Form",
        "sarkari": "Sarkari Form",
        "general": "General Form",
    }
    return {
        "form_title": titles.get(template_id),
        "confirmation_phrase": None,
        "fields": fields,
    }


def analyze_coupon_saathi(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Coupon hisaab core se. Backend ka structured coupon core ke
    dict roop me badla jata hai; cashback shabd text me saaf jata hai
    taaki core use turant bachat se alag rakhe, bank/card shart terms
    me jati hai taaki shart Hinglish me samjhai jaye. Kuch invent
    nahi hota: jo field khaali hai wo core ko khaali hi jata hai."""
    coupons = []
    for item in payload.get("coupons", []):
        title = (item.get("title") or "").strip()
        discount_type = item.get("discount_type")
        if discount_type == "cashback" and "cashback" not in title.casefold():
            title = f"Cashback offer: {title}".strip().rstrip(":").strip()
        terms_parts = [
            part.strip()
            for part in (
                item.get("terms_text") or "",
                item.get("bank_card_condition") or "",
            )
            if part and part.strip()
        ]
        coupon: Dict[str, Any] = {
            "code": item.get("code"),
            "text": title or None,
            "terms": " ".join(terms_parts) or None,
            "max_discount": item.get("max_discount_cap"),
            "min_order": item.get("min_order_amount"),
            "expiry": item.get("expiry_date") or item.get("expiry_text"),
            "source": item.get("source"),
            "claimed_saving": item.get("claimed_saving"),
        }
        if item.get("value_is_percent"):
            coupon["discount_percent"] = item.get("value")
        else:
            coupon["discount_amount"] = item.get("value")
        coupons.append(coupon)
    try:
        result = _dump(
            _load("coupon_saathi")(coupons, cart_total=payload.get("cart_amount"))
        )
    except CoreUnavailable:
        raise
    except Exception:
        raise CoreContractError("coupon_saathi core fail hua") from None

    def money(value):
        return str(value) if value is not None else None

    def row(item: Dict[str, Any]) -> Dict[str, Any]:
        signals = []
        for signal in item.get("signals") or []:
            if not isinstance(signal, dict):
                continue
            signals.append(
                {
                    "code": signal.get("code", "signal"),
                    "label_hi": signal.get("label", ""),
                    "severity": signal.get("severity", "low"),
                    "certainty": signal.get("certainty", "shak"),
                    "detail_hi": signal.get("detail", ""),
                    "evidence": list(signal.get("evidence") or []),
                }
            )
        expiry = item.get("expiry")
        return {
            "code": item.get("code"),
            "title": item.get("text"),
            "source": item.get("source"),
            "status": item.get("status"),
            "confidence": item.get("confidence"),
            "instant_saving": money(item.get("actual_saving")),
            "cashback_amount": money(item.get("cashback_amount")),
            "payable_after": money(item.get("payable_after")),
            "gross_saving": money(item.get("gross_saving")),
            "cap_applied": bool(item.get("cap_applied")),
            "saving_is_estimate": bool(item.get("saving_is_estimate")),
            "min_order_amount": money(item.get("min_order")),
            "min_order_met": item.get("min_order_met"),
            "min_order_shortfall": money(item.get("min_order_shortfall")),
            "expiry_date": str(expiry)[:10] if expiry else None,
            "is_expired": item.get("is_expired"),
            "conditions_hi": [str(x) for x in (item.get("conditions") or [])],
            "unknowns_hi": [str(x) for x in (item.get("unknowns") or [])],
            "reasons_hi": [str(x) for x in (item.get("reasons") or [])],
            "signals": signals,
        }

    evaluations = result.get("evaluations") or []
    best = result.get("best")
    proposal = result.get("apply_action")
    return {
        "cart_amount": money(result.get("cart_total")),
        "results": [row(item) for item in evaluations if isinstance(item, dict)],
        "best_code": best.get("code") if isinstance(best, dict) else None,
        "best_reason_hi": result.get("best_reason"),
        "apply_proposal": (
            {
                "code": proposal.get("code"),
                "expected_saving": money(proposal.get("expected_saving")),
                "payable_after": money(proposal.get("payable_after")),
                "confirmation_text_hi": proposal.get("confirmation_text", ""),
            }
            if isinstance(proposal, dict)
            else None
        ),
        "verdict_hi": result.get("spoken_text", ""),
        "limitations_hi": [str(x) for x in (result.get("limitations") or [])],
    }


def build_grocery_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Recipe samagri list core se. Keemat yahan kabhi nahi aati;
    cart sirf confirmation-gate prastaav hai."""
    try:
        result = _dump(_load("grocery_saathi")(
            payload.get("dish"), payload.get("servings"),
            have_at_home=tuple(payload.get("have_at_home") or ()),
            excluded=tuple(payload.get("excluded") or ()),
            cart_requested=bool(payload.get("cart_requested")),
        ))
    except CoreUnavailable:
        raise
    except Exception:
        raise CoreContractError("grocery_saathi core fail hua") from None
    return result
