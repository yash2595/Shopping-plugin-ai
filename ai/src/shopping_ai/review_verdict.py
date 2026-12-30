"""Review verdict: diye gaye reviews se imaandaar lena/nahi/soch-kar salah.

Sirf diye gaye reviews ginne jate hain — rating/review invent kabhi nahi,
duplicate text ek hi baar gina jata hai, data kam ho to seema saaf boli
jati hai aur suggestion ``soch_kar`` rehta hai. Har theme ke saath asal
review ka excerpt evidence me jata hai. ``spoken_text`` Hinglish Roman me
hai, user ko seedha sunaya ja sakta hai.

Frontend/backend wiring: ``analyze_reviews`` tool reviews capture karke
is module ko deta hai; ``review_verdict`` tool iska ``suggestion`` +
``spoken_text`` user ko sunata/dikhata hai. Kharidna phir bhi user ke
explicit confirmation ke bina kabhi nahi hota — ye sirf salah hai.
"""

import re
from collections import Counter
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from shopping_ai.models import Contract, ShortText
from shopping_ai.review_trust import ReviewTrust, analyze_review_trust

Suggestion = Literal["lena_chahiye", "nahi", "soch_kar"]


class ReviewInput(Contract):
    """Ek captured review. Rating/text jo page par tha wahi; invent nahi."""

    rating: Annotated[float, Field(ge=1, le=5)]
    text: Annotated[str, Field(default="", max_length=2000)] = ""
    verified: StrictBool | None = None
    review_id: ShortText | None = None
    # Trust analysis ke liye taareekh (ISO string), page par ho tabhi.
    review_date: ShortText | None = None


class ThemeEvidence(Contract):
    theme: ShortText
    label: ShortText  # Hinglish Roman label, sunane ke liye
    count: int = Field(ge=1)
    share_percent: Annotated[float, Field(ge=0, le=100)]
    evidence: tuple[Annotated[str, Field(min_length=1, max_length=220)], ...] = Field(
        min_length=1, max_length=2
    )


class ReviewVerdict(Contract):
    suggestion: Suggestion
    reasons: tuple[ShortText, ...] = Field(min_length=1)
    confidence: Literal["low", "medium", "high"]
    total_received: int = Field(ge=0)
    sample_size: int = Field(ge=0)  # duplicate hatane ke baad
    duplicates_removed: int = Field(ge=0)
    average_rating: Annotated[float, Field(ge=1, le=5)] | None = None
    rating_distribution: dict[str, int]  # {"5": n, "4": n, ..., "1": n}
    positive_count: int = Field(ge=0)  # 4-5 star
    negative_count: int = Field(ge=0)  # 1-2 star
    verified_count: int = Field(ge=0)
    verified_average_rating: Annotated[float, Field(ge=1, le=5)] | None = None
    praise_themes: tuple[ThemeEvidence, ...] = ()
    complaint_themes: tuple[ThemeEvidence, ...] = ()
    budget_fit: Literal["within_budget", "over_budget", "unknown"] = "unknown"
    # Optional: reviews ke bharose ke sanket (review_trust module).
    trust: ReviewTrust | None = None
    limitations: tuple[ShortText, ...] = ()
    spoken_text: Annotated[str, Field(min_length=1, max_length=1500)]

    @model_validator(mode="after")
    def honest_counts(self):
        if self.sample_size + self.duplicates_removed != self.total_received:
            raise ValueError("Sample + duplicates must equal total received")
        if sum(self.rating_distribution.values()) != self.sample_size:
            raise ValueError("Rating distribution must cover exactly the sample")
        if self.sample_size == 0 and self.average_rating is not None:
            raise ValueError("No reviews means no average rating")
        return self


