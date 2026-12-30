"""Review summary: deterministic sample stats, plus a grounded AI summary
when a real model provider is configured.

Honesty rules (Hissa C):
- The mock/fake provider is NEVER presented as customer consensus. With a
  mock provider (or AI_PROVIDER=mock) the response stays the old
  deterministic sample_stats with summary_available=False.
- With a real provider, every pros/cons/theme claim the model returns is
  validated against the submitted reviews: a claim is kept only if at
  least one review lexically supports it (shared content words, rating
  polarity not strongly opposite). Kept claims carry evidence (review
  refs + short quotes on the fresh response). Unsupported claims are
  dropped and counted in dropped_claims.
- If no claim survives, the data is too thin, the provider fails, or the
  daily AI limit is exhausted, the response falls back to sample_stats
  with summary_available=False and a caveat saying why. No invented
  consensus, ever.
- Raw review text is never stored: the DB row keeps claims, review refs
  and support counts, but not quotes.
"""

import decimal
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.ai.contracts import (
    AIProvider,
    ReviewItemContract,
    ReviewSummaryRequest,
)
from app.ai.mock import MockProvider
from app.config import get_settings
from app.models.user import User
from app.repositories.review_repo import ReviewRepository
from app.repositories.snapshot_repo import SnapshotRepository
from app.repositories.usage_repo import UsageRepository
from app.schemas.review import (
    ReviewClaimEvidence,
    ReviewItemInput,
    ReviewSummaryPostRequest,
    ReviewSummaryResponse,
)
from app.services.text_safety import mask_pii

settings = get_settings()

# A grounded summary needs some substance: at least this many usable
# reviews carrying at least _MIN_WORDS_PER_REVIEW content words each.
_MIN_SUBSTANTIVE_REVIEWS = 3
_MIN_WORDS_PER_REVIEW = 3
_MAX_QUOTE_CHARS = 200
_MAX_EVIDENCE_REFS = 5

_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "be",
    "been", "it", "its", "this", "that", "these", "those", "i", "we", "you",
    "they", "he", "she", "my", "our", "your", "their", "me", "us", "them",
    "of", "to", "in", "on", "for", "with", "at", "by", "from", "as", "so",
    "very", "really", "quite", "just", "also", "than", "then", "there",
    "have", "has", "had", "do", "does", "did", "will", "would", "can",
    "could", "should", "all", "any", "some", "more", "most", "much",
    "many", "one", "two", "get", "got", "use", "used", "using", "product",
    "item", "one", "day", "days",
    # Hinglish filler
    "hai", "hain", "tha", "thi", "ka", "ki", "ke", "ko", "mein", "se",
    "aur", "bhi", "bahut", "accha", "acha",
}


def strip_html_and_control_chars(text: str) -> str:
    # Strip HTML tags
    cleaned = re.sub(r"<[^>]+>", "", text)
    # Strip non-printable/control characters
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", cleaned)
    return cleaned.strip()


