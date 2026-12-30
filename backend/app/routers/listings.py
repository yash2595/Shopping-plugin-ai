import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.ai.contracts import AIProvider
from app.config import get_settings
from app.db import get_db
from app.deps import (
    get_ai_provider,
    get_current_user,
    get_observation_service,
    get_review_service,
    get_review_verdict_service,
    get_snapshot_service,
    get_usage_repo,
)
from app.models.user import User
from app.repositories.usage_repo import UsageRepository
from app.schemas.review import (
    ReviewSummaryPostRequest,
    ReviewSummaryResponse,
)
from app.schemas.snapshot import (
    ObservationCreate,
    ObservationResponse,
    PriceHistoryResponse,
)
from app.services.knowledge_service import (
    EmbeddingBackfillResult,
    KnowledgeAnswer,
    KnowledgeService,
)
from app.services.observation_service import ObservationService
from app.schemas.tool_flow import ReviewVerdictRequest, ReviewVerdictResponse
from app.services.review_service import ReviewService
from app.services.review_verdict_service import ReviewVerdictService
from app.services.snapshot_service import SnapshotService

router = APIRouter(prefix="/v1/listings", tags=["listings"])
settings = get_settings()


@router.post(
    "/{listing_id}/observations", response_model=ObservationResponse, status_code=status.HTTP_200_OK
)
def record_observation(
    listing_id: uuid.UUID,
    data: ObservationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    observation_service: ObservationService = Depends(get_observation_service),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
    usage_repo: UsageRepository = Depends(get_usage_repo),
):
    """
    Record a price observation for an existing listing.
    Requires caller to have captured at least one snapshot for this listing
    (otherwise 409 LISTING_NOT_SEEN).
    Enforces rate limits on hourly and daily observation counts (otherwise 429 RATE_LIMITED).
    Reuses 6h deduplication and >50% jump logic.
    Atomically triggers active qualifying alerts with trusted-observation rules.
    """
    # 1. Verify listing exists
    listing = snapshot_service.snapshot_repo.get_listing_by_id(db, listing_id)
    if not listing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found",
        )

    # 2. Check caller has captured a snapshot for this listing
    has_seen = snapshot_service.snapshot_repo.has_user_snapshot_for_listing(
        db, user_id=current_user.id, listing_id=listing_id
    )
    if not has_seen:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "LISTING_NOT_SEEN",
                "message": "User has not captured a snapshot for this listing",
            },
        )

    # 3. Usage counters & Rate limiting
    server_now = datetime.datetime.now(datetime.timezone.utc)
    if data.captured_at and data.captured_at > server_now + datetime.timedelta(
        minutes=settings.MAX_FUTURE_TIMESTAMP_MINUTES
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "INVALID_TIMESTAMP",
                "message": "captured_at timestamp cannot be more than 5 minutes in the future",
            },
        )

    day = server_now.date()
    hourly_key = f"obs:{listing_id}:{server_now.hour}"
    daily_key = "obs_daily"

    hourly_count = usage_repo.increment_and_get_count(
        db, user_id=current_user.id, day=day, key=hourly_key
    )
    daily_count = usage_repo.increment_and_get_count(
        db, user_id=current_user.id, day=day, key=daily_key
    )

    if (
        hourly_count > settings.MAX_OBSERVATIONS_PER_LISTING_PER_HOUR
        or daily_count > settings.MAX_OBSERVATIONS_PER_USER_PER_DAY
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMITED",
                "message": "Observation rate limit exceeded",
            },
        )

    # 4. Record observation and trigger alerts atomically
    recorded, obs_status, triggered = observation_service.record_observation_and_evaluate_alerts(
        db=db,
        listing_id=listing_id,
        price=data.price,
        in_stock=data.in_stock,
        captured_at=data.captured_at,
        source="observation",
        user_id=current_user.id,
    )
    db.commit()

    return ObservationResponse(
        recorded=recorded,
        status=obs_status,
        triggered_alerts=triggered,
    )


@router.get("/{id}/history", response_model=PriceHistoryResponse)
def get_price_history(
    id: uuid.UUID,
    days: int = Query(30, ge=1, le=365),
    resolution: str = Query("daily", pattern="^(raw|daily)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
):
    """
    Retrieve historical price observations and deal statistics for a listing.
    Accepted observations only. Returns insufficient_data when fewer than 3 points.
    Resolution can be 'daily' (lowest accepted price per day) or 'raw'.
    """
    history = snapshot_service.get_price_history(
        db, listing_id=id, days=days, resolution=resolution
    )
    if not history:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found",
        )
    return history