# theme -> (Hinglish label, keywords). Keywords asal review text me
# dhoondhe jate hain; theme tabhi banta hai jab shabd sach me mila ho.
_THEMES: dict[str, tuple[str, tuple[str, ...]]] = {
    "battery": ("battery", ("battery", "backup", "mah", "charge chalta", "charging")),
    "sound": ("awaaz/sound", ("sound", "awaaz", "awaz", "audio", "bass", "speaker")),
    "comfort": ("comfort/fit", ("comfort", "comfortable", "fit", "kaan me dard", "tight")),
    "build_quality": ("quality/build", ("quality", "build", "mazboot", "sturdy", "plastic")),
    "value_for_money": ("paisa vasool", ("paisa vasool", "value for money", "worth", "keemat")),
    "heating": ("garam hona", ("garam", "heat", "heating", "overheat", "hot ho")),
    "camera": ("camera", ("camera", "photo", "picture quality")),
    "display": ("screen/display", ("display", "screen", "brightness")),
    "performance": ("speed/performance", ("slow", "hang", "lag", "fast", "smooth", "speed")),
    "durability": ("tikau hona", ("toot", "broke", "broken", "kharab ho gaya", "band ho gaya")),
    "connectivity": ("connection", ("bluetooth", "disconnect", "connect", "pairing", "range")),
    "delivery": ("delivery", ("delivery", "deliver", "packaging", "packing")),
    "service": ("service/support", ("service", "support", "warranty", "replacement")),
    "size_weight": ("size/vajan", ("weight", "vajan", "wajan", "heavy", "bhaari", "halka", "size")),
}
_NEGATIVE_CUES = (
    "bakwaas",
    "bakwas",
    "kharab",
    "poor",
    "bad",
    "worst",
    "bekar",
    "bekaar",
    "disappoint",
    "problem",
    "issue",
    "nahi chalta",
    "nahi chalti",
    "band ho",
    "toot",
    "slow",
    "hang",
    "garam",
    "heat",
    "overheat",
    "disconnect",
    "dard",
    "tight",
    "heavy",
    "bhaari",
    "kam hai",
    "kamzor",
    "ghatiya",
    "waste",
    "refund",
    "return kar",
    "mat lo",
    "mat lena",
    "dhokha",
)
_POSITIVE_CUES = (
    "badhiya",
    "badiya",
    "accha",
    "achha",
    "acchi",
    "great",
    "excellent",
    "zabardast",
    "mast",
    "smooth",
    "fast",
    "paisa vasool",
    "worth",
    "mazboot",
    "comfortable",
    "halka",
    "clear",
    "superb",
    "amazing",
    "best",
    "khush",
    "pasand",
    "recommend",
)
# Use-case ke liye kaunsi theme sabse zyada matter karti hai.
_USE_CASE_THEMES = {
    "gym": ("comfort", "battery", "connectivity"),
    "running": ("comfort", "battery", "connectivity"),
    "workout": ("comfort", "battery", "connectivity"),
    "office": ("comfort", "battery", "connectivity"),
    "gaming": ("performance", "heating", "display"),
    "camera": ("camera", "display", "battery"),
    "photography": ("camera", "display", "battery"),
    "travel": ("battery", "size_weight", "durability"),
    "study": ("comfort", "battery", "display"),
    "music": ("sound", "battery", "comfort"),
}