def _stem(word: str) -> str:
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def content_words(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {_stem(w) for w in words if len(w) >= 3 and w not in _STOPWORDS}


def _review_words(review: ReviewItemInput) -> set:
    return content_words(f"{review.title or ''} {review.text}")


_NEGATION_WORDS = {"not", "no", "never", "n't", "nahi", "nahin", "nhi", "bina"}
_MAX_CLAIM_CHARS = 200


def _numbers_in(text: str) -> set:
    return {float(m) for m in re.findall(r"\d+(?:\.\d+)?", text)}


def _negated_before_shared(claim_words: set, review: ReviewItemInput) -> bool:
    """True jab review me shared shabd se thik pehle naa wala shabd ho
    ("battery is not good" pro claim "good battery" ko support nahi
    karta, chahe shabd mil jayein)."""
    tokens = re.findall(r"[a-z']+", f"{review.title or ''} {review.text}".lower())
    stemmed = [_stem(t) for t in tokens]
    intensifiers = {"very", "really", "so", "that", "bahut"}
    for idx, token in enumerate(tokens):
        if token not in _NEGATION_WORDS and not token.endswith("n't"):
            continue
        # Sirf chipka hua naa ("not good", "not very good",
        # "no heating issue"); door ka "not" ("battery not charging,
        # drains fast" me con claim) support nahi rokta.
        following = stemmed[idx + 1 : idx + 3]
        if following and following[0] in claim_words:
            return True
        if (
            len(following) == 2
            and tokens[idx + 1] in intensifiers
            and following[1] in claim_words
        ):
            return True
    return False


def _supports(
    claim_words: set, review: ReviewItemInput, kind: str, claim_text: str = ""
) -> bool:
    """True when this review lexically supports the claim.

    Needs at least 2 shared content words (1 for a one-word claim) and at
    least 40% of the claim's content words present. Rating polarity must
    not be strongly opposite: a pro claim is not supported by a 1-2 star
    review, a con claim is not supported by a 5 star review. Numbers in
    the claim must literally appear in the review ("battery lasts 48
    hours" is not supported by "battery lasts all day"), and a negated
    mention ("not good") does not support the claim.
    """
    if not claim_words:
        return False
    if kind == "pro" and review.rating <= 2:
        return False
    if kind == "con" and review.rating >= 5:
        return False
    claim_numbers = _numbers_in(claim_text)
    if claim_numbers and not claim_numbers.issubset(
        _numbers_in(f"{review.title or ''} {review.text}")
    ):
        return False
    shared = claim_words & _review_words(review)
    needed = 1 if len(claim_words) == 1 else 2
    if not (len(shared) >= needed and len(shared) / len(claim_words) >= 0.4):
        return False
    if kind in ("pro", "con") and _negated_before_shared(claim_words, review):
        return False
    return True


def ground_claims(
    claims: Sequence[str], kind: str, reviews: Sequence[ReviewItemInput]
) -> Tuple[List[ReviewClaimEvidence], int]:
    """Split model claims into (evidence-backed kept claims, dropped count)."""
    kept: List[ReviewClaimEvidence] = []
    dropped = 0
    seen = set()
    for raw_claim in claims or []:
        if not isinstance(raw_claim, str):
            dropped += 1
            continue
        # Model ke claim me HTML/control/PII plain nahi jayega.
        claim = strip_html_and_control_chars(raw_claim)
        if not claim or len(claim) > _MAX_CLAIM_CHARS or claim.lower() in seen:
            dropped += 1
            continue
        seen.add(claim.lower())
        claim_words = content_words(claim)
        refs: List[str] = []
        quotes: List[str] = []
        seen_review_texts = set()
        for idx, review in enumerate(reviews, start=1):
            # Ek hi review do baar chipka ho to support ek hi gina jayega.
            fingerprint = " ".join(review.text.casefold().split())
            if fingerprint in seen_review_texts:
                continue
            if _supports(claim_words, review, kind, claim_text=claim):
                seen_review_texts.add(fingerprint)
                refs.append(f"review_{idx}")
                if len(quotes) < _MAX_EVIDENCE_REFS:
                    quotes.append(mask_pii(review.text[:_MAX_QUOTE_CHARS])[0])
        if not refs:
            dropped += 1
            continue
        kept.append(
            ReviewClaimEvidence(
                claim=mask_pii(claim)[0],
                kind=kind,  # type: ignore[arg-type]
                review_refs=refs[:_MAX_EVIDENCE_REFS],
                support_count=len(refs),
                quotes=quotes,
            )
        )
    return kept, dropped


def _overall_numbers_ok(overall: str, sample_size: int, avg_rating: decimal.Decimal) -> bool:
    """Reject model overall prose carrying numbers we cannot verify
    (invented percentages/counts). Allowed: sample size, the sample
    average, and plain ratings 1-5."""
    allowed = {float(sample_size), float(avg_rating), 1.0, 2.0, 3.0, 4.0, 5.0}
    for match in re.findall(r"\d+(?:\.\d+)?", overall):
        if float(match) not in allowed:
            return False
    if "%" in overall or re.search(r"\bpercent(?:age)?\b", overall, re.I):
        return False
    return True


def is_mock_provider(provider: Any) -> bool:
    if isinstance(provider, MockProvider):
        return True
    if getattr(provider, "is_mock", False):
        return True
    return "mock" in type(provider).__name__.lower() or "fake" in type(provider).__name__.lower()


def _hash_for(tag: str, user_id: uuid.UUID, reviews: Sequence[ReviewItemInput]) -> str:
    sorted_elements = sorted([(r.rating, r.text, r.title or "") for r in reviews])
    canonical_str = json.dumps([tag, str(user_id), sorted_elements], sort_keys=True)
    return hashlib.sha256(canonical_str.encode("utf-8")).hexdigest()


class ReviewService:
    def __init__(
        self,
        review_repo: Optional[ReviewRepository] = None,
        snapshot_repo: Optional[SnapshotRepository] = None,
        usage_repo: Optional[UsageRepository] = None,
    ):
        self.review_repo = review_repo or ReviewRepository()
        self.snapshot_repo = snapshot_repo or SnapshotRepository()
        self.usage_repo = usage_repo or UsageRepository()

    # -- response builders -------------------------------------------------
    def _stats_response(
        self,
        listing_id: uuid.UUID,
        sample_size: int,
        avg_rating: decimal.Decimal,
        created_at: datetime,
        cached: bool,
        reason: str,
        dropped_claims: int = 0,
    ) -> ReviewSummaryResponse:
        return ReviewSummaryResponse(
            listing_id=listing_id,
            overall=f"Captured review sample: {sample_size} reviews; average rating {avg_rating}/5. "
            "No AI pros/cons/themes summary was generated.",
            pros=[],
            cons=[],
            themes=[],
            caveat=f"Based on {sample_size} reviews shown on the page, not all reviews. "
            f"{reason} Customer claims are not independently verified.",
            sample_size=sample_size,
            average_rating_in_sample=avg_rating,
            cached=cached,
            kind="sample_stats",
            summary_available=False,
            evidence=[],
            dropped_claims=dropped_claims,
            created_at=created_at,
        )

    def _stored_response(
        self, listing_id: uuid.UUID, row: Any, cached: bool
    ) -> ReviewSummaryResponse:
        sum_data: Dict[str, Any] = row.summary
        evidence = [
            ReviewClaimEvidence(
                claim=e.get("claim", ""),
                kind=e.get("kind", "theme"),
                review_refs=e.get("review_refs", []),
                support_count=e.get("support_count", 0),
                quotes=[],  # raw review text is never stored
            )
            for e in sum_data.get("evidence", [])
        ]
        return ReviewSummaryResponse(
            listing_id=listing_id,
            overall=sum_data.get("overall", ""),
            pros=sum_data.get("pros", []),
            cons=sum_data.get("cons", []),
            themes=sum_data.get("themes", []),
            caveat=sum_data.get(
                "caveat",
                f"Based on {row.sample_size} reviews shown on the page, not all reviews.",
            ),
            sample_size=row.sample_size,
            average_rating_in_sample=row.average_rating_in_sample,
            cached=cached,
            kind=sum_data.get("kind", "sample_stats"),
            summary_available=sum_data.get("kind") == "ai_grounded",
            evidence=evidence,
            dropped_claims=sum_data.get("dropped_claims", 0),
            created_at=row.created_at,
        )

    # -- main entry --------------------------------------------------------
    def generate_review_summary(
        self,
        db: Session,
        listing_id: uuid.UUID,
        user: User,
        data: ReviewSummaryPostRequest,
        ai_provider: AIProvider,
    ) -> ReviewSummaryResponse:
        now = datetime.now(timezone.utc)

        listing = self.snapshot_repo.get_listing_by_id(db, listing_id)
        if not listing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "not_found", "message": "Listing not found"},
            )

        has_seen = self.snapshot_repo.has_user_snapshot_for_listing(
            db, user_id=user.id, listing_id=listing_id
        )
        if not has_seen:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "LISTING_NOT_SEEN",
                    "message": "User has not captured a snapshot for this listing",
                },
            )

        if len(data.reviews) > settings.MAX_REVIEWS_PER_SUMMARY:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "REVIEWS_TOO_LARGE",
                    "message": f"Maximum {settings.MAX_REVIEWS_PER_SUMMARY} reviews allowed per request",
                },
            )

        total_chars = sum(len(r.text) for r in data.reviews)
        if total_chars > settings.MAX_TOTAL_REVIEWS_CHARS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "REVIEWS_TOO_LARGE",
                    "message": f"Total review length exceeds {settings.MAX_TOTAL_REVIEWS_CHARS} characters",
                },
            )

        usable_reviews: List[ReviewItemInput] = []
        for r in data.reviews:
            if len(r.text) > settings.MAX_REVIEW_LENGTH_CHARS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={
                        "code": "REVIEWS_TOO_LARGE",
                        "message": f"Individual review exceeds {settings.MAX_REVIEW_LENGTH_CHARS} characters",
                    },
                )
            cleaned_text = strip_html_and_control_chars(r.text)
            cleaned_title = strip_html_and_control_chars(r.title) if r.title else None
            if cleaned_text:
                usable_reviews.append(
                    ReviewItemInput(
                        rating=r.rating,
                        title=cleaned_title,
                        text=cleaned_text,
                        reviewed_at=r.reviewed_at,
                    )
                )

        if len(usable_reviews) < settings.MIN_USABLE_REVIEWS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "NOT_ENOUGH_REVIEWS",
                    "message": f"At least {settings.MIN_USABLE_REVIEWS} usable reviews required to generate summary",
                },
            )

        sample_size = len(usable_reviews)
        avg_rating = (
            decimal.Decimal(sum(r.rating for r in usable_reviews)) / sample_size
        ).quantize(decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP)

        # Decide honestly whether a real model summary is even possible.
        # Mock/fake provider output is never shown as consensus.
        substantive = sum(
            1 for r in usable_reviews if len(_review_words(r)) >= _MIN_WORDS_PER_REVIEW
        )
        if settings.AI_PROVIDER.lower() == "mock" or is_mock_provider(ai_provider):
            ai_blocked_reason: Optional[str] = (
                "Pros, cons and themes are not available from this endpoint "
                "because no real AI provider is configured (mock mode)."
            )
        elif substantive < _MIN_SUBSTANTIVE_REVIEWS:
            ai_blocked_reason = (
                "Pros, cons and themes are not available because the captured "
                "reviews do not contain enough detail to ground a summary."
            )
        else:
            ai_blocked_reason = None

        stats_hash = _hash_for("sample-stats-v1", user.id, usable_reviews)
        grounded_hash = _hash_for("ai-grounded-v2", user.id, usable_reviews)
        want_grounded = ai_blocked_reason is None
        reviews_hash = grounded_hash if want_grounded else stats_hash
        want_version = 2 if want_grounded else 1

        cache_cutoff = now - timedelta(days=settings.REVIEW_SUMMARY_CACHE_DAYS)
        cached_summary = self.review_repo.get_fresh_summary_by_hash(
            db,
            listing_id=listing_id,
            reviews_hash=reviews_hash,
            since=cache_cutoff,
        )
        if cached_summary and cached_summary.summary.get("grounding_version") == want_version:
            return self._stored_response(listing_id, cached_summary, cached=True)

        if not want_grounded:
            return self._store_stats(
                db, listing_id, user, stats_hash, sample_size, avg_rating,
                reason=ai_blocked_reason or "",
            )

        # Real model call, counted against the shared daily AI limit.
        try:
            ai_count = self.usage_repo.increment_and_get_count(
                db, user_id=user.id, day=now.date(), key="ai_daily"
            )
        except HTTPException:
            db.rollback()
            return self._store_stats(
                db, listing_id, user, stats_hash, sample_size, avg_rating,
                reason="AI summary is unavailable today (daily AI limit reached); "
                "showing sample statistics only.",
            )
        if ai_count > settings.MAX_AI_CALLS_PER_USER_PER_DAY:
            db.rollback()
            return self._store_stats(
                db, listing_id, user, stats_hash, sample_size, avg_rating,
                reason="AI summary is unavailable today (your daily AI limit is "
                "reached); showing sample statistics only.",
            )

        try:
            model_summary = ai_provider.summarize_reviews(
                ReviewSummaryRequest(
                    listing_title=listing.title,
                    reviews=[
                        ReviewItemContract(
                            rating=r.rating, title=r.title, text=r.text[:1000]
                        )
                        for r in usable_reviews
                    ],
                )
            )
        except Exception:
            db.rollback()
            return self._store_stats(
                db, listing_id, user, stats_hash, sample_size, avg_rating,
                reason="AI summary could not be generated (provider unavailable); "
                "showing sample statistics only.",
            )

        pros_ev, dropped_pros = ground_claims(model_summary.pros, "pro", usable_reviews)
        cons_ev, dropped_cons = ground_claims(model_summary.cons, "con", usable_reviews)
        themes_ev, dropped_themes = ground_claims(model_summary.themes, "theme", usable_reviews)
        evidence = pros_ev + cons_ev + themes_ev
        dropped = dropped_pros + dropped_cons + dropped_themes

        if not evidence:
            db.rollback()
            return self._store_stats(
                db, listing_id, user, stats_hash, sample_size, avg_rating,
                reason="AI summary is not available because none of the generated "
                "claims could be verified against the captured reviews.",
                dropped_claims=dropped,
            )

        overall = mask_pii(
            strip_html_and_control_chars(model_summary.overall or "")
        )[0]
        if not overall or not _overall_numbers_ok(overall, sample_size, avg_rating):
            overall = (
                f"Based on {sample_size} captured reviews (average {avg_rating}/5), "
                f"{len(pros_ev)} supported pros, {len(cons_ev)} supported cons and "
                f"{len(themes_ev)} themes were verified against review evidence."
            )
        caveat = (
            f"Based on {sample_size} reviews shown on the page, not all reviews. "
            f"Every pro/con/theme below is backed by at least one captured review; "
            f"{dropped} unverified claim(s) were dropped. "
            "Customer claims are not independently verified."
        )

        stored = self.review_repo.create_summary(
            db,
            listing_id=listing_id,
            reviews_hash=grounded_hash,
            sample_size=sample_size,
            average_rating_in_sample=avg_rating,
            summary={
                "overall": overall,
                "pros": [e.claim for e in pros_ev],
                "cons": [e.claim for e in cons_ev],
                "themes": [e.claim for e in themes_ev],
                "caveat": caveat,
                "kind": "ai_grounded",
                "grounding_version": 2,
                "owner_id": str(user.id),
                "provider": settings.AI_PROVIDER.lower(),
                "dropped_claims": dropped,
                # Claims + refs only; quotes/raw review text never stored.
                "evidence": [
                    {
                        "claim": e.claim,
                        "kind": e.kind,
                        "review_refs": e.review_refs,
                        "support_count": e.support_count,
                    }
                    for e in evidence
                ],
            },
        )
        db.commit()
        db.refresh(stored)

        return ReviewSummaryResponse(
            listing_id=listing_id,
            overall=overall,
            pros=[e.claim for e in pros_ev],
            cons=[e.claim for e in cons_ev],
            themes=[e.claim for e in themes_ev],
            caveat=caveat,
            sample_size=sample_size,
            average_rating_in_sample=avg_rating,
            cached=False,
            kind="ai_grounded",
            summary_available=True,
            evidence=evidence,
            dropped_claims=dropped,
            created_at=stored.created_at,
        )

    def _store_stats(
        self,
        db: Session,
        listing_id: uuid.UUID,
        user: User,
        stats_hash: str,
        sample_size: int,
        avg_rating: decimal.Decimal,
        reason: str,
        dropped_claims: int = 0,
    ) -> ReviewSummaryResponse:
        # Reuse a fresh stats row instead of rewriting it on every fallback.
        cache_cutoff = datetime.now(timezone.utc) - timedelta(
            days=settings.REVIEW_SUMMARY_CACHE_DAYS
        )
        existing = self.review_repo.get_fresh_summary_by_hash(
            db, listing_id=listing_id, reviews_hash=stats_hash, since=cache_cutoff
        )
        if existing and existing.summary.get("grounding_version") == 1:
            resp = self._stored_response(listing_id, existing, cached=True)
            resp.dropped_claims = dropped_claims
            return resp

        stats = self._stats_response(
            listing_id, sample_size, avg_rating, datetime.now(timezone.utc),
            cached=False, reason=reason, dropped_claims=dropped_claims,
        )
        stored = self.review_repo.create_summary(
            db,
            listing_id=listing_id,
            reviews_hash=stats_hash,
            sample_size=sample_size,
            average_rating_in_sample=avg_rating,
            summary={
                "overall": stats.overall,
                "pros": [],
                "cons": [],
                "themes": [],
                "caveat": stats.caveat,
                "kind": "sample_stats",
                "grounding_version": 1,
                "owner_id": str(user.id),
                "dropped_claims": dropped_claims,
                "evidence": [],
            },
        )
        db.commit()
        db.refresh(stored)
        stats.created_at = stored.created_at
        return stats

    def get_latest_review_summary(
        self,
        db: Session,
        listing_id: uuid.UUID,
        user: User,
    ) -> ReviewSummaryResponse:
        listing = self.snapshot_repo.get_listing_by_id(db, listing_id)
        if not listing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "not_found", "message": "Listing not found"},
            )

        if not self.snapshot_repo.has_user_snapshot_for_listing(
            db, user_id=user.id, listing_id=listing_id
        ):
            raise HTTPException(status_code=404, detail="Listing not found")

        latest = self.review_repo.get_latest_summary_for_listing(db, listing_id, user.id)
        if not latest or latest.summary.get("grounding_version") not in (1, 2):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "NO_SUMMARY",
                    "message": "No review summary available for this listing",
                },
            )

        return self._stored_response(listing_id, latest, cached=True)
