"""Review analysis + verdict: captured reviews par imaandaar suggestion.

Niyam (kabhi nahi tootte):
- Sirf diye gaye captured reviews par baat hoti hai. Invented rating,
  review ya consensus kabhi nahi; dusre user ka data kabhi nahi.
- Bounded sankhya: duplicate hat-te hain, seema (MAX_REVIEWS_PER_SUMMARY)
  se zyada analyze nahi hote, aur seema lagi to jawab me saaf dikhta hai
  (reviews_received / reviews_analyzed / duplicates_removed / truncated).
- Pros/cons evidence ke saath: listing mile to existing ReviewService ka
  grounded summary (ai_grounded ho tabhi summary_available=True); warna
  deterministic lexical themes, jinhe bhi review_service.ground_claims
  se evidence-validate kiya jata hai. Mock kabhi consensus nahi banta.
- Suggestion (lena_chahiye / nahi / soch_kar) sirf sample ke numbers,
  budget aur use-case par banta hai; sample patla ho to soch_kar, pakka
  daava kabhi nahi.
- Rate limit: per-user roz ka cap (usage counter); AI summary apna
  ai_daily/global cap ReviewService ke andar alag se lagati hai.
"""

import decimal
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import List, Optional, Sequence, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.user import User
from app.repositories.usage_repo import UsageRepository
from app.schemas.review import (
    ReviewClaimEvidence,
    ReviewItemInput,
    ReviewSummaryPostRequest,
)
from app.schemas.tool_flow import (
    RatingDistribution,
    ReviewVerdictRequest,
    ReviewVerdictResponse,
)
from app.services.review_service import (
    ReviewService,
    content_words,
    ground_claims,
    strip_html_and_control_chars,
)
from app.services.text_safety import mask_pii

settings = get_settings()

# Aspect lexicon: (label, keywords). Sirf in shabdon ke asal review me
# milne par hi theme banta hai; shabd na mile to theme bhi nahi.
_ASPECTS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Battery/charging", ("battery", "charging", "charge", "backup")),
    ("Display/screen", ("display", "screen", "brightness")),
    ("Camera/photo", ("camera", "photo", "picture", "selfie")),
    ("Performance/speed", ("performance", "speed", "fast", "slow", "lag", "processor", "gaming", "hang")),
    ("Build quality", ("build", "sturdy", "plastic", "metal", "quality")),
    ("Price/value for money", ("price", "paisa", "value", "money", "worth", "mehenga", "sasta", "cheap", "costly")),
    ("Delivery/packaging", ("delivery", "delivered", "shipping", "packaging", "package")),
    ("Service/support", ("service", "support", "warranty", "replacement", "refund", "return")),
    ("Heating", ("heating", "heat", "garam", "hot")),
    ("Sound/speaker", ("sound", "speaker", "audio", "volume")),
    ("Comfort/fit/size", ("comfortable", "comfort", "fit", "size", "fitting")),
    ("Durability", ("durable", "durability", "broke", "broken", "damage", "crack")),
)

_SUGGESTION_LABELS = {
    "lena_chahiye": "Lena chahiye",
    "nahi": "Nahi lena chahiye",
    "soch_kar": "Soch kar lo",
}


def prepare_reviews(
    reviews: Sequence[ReviewItemInput],
) -> Tuple[List[ReviewItemInput], dict]:
    """Saaf karo, duplicate hatao, seema lagao — aur har katauti gin kar
    wapas do taaki jawab me saaf dikhe. Order wahi rehta hai jo aaya."""
    limit = settings.MAX_REVIEWS_PER_SUMMARY
    seen = set()
    usable: List[ReviewItemInput] = []
    duplicates = 0
    unusable = 0
    clipped = 0
    for review in reviews:
        text = strip_html_and_control_chars(review.text or "")
        title = (
            strip_html_and_control_chars(review.title) if review.title else None
        )
        if not text:
            unusable += 1
            continue
        fingerprint = " ".join(text.casefold().split())
        if fingerprint in seen:
            duplicates += 1
            continue
        seen.add(fingerprint)
        if len(text) > settings.MAX_REVIEW_LENGTH_CHARS:
            text = text[: settings.MAX_REVIEW_LENGTH_CHARS]
            clipped += 1
        usable.append(
            ReviewItemInput(
                rating=review.rating,
                title=title,
                text=text,
                reviewed_at=review.reviewed_at,
            )
        )
    truncated = len(usable) > limit
    return usable[:limit], {
        "received": len(reviews),
        "duplicates_removed": duplicates,
        "unusable_removed": unusable,
        "text_clipped": clipped,
        "truncated": truncated,
        "limit": limit,
    }


