"""Tool-flow schemas: search offers state, frontend pending-action
commands/reports, aur review verdict.

Imaandaari ke niyam schema me bhi bandhe hain: offer ki keemat/rating
sirf tab jab source ne asal me di ho (None = pata nahi, invent nahi),
verdict hamesha kitne reviews analyze hue aur seema lagi ya nahi, ye
saaf batata hai."""

import decimal
import uuid
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import Field, field_validator

from app.schemas.common import BaseSchema
from app.schemas.review import ReviewClaimEvidence, ReviewItemInput

OfferSource = Literal["frontend_search", "own_snapshot", "own_observation"]


class OfferInput(BaseSchema):
    """Ek search-result offer jo frontend ne asal page se capture kiya,
    ya backend ne user ke apne snapshot se banaya. URL sirf https public
    link hoga (service validate karti hai, query/fragment hat jata hai)."""

    title: str = Field(..., min_length=1, max_length=500)
    retailer: Optional[str] = Field(None, max_length=100)
    url: Optional[str] = Field(None, max_length=2000)
    price_inr: Optional[decimal.Decimal] = Field(
        None, max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False
    )
    rating: Optional[decimal.Decimal] = Field(
        None, ge=0, le=5, allow_inf_nan=False
    )
    rating_count: Optional[int] = Field(None, ge=0, le=100000000)
    in_stock: Optional[bool] = None
    listing_id: Optional[uuid.UUID] = None
    source: OfferSource = "frontend_search"


class ToolContextPut(BaseSchema):
    """Frontend search state workflow me rakho: query/budget/use-case aur
    asal capture kiye offers. Backend inhi par market_search/
    compare_offers chalata hai; khaali offers par step imaandaar fail."""

    query: Optional[str] = Field(None, max_length=500)
    budget_inr: Optional[decimal.Decimal] = Field(
        None, max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False
    )
    use_case: Optional[str] = Field(None, max_length=500)
    offers: Optional[List[OfferInput]] = Field(None, max_length=100)
    selected_offer_index: Optional[int] = Field(None, ge=0, le=99)
    # Frontend ke asal capture kiye product reviews. Diya jaye to purana
    # captured-review sample poora badal jata hai; na diya jaye to purana
    # sample waise hi rehta hai. Backend dedupe + seema lagata hai.
    reviews: Optional[List[ReviewItemInput]] = Field(None, max_length=100)
    # Doctor search ke liye sirf ilaaka/visheshagyata shabd; asal doctor
    # data backend ke paas nahi hai, isliye handler command banata hai.
    doctor_query: Optional[str] = Field(None, max_length=500)
    doctor_area: Optional[str] = Field(None, max_length=200)
    # Dangerous integration steps ke target: send_email step is draft
    # ko, book_appointment step is request ko chalata hai — sirf
    # workflow confirmation gate ke baad, owner-scoped jaanch ke saath.
    email_draft_id: Optional[uuid.UUID] = None
    appointment_request_id: Optional[uuid.UUID] = None


class ToolContextRead(BaseSchema):
    workflow_id: uuid.UUID
    query: Optional[str] = None
    budget_inr: Optional[decimal.Decimal] = None
    use_case: Optional[str] = None
    offers: List[OfferInput] = Field(default_factory=list)
    selected_offer_index: Optional[int] = None
    selected_offer: Optional[OfferInput] = None
    captured_reviews_count: int = 0
    comparison: Optional[dict] = None
    verdict: Optional[dict] = None
    doctor_search: Optional[dict] = None
    email_draft_id: Optional[uuid.UUID] = None
    appointment_request_id: Optional[uuid.UUID] = None
    updated_at: Optional[datetime] = None


class PendingActionRead(BaseSchema):
    """Frontend executor ke liye saaf command. status=pending matlab
    browser action abhi hua NAHI hai; frontend karke report kare tabhi
    reported hoga. Backend kabhi khud success nahi maanta."""

    id: uuid.UUID
    workflow_id: uuid.UUID
    step_id: str
    tool: Literal[
        "open_offer", "scroll_to_reviews", "capture_reviews", "doctor_search"
    ]
    status: Literal["pending", "reported", "failed", "expired", "cancelled"]
    command: dict = Field(default_factory=dict)
    result: Optional[dict] = None
    detail: Optional[str] = None
    expires_at: datetime
    reported_at: Optional[datetime] = None
    created_at: datetime


