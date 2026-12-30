"""Unique round schemas: review-trust, price-guardian, form saathi,
on-the-spot study. Sab bounded, extra=forbid (BaseSchema). PII jawab
response me hamesha masked; plain value kisi response schema me hai
hi nahi."""

import decimal
import uuid
from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import Field, model_validator

from app.schemas.alert import AlertRead
from app.schemas.common import BaseSchema

# ---------------------------------------------------------------- review trust


class CapturedReviewInput(BaseSchema):
    rating: int = Field(..., strict=True, ge=1, le=5)
    text: str = Field(..., min_length=1, max_length=2000)
    title: Optional[str] = Field(default=None, max_length=200)
    verified_purchase: Optional[bool] = None
    reviewed_at: Optional[datetime] = None
    helpful_count: Optional[int] = Field(
        default=None, strict=True, ge=0, le=10_000_000
    )


class ReviewTrustRequest(BaseSchema):
    reviews: List[CapturedReviewInput] = Field(
        ..., min_length=1, max_length=100
    )
    displayed_total_reviews: Optional[int] = Field(
        default=None, strict=True, ge=0, le=100_000_000
    )
    displayed_average_rating: Optional[decimal.Decimal] = Field(
        default=None, ge=0, le=5, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def total_text_bounded(self):
        total = sum(len(r.text) + len(r.title or "") for r in self.reviews)
        if total > 120_000:
            raise ValueError("reviews ka kul text bahut bada hai")
        return self


class ReviewTrustSignal(BaseSchema):
    code: str = Field(..., max_length=64)
    label_hi: str = Field(..., max_length=300)
    severity: Literal["info", "low", "medium", "high"] = "info"
    certainty: Optional[Literal["shak", "pakka_sanket"]] = None
    count: Optional[int] = Field(default=None, ge=0)
    share_percent: Optional[float] = Field(default=None, ge=0, le=100)
    detail_hi: Optional[str] = Field(default=None, max_length=600)
    # Evidence hamesha PII-masked; bina evidence ke high ilzaam
    # backend gira deta hai (jhootha trust ilzaam nahi).
    evidence: List[str] = Field(default_factory=list, max_length=5)


class ReviewTrustResponse(BaseSchema):
    reviews_received: int
    reviews_analyzed: int
    trust_score: Optional[float] = Field(default=None, ge=0, le=100)
    trust_level: Literal["high", "medium", "low", "insufficient_data"]
    verdict_hi: str = Field(..., max_length=1500)
    signals: List[ReviewTrustSignal] = Field(
        default_factory=list, max_length=20
    )
    caveat_hi: str = Field(..., max_length=1000)
    confidence: Optional[Literal["low", "medium", "high"]] = None
    analysis_mode: Literal["core"] = "core"
    evidence_masked: Literal[True] = True


# ---------------------------------------------------------------- price guardian


class PriceGuardianResponse(BaseSchema):
    listing_id: uuid.UUID
    current_price: Optional[decimal.Decimal] = None
    observation_count: int
    history_span_days: float
    advice: Literal["buy_now", "wait", "watch", "insufficient_data"]
    confidence: Optional[Literal["low", "medium", "high"]] = None
    fake_discount_suspected: bool = False
    fake_discount_signals: List[str] = Field(
        default_factory=list, max_length=10
    )
    reasons_hi: List[str] = Field(default_factory=list, max_length=10)
    lowest_price: Optional[decimal.Decimal] = None
    highest_price: Optional[decimal.Decimal] = None
    average_price: Optional[decimal.Decimal] = None
    suggested_target_price: Optional[decimal.Decimal] = None
    trend: Optional[str] = Field(default=None, max_length=30)
    analyzed_point_count: Optional[int] = Field(default=None, ge=0)
    median_price: Optional[decimal.Decimal] = None
    change_percent: Optional[float] = None
    guardian_note_hi: str = Field(default="", max_length=1500)
    limitations_hi: List[str] = Field(default_factory=list, max_length=10)
    claimed_mrp: Optional[decimal.Decimal] = None
    claimed_discount_percent: Optional[decimal.Decimal] = None
    analysis_mode: Literal["core"] = "core"
    history_source: Literal["accepted_price_observations"] = (
        "accepted_price_observations"
    )


class PriceGuardianAlertRequest(BaseSchema):
    target_price: decimal.Decimal = Field(
        ...,
        max_digits=12,
        decimal_places=2,
        gt=0,
        allow_inf_nan=False,
    )


class PriceGuardianAlertResponse(BaseSchema):
    alert: AlertRead
    created: Literal[True] = True
    note_hi: str = Field(..., max_length=300)


# ---------------------------------------------------------------- form saathi

FieldType = Literal[
    "text", "email", "phone", "mobile", "date", "number", "select",
    "textarea", "checkbox", "pincode", "aadhaar",
]
FormTemplateId = Literal["college", "sarkari", "general"]
FormSessionStatus = Literal[
    "in_progress",
    "awaiting_field_confirmation",
    "awaiting_submit_confirmation",
    "ready_to_submit",
]


class FormFieldInput(BaseSchema):
    """Client page se padha hua ek field. Password/OTP/PIN/CVV type
    field yahan hai hi nahi — aisi label aaye to service 422 degi,
    credential kabhi collect nahi hota."""

    field_id: Optional[str] = Field(
        default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$"
    )
    label: str = Field(..., min_length=1, max_length=120)
    field_type: FieldType = "text"
    required: bool = True
    options: List[str] = Field(default_factory=list, max_length=20)
    help_text: Optional[str] = Field(default=None, max_length=300)
    # None = backend andaza lagayega (surakshit taraf: sensitive).
    # False tabhi mana jayega jab label/type PII jaisa na ho.
    sensitive: Optional[bool] = None


class FormFieldDef(BaseSchema):
    field_id: str
    label: str
    field_type: FieldType
    required: bool
    options: List[str] = Field(default_factory=list)
    help_text: Optional[str] = None
    sensitive: bool = True


class FormQuestion(BaseSchema):
    field_id: str
    label: str
    field_type: FieldType
    required: bool
    options: List[str] = Field(default_factory=list)
    help_text: Optional[str] = None
    question_hi: str
    position: int  # 1-based
    total_fields: int


class PendingFieldConfirmation(BaseSchema):
    field_id: str
    label: str
    masked_value: Optional[str] = None
    skipped: bool = False
    prompt_hi: str


class MaskedSummaryItem(BaseSchema):
    field_id: str
    label: str
    masked_value: Optional[str] = None
    skipped: bool = False


class FormSessionCreateRequest(BaseSchema):
    """Teen raaste: template_id (shuruaati example, core se),
    fields (page se padhe generic fields), ya study_session_id
    (study ke fields). fields + study_session_id saath chal sakte
    hain (fields jeetenge, study link rahega)."""

    template_id: Optional[FormTemplateId] = None
    fields: Optional[List[FormFieldInput]] = Field(
        default=None, min_length=1, max_length=50
    )
    study_session_id: Optional[uuid.UUID] = None
    form_title: Optional[str] = Field(default=None, max_length=150)
    source_url: Optional[str] = Field(default=None, max_length=2000)
    confirmation_phrase: Optional[str] = Field(
        default=None, min_length=3, max_length=60
    )

    @model_validator(mode="after")
    def exactly_one_source(self):
        if self.template_id and (self.fields or self.study_session_id):
            raise ValueError(
                "template_id ke saath fields/study_session_id nahi chalega"
            )
        if not (self.template_id or self.fields or self.study_session_id):
            raise ValueError(
                "template_id, fields ya study_session_id me se ek zaroori hai"
            )
        return self


class FormSessionResponse(BaseSchema):
    id: uuid.UUID
    template_id: str
    study_session_id: Optional[uuid.UUID] = None
    form_title: Optional[str] = None
    source_url: Optional[str] = None
    status: FormSessionStatus
    fields: List[FormFieldDef]
    current_question: Optional[FormQuestion] = None
    pending_confirmation: Optional[PendingFieldConfirmation] = None
    masked_answers: Dict[str, Optional[str]] = Field(default_factory=dict)
    masked_summary: List[MaskedSummaryItem] = Field(default_factory=list)
    answered_count: int
    total_fields: int
    progress_percent: int
    # Exact phrase sirf tab dikhta hai jab submit confirmation ka
    # samay aaya ho; usi ko type karna lazmi hai.
    confirmation_phrase: Optional[str] = None
    ready_to_submit: bool = False
    # Asal bahari submit backend kabhi nahi karta.
    external_submit_done: Literal[False] = False
    note_hi: str = Field(..., max_length=400)
    created_at: datetime
    updated_at: datetime


class FormAnswerRequest(BaseSchema):
    field_id: Optional[str] = Field(
        default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$"
    )
    value: Optional[str] = Field(default=None, max_length=1000)
    skip: bool = False

    @model_validator(mode="after")
    def value_xor_skip(self):
        if self.skip and self.value is not None:
            raise ValueError("skip ke saath value nahi chalegi")
        if not self.skip and self.value is None:
            raise ValueError("value do ya skip=true karo")
        return self


class FormConfirmFieldRequest(BaseSchema):
    confirmed: bool


class FormConfirmSubmitRequest(BaseSchema):
    # Khaali/galat phrase schema error nahi, 409 hai: bina exact
    # confirmation submit-ready kabhi nahi.
    confirmation_phrase: str = Field(default="", max_length=100)


# ---------------------------------------------------------------- study


class StudyPlanStep(BaseSchema):
    step: int
    title_hi: str = Field(..., max_length=200)
    detail_hi: str = Field(..., max_length=500)


class StudySessionCreateRequest(BaseSchema):
    title: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=4000)
    source_url: Optional[str] = Field(default=None, max_length=2000)
    fields: Optional[List[FormFieldInput]] = Field(
        default=None, min_length=1, max_length=50
    )


