"""Shopping research buyer guide — saboot ke saath, invent kabhi nahi.

ChatGPT shopping research wali kasauti: clarifying sawaal, top picks
wajah ke saath, trade-off, tulna, "not interested / more like this"
feedback. Vaani aage: review trust + price guardian + coupon hisaab
guide me jud sakta hai, aur har daava page saboot se bandha hai.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def _as_price(value) -> float | None:
    """Page saboot wali keemat: int/float/Decimal/numeric string.

    Bool, negative, zero aur na-parse hone wali keemat pick nahi
    banegi — pehle Decimal keemat chup-chaap gir jati thi aur
    negative keemat top pick ban jati thi.
    """
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value).replace(",", "").replace("₹", "").strip())
    except InvalidOperation:
        return None
    # inf/nan aur hadd se badi rakam keemat nahi hai: float me
    # badalne par overflow/ajeeb score banta tha.
    if amount <= 0 or not amount.is_finite() or amount > Decimal("1000000000000"):
        return None
    return float(amount)


def clarifying_questions(need: dict) -> list[str]:
    if not isinstance(need, dict):
        need = {}
    questions = []
    if not need.get("category"):
        questions.append("Kya kharidna hai, ye batao?")
    # Budget inf/negative/zero hai to budget mila hi nahi: sawaal
    # gayab nahi hoga.
    if _as_price(need.get("budget_max")) is None:
        questions.append("Budget kitna rakhein?")
    if not need.get("use_case"):
        questions.append("Kis kaam ke liye chahiye — roz ka istemal, gift, ya kuch aur?")
    return questions


def _title_set(value) -> set[str]:
    """Feedback list ya ek akela title string, dono chalenge.

    String ko akshar-akshar todna ya crash karna galat tha:
    feedback="Mehenga" ek title hai.
    """
    if value is None:
        return set()
    if isinstance(value, str):
        return {value.strip().lower()} if value.strip() else set()
    try:
        return {str(x).strip().lower() for x in value if str(x).strip()}
    except TypeError:
        return {str(value).strip().lower()}


def build_buyer_guide(need: dict, offers: list[dict], feedback: dict | None = None) -> dict:
    if not isinstance(need, dict):
        need = {}
    # Feedback string aaye to wahi ek not-interested title hai.
    if isinstance(feedback, str):
        feedback = {"not_interested": feedback}
    if not isinstance(feedback, dict):
        feedback = {}
    not_interested = _title_set(feedback.get("not_interested"))
    more_like = _title_set(feedback.get("more_like_this"))
    budget = _as_price(need.get("budget_max"))
    picks = []
    seen: set[tuple[str, float, str]] = set()
    for offer in offers or []:
        if not isinstance(offer, dict):
            continue
        title = str(offer.get("title") or "").strip()
        price = _as_price(offer.get("price"))
        if not title or price is None:
            continue  # keemat invent nahi, bina saboot pick nahi
        if title.lower() in not_interested:
            continue
        # Ek hi listing do baar aaye to ek hi pick hai.
        dedupe_key = (title.lower(), price, str(offer.get("source_url") or ""))
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        score = 0
        reasons = []
        if budget and price <= budget:
            score += 2
            reasons.append(f"budget ke andar hai (₹{price:,.0f})")
        elif budget:
            reasons.append(f"budget se upar hai (₹{price:,.0f}), chhupaya nahi")
        rating = offer.get("rating")
        # Page se rating string/Decimal me bhi aati hai ("4.5"):
        # use phenkna saboot phenkna tha. Hadd se bahar/nan nahi.
        if isinstance(rating, bool):
            rating = None
        else:
            try:
                rating = float(Decimal(str(rating).strip()))
            except (InvalidOperation, ValueError, AttributeError):
                rating = None
            if rating is not None and not 0 <= rating <= 5:
                rating = None
        if rating is not None:
            score += rating
            reasons.append(f"page par rating {rating} dikhi")
        if title.lower() in more_like:
            score += 3
            reasons.append("tumne is jaise aur dikhane ko kaha tha")
        if offer.get("trust_note"):
            reasons.append(str(offer["trust_note"]))
        if offer.get("price_note"):
            reasons.append(str(offer["price_note"]))
        picks.append(
            {
                "title": title,
                "price": price,
                "rating": rating,
                "source_url": offer.get("source_url"),
                "reasons": reasons,
                "_score": score,
            }
        )
    # Budget hai to budget ke andar wala hamesha pehle: rating ke
    # dum par budget se bahar wala top pick nahi banega. Bahar wala
    # all_options me wajah ke saath rehta hai, chhupta nahi.
    picks.sort(
        key=lambda p: (
            0 if (budget is None or p["price"] <= budget) else 1,
            -p["_score"],
            p["price"],
        )
    )
    for pick in picks:
        pick.pop("_score")
    return {
        "questions": clarifying_questions(need),
        "top_picks": picks[:3],
        "all_options": picks,
        "tradeoffs": (
            "Sasta wala budget bachata hai, zyada rating wala bharosa "
            "deta hai — dono wajah upar likhi hai, faisla tumhara."
            if len(picks) > 1
            else "Tulna ke liye kam se kam do saboot wale option chahiye."
        ),
        "honest_note": (
            "Keemat/rating page saboot se hai; kharidne se pehle dukaan "
            "par phir check kar lena, keemat badal sakti hai."
        ),
        "checkout": "Checkout par rukunga, tumhari pakki haan bina kharid kabhi nahi.",
    }