def _aspect_counts(reviews: Sequence[ReviewItemInput]):
    """Har aspect ke liye tareef (rating>=4) aur shikayat (rating<=2)
    wale reviews gino. Beech wali rating theme me gini jati hai par
    tareef/shikayat dono me nahi."""
    praise: Counter = Counter()
    complaints: Counter = Counter()
    praise_example: dict = {}
    complaint_example: dict = {}
    for review in reviews:
        words = content_words(f"{review.title or ''} {review.text}")
        for label, keywords in _ASPECTS:
            keys = set()
            for keyword in keywords:
                keys |= content_words(keyword)
            if not (words & keys):
                continue
            if review.rating >= 4:
                praise[label] += 1
                current = praise_example.get(label)
                if current is None or review.rating > current.rating:
                    praise_example[label] = review
            elif review.rating <= 2:
                complaints[label] += 1
                current = complaint_example.get(label)
                if current is None or review.rating < current.rating:
                    complaint_example[label] = review
    return praise, complaints, praise_example, complaint_example


def _example_sentence(review: ReviewItemInput, label: str) -> str:
    """Claim asal review ki hi line se banta hai (invented shabd nahi),
    isliye grounding use hamesha source review se jod sakti hai."""
    keywords = dict(_ASPECTS)[label]
    keys = set()
    for keyword in keywords:
        keys |= content_words(keyword)
    sentences = re.split(r"(?<=[.!?])\s+", review.text.strip())
    best = ""
    for sentence in sentences:
        if content_words(sentence) & keys:
            best = sentence.strip()
            break
    if not best:
        best = review.text.strip()
    best = mask_pii(best)[0]
    if len(best) > 160:
        best = best[:157].rstrip() + "..."
    return best


def _lexical_claims(reviews: Sequence[ReviewItemInput]):
    praise, complaints, praise_example, complaint_example = _aspect_counts(reviews)
    pro_claims = [
        _example_sentence(praise_example[label], label)
        for label, _ in praise.most_common(5)
    ]
    con_claims = [
        _example_sentence(complaint_example[label], label)
        for label, _ in complaints.most_common(5)
    ]
    pros, dropped_pros = ground_claims(pro_claims, "pro", list(reviews))
    cons, dropped_cons = ground_claims(con_claims, "con", list(reviews))
    common_praise = [
        f"{label}: {count} review(s) me tareef"
        for label, count in praise.most_common(5)
    ]
    common_complaints = [
        f"{label}: {count} review(s) me shikayat"
        for label, count in complaints.most_common(5)
    ]
    return pros, cons, common_praise, common_complaints, dropped_pros + dropped_cons