class DoctorResultInput(BaseSchema):
    """Frontend/maps se capture hua doctor result. Backend ise verify
    nahi karta; source hamesha frontend_capture likha jata hai."""

    name: str = Field(..., min_length=1, max_length=200)
    specialty: Optional[str] = Field(None, max_length=200)
    area: Optional[str] = Field(None, max_length=200)
    rating: Optional[decimal.Decimal] = Field(
        None, ge=0, le=5, allow_inf_nan=False
    )
    rating_count: Optional[int] = Field(None, ge=0, le=100000000)
    # Page par jaisa dikha waisa hi ("1.2 km", "850 m"); backend isse
    # doori ka hisaab/invent nahi karta.
    distance_text: Optional[str] = Field(None, max_length=50)
    source_url: Optional[str] = Field(None, max_length=2000)


class PendingActionReport(BaseSchema):
    """Frontend ka asal result. success=false imaandaar fail hai;
    capture_reviews ke success par reviews zaroor aane chahiye."""

    success: bool
    detail: Optional[str] = Field(None, max_length=500)
    # open_offer: asal khula URL (https validate hoga).
    opened_url: Optional[str] = Field(None, max_length=2000)
    # scroll_to_reviews: reviews section asal me dikha ya nahi.
    reviews_visible: Optional[bool] = None
    # capture_reviews: page se uthaye reviews (bounded, dedupe hoga).
    reviews: Optional[List[ReviewItemInput]] = Field(None, max_length=100)
    displayed_total_reviews: Optional[int] = Field(None, ge=0, le=100000000)
    displayed_average_rating: Optional[decimal.Decimal] = Field(
        None, ge=0, le=5, allow_inf_nan=False
    )
    # doctor_search: frontend ke capture kiye results (bounded).
    doctors: Optional[List[DoctorResultInput]] = Field(None, max_length=20)

    @field_validator("detail")
    @classmethod
    def _detail_strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class ReviewVerdictRequest(BaseSchema):
    """Captured reviews par verdict. budget/use_case mile to wajah me
    jodta hai; na mile to budget wala daava bilkul nahi banta."""

    reviews: List[ReviewItemInput] = Field(..., min_length=1, max_length=100)
    budget_inr: Optional[decimal.Decimal] = Field(
        None, max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False
    )
    price_inr: Optional[decimal.Decimal] = Field(
        None, max_digits=12, decimal_places=2, gt=0, allow_inf_nan=False
    )
    use_case: Optional[str] = Field(None, max_length=500)
    displayed_total_reviews: Optional[int] = Field(None, ge=0, le=100000000)
    displayed_average_rating: Optional[decimal.Decimal] = Field(
        None, ge=0, le=5, allow_inf_nan=False
    )


class RatingDistribution(BaseSchema):
    star_1: int = 0
    star_2: int = 0
    star_3: int = 0
    star_4: int = 0
    star_5: int = 0


class ReviewVerdictResponse(BaseSchema):
    """Suggestion sirf captured reviews ke saboot par. summary_available
    False ho to pros/cons deterministic lexical themes hain (AI ka
    daava nahi) aur caveat wajah saaf kehta hai."""

    listing_id: Optional[uuid.UUID] = None
    suggestion: Literal["lena_chahiye", "nahi", "soch_kar"]
    suggestion_label: str
    reasons: List[str] = Field(default_factory=list)
    # Kitne reviews aaye / asal me analyze hue / duplicate hate / seema.
    reviews_received: int
    reviews_analyzed: int
    duplicates_removed: int = 0
    unusable_removed: int = 0
    truncated: bool = False
    analysis_limit: int
    average_rating_in_sample: decimal.Decimal
    rating_distribution: RatingDistribution
    positive_share: float
    negative_share: float
    pros: List[ReviewClaimEvidence] = Field(default_factory=list)
    cons: List[ReviewClaimEvidence] = Field(default_factory=list)
    common_praise: List[str] = Field(default_factory=list)
    common_complaints: List[str] = Field(default_factory=list)
    summary_available: bool = False
    summary_kind: str = "lexical_themes"
    dropped_claims: int = 0
    budget_note: Optional[str] = None
    use_case_note: Optional[str] = None
    caveat: str
    created_at: datetime