class StudySessionResponse(BaseSchema):
    id: uuid.UUID
    title: str
    description_masked: str
    source_url: Optional[str] = None
    fields: List[FormFieldDef] = Field(default_factory=list)
    plan: List[StudyPlanStep] = Field(default_factory=list)
    # Model na ho to labelled rules fallback; train hone ka daava
    # kabhi nahi (model_trained hamesha False).
    learning_mode: Literal["rules_fallback"] = "rules_fallback"
    model_used: Literal[False] = False
    model_trained: Literal[False] = False
    status: Literal["ready"] = "ready"
    feedback_id: Optional[uuid.UUID] = None
    memory_linked: bool = False
    note_hi: str = Field(..., max_length=500)
    created_at: datetime
    updated_at: datetime


class StudyFeedbackRequest(BaseSchema):
    verdict: Literal["correct", "incorrect"]
    note: Optional[str] = Field(default=None, max_length=1000)
    correction: Optional[str] = Field(default=None, max_length=1000)


class StudyFeedbackResponse(BaseSchema):
    study_session_id: uuid.UUID
    feedback_id: uuid.UUID
    verdict: Literal["correct", "incorrect"]
    memory_linked: bool = False
    model_trained: Literal[False] = False
    note_hi: str = Field(..., max_length=400)