def _decide(
    *,
    analyzed: int,
    average: decimal.Decimal,
    positive_share: float,
    negative_share: float,
    budget_inr: Optional[decimal.Decimal],
    price_inr: Optional[decimal.Decimal],
    use_case: Optional[str],
    common_praise: List[str],
    common_complaints: List[str],
) -> Tuple[str, List[str], Optional[str], Optional[str]]:
    reasons: List[str] = []
    budget_note = None
    use_case_note = None
    over_budget = (
        budget_inr is not None and price_inr is not None and price_inr > budget_inr
    )
    if budget_inr is not None and price_inr is not None:
        if over_budget:
            budget_note = (
                f"Keemat Rs {price_inr} tumhare budget Rs {budget_inr} se zyada hai."
            )
        else:
            budget_note = (
                f"Keemat Rs {price_inr} tumhare budget Rs {budget_inr} ke andar hai."
            )
    elif budget_inr is not None:
        budget_note = (
            f"Budget Rs {budget_inr} note kiya, par is offer ki keemat "
            "capture nahi hui, isliye budget par pakka nahi keh sakta."
        )
    if use_case:
        use_case_note = f"Tumhara use-case: {use_case[:200]}. "
        use_case_note += (
            "Upar ki tareef/shikayat me jo cheez tumhare kaam ki hai, "
            "usi par sabse zyada dhyaan do."
        )

    reasons.append(
        f"{analyzed} captured review(s) ka average {average}/5 hai; "
        f"{round(positive_share * 100)}% positive (4-5 star), "
        f"{round(negative_share * 100)}% negative (1-2 star)."
    )
    if common_praise:
        reasons.append("Sabse aam tareef: " + common_praise[0] + ".")
    if common_complaints:
        reasons.append("Sabse aam shikayat: " + common_complaints[0] + ".")

    if analyzed < 3:
        reasons.append(
            "Reviews bahut kam hain, isliye pakka suggestion nahi de sakta."
        )
        return "soch_kar", reasons, budget_note, use_case_note
    if average <= decimal.Decimal("2.8") or negative_share >= 0.4:
        reasons.append("Negative reviews zyada hain, risk zyada hai.")
        return "nahi", reasons, budget_note, use_case_note
    if over_budget:
        reasons.append("Reviews theek hon tab bhi budget se bahar hai.")
        return "soch_kar", reasons, budget_note, use_case_note
    if average >= decimal.Decimal("4.0") and negative_share <= 0.2:
        reasons.append("Zyadatar khariddaar khush dikhe, shikayat kam hai.")
        return "lena_chahiye", reasons, budget_note, use_case_note
    reasons.append("Mile-jule reviews hain; shikayat wali baat check karke lo.")
    return "soch_kar", reasons, budget_note, use_case_note


