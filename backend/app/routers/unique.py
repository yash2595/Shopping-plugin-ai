"""Unique round routes: review-trust, price-guardian, form saathi,
on-the-spot study. Sab authenticated, owner-scoped, bounded."""

import decimal
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_unique_service
from app.models.user import User
from app.schemas.unique import (
    CouponAnalysisRequest,
    CouponAnalysisResponse,
    FormAnswerRequest,
    FormConfirmFieldRequest,
    FormConfirmSubmitRequest,
    FormSessionCreateRequest,
    FormSessionResponse,
    GroceryPlanRequest,
    GroceryPlanResponse,
    PriceGuardianAlertRequest,
    PriceGuardianAlertResponse,
    PriceGuardianResponse,
    ReviewTrustRequest,
    ReviewTrustResponse,
    StudyFeedbackRequest,
    StudyFeedbackResponse,
    StudySessionCreateRequest,
    StudySessionResponse,
)
from app.services.unique_service import UniqueService

router = APIRouter(tags=["unique"])


@router.post(
    "/v1/unique/review-trust",
    response_model=ReviewTrustResponse,
    status_code=status.HTTP_200_OK,
)
def review_trust(
    data: ReviewTrustRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Captured reviews (max 100) par trust analysis. Sirf caller ke
    bheje reviews jate hain, dusre user ka data aata hi nahi; evidence
    PII-masked hai aur bina saboot ke bada ilzaam nahi lagta. Core
    module juda na ho to imaandaar 503, nakli score kabhi nahi."""
    return service.review_trust(db, current_user, data)


@router.post(
    "/v1/unique/coupon-analysis",
    response_model=CouponAnalysisResponse,
    status_code=status.HTTP_200_OK,
)
def coupon_analysis(
    data: CouponAnalysisRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Capture hue coupons (max 20) ka asal hisaab cart amount par:
    cap/min-order/expiry ke baad ki bachat, cashback alag, nakli/
    expired shak saboot ke saath (shak vs pakka sanket alag).
    Coupon lagana/kharidna/payment yahan kabhi nahi hota — apply
    sirf confirmation-gate prastaav hai. Core na ho to 503."""
    return service.coupon_analysis(db, current_user, data)


@router.get(
    "/v1/listings/{listing_id}/price-guardian",
    response_model=PriceGuardianResponse,
)
def price_guardian(
    listing_id: uuid.UUID,
    claimed_mrp: Optional[decimal.Decimal] = Query(
        default=None, gt=0, le=10000000, allow_inf_nan=False
    ),
    claimed_discount_percent: Optional[decimal.Decimal] = Query(
        default=None, ge=0, le=100, allow_inf_nan=False
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Asal accepted price history se guardian salah + nakli discount
    sanket. Listing na mile to 404; core na ho to 503."""
    return service.price_guardian(
        db,
        current_user,
        listing_id,
        claimed_mrp=claimed_mrp,
        claimed_discount_percent=claimed_discount_percent,
    )


@router.post(
    "/v1/listings/{listing_id}/price-guardian/alert",
    response_model=PriceGuardianAlertResponse,
    status_code=status.HTTP_201_CREATED,
)
def price_guardian_alert(
    listing_id: uuid.UUID,
    data: PriceGuardianAlertRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Apne liye price alert existing alert/notification system se.
    Duplicate active alert 409, cap par 429, dusre user ka alert
    kabhi nahi dikhta/milta."""
    return service.price_guardian_alert(db, current_user, listing_id, data)


@router.post(
    "/v1/form-saathi/sessions",
    response_model=FormSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_form_session(
    data: FormSessionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Generic form session: page se padhe fields, ya template
    (college/sarkari/general, shuruaati example), ya study session ke
    fields. Jawab encrypted+masked rehte hain; encryption key na ho
    to 503."""
    return service.create_form_session(db, current_user, data)


@router.get(
    "/v1/form-saathi/sessions/{session_id}",
    response_model=FormSessionResponse,
)
def get_form_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Sirf apna session; dusre user ka id bhi 404."""
    return service.get_form_session(db, current_user, session_id)


@router.post(
    "/v1/form-saathi/sessions/{session_id}/answer",
    response_model=FormSessionResponse,
)
def answer_form_field(
    session_id: uuid.UUID,
    data: FormAnswerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Ek sawaal ka jawab. Jawab final nahi hota: state confirmation
    par rukta hai ('maine suna ye, sahi hai?' masked jawab ke saath)."""
    return service.answer_form_field(db, current_user, session_id, data)


@router.post(
    "/v1/form-saathi/sessions/{session_id}/confirm-field",
    response_model=FormSessionResponse,
)
def confirm_form_field(
    session_id: uuid.UUID,
    data: FormConfirmFieldRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Haan par field final + agli field; na par wahi field dobara.
    Bina confirmation field final kabhi nahi."""
    return service.confirm_form_field(db, current_user, session_id, data)


@router.post(
    "/v1/form-saathi/sessions/{session_id}/confirm-submit",
    response_model=FormSessionResponse,
)
def confirm_form_submit(
    session_id: uuid.UUID,
    data: FormConfirmSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Exact confirmation phrase lazmi; bina uske 409 aur
    submit-ready kabhi nahi. Asal bahari submit backend nahi karta,
    sirf ready_to_submit + masked summary."""
    return service.confirm_form_submit(db, current_user, session_id, data)


@router.post(
    "/v1/unique/study-sessions",
    response_model=StudySessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_study_session(
    data: StudySessionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """On-the-spot study: nayi cheez/page ka varnan -> masked record
    + rules plan, owner-scoped, consent ho to yaad se juda. Model
    train hone ka daava nahi (rules_fallback labelled)."""
    return service.create_study_session(db, current_user, data)


@router.get(
    "/v1/unique/study-sessions/{study_id}",
    response_model=StudySessionResponse,
)
def get_study_session(
    study_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Sirf apna study record; dusre user ka id bhi 404."""
    return service.get_study_session(db, current_user, study_id)


@router.post(
    "/v1/unique/study-sessions/{study_id}/feedback",
    response_model=StudyFeedbackResponse,
)
def study_feedback(
    study_id: uuid.UUID,
    data: StudyFeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Study par sahi/galat feedback existing feedback system me;
    consent ho to yaad bhi update. Model train nahi hota."""
    return service.study_feedback(db, current_user, study_id, data)


@router.post(
    "/v1/unique/grocery-plan",
    response_model=GroceryPlanResponse,
    status_code=status.HTTP_200_OK,
)
def grocery_plan(
    data: GroceryPlanRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: UniqueService = Depends(get_unique_service),
):
    """Recipe se samagri list (matra, ghar-me-hai/allergy hata kar).
    Keemat page saboot bina kabhi nahi; cart sirf confirmation gate
    tak prastaav hai, kharidna/payment yahan kabhi nahi hota."""
    return service.grocery_plan(db, current_user, data)