def _fingerprint(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _excerpt(text: str, keyword: str) -> str:
    match = re.search(re.escape(keyword), text, re.I)
    if not match:
        return text.strip()[:200]
    start = max(0, match.start() - 70)
    excerpt = text[start : match.end() + 90].strip()
    return ("..." if start else "") + excerpt[:200]


def _theme_sentiment(review: ReviewInput) -> Literal["positive", "negative", "neutral"]:
    text = review.text.casefold()
    negative = any(cue in text for cue in _NEGATIVE_CUES)
    positive = any(cue in text for cue in _POSITIVE_CUES)
    if negative and not positive:
        return "negative"
    if positive and not negative:
        return "positive"
    if review.rating >= 4:
        return "positive"
    if review.rating <= 2:
        return "negative"
    return "neutral"


def _themes(reviews: list[ReviewInput], sentiment: str) -> tuple[ThemeEvidence, ...]:
    counts: Counter[str] = Counter()
    evidence: dict[str, list[str]] = {}
    for review in reviews:
        if _theme_sentiment(review) != sentiment:
            continue
        text = review.text.casefold()
        for theme, (_label, keywords) in _THEMES.items():
            hit = next((kw for kw in keywords if kw in text), None)
            if hit:
                counts[theme] += 1
                bucket = evidence.setdefault(theme, [])
                excerpt = _excerpt(review.text, hit)
                if len(bucket) < 2 and excerpt not in bucket:
                    bucket.append(excerpt)
    sample = len(reviews)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return tuple(
        ThemeEvidence(
            theme=theme,
            label=_THEMES[theme][0],
            count=count,
            share_percent=round(100 * count / sample, 1) if sample else 0,
            evidence=tuple(evidence[theme]),
        )
        for theme, count in ranked[:4]
    )


def _money_text(amount: Decimal) -> str:
    return f"{amount:,.0f}" if amount == amount.to_integral_value() else f"{amount:,.2f}"


def build_review_verdict(
    reviews,
    *,
    price: Decimal | None = None,
    budget: Decimal | None = None,
    use_case: str | None = None,
    trust: ReviewTrust | None = None,
    include_trust: bool = False,
) -> ReviewVerdict:
    """Diye gaye reviews se verdict banao. Reviews dict ya ReviewInput ho
    sakte hain (analysis.ReviewObservation bhi: rating/text/verified_purchase_observed)."""
    normalized: list[ReviewInput] = []
    for item in reviews:
        if isinstance(item, ReviewInput):
            normalized.append(item)
            continue
        data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
        if "verified" not in data and "verified_purchase_observed" in data:
            data["verified"] = data.pop("verified_purchase_observed")
        if "review_date" not in data:
            for key in ("date", "posted_at", "created_at"):
                if data.get(key) is not None:
                    data["review_date"] = str(data[key])[:10]
                    break
        normalized.append(
            ReviewInput.model_validate(
                {
                    k: data[k]
                    for k in ("rating", "text", "verified", "review_id", "review_date")
                    if k in data
                }
            )
        )
    total = len(normalized)
    seen: set[str] = set()
    unique: list[ReviewInput] = []
    for review in normalized:
        fingerprint = _fingerprint(review.text)
        if fingerprint and fingerprint in seen:
            continue  # duplicate review dobara nahi gina jayega
        if fingerprint:
            seen.add(fingerprint)
        unique.append(review)
    duplicates = total - len(unique)
    sample = len(unique)
    distribution = {str(star): 0 for star in (5, 4, 3, 2, 1)}
    for review in unique:
        distribution[str(max(1, min(5, round(review.rating))))] += 1
    positive = sum(1 for r in unique if r.rating >= 4)
    negative = sum(1 for r in unique if r.rating <= 2)
    average = round(sum(r.rating for r in unique) / sample, 2) if sample else None
    verified = [r for r in unique if r.verified is True]
    verified_average = (
        round(sum(r.rating for r in verified) / len(verified), 2) if verified else None
    )
    praise = _themes(unique, "positive")
    complaints = _themes(unique, "negative")

    limitations: list[str] = ["Ye salah sirf diye gaye reviews par hai, saare customers par nahi."]
    if duplicates:
        limitations.append(f"{duplicates} duplicate review hataye gaye, dobara nahi gine.")
    if sample and not verified:
        limitations.append("Verified purchase ki jaankari reviews me nahi mili.")
    if 0 < sample < 5:
        limitations.append(f"Sirf {sample} review mile, itne kam data par pakki salah nahi banti.")

    budget_fit: Literal["within_budget", "over_budget", "unknown"] = "unknown"
    if price is not None and budget is not None:
        budget_fit = "within_budget" if price <= budget else "over_budget"

    reasons: list[str] = []
    if sample == 0:
        suggestion: Suggestion = "soch_kar"
        confidence: Literal["low", "medium", "high"] = "low"
        reasons.append("Ek bhi review nahi mila, isliye rating ya salah invent nahi karunga.")
    elif sample < 3:
        suggestion = "soch_kar"
        confidence = "low"
        reasons.append(
            f"Sirf {sample} review mile (average {average} star), "
            "itne kam data par lena/nahi pakka nahi kaha ja sakta."
        )
    else:
        positive_share = positive / sample
        negative_share = negative / sample
        confidence = "high" if sample >= 20 else "medium" if sample >= 8 else "low"
        top_complaint = complaints[0] if complaints else None
        strong = (
            average is not None
            and average >= 4.2
            and positive_share >= 0.7
            and negative_share <= 0.15
        )
        if strong:
            suggestion = "lena_chahiye"
            reasons.append(
                f"{sample} reviews me average {average} star hai aur {positive} logo ne "
                "4-5 star diye hain."
            )
            if top_complaint and top_complaint.share_percent >= 40:
                suggestion = "soch_kar"
                reasons.append(
                    f"Lekin {top_complaint.label} ki shikayat {top_complaint.count} "
                    f"reviews ({top_complaint.share_percent}%) me hai, isliye soch kar lo."
                )
        elif (average is not None and average <= 2.8) or negative_share >= 0.5:
            suggestion = "nahi"
            reasons.append(
                f"{sample} reviews me average sirf {average} star hai aur {negative} logo ne "
                "1-2 star diye hain."
            )
        else:
            suggestion = "soch_kar"
            reasons.append(
                f"{sample} reviews me average {average} star hai; {positive} positive aur "
                f"{negative} negative hain, tasveer mili-juli hai."
            )
        if praise:
            top = praise[0]
            reasons.append(
                f"Sabse zyada tareef {top.label} ki hai ({top.count} reviews, "
                f"{top.share_percent}%)."
            )
        if (
            complaints
            and (suggestion != "soch_kar" or complaints[0].share_percent >= 25)
            and not any(complaints[0].label in reason for reason in reasons)
        ):
            top = complaints[0]
            reasons.append(
                f"Sabse aam shikayat {top.label} ki hai ({top.count} reviews, "
                f"{top.share_percent}%)."
            )
    # Budget/use-case salah ko badal sakte hain, chhupaya nahi jayega.
    if budget_fit == "over_budget" and price is not None and budget is not None:
        reasons.append(
            f"Price {_money_text(price)} rupaye hai, tumhare budget "
            f"{_money_text(budget)} rupaye se {_money_text(price - budget)} rupaye zyada."
        )
        if suggestion == "lena_chahiye":
            suggestion = "soch_kar"
    elif budget_fit == "within_budget" and price is not None and budget is not None:
        reasons.append(
            f"Price {_money_text(price)} rupaye tumhare budget "
            f"{_money_text(budget)} rupaye ke andar hai."
        )
    if use_case:
        relevant = _USE_CASE_THEMES.get(use_case.casefold(), ())
        bad = next((t for t in complaints if t.theme in relevant), None)
        good = next((t for t in praise if t.theme in relevant), None)
        if bad and bad.count >= 2 and bad.share_percent >= 20:
            reasons.append(
                f"Tumhare use ({use_case}) ke liye {bad.label} matter karta hai aur "
                f"wahi shikayat {bad.count} reviews me hai."
            )
            if suggestion == "lena_chahiye":
                suggestion = "soch_kar"
        elif good:
            reasons.append(
                f"Tumhare use ({use_case}) ke liye {good.label} ki tareef "
                f"{good.count} reviews me mili hai."
            )

    # Trust sanket: bharosa kam ho to lena_chahiye soch_kar ban jata hai,
    # wajah reasons/spoken me saaf jati hai. Ilzaam kabhi nahi.
    if trust is None and include_trust:
        trust = analyze_review_trust(normalized)
    if trust is not None:
        if trust.total_received != total:
            raise ValueError("Trust analysis inhi reviews par hona chahiye")
        if trust.level == "kam_bharosa":
            reasons.append(
                f"Reviews ke bharose ka score kam hai ({trust.trust_score}/100): "
                + "; ".join(s.label for s in trust.signals)
                + ". Ye sanket hain, pakka ilzaam nahi."
            )
            if suggestion == "lena_chahiye":
                suggestion = "soch_kar"
            if confidence == "high":
                confidence = "medium"
        elif trust.level == "darmiyana_bharosa" and trust.signals:
            reasons.append(
                f"Reviews ka bharosa darmiyana hai ({trust.trust_score}/100): "
                + "; ".join(s.label for s in trust.signals)
                + ". Ye sanket hai, pakka ilzaam nahi."
            )
            if any(s.severity == "high" for s in trust.signals) and (suggestion == "lena_chahiye"):
                suggestion = "soch_kar"
        elif trust.level == "data_kam":
            limitations.append("Reviews kam hone se bharose ka score nahi bana, seema yahi hai.")

    spoken_parts: list[str] = []
    if sample == 0:
        spoken_parts.append(
            "Is product ke reviews mujhe mile hi nahi, isliye main rating ya "
            "lena-nahi ki pakki salah invent nahi karunga."
        )
    else:
        spoken_parts.append(
            f"Maine {sample} reviews dekhe"
            + (f", {duplicates} duplicate hataye" if duplicates else "")
            + f". Average rating {average} star hai, {positive} logo ne 4-5 star "
            f"diye aur {negative} ne 1-2 star."
        )
        if praise:
            spoken_parts.append(
                f"Tareef sabse zyada {praise[0].label} ki hai ({praise[0].count} reviews me)."
            )
        if complaints:
            spoken_parts.append(
                f"Shikayat sabse zyada {complaints[0].label} ki hai "
                f"({complaints[0].count} reviews me)."
            )
    verdict_line = {
        "lena_chahiye": "Meri salah hai: le sakte ho.",
        "nahi": "Meri salah hai: ye mat lo.",
        "soch_kar": "Meri salah hai: soch kar lo, abhi pakka haan ya na nahi banta.",
    }[suggestion]
    spoken_parts.append(verdict_line)
    spoken_parts.extend(reasons[1:] if sample else reasons)
    if sample and sample < 5:
        spoken_parts.append("Reviews kam hain, isliye ye salah seemit data par hai.")
    if trust is not None and trust.level == "kam_bharosa":
        spoken_parts.append(trust.spoken_text)

    return ReviewVerdict(
        suggestion=suggestion,
        reasons=tuple(reasons),
        confidence=confidence,
        total_received=total,
        sample_size=sample,
        duplicates_removed=duplicates,
        average_rating=average,
        rating_distribution=distribution,
        positive_count=positive,
        negative_count=negative,
        verified_count=len(verified),
        verified_average_rating=verified_average,
        praise_themes=praise,
        complaint_themes=complaints,
        budget_fit=budget_fit,
        trust=trust,
        limitations=tuple(limitations),
        spoken_text=" ".join(spoken_parts)[:1500],
    )