# ---------------------------------------------------------------- coupon saathi


class CapturedCouponInput(BaseSchema):
    """Page se capture hua ek coupon/offer. Jo page par nahi tha wo
    None rahega — backend/core shart invent nahi karega."""

    code: Optional[str] = Field(
        default=None, min_length=1, max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    discount_type: Literal["percent", "flat", "cashback"]
    # percent (ya cashback-percent) me 0-100; flat me rupaye.
    value: decimal.Decimal = Field(
        ..., gt=0, le=10_000_000, max_digits=12, decimal_places=2,
        allow_inf_nan=False,
    )
    value_is_percent: bool = False
    min_order_amount: Optional[decimal.Decimal] = Field(
        default=None, ge=0, le=10_000_000, allow_inf_nan=False
    )
    max_discount_cap: Optional[decimal.Decimal] = Field(
        default=None, ge=0, le=10_000_000, allow_inf_nan=False
    )
    expiry_date: Optional[str] = Field(default=None, max_length=40)
    expiry_text: Optional[str] = Field(default=None, max_length=200)
    terms_text: Optional[str] = Field(default=None, max_length=1000)
    bank_card_condition: Optional[str] = Field(default=None, max_length=300)
    source: Optional[str] = Field(default=None, max_length=200)
    claimed_saving: Optional[decimal.Decimal] = Field(
        default=None, ge=0, le=10_000_000, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def coherent_coupon(self):
        if self.code is None and not (self.title or "").strip():
            raise ValueError("coupon ka code ya title, ek zaroori hai")
        if self.discount_type == "percent" and not self.value_is_percent:
            raise ValueError("percent coupon me value_is_percent true hoga")
        if self.discount_type == "flat" and self.value_is_percent:
            raise ValueError("flat coupon me value_is_percent false hoga")
        if self.value_is_percent and self.value > 100:
            raise ValueError("percent value 100 se zyada nahi ho sakti")
        return self


class CouponAnalysisRequest(BaseSchema):
    cart_amount: decimal.Decimal = Field(
        ..., gt=0, le=10_000_000, max_digits=12, decimal_places=2,
        allow_inf_nan=False,
    )
    coupons: List[CapturedCouponInput] = Field(
        ..., min_length=1, max_length=20
    )

    @model_validator(mode="after")
    def total_text_bounded(self):
        total = sum(
            len(c.title or "") + len(c.terms_text or "")
            + len(c.bank_card_condition or "") + len(c.expiry_text or "")
            for c in self.coupons
        )
        if total > 20_000:
            raise ValueError("coupons ka kul text bahut bada hai")
        return self


class CouponSignalOut(BaseSchema):
    code: str = Field(..., max_length=64)
    label_hi: str = Field(..., max_length=300)
    severity: Literal["low", "medium", "high"] = "low"
    certainty: Literal["shak", "pakka_sanket"] = "shak"
    detail_hi: str = Field(default="", max_length=600)
    evidence: List[str] = Field(default_factory=list, max_length=3)


class CouponResultOut(BaseSchema):
    code: Optional[str] = Field(default=None, max_length=100)
    title: Optional[str] = Field(default=None, max_length=300)
    source: Optional[str] = Field(default=None, max_length=200)
    status: Literal[
        "lag_sakta_hai", "nahi_lagega", "jaankari_adhuri", "shak_wala"
    ]
    confidence: Literal["pakka", "adhura", "shak_wala"]
    # Turant bachat aur cashback hamesha alag: cashback abhi ka bill
    # kam nahi karta.
    instant_saving: Optional[decimal.Decimal] = None
    cashback_amount: Optional[decimal.Decimal] = None
    payable_after: Optional[decimal.Decimal] = None
    gross_saving: Optional[decimal.Decimal] = None
    cap_applied: bool = False
    saving_is_estimate: bool = False
    min_order_amount: Optional[decimal.Decimal] = None
    min_order_met: Optional[bool] = None
    min_order_shortfall: Optional[decimal.Decimal] = None
    expiry_date: Optional[str] = Field(default=None, max_length=40)
    is_expired: Optional[bool] = None
    conditions_hi: List[str] = Field(default_factory=list, max_length=15)
    unknowns_hi: List[str] = Field(default_factory=list, max_length=15)
    reasons_hi: List[str] = Field(default_factory=list, max_length=10)
    signals: List[CouponSignalOut] = Field(
        default_factory=list, max_length=10
    )


class CouponApplyProposalOut(BaseSchema):
    """Sirf prastaav: exact phrase confirm kiye bina aage kuch nahi,
    aur confirm ke baad bhi asal apply user site par khud karega."""

    code: str = Field(..., max_length=100)
    expected_saving: decimal.Decimal
    payable_after: Optional[decimal.Decimal] = None
    confirmation_text_hi: str = Field(..., max_length=600)
    confirmation_phrase: str = Field(..., max_length=60)
    requires_confirmation: Literal[True] = True
    executed: Literal[False] = False


class CouponAnalysisResponse(BaseSchema):
    cart_amount: decimal.Decimal
    coupons_received: int
    results: List[CouponResultOut] = Field(
        default_factory=list, max_length=20
    )
    best_code: Optional[str] = Field(default=None, max_length=100)
    best_reason_hi: Optional[str] = Field(default=None, max_length=600)
    apply_proposal: Optional[CouponApplyProposalOut] = None
    verdict_hi: str = Field(..., max_length=1500)
    limitations_hi: List[str] = Field(default_factory=list, max_length=10)
    analysis_mode: Literal["core"] = "core"
    # Hisaab hi hua hai: coupon lagaya nahi, kharida nahi, payment nahi.
    coupon_applied: Literal[False] = False
    payment_done: Literal[False] = False


# ---------------------------------------------------------------- grocery saathi


class GroceryPlanRequest(BaseSchema):
    """Recipe se samagri list. Dish brain slot wala key hai; anjaani
    dish par core imaandaar mana karega, galat list nahi banegi."""

    dish: str = Field(..., min_length=1, max_length=60,
                      pattern=r"^[a-z][a-z0-9_]{0,59}$")
    servings: int = Field(..., strict=True, ge=1, le=50)
    have_at_home: List[str] = Field(default_factory=list, max_length=40)
    excluded: List[str] = Field(default_factory=list, max_length=40)
    cart_requested: bool = False


class GroceryItemOut(BaseSchema):
    key: str = Field(..., max_length=80)
    name: str = Field(..., max_length=160)
    qty: float = Field(..., ge=0)
    unit: str = Field(..., max_length=30)
    qty_label: str = Field(..., max_length=80)
    optional: bool = False
    note: Optional[str] = Field(default=None, max_length=300)
    reason: Optional[str] = Field(default=None, max_length=300)


class GroceryCartProposalOut(BaseSchema):
    requested: bool = False
    items: List[str] = Field(default_factory=list, max_length=60)
    requires_confirmation: Literal[True] = True
    executed: Literal[False] = False
    note: str = Field(..., max_length=600)


class GroceryPlanResponse(BaseSchema):
    ok: bool
    dish: Optional[str] = Field(default=None, max_length=60)
    dish_name: Optional[str] = Field(default=None, max_length=160)
    servings: Optional[int] = Field(default=None, ge=1, le=50)
    shopping_list: List[GroceryItemOut] = Field(
        default_factory=list, max_length=60)
    optional_list: List[GroceryItemOut] = Field(
        default_factory=list, max_length=60)
    removed_have_at_home: List[GroceryItemOut] = Field(
        default_factory=list, max_length=60)
    removed_excluded: List[GroceryItemOut] = Field(
        default_factory=list, max_length=60)
    white_box: List[str] = Field(default_factory=list, max_length=12)
    questions: List[str] = Field(default_factory=list, max_length=6)
    cart_proposal: Optional[GroceryCartProposalOut] = None
    honest_note: str = Field(default="", max_length=600)
    reason: Optional[str] = Field(default=None, max_length=600)
    known_dishes: List[str] = Field(default_factory=list, max_length=40)
    analysis_mode: Literal["core"] = "core"
    # List hi bani hai: cart me dala nahi, kharida nahi, payment nahi.
    cart_added: Literal[False] = False
    payment_done: Literal[False] = False
