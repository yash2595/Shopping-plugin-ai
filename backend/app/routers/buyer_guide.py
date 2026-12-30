"""Buyer guide API: need + page saboot wale offers do, top picks lo.

Asli hisaab ``shopping_ai.buyer_guide.build_buyer_guide`` karta hai
(ai/ hissa); yahan auth, contract aur page-text injection
screening ki wiring hai. Offer ka title/note page se aata hai —
chhupa nirdesh mile to woh offer guide me nahi jayega, aur
``screened_out`` me uski sankhya imaandaari se dikhegi.
"""

from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import get_current_user
from app.models.user import User
from app.schemas.buyer_guide import BuyerGuideRequest, BuyerGuideResponse
from app.services.page_screening import is_suspicious_page_text

router = APIRouter(prefix="/v1/buyer-guide", tags=["buyer-guide"])


@router.post("", response_model=BuyerGuideResponse)
def create_buyer_guide(
    payload: BuyerGuideRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        from shopping_ai.buyer_guide import build_buyer_guide
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "buyer_guide_unavailable",
                "message": "Buyer guide abhi uplabdh nahi hai.",
            },
        ) from None
    offers = []
    screened_out = 0
    for offer in payload.offers:
        page_text = " ".join(
            part
            for part in (offer.title, offer.trust_note, offer.price_note)
            if part
        )
        if is_suspicious_page_text(page_text):
            screened_out += 1
            continue
        offers.append(offer.model_dump())
    guide = build_buyer_guide(
        payload.need.model_dump(),
        offers,
        payload.feedback.model_dump(),
    )
    return {**guide, "screened_out": screened_out}