@router.post(
    "/{id}/review-summary", response_model=ReviewSummaryResponse, status_code=status.HTTP_200_OK
)
def create_review_summary(
    id: uuid.UUID,
    data: ReviewSummaryPostRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    review_service: ReviewService = Depends(get_review_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """
    Generate or retrieve a cached review summary for a listing.
    With a real AI provider configured, pros/cons/themes are model-generated
    but every kept claim is evidence-validated against the submitted reviews
    (kind="ai_grounded", summary_available=true, see `evidence`); unverified
    claims are dropped. With the mock provider, thin data, or provider
    failure, returns deterministic sample statistics only
    (kind="sample_stats", summary_available=false) — mock output is never
    presented as customer consensus.
    Requires user to have captured at least one snapshot for this listing.
    """
    return review_service.generate_review_summary(
        db=db,
        listing_id=id,
        user=current_user,
        data=data,
        ai_provider=ai_provider,
    )


@router.post(
    "/{id}/review-verdict", response_model=ReviewVerdictResponse, status_code=status.HTTP_200_OK
)
def create_review_verdict(
    id: uuid.UUID,
    data: ReviewVerdictRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
    verdict_service: ReviewVerdictService = Depends(get_review_verdict_service),
    ai_provider: AIProvider = Depends(get_ai_provider),
):
    """
    Captured reviews par analysis + verdict (lena_chahiye / nahi /
    soch_kar, wajah ke saath). Rating distribution, grounded pros/cons
    evidence ke saath (ai_grounded summary mile tabhi
    summary_available=true; warna deterministic lexical themes), aam
    tareef/shikayat, budget/use-case note. Duplicate hat-te hain, seema
    (MAX_REVIEWS_PER_SUMMARY) se zyada analyze nahi hote aur jawab me
    reviews_received/reviews_analyzed/truncated saaf dikhta hai.
    Invented rating/review kabhi nahi. Requires user to have captured
    at least one snapshot for this listing. Per-user daily cap hai.
    """
    listing = snapshot_service.snapshot_repo.get_listing_by_id(db, id)
    if not listing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Listing not found"},
        )
    if not snapshot_service.snapshot_repo.has_user_snapshot_for_listing(
        db, user_id=current_user.id, listing_id=id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "LISTING_NOT_SEEN",
                "message": "User has not captured a snapshot for this listing",
            },
        )
    return verdict_service.analyze(
        db,
        current_user,
        data,
        listing_id=id,
        ai_provider=ai_provider,
    )


@router.get(
    "/{id}/review-summary", response_model=ReviewSummaryResponse, status_code=status.HTTP_200_OK
)
def get_review_summary(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    review_service: ReviewService = Depends(get_review_service),
):
    """
    Retrieve latest stored review summary for a listing (sample statistics
    or evidence-grounded AI summary, per its `kind`).
    Returns 404 NO_SUMMARY if none exists.
    """
    return review_service.get_latest_review_summary(db=db, listing_id=id, user=current_user)


@router.get("/knowledge/search", response_model=KnowledgeAnswer)
def search_knowledge(
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(5, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Grounded search over the caller's own captured data only (snapshots,
    own price observations, own review summaries). Every hit carries its
    source; when nothing matches, found=false and the answer plainly says
    so instead of inventing outside knowledge. When a real embedding
    provider is configured, retrieval is semantic_hybrid: embeddings are
    stored in the database and searched there (pgvector HNSW/exact when
    the extension is present, labelled in-process cosine otherwise),
    blended with the lexical score. Without one — or if the provider
    fails — it is
    a labelled lexical_fallback: `retrieval_mode` and `fallback_reason`
    in the response always say which path actually ran.
    """
    return KnowledgeService().answer(db, user_id=current_user.id, query=q, limit=limit)


@router.post(
    "/knowledge/embeddings/backfill",
    response_model=EmbeddingBackfillResult,
)
def backfill_knowledge_embeddings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Fill stored embeddings for the caller's own captured documents.

    Only the caller's documents are embedded. Without a configured
    embedding provider the result says so plainly
    (status=no_embedding_provider) instead of faking semantic search.
    Unchanged documents reuse their stored vector (content hash).
    """
    return KnowledgeService().backfill_embeddings(
        db, user_id=current_user.id
    )
