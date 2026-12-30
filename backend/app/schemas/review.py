import decimal
import uuid
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import Field

from app.schemas.common import BaseSchema


class ReviewItemInput(BaseSchema):
    rating: int = Field(..., strict=True, ge=1, le=5)
    title: Optional[str] = Field(None, max_length=500)
    text: str = Field(..., max_length=5000)
    reviewed_at: Optional[datetime] = None


class ReviewSummaryPostRequest(BaseSchema):
    reviews: List[ReviewItemInput] = Field(..., max_length=100)
    displayed_total_reviews: Optional[int] = Field(None, ge=0, le=100000000)
    displayed_average_rating: Optional[decimal.Decimal] = Field(None, ge=0, le=5, allow_inf_nan=False)


class ReviewClaimEvidence(BaseSchema):
    """One kept pros/cons/theme claim and the reviews that support it.

    review_refs are positional ids of the submitted reviews ("review_1" is
    the first usable review in the request). quotes are short excerpts of
    those reviews; they are only present on the fresh POST response because
    raw review text is never stored, so a cached/GET response carries the
    refs and support_count with empty quotes.
    """

    claim: str
    kind: Literal["pro", "con", "theme"]
    review_refs: List[str] = Field(default_factory=list)
    support_count: int = 0
    quotes: List[str] = Field(default_factory=list)


class ReviewSummaryResponse(BaseSchema):
    listing_id: uuid.UUID
    overall: str
    pros: List[str] = Field(default_factory=list)
    cons: List[str] = Field(default_factory=list)
    themes: List[str] = Field(default_factory=list)
    caveat: str
    sample_size: int
    average_rating_in_sample: decimal.Decimal
    cached: bool = False
    # kind="sample_stats": deterministic counts/average only, no AI
    # pros/cons/themes summary (mock provider, AI unavailable, too little
    # grounded evidence, ...); summary_available is False and
    # pros/cons/themes are empty.
    # kind="ai_grounded": pros/cons/themes came from the configured model
    # provider and every kept claim passed evidence validation against the
    # submitted reviews (see `evidence`); claims without evidence were
    # dropped and counted in `dropped_claims`.
    kind: str = "sample_stats"
    summary_available: bool = False
    evidence: List[ReviewClaimEvidence] = Field(default_factory=list)
    dropped_claims: int = 0
    created_at: datetime
