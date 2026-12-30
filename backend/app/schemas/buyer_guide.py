"""Buyer guide API contract (frontend isi par banega).

POST /v1/buyer-guide (auth zaroori)
Request:
  {
    "need": {"category": "headphones", "budget_max": 5000,
             "use_case": "roz ka istemal"},
    "offers": [{"title": "...", "price": 4499, "rating": 4.3,
                "source_url": "https://...",
                "trust_note": "...", "price_note": "..."}],
    "feedback": {"not_interested": ["..."],
                 "more_like_this": ["..."]}
  }
Response: questions, top_picks (max 3), all_options, tradeoffs,
honest_note, checkout, screened_out (injection shak par hataye
gaye offer ki sankhya). Keemat/rating invent kabhi nahi hoti —
bina keemat wala offer pick nahi banta.
"""

from typing import List, Optional

from pydantic import Field, field_validator

from app.schemas.common import BaseSchema


class BuyerGuideNeed(BaseSchema):
    category: Optional[str] = Field(default=None, max_length=120)
    budget_max: Optional[float] = Field(default=None, gt=0, le=1e12)
    use_case: Optional[str] = Field(default=None, max_length=200)


class BuyerGuideOffer(BaseSchema):
    title: str = Field(min_length=1, max_length=300)
    # Keemat number ya numeric string ("4,499") dono chalegi;
    # asal jaanch build_buyer_guide karta hai, invent kabhi nahi.
    price: float | str
    rating: Optional[float | str] = None
    source_url: Optional[str] = Field(default=None, max_length=2000)
    trust_note: Optional[str] = Field(default=None, max_length=500)
    price_note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("source_url")
    @classmethod
    def _http_only(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        # javascript:/data: jaisi link frontend me kabhi nahi jayegi.
        if not cleaned.lower().startswith(("http://", "https://")):
            return None
        return cleaned


class BuyerGuideFeedback(BaseSchema):
    not_interested: List[str] = Field(default_factory=list, max_length=50)
    more_like_this: List[str] = Field(default_factory=list, max_length=50)


class BuyerGuideRequest(BaseSchema):
    need: BuyerGuideNeed = Field(default_factory=BuyerGuideNeed)
    offers: List[BuyerGuideOffer] = Field(
        default_factory=list, max_length=50
    )
    feedback: BuyerGuideFeedback = Field(
        default_factory=BuyerGuideFeedback
    )


class BuyerGuidePick(BaseSchema):
    title: str
    price: float
    rating: Optional[float] = None
    source_url: Optional[str] = None
    reasons: List[str] = Field(default_factory=list)


class BuyerGuideResponse(BaseSchema):
    questions: List[str]
    top_picks: List[BuyerGuidePick]
    all_options: List[BuyerGuidePick]
    tradeoffs: str
    honest_note: str
    checkout: str
    screened_out: int = 0