class ReviewVerdictService:
    def __init__(
        self,
        review_service: Optional[ReviewService] = None,
        usage_repo: Optional[UsageRepository] = None,
    ):
        self.review_service = review_service or ReviewService()
        self.usage_repo = usage_repo or UsageRepository()

    def analyze(
        self,
        db: Session,
        user: User,
        request: ReviewVerdictRequest,
        *,
        listing_id: Optional[uuid.UUID] = None,
        ai_provider=None,
        enforce_rate_limit: bool = True,
    ) -> ReviewVerdictResponse:
        usable, prep = prepare_reviews(request.reviews)
        if not usable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "NOT_ENOUGH_REVIEWS",
                    "message": "Koi usable captured review nahi mila",
                },
            )

        if enforce_rate_limit:
            count = self.usage_repo.increment_and_get_count(
                db,
                user_id=user.id,
                day=datetime.now(timezone.utc).date(),
                key="review_verdict_daily",
            )
            if count > settings.MAX_REVIEW_VERDICTS_PER_USER_PER_DAY:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={
                        "code": "RATE_LIMITED",
                        "message": "Aaj ke review verdict ki seema poori ho gayi",
                    },
                )

        analyzed = len(usable)
        average = (
            decimal.Decimal(sum(r.rating for r in usable)) / analyzed
        ).quantize(decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP)
        distribution = RatingDistribution(
            **{
                f"star_{star}": sum(1 for r in usable if r.rating == star)
                for star in range(1, 6)
            }
        )
        positive_share = round(
            sum(1 for r in usable if r.rating >= 4) / analyzed, 4
        )
        negative_share = round(
            sum(1 for r in usable if r.rating <= 2) / analyzed, 4
        )

        pros: List[ReviewClaimEvidence] = []
        cons: List[ReviewClaimEvidence] = []
        common_praise: List[str] = []
        common_complaints: List[str] = []
        dropped = 0
        summary_available = False
        summary_kind = "lexical_themes"
        summary_note = (
            "AI summary nahi bani; pros/cons captured reviews ke shabdon "
            "se bane deterministic themes hain, har ek evidence ke saath."
        )

        # Listing ho to existing grounded summary ki koshish; sirf
        # ai_grounded mile tabhi summary_available=True hoga.
        if listing_id is not None and ai_provider is not None:
            try:
                summary = self.review_service.generate_review_summary(
                    db=db,
                    listing_id=listing_id,
                    user=user,
                    data=ReviewSummaryPostRequest(reviews=usable),
                    ai_provider=ai_provider,
                )
            except HTTPException:
                db.rollback()
                summary = None
                summary_note = (
                    "Listing ka AI summary nahi ban paya; pros/cons "
                    "deterministic themes hain, evidence ke saath."
                )
            if summary is not None and summary.summary_available:
                pros = [e for e in summary.evidence if e.kind == "pro"]
                cons = [e for e in summary.evidence if e.kind == "con"]
                dropped = summary.dropped_claims
                summary_available = True
                summary_kind = summary.kind
                summary_note = (
                    "Pros/cons AI summary se hain aur har claim captured "
                    "review evidence se verify hua hai."
                )
                _, _, common_praise, common_complaints, _ = _lexical_claims(usable)
            elif summary is not None:
                summary_note = (
                    "AI summary available nahi hai "
                    f"({summary.kind}); pros/cons deterministic themes "
                    "hain, evidence ke saath."
                )

        if not summary_available:
            pros, cons, common_praise, common_complaints, dropped = _lexical_claims(
                usable
            )

        suggestion, reasons, budget_note, use_case_note = _decide(
            analyzed=analyzed,
            average=average,
            positive_share=positive_share,
            negative_share=negative_share,
            budget_inr=request.budget_inr,
            price_inr=request.price_inr,
            use_case=request.use_case,
            common_praise=common_praise,
            common_complaints=common_complaints,
        )

        caveat_parts = [
            f"Ye verdict sirf {analyzed} captured review(s) par hai, "
            "page ke saare reviews par nahi.",
            summary_note,
            "Customer claims independently verify nahi hue hain.",
        ]
        if prep["truncated"]:
            caveat_parts.append(
                f"Seema lagi: {prep['received']} review aaye the, "
                f"sirf pehle {prep['limit']} unique reviews analyze hue."
            )
        if prep["duplicates_removed"]:
            caveat_parts.append(
                f"{prep['duplicates_removed']} duplicate review hataye gaye."
            )
        if prep["unusable_removed"]:
            caveat_parts.append(
                f"{prep['unusable_removed']} khaali review hataye gaye."
            )
        if request.displayed_total_reviews is not None:
            caveat_parts.append(
                f"Page par kul {request.displayed_total_reviews} reviews "
                "dikhe the (frontend capture); sample uska chhota hissa hai."
            )

        # Usage counter commit: summary path pehle hi commit kar chuka ho
        # sakta hai, ye doosra commit sirf bacha hua counter pakka karta hai.
        db.commit()

        return ReviewVerdictResponse(
            listing_id=listing_id,
            suggestion=suggestion,  # type: ignore[arg-type]
            suggestion_label=_SUGGESTION_LABELS[suggestion],
            reasons=reasons,
            reviews_received=prep["received"],
            reviews_analyzed=analyzed,
            duplicates_removed=prep["duplicates_removed"],
            unusable_removed=prep["unusable_removed"],
            truncated=prep["truncated"],
            analysis_limit=prep["limit"],
            average_rating_in_sample=average,
            rating_distribution=distribution,
            positive_share=positive_share,
            negative_share=negative_share,
            pros=pros,
            cons=cons,
            common_praise=common_praise,
            common_complaints=common_complaints,
            summary_available=summary_available,
            summary_kind=summary_kind,
            dropped_claims=dropped,
            budget_note=budget_note,
            use_case_note=use_case_note,
            caveat=" ".join(caveat_parts),
            created_at=datetime.now(timezone.utc),
        )
