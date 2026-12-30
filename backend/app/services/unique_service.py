"""Unique round backend service.

Teen flow + study, sab owner-scoped, bounded, rate-limited:
1. Review-trust: captured reviews (sirf caller ke bheje hue, dusre
   user ka data aata hi nahi) -> core adapter; evidence PII-masked,
   bina evidence ke high ilzaam gira diya jata hai.
2. Price-guardian: asal accepted price history -> core adapter;
   alert existing PriceAlert system se (duplicate/cap wahi).
3. Form saathi: generic fields (page se padhe hue) ya template ya
   study fields; ek-ek field -> jawab pending (encrypted) ->
   "maine suna ye, sahi hai?" masked confirmation -> haan par final,
   na par wahi field dobara. Bina field confirmation field final
   kabhi nahi, bina exact submit phrase ready_to_submit kabhi nahi.
   Asal bahari submit backend nahi karta.
4. Study: nayi cheez/page ka varnan -> masked record + rules plan,
   feedback/yaad se juda, model_trained hamesha False.

PII: form jawab DB me sirf AES-256-GCM ciphertext + masked roop;
response/export/log me plain kabhi nahi. Key na ho to 503.
Core module na ho to imaandaar 503, nakli result kabhi nahi.
"""

import decimal
import hashlib
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings, is_valid_email_address
from app.models.brain import Feedback, MemoryConsent
from app.models.unique import FormSaathiSession, StudySession
from app.models.user import User
from app.repositories.snapshot_repo import SnapshotRepository
from app.repositories.usage_repo import UsageRepository
from app.schemas.unique import (
    CouponAnalysisRequest,
    CouponAnalysisResponse,
    CouponApplyProposalOut,
    CouponResultOut,
    CouponSignalOut,
    FormAnswerRequest,
    FormConfirmFieldRequest,
    FormConfirmSubmitRequest,
    FormFieldDef,
    FormFieldInput,
    FormQuestion,
    FormSessionCreateRequest,
    FormSessionResponse,
    GroceryPlanRequest,
    GroceryPlanResponse,
    MaskedSummaryItem,
    PendingFieldConfirmation,
    PriceGuardianAlertRequest,
    PriceGuardianAlertResponse,
    PriceGuardianResponse,
    ReviewTrustRequest,
    ReviewTrustResponse,
    ReviewTrustSignal,
    StudyFeedbackRequest,
    StudyFeedbackResponse,
    StudyPlanStep,
    StudySessionCreateRequest,
    StudySessionResponse,
)
from app.services import unique_core_adapter as core_adapter
from app.services.alert_service import AlertService
from app.services.form_crypto import (
    FormDecryptionError,
    FormEncryptionUnavailable,
    decrypt_answers,
    encrypt_answers,
    encryption_configured,
)
from app.services.text_safety import mask_pii

DEFAULT_CONFIRMATION_PHRASE = "HAAN SUBMIT KARO"
_CREDENTIAL_LABEL = re.compile(
    r"pass\s*word|passwd|pass\s*code|\botp\b"
    r"|one\s*time\s*(?:code|password|pin)?"
    r"|verification\s*code|security\s*code|authentication\s*code"
    r"|authenticator\s*code|login\s*code|\bmpin\b|\bpin\b(?!\s*code)"
    r"|cvv|cvc|secret|token|api\s*key"
    r"|पासवर्ड|पास\s*कोड|ओटीपी|सत्यापन\s*कोड|सुरक्षा\s*कोड"
    r"|पिन(?!\s*कोड)",
    re.IGNORECASE,
)


def _is_credential_field(*texts: Optional[str]) -> bool:
    """Label/field_id/help_text — teeno me se kahi bhi credential ka
    sanket ho to field collect nahi hoga. field_id ke underscore/
    hyphen pehle space bante hain taaki ``user_password`` ya
    ``verification_code`` chhup na paye; ``Pass word`` jaisa bikhra
    roop bhi pakda jata hai."""
    for text in texts:
        if not text:
            continue
        normalized = re.sub(r"[_\-]+", " ", str(text))
        if _CREDENTIAL_LABEL.search(normalized):
            return True
    return False
_PII_LABEL = re.compile(
    r"aadhaar|aadhar|\bpan\b|mobile|phone|email|e-mail|janm|birth|"
    r"\bdob\b|address|pata|naam|\bname\b|account|roll|registration|"
    r"passport|voter|driving|licen[cs]e",
    re.IGNORECASE,
)
_PAN = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
_TAG = re.compile(r"<[^>]{0,200}>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _err(code: int, error_code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=code, detail={"code": error_code, "message": message}
    )


def _core_unavailable(feature: str) -> HTTPException:
    return _err(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "CORE_UNAVAILABLE",
        f"{feature} ka core module abhi juda nahi hai; "
        "nakli result nahi diya jayega. Thodi der baad koshish karo.",
    )


def _mask_text(value: Any, limit: int = 600) -> str:
    text = str(value or "")[:limit]
    text = _PAN.sub("[pan number chhupaya]", text)
    masked, _ = mask_pii(text)
    return masked[:limit]


def sanitize_label(value: str, limit: int) -> str:
    """Page se aaya label/help saaf karo: tag/control hatao, PII mask."""
    text = _TAG.sub(" ", value or "")
    text = _CONTROL.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return _mask_text(text, limit).strip()


def sanitize_source_url(value: Optional[str]) -> Optional[str]:
    """Sirf https origin+path; query/fragment (PII/token) kabhi store
    nahi. Galat URL par None ki jagah 422 — chupchaap badlaav nahi."""
    if value is None or not value.strip():
        return None
    raw = value.strip()
    if len(raw) > 2000 or any(ch.isspace() for ch in raw):
        raise _err(422, "INVALID_SOURCE_URL", "source_url sahi nahi hai")
    parsed = urlsplit(raw)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise _err(
            422,
            "INVALID_SOURCE_URL",
            "source_url sirf https wala hona chahiye, bina credentials ke",
        )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))[
        :2000
    ]


def _slugify(label: str, index: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not slug or not slug[0].isalpha():
        slug = f"field_{index + 1}"
    return slug[:64]


def normalize_fields(
    inputs: List[FormFieldInput],
) -> List[Dict[str, Any]]:
    """Generic fields ko saaf, bounded, unique-id wali definition me
    badlo. Credential field (password/OTP/PIN/CVV) kabhi collect
    nahi hota — aisi label aaye to poora form 422."""
    if not inputs or len(inputs) > 50:
        raise _err(422, "INVALID_FIELDS", "1 se 50 fields hone chahiye")
    fields: List[Dict[str, Any]] = []
    seen: set = set()
    for index, item in enumerate(inputs):
        label = sanitize_label(item.label, 120)
        if not label:
            raise _err(422, "INVALID_FIELDS", "Field label khaali hai")
        if _is_credential_field(label, item.field_id, item.help_text):
            raise _err(
                422,
                "CREDENTIAL_FIELD_NOT_COLLECTED",
                "Password/OTP/PIN jaisa field Vaani kabhi nahi "
                "poochhti; woh khud page par bharo.",
            )
        options: List[str] = []
        for option in item.options:
            cleaned = sanitize_label(option, 80)
            if cleaned and cleaned not in options:
                options.append(cleaned)
        if item.field_type == "select" and not options:
            raise _err(
                422,
                "INVALID_FIELDS",
                f"'{label}' select field hai, options zaroori hain",
            )
        if item.field_type != "select":
            options = []
        field_id = item.field_id or _slugify(label, index)
        base, suffix = field_id, 2
        while field_id in seen:
            field_id = f"{base[:60]}_{suffix}"
            suffix += 1
        seen.add(field_id)
        sensitive = item.sensitive
        if sensitive is None:
            sensitive = True
        field_type = "phone" if item.field_type == "mobile" else item.field_type
        if field_type in {
            "email", "phone", "date", "aadhaar", "pincode",
        } or _PII_LABEL.search(label):
            sensitive = True
        fields.append(
            {
                "field_id": field_id,
                "label": label,
                "field_type": field_type,
                "required": bool(item.required),
                "options": options,
                "help_text": (
                    sanitize_label(item.help_text, 300)
                    if item.help_text
                    else None
                )
                or None,
                "sensitive": bool(sensitive),
            }
        )
    return fields


def mask_value(field: Dict[str, Any], value: str) -> str:
    """Response/export ke liye masked roop. Sensitive hamesha mask;
    non-sensitive par bhi PII-pattern masking lagti hai."""
    if not field.get("sensitive", True):
        return _mask_text(value, 200)
    field_type = field.get("field_type")
    if field_type == "email" and "@" in value:
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}"
    if field_type == "phone":
        digits = re.sub(r"\D", "", value)
        return f"********{digits[-2:]}" if len(digits) >= 2 else "********"
    if field_type == "date":
        return "**/**/****"
    if field_type in {"aadhaar", "pincode"}:
        digits = re.sub(r"\D", "", value)
        return f"********{digits[-2:]}" if len(digits) >= 2 else "********"
    if field_type == "checkbox":
        return "haan" if value == "true" else "na"
    if field_type == "number":
        return "****"
    return f"{value[:1]}***" if value else "***"


def validate_answer(field: Dict[str, Any], raw: str) -> str:
    """Type ke hisaab se jaanch + normalize. Galat jawab 422 Hinglish
    wajah ke saath; value error message me kabhi echo nahi hoti."""
    value = _CONTROL.sub("", raw or "").strip()
    label = field["label"]
    field_type = field["field_type"]

    def invalid(hint: str) -> HTTPException:
        return _err(
            422,
            "INVALID_ANSWER",
            f"'{label}' ka jawab sahi nahi laga. {hint}",
        )

    if not value:
        raise invalid("Khaali jawab nahi chalega.")
    if field_type == "email":
        if not is_valid_email_address(value):
            raise invalid("Sahi email batao, jaise naam@example.com.")
        return value
    if field_type == "phone":
        digits = re.sub(r"\D", "", value)
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        elif digits.startswith("0") and len(digits) == 11:
            digits = digits[1:]
        if len(digits) != 10 or digits[0] not in "6789":
            raise invalid("10 digit ka mobile number batao.")
        return f"+91{digits}"
    if field_type == "date":
        parsed: Optional[date] = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                parsed = datetime.strptime(value, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None or not (1900 <= parsed.year <= 2100):
            raise invalid("Date DD/MM/YYYY roop me batao.")
        if _PII_LABEL.search(label) and parsed > _utc_now().date():
            raise invalid("Janm tithi aaj se aage nahi ho sakti.")
        return parsed.isoformat()
    if field_type == "pincode":
        digits = re.sub(r"\D", "", value)
        if len(digits) != 6 or digits[0] == "0":
            raise invalid("6 digit ka pin code batao.")
        return digits
    if field_type == "aadhaar":
        digits = re.sub(r"\D", "", value)
        if len(digits) != 12 or digits[0] in "01":
            raise invalid("12 digit ka Aadhaar number batao.")
        return digits
    if field_type == "number":
        try:
            number = decimal.Decimal(value.replace(",", ""))
        except decimal.InvalidOperation:
            raise invalid("Sirf number batao.") from None
        if not number.is_finite() or abs(number) > decimal.Decimal("1e12"):
            raise invalid("Number seema se bahar hai.")
        return format(number.normalize(), "f")
    if field_type == "select":
        for option in field.get("options", []):
            if value.lower() == option.lower():
                return option
        raise invalid(
            "In options me se ek chuno: "
            + ", ".join(field.get("options", [])[:10])
            + "."
        )
    if field_type == "checkbox":
        lowered = value.lower()
        if lowered in {"haan", "yes", "true", "1", "sahi"}:
            return "true"
        if lowered in {"na", "nahi", "no", "false", "0"}:
            if field.get("required"):
                raise invalid("Ye zaroori hai; haan karna hoga.")
            return "false"
        raise invalid("Haan ya na bolo.")
    limit = 1000 if field_type == "textarea" else 500
    if len(value) > limit:
        raise invalid(f"Jawab {limit} akshar se lamba hai.")
    if _is_credential_field(
        label, field.get("field_id"), field.get("help_text")
    ):
        raise invalid("Ye field Vaani nahi poochhti.")
    return value


def question_hi(field: Dict[str, Any]) -> str:
    parts = [f"Ab '{field['label']}' batao."]
    if field.get("help_text"):
        parts.append(field["help_text"])
    hints = {
        "email": "Email roop me batao.",
        "phone": "10 digit ka mobile number batao.",
        "date": "Date DD/MM/YYYY roop me batao.",
        "number": "Sirf number batao.",
        "checkbox": "Haan ya na bolo.",
        "pincode": "6 digit ka pin code batao.",
        "aadhaar": "12 digit ka Aadhaar number batao; ye masked hi dikhega.",
    }
    if field["field_type"] in hints:
        parts.append(hints[field["field_type"]])
    if field.get("options"):
        parts.append("Options: " + ", ".join(field["options"][:10]) + ".")
    if field.get("required"):
        parts.append("Ye zaroori hai.")
    else:
        parts.append("Ye optional hai, chaaho to skip kar sakte ho.")
    return " ".join(parts)


class UniqueService:
    def __init__(
        self,
        usage_repo: Optional[UsageRepository] = None,
        snapshot_repo: Optional[SnapshotRepository] = None,
        alert_service: Optional[AlertService] = None,
    ):
        self.usage_repo = usage_repo or UsageRepository()
        self.snapshot_repo = snapshot_repo or SnapshotRepository()
        self.alert_service = alert_service or AlertService()

    # -- rate limit (existing usage-counter pattern) -------------------
    def _rate_limit(
        self, db: Session, user: User, key: str, cap: int, message: str
    ) -> None:
        count = self.usage_repo.increment_and_get_count(
            db, user_id=user.id, day=_utc_now().date(), key=key
        )
        if count > cap:
            db.rollback()
            raise _err(429, "RATE_LIMITED", message)

    # ------------------------------------------------------------ review trust
    def review_trust(
        self, db: Session, user: User, request: ReviewTrustRequest
    ) -> ReviewTrustResponse:
        now = _utc_now()
        for review in request.reviews:
            if not review.text.strip():
                raise _err(
                    422, "INVALID_REVIEW", "Review text khaali hai"
                )
            if review.reviewed_at is not None:
                reviewed = review.reviewed_at
                if reviewed.tzinfo is None:
                    reviewed = reviewed.replace(tzinfo=timezone.utc)
                if reviewed > now + timedelta(days=1):
                    raise _err(
                        422,
                        "INVALID_REVIEW_DATE",
                        "Review ki date aane wale samay ki hai",
                    )
                if reviewed < now - timedelta(days=3650):
                    raise _err(
                        422,
                        "INVALID_REVIEW_DATE",
                        "Review ki date bahut purani hai",
                    )
        payload = {
            "reviews": [
                {
                    "rating": r.rating,
                    "text": r.text.strip(),
                    "title": (r.title or "").strip() or None,
                    "verified_purchase": r.verified_purchase,
                    "reviewed_at": (
                        r.reviewed_at.isoformat() if r.reviewed_at else None
                    ),
                    "helpful_count": r.helpful_count,
                }
                for r in request.reviews
            ],
            "displayed_total_reviews": request.displayed_total_reviews,
            "displayed_average_rating": (
                str(request.displayed_average_rating)
                if request.displayed_average_rating is not None
                else None
            ),
        }
        settings = get_settings()
        try:
            # Core hai ya nahi pehle jaancho: 503 par quota nahi jalega.
            if not core_adapter.availability()["review_trust"]:
                raise core_adapter.CoreUnavailable("review_trust")
            self._rate_limit(
                db,
                user,
                "review_trust_daily",
                settings.MAX_REVIEW_TRUST_PER_USER_PER_DAY,
                "Aaj ke review-trust analysis ki seema poori ho gayi",
            )
            db.commit()
            result = core_adapter.analyze_review_trust(payload)
        except core_adapter.CoreUnavailable:
            db.rollback()
            raise _core_unavailable("Review-trust") from None
        except core_adapter.CoreContractError:
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Review-trust core ka jawab sahi roop me nahi aaya",
            ) from None
        return self._review_trust_response(request, result)

    def _review_trust_response(
        self, request: ReviewTrustRequest, result: Dict[str, Any]
    ) -> ReviewTrustResponse:
        received = len(request.reviews)
        try:
            analyzed = int(result.get("reviews_analyzed", received))
            score = result.get("trust_score")
            score = float(score) if score is not None else None
            level = str(result.get("trust_level", "insufficient_data"))
            signals_raw = result.get("signals") or []
            if not isinstance(signals_raw, list):
                raise ValueError
            signals: List[ReviewTrustSignal] = []
            for item in signals_raw[:20]:
                if not isinstance(item, dict):
                    continue
                evidence = [
                    _mask_text(e, 300)
                    for e in (item.get("evidence") or [])[:5]
                    if str(e).strip()
                ]
                severity = str(item.get("severity", "info"))
                if severity not in {"info", "low", "medium", "high"}:
                    severity = "info"
                # Bina saboot ke bada ilzaam nahi: high signal ke
                # saath evidence khaali ho to signal gira do.
                if severity == "high" and not evidence:
                    continue
                certainty = item.get("certainty")
                if certainty not in {"shak", "pakka_sanket"}:
                    certainty = None
                signals.append(
                    ReviewTrustSignal(
                        code=_mask_text(item.get("code", "signal"), 64),
                        label_hi=_mask_text(item.get("label_hi", ""), 300),
                        severity=severity,  # type: ignore[arg-type]
                        certainty=certainty,
                        count=(
                            int(item["count"])
                            if isinstance(item.get("count"), int)
                            else None
                        ),
                        share_percent=(
                            float(item["share_percent"])
                            if isinstance(
                                item.get("share_percent"), (int, float)
                            )
                            else None
                        ),
                        detail_hi=(
                            _mask_text(item["detail_hi"], 600)
                            if item.get("detail_hi")
                            else None
                        ),
                        evidence=evidence,
                    )
                )
            if level not in {"high", "medium", "low", "insufficient_data"}:
                raise ValueError
            if score is not None and not (0 <= score <= 100):
                raise ValueError
        except (TypeError, ValueError):
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Review-trust core ka jawab sahi roop me nahi aaya",
            ) from None
        return ReviewTrustResponse(
            reviews_received=received,
            reviews_analyzed=max(0, min(analyzed, received)),
            trust_score=score,
            trust_level=level,  # type: ignore[arg-type]
            verdict_hi=_mask_text(result.get("verdict_hi", ""), 1500),
            signals=signals,
            caveat_hi=_mask_text(
                result.get(
                    "caveat_hi",
                    "Ye salah sirf bheje gaye captured reviews par hai; "
                    "saare reviews ka daava nahi hai.",
                ),
                1000,
            ),
            confidence=(
                result.get("confidence")
                if result.get("confidence") in {"low", "medium", "high"}
                else None
            ),
        )

    # ------------------------------------------------------------ grocery saathi
    def grocery_plan(
        self, db: Session, user: User, request: GroceryPlanRequest
    ) -> GroceryPlanResponse:
        """Recipe se samagri list screen ke liye. Sirf caller ki dish/
        servings jate hain; keemat invent nahi, cart/kharid kabhi nahi.
        Core na ho to imaandaar 503."""
        if not core_adapter.availability().get("grocery_saathi"):
            raise _core_unavailable("Grocery list")
        self._rate_limit(
            db, user, "grocery_plan_daily",
            getattr(get_settings(), "MAX_GROCERY_PLAN_PER_USER_PER_DAY", 200),
            "Aaj ke grocery list hisaab ki seema poori ho gayi",
        )
        db.commit()
        try:
            result = core_adapter.build_grocery_plan({
                "dish": request.dish,
                "servings": request.servings,
                "have_at_home": request.have_at_home,
                "excluded": request.excluded,
                "cart_requested": request.cart_requested,
            })
        except core_adapter.CoreUnavailable:
            raise _core_unavailable("Grocery list") from None
        except core_adapter.CoreContractError:
            raise _err(503, "CORE_CONTRACT_ERROR",
                       "Grocery list core ka jawab sahi roop me nahi aaya") from None
        try:
            return GroceryPlanResponse(**result)
        except Exception:
            raise _err(503, "CORE_CONTRACT_ERROR",
                       "Grocery list core ka jawab sahi roop me nahi aaya") from None

    # ------------------------------------------------------------ coupon saathi
    def coupon_analysis(
        self, db: Session, user: User, request: CouponAnalysisRequest
    ) -> CouponAnalysisResponse:
        """Capture hue coupons ka hisaab cart par. Sirf caller ke
        bheje coupon jate hain; coupon lagana/kharidna/payment yahan
        kabhi nahi hota — apply sirf confirmation-gate prastaav hai.
        Core na ho to imaandaar 503, nakli bachat kabhi nahi."""
        payload = {
            "cart_amount": str(request.cart_amount),
            "coupons": [
                {
                    "code": c.code,
                    "title": (c.title or "").strip() or None,
                    "discount_type": c.discount_type,
                    "value": str(c.value),
                    "value_is_percent": c.value_is_percent,
                    "min_order_amount": (
                        str(c.min_order_amount)
                        if c.min_order_amount is not None
                        else None
                    ),
                    "max_discount_cap": (
                        str(c.max_discount_cap)
                        if c.max_discount_cap is not None
                        else None
                    ),
                    "expiry_date": c.expiry_date,
                    "expiry_text": c.expiry_text,
                    "terms_text": c.terms_text,
                    "bank_card_condition": c.bank_card_condition,
                    "source": c.source,
                    "claimed_saving": (
                        str(c.claimed_saving)
                        if c.claimed_saving is not None
                        else None
                    ),
                }
                for c in request.coupons
            ],
        }
        settings = get_settings()
        try:
            # Core hai ya nahi pehle jaancho: 503 par quota nahi jalega.
            if not core_adapter.availability().get("coupon_saathi"):
                raise core_adapter.CoreUnavailable("coupon_saathi")
            self._rate_limit(
                db,
                user,
                "coupon_analysis_daily",
                # config.py dusre worker ke paas hai; setting aaye to
                # wahi chalegi, tab tak review-trust wala cap pattern.
                getattr(
                    settings, "MAX_COUPON_ANALYSIS_PER_USER_PER_DAY", 100
                ),
                "Aaj ke coupon hisaab ki seema poori ho gayi",
            )
            db.commit()
            result = core_adapter.analyze_coupon_saathi(payload)
        except core_adapter.CoreUnavailable:
            db.rollback()
            raise _core_unavailable("Coupon hisaab") from None
        except core_adapter.CoreContractError:
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Coupon hisaab core ka jawab sahi roop me nahi aaya",
            ) from None
        return self._coupon_analysis_response(request, result)

    def _coupon_analysis_response(
        self, request: CouponAnalysisRequest, result: Dict[str, Any]
    ) -> CouponAnalysisResponse:
        cart = request.cart_amount

        def money(
            value: Any, *, cart_bound: bool = True
        ) -> Optional[decimal.Decimal]:
            if value is None:
                return None
            parsed = decimal.Decimal(str(value))
            if not parsed.is_finite() or parsed < 0:
                raise ValueError("rakam galat hai")
            if cart_bound and parsed > cart:
                raise ValueError("bachat cart se bahar hai")
            return parsed

        try:
            rows_raw = result.get("results")
            if not isinstance(rows_raw, list) or len(rows_raw) != len(
                request.coupons
            ):
                raise ValueError
            rows: List[CouponResultOut] = []
            for item in rows_raw:
                if not isinstance(item, dict):
                    raise ValueError
                instant = money(item.get("instant_saving"))
                payable = money(item.get("payable_after"))
                # Hisaab backend par dobara jaancho: payable = cart -
                # turant bachat. Bemel ho to nakli hisaab nahi jayega.
                if instant is not None and payable is not None:
                    if abs((cart - instant) - payable) > decimal.Decimal(
                        "0.01"
                    ):
                        raise ValueError
                signals: List[CouponSignalOut] = []
                for raw_signal in (item.get("signals") or [])[:10]:
                    if not isinstance(raw_signal, dict):
                        continue
                    evidence = [
                        _mask_text(e, 300)
                        for e in (raw_signal.get("evidence") or [])[:3]
                        if str(e).strip()
                    ]
                    severity = str(raw_signal.get("severity", "low"))
                    if severity not in {"low", "medium", "high"}:
                        severity = "low"
                    # Bina saboot ke bada ilzaam nahi (review-trust pattern).
                    if severity == "high" and not evidence:
                        continue
                    certainty = raw_signal.get("certainty")
                    if certainty not in {"shak", "pakka_sanket"}:
                        certainty = "shak"
                    signals.append(
                        CouponSignalOut(
                            code=_mask_text(
                                raw_signal.get("code", "signal"), 64
                            ),
                            label_hi=_mask_text(
                                raw_signal.get("label_hi", ""), 300
                            ),
                            severity=severity,  # type: ignore[arg-type]
                            certainty=certainty,
                            detail_hi=_mask_text(
                                raw_signal.get("detail_hi", ""), 600
                            ),
                            evidence=evidence,
                        )
                    )
                status = str(item.get("status", ""))
                confidence = str(item.get("confidence", ""))
                if status not in {
                    "lag_sakta_hai", "nahi_lagega",
                    "jaankari_adhuri", "shak_wala",
                } or confidence not in {"pakka", "adhura", "shak_wala"}:
                    raise ValueError
                rows.append(
                    CouponResultOut(
                        code=(
                            _mask_text(item["code"], 100)
                            if item.get("code")
                            else None
                        ),
                        title=(
                            sanitize_label(str(item["title"]), 300)
                            if item.get("title")
                            else None
                        ),
                        source=(
                            sanitize_label(str(item["source"]), 200)
                            if item.get("source")
                            else None
                        ),
                        status=status,  # type: ignore[arg-type]
                        confidence=confidence,  # type: ignore[arg-type]
                        instant_saving=instant,
                        cashback_amount=money(item.get("cashback_amount")),
                        payable_after=payable,
                        gross_saving=money(
                            item.get("gross_saving"), cart_bound=False
                        ),
                        cap_applied=bool(item.get("cap_applied")),
                        saving_is_estimate=bool(
                            item.get("saving_is_estimate")
                        ),
                        min_order_amount=(
                            decimal.Decimal(str(item["min_order_amount"]))
                            if item.get("min_order_amount") is not None
                            else None
                        ),
                        min_order_met=item.get("min_order_met"),
                        min_order_shortfall=money(
                            item.get("min_order_shortfall"),
                            cart_bound=False,
                        ),
                        expiry_date=item.get("expiry_date"),
                        is_expired=item.get("is_expired"),
                        conditions_hi=[
                            _mask_text(x, 500)
                            for x in (item.get("conditions_hi") or [])[:15]
                        ],
                        unknowns_hi=[
                            _mask_text(x, 500)
                            for x in (item.get("unknowns_hi") or [])[:15]
                        ],
                        reasons_hi=[
                            _mask_text(x, 500)
                            for x in (item.get("reasons_hi") or [])[:10]
                        ],
                        signals=signals,
                    )
                )
            proposal = None
            raw_proposal = result.get("apply_proposal")
            if isinstance(raw_proposal, dict) and raw_proposal.get("code"):
                # Prastaav sirf usi code ka jo results me lag_sakta_hai hai.
                if not any(
                    row.code == raw_proposal["code"]
                    and row.status == "lag_sakta_hai"
                    for row in rows
                ):
                    raise ValueError
                proposal = CouponApplyProposalOut(
                    code=_mask_text(raw_proposal["code"], 100),
                    expected_saving=money(
                        raw_proposal.get("expected_saving")
                    )
                    or decimal.Decimal("0"),
                    payable_after=money(raw_proposal.get("payable_after")),
                    confirmation_text_hi=_mask_text(
                        raw_proposal.get("confirmation_text_hi", ""), 600
                    ),
                    confirmation_phrase="HAAN COUPON LAGAO",
                )
            best_code = result.get("best_code")
            if best_code is not None and not any(
                row.code == best_code for row in rows
            ):
                raise ValueError
        except (TypeError, ValueError, decimal.InvalidOperation):
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Coupon hisaab core ka jawab sahi roop me nahi aaya",
            ) from None
        return CouponAnalysisResponse(
            cart_amount=cart,
            coupons_received=len(request.coupons),
            results=rows,
            best_code=best_code,
            best_reason_hi=(
                _mask_text(result["best_reason_hi"], 600)
                if result.get("best_reason_hi")
                else None
            ),
            apply_proposal=proposal,
            verdict_hi=_mask_text(result.get("verdict_hi", ""), 1500),
            limitations_hi=[
                _mask_text(x, 500)
                for x in (result.get("limitations_hi") or [])[:10]
            ],
        )

    # ------------------------------------------------------------ price guardian
    def price_guardian(
        self,
        db: Session,
        user: User,
        listing_id: uuid.UUID,
        claimed_mrp: Optional[decimal.Decimal] = None,
        claimed_discount_percent: Optional[decimal.Decimal] = None,
    ) -> PriceGuardianResponse:
        listing = self.snapshot_repo.get_listing_by_id(db, listing_id)
        if listing is None:
            raise _err(404, "not_found", "Listing not found")
        stats = self.snapshot_repo.accepted_observation_stats(
            db, listing_id=listing_id
        )
        points = self.snapshot_repo.get_history_observations(
            db, listing_id=listing_id, since=_utc_now() - timedelta(days=3650),
            limit=365,
        )
        latest = self.snapshot_repo.get_latest_accepted_observation(
            db, listing_id=listing_id
        )
        current_price = latest.price if latest else None
        payload = {
            "listing": {
                "id": str(listing.id),
                "retailer": listing.retailer,
                "title": listing.title,
            },
            "current_price": (
                str(current_price) if current_price is not None else None
            ),
            "claimed_mrp": (
                str(claimed_mrp) if claimed_mrp is not None else None
            ),
            "claimed_discount_percent": (
                str(claimed_discount_percent)
                if claimed_discount_percent is not None
                else None
            ),
            "observation_count_total": stats["count"],
            "history": [
                {
                    "price": str(p.price),
                    "captured_at": p.captured_at.isoformat(),
                    "in_stock": bool(p.in_stock),
                }
                for p in points
            ],
        }
        settings = get_settings()
        try:
            if not core_adapter.availability()["price_guardian"]:
                raise core_adapter.CoreUnavailable("price_guardian")
            self._rate_limit(
                db,
                user,
                "price_guardian_daily",
                settings.MAX_PRICE_GUARDIAN_PER_USER_PER_DAY,
                "Aaj ke price-guardian ki seema poori ho gayi",
            )
            db.commit()
            result = core_adapter.analyze_price_guardian(payload)
        except core_adapter.CoreUnavailable:
            db.rollback()
            raise _core_unavailable("Price-guardian") from None
        except core_adapter.CoreContractError:
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Price-guardian core ka jawab sahi roop me nahi aaya",
            ) from None
        first_ts, last_ts = stats["first_ts"], stats["latest_ts"]
        span_days = (
            round((last_ts - first_ts).total_seconds() / 86400.0, 2)
            if first_ts and last_ts
            else 0.0
        )
        try:
            advice = str(result.get("advice", "insufficient_data"))
            if advice not in {"buy_now", "wait", "watch", "insufficient_data"}:
                raise ValueError
            confidence = result.get("confidence")
            if confidence is not None and confidence not in {
                "low", "medium", "high"
            }:
                raise ValueError
            suggested_raw = result.get("suggested_target_price")
            suggested = (
                decimal.Decimal(str(suggested_raw))
                if suggested_raw is not None
                else None
            )
            if suggested is not None and (
                not suggested.is_finite()
                or suggested <= 0
                or suggested > decimal.Decimal("10000000")
            ):
                raise ValueError
            fake_signals = [
                _mask_text(s, 300)
                for s in (result.get("fake_discount_signals") or [])[:10]
                if str(s).strip()
            ]
            fake_suspected = bool(result.get("fake_discount_suspected"))
            # Bina sanket ke nakli-discount ilzaam nahi.
            if fake_suspected and not fake_signals:
                fake_suspected = False
            reasons = [
                _mask_text(r, 300)
                for r in (result.get("reasons_hi") or [])[:10]
                if str(r).strip()
            ]
        except (TypeError, ValueError, decimal.InvalidOperation):
            raise _err(
                503,
                "CORE_CONTRACT_ERROR",
                "Price-guardian core ka jawab sahi roop me nahi aaya",
            ) from None
        return PriceGuardianResponse(
            listing_id=listing.id,
            current_price=current_price,
            observation_count=stats["count"],
            history_span_days=span_days,
            advice=advice,  # type: ignore[arg-type]
            confidence=confidence,
            fake_discount_suspected=fake_suspected,
            fake_discount_signals=fake_signals,
            reasons_hi=reasons,
            lowest_price=stats["min_price"],
            highest_price=stats["max_price"],
            average_price=stats["average_price"],
            suggested_target_price=suggested,
            trend=(
                _mask_text(result["trend"], 30)
                if result.get("trend")
                else None
            ),
            analyzed_point_count=(
                int(result["analyzed_point_count"])
                if isinstance(result.get("analyzed_point_count"), int)
                else None
            ),
            median_price=(
                decimal.Decimal(str(result["median_price"]))
                if result.get("median_price") is not None
                else None
            ),
            change_percent=(
                float(result["change_percent"])
                if isinstance(result.get("change_percent"), (int, float))
                else None
            ),
            guardian_note_hi=_mask_text(
                result.get("guardian_note_hi", ""), 1500
            ),
            limitations_hi=[
                _mask_text(x, 400)
                for x in (result.get("limitations_hi") or [])[:10]
                if str(x).strip()
            ],
            claimed_mrp=claimed_mrp,
            claimed_discount_percent=claimed_discount_percent,
        )

    def price_guardian_alert(
        self,
        db: Session,
        user: User,
        listing_id: uuid.UUID,
        request: PriceGuardianAlertRequest,
    ) -> PriceGuardianAlertResponse:
        settings = get_settings()
        self._rate_limit(
            db,
            user,
            "price_guardian_alert_daily",
            settings.MAX_PRICE_GUARDIAN_ALERTS_PER_USER_PER_DAY,
            "Aaj ke price alert banane ki seema poori ho gayi",
        )
        alert, error = self.alert_service.create_alert(
            db,
            user,
            listing_id,
            request.target_price,
            commit=False,
        )
        if error == "listing_not_found":
            db.rollback()
            raise _err(404, "not_found", "Listing not found")
        if error == "ALERT_LIMIT_REACHED":
            db.rollback()
            raise _err(
                429,
                "ALERT_LIMIT_REACHED",
                "Active price alert ki seema poori hai; pehle ek band karo",
            )
        if error == "ALERT_ALREADY_EXISTS":
            db.rollback()
            raise _err(
                409,
                "ALERT_ALREADY_EXISTS",
                "Is listing par tumhara active alert pehle se hai",
            )
        db.commit()
        db.refresh(alert)
        return PriceGuardianAlertResponse(
            alert=alert,
            note_hi=(
                "Alert lag gaya. Keemat target par aate hi existing "
                "notification raaste se khabar milegi."
            ),
        )

    # ------------------------------------------------------------ form saathi
    def _require_encryption(self) -> None:
        if not encryption_configured():
            raise _err(
                503,
                "FORM_ENCRYPTION_NOT_CONFIGURED",
                "Form saathi abhi band hai: server par encryption key "
                "configure nahi hai, isliye PII plain store karke "
                "form nahi chalaya jayega.",
            )

    def _own_form_session(
        self, db: Session, user: User, session_id: uuid.UUID,
        *, lock: bool = False,
    ) -> FormSaathiSession:
        stmt = select(FormSaathiSession).where(
            FormSaathiSession.id == session_id,
            FormSaathiSession.user_id == user.id,
        )
        if lock:
            stmt = stmt.with_for_update()
        row = db.scalars(stmt).first()
        if row is None:
            # Dusre user ka session bhi 404 hi hai: hai ya nahi, ye
            # bhi nahi bataya jata.
            raise _err(404, "not_found", "Form session not found")
        return row

    def _own_study_session(
        self, db: Session, user: User, study_id: uuid.UUID,
        *, lock: bool = False,
    ) -> StudySession:
        stmt = select(StudySession).where(
            StudySession.id == study_id,
            StudySession.user_id == user.id,
        )
        if lock:
            stmt = stmt.with_for_update()
        row = db.scalars(stmt).first()
        if row is None:
            raise _err(404, "not_found", "Study session not found")
        return row

    def create_form_session(
        self, db: Session, user: User, request: FormSessionCreateRequest
    ) -> FormSessionResponse:
        self._require_encryption()
        settings = get_settings()
        study: Optional[StudySession] = None
        if request.study_session_id is not None:
            study = self._own_study_session(
                db, user, request.study_session_id
            )
        template_id = "custom"
        fields: List[Dict[str, Any]]
        form_title = (
            sanitize_label(request.form_title, 150)
            if request.form_title
            else None
        ) or None
        confirmation_phrase = (
            sanitize_label(request.confirmation_phrase, 60)
            if request.confirmation_phrase
            else DEFAULT_CONFIRMATION_PHRASE
        )
        if request.template_id:
            template_id = request.template_id
            try:
                if not core_adapter.availability()[
                    "form_saathi_template"
                ]:
                    raise core_adapter.CoreUnavailable(
                        "form_saathi_template"
                    )
                template = core_adapter.get_form_template(template_id)
            except core_adapter.CoreUnavailable:
                raise _core_unavailable("Form template") from None
            except core_adapter.CoreContractError:
                raise _err(
                    503,
                    "CORE_CONTRACT_ERROR",
                    "Form template core ka jawab sahi roop me nahi aaya",
                ) from None
            raw_fields = template.get("fields")
            if not isinstance(raw_fields, list) or not raw_fields:
                raise _err(
                    503,
                    "CORE_CONTRACT_ERROR",
                    "Form template me fields nahi aaye",
                )
            try:
                inputs = [FormFieldInput(**f) for f in raw_fields[:50]]
            except Exception:
                raise _err(
                    503,
                    "CORE_CONTRACT_ERROR",
                    "Form template ke fields sahi roop me nahi aaye",
                ) from None
            fields = normalize_fields(inputs)
            if not form_title and template.get("form_title"):
                form_title = sanitize_label(str(template["form_title"]), 150)
            if not request.confirmation_phrase and template.get(
                "confirmation_phrase"
            ):
                confirmation_phrase = sanitize_label(
                    str(template["confirmation_phrase"]), 60
                ) or DEFAULT_CONFIRMATION_PHRASE
        elif request.fields:
            fields = normalize_fields(request.fields)
            template_id = "study" if study is not None else "custom"
        else:
            assert study is not None
            if not study.fields:
                raise _err(
                    422,
                    "STUDY_HAS_NO_FIELDS",
                    "Is study session me form fields nahi hain; "
                    "page se padhe fields bhejo",
                )
            fields = [dict(f) for f in study.fields]
            # Study ke purane fields bhi credential gate se guzrein —
            # label/field_id/help_text me credential ho to 422.
            for stored in fields:
                if _is_credential_field(
                    stored.get("label"),
                    stored.get("field_id"),
                    stored.get("help_text"),
                ):
                    raise _err(
                        422,
                        "CREDENTIAL_FIELD_NOT_COLLECTED",
                        "Password/OTP/PIN jaisa field Vaani kabhi "
                        "nahi poochhti; woh khud page par bharo.",
                    )
            template_id = "study"
            if not form_title:
                form_title = study.title
        if len(confirmation_phrase) < 3:
            raise _err(
                422,
                "INVALID_CONFIRMATION_PHRASE",
                "Confirmation phrase bahut chhota hai",
            )
        active = db.scalar(
            select(func.count())
            .select_from(FormSaathiSession)
            .where(
                FormSaathiSession.user_id == user.id,
                FormSaathiSession.status != "ready_to_submit",
            )
        )
        if (active or 0) >= settings.MAX_ACTIVE_FORM_SAATHI_SESSIONS_PER_USER:
            raise _err(
                429,
                "FORM_SESSION_LIMIT_REACHED",
                "Adhoore form sessions ki seema poori hai; "
                "pehle ek poora karo",
            )
        self._rate_limit(
            db,
            user,
            "form_saathi_session_daily",
            settings.MAX_FORM_SAATHI_SESSIONS_PER_USER_PER_DAY,
            "Aaj ke form session banane ki seema poori ho gayi",
        )
        row = FormSaathiSession(
            user_id=user.id,
            study_session_id=study.id if study else None,
            template_id=template_id,
            form_title=form_title,
            source_url=sanitize_source_url(request.source_url)
            or (study.source_url if study else None),
            fields=fields,
            status="in_progress",
            current_index=0,
            masked_answers={},
            confirmation_phrase=confirmation_phrase,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return self._form_response(row)

    def get_form_session(
        self, db: Session, user: User, session_id: uuid.UUID
    ) -> FormSessionResponse:
        return self._form_response(
            self._own_form_session(db, user, session_id)
        )

    def answer_form_field(
        self,
        db: Session,
        user: User,
        session_id: uuid.UUID,
        request: FormAnswerRequest,
    ) -> FormSessionResponse:
        self._require_encryption()
        row = self._own_form_session(db, user, session_id, lock=True)
        if row.status == "ready_to_submit":
            db.rollback()
            raise _err(
                409,
                "FORM_ALREADY_READY",
                "Form submit-ready hai; jawab ab nahi badlega",
            )
        if row.status == "awaiting_field_confirmation":
            db.rollback()
            raise _err(
                409,
                "FIELD_CONFIRMATION_PENDING",
                "Pehle pichhle jawab par haan ya na bolo, "
                "phir agla jawab do",
            )
        if row.status == "awaiting_submit_confirmation":
            db.rollback()
            raise _err(
                409,
                "FORM_COMPLETE",
                "Saare fields ho gaye; ab submit confirmation do",
            )
        fields = row.fields or []
        if row.current_index >= len(fields):
            db.rollback()
            raise _err(409, "FORM_COMPLETE", "Saare fields ho gaye")
        field = fields[row.current_index]
        if request.field_id and request.field_id != field["field_id"]:
            db.rollback()
            raise _err(
                409,
                "WRONG_FIELD",
                "Abhi dusra field chal raha hai; ek-ek karke bharte hain",
            )
        if request.skip:
            if field.get("required"):
                db.rollback()
                raise _err(
                    422,
                    "FIELD_REQUIRED",
                    f"'{field['label']}' zaroori hai, skip nahi hoga",
                )
            normalized = None
            masked = None
        else:
            try:
                normalized = validate_answer(field, request.value or "")
            except HTTPException:
                db.rollback()
                raise
            masked = mask_value(field, normalized)
        settings = get_settings()
        self._rate_limit(
            db,
            user,
            "form_saathi_answer_daily",
            settings.MAX_FORM_SAATHI_ANSWERS_PER_USER_PER_DAY,
            "Aaj ke form jawabon ki seema poori ho gayi",
        )
        try:
            row.pending_encrypted = encrypt_answers(
                {"value": normalized},
                user_id=user.id,
                session_id=row.id,
                template_id=row.template_id,
            )
        except FormEncryptionUnavailable:
            db.rollback()
            self._require_encryption()
            raise
        row.pending_field_id = field["field_id"]
        row.pending_masked = masked
        row.pending_skipped = bool(request.skip)
        row.status = "awaiting_field_confirmation"
        row.version += 1
        row.updated_at = _utc_now()
        db.commit()
        db.refresh(row)
        return self._form_response(row)

    def confirm_form_field(
        self,
        db: Session,
        user: User,
        session_id: uuid.UUID,
        request: FormConfirmFieldRequest,
    ) -> FormSessionResponse:
        self._require_encryption()
        row = self._own_form_session(db, user, session_id, lock=True)
        if row.status != "awaiting_field_confirmation" or not (
            row.pending_field_id
        ):
            db.rollback()
            raise _err(
                409,
                "NO_PENDING_FIELD",
                "Abhi koi jawab confirmation ke intezaar me nahi hai",
            )
        fields = row.fields or []
        field = fields[row.current_index]
        if not request.confirmed:
            # Na bola: pending mit gaya, wahi field dobara poochhenge.
            row.pending_field_id = None
            row.pending_encrypted = None
            row.pending_masked = None
            row.pending_skipped = False
            row.status = "in_progress"
            row.version += 1
            row.updated_at = _utc_now()
            db.commit()
            db.refresh(row)
            return self._form_response(row)
        try:
            pending = decrypt_answers(
                row.pending_encrypted,
                user_id=user.id,
                session_id=row.id,
                template_id=row.template_id,
            )
            answers = decrypt_answers(
                row.answers_encrypted,
                user_id=user.id,
                session_id=row.id,
                template_id=row.template_id,
            )
        except (FormDecryptionError, FormEncryptionUnavailable):
            db.rollback()
            raise _err(
                503,
                "FORM_DECRYPTION_FAILED",
                "Save jawab verify nahi hua; form dobara shuru karo",
            ) from None
        answers[field["field_id"]] = pending.get("value")
        masked = dict(row.masked_answers or {})
        masked[field["field_id"]] = row.pending_masked
        try:
            row.answers_encrypted = encrypt_answers(
                answers,
                user_id=user.id,
                session_id=row.id,
                template_id=row.template_id,
            )
        except FormEncryptionUnavailable:
            db.rollback()
            self._require_encryption()
            raise
        row.masked_answers = masked
        row.pending_field_id = None
        row.pending_encrypted = None
        row.pending_masked = None
        row.pending_skipped = False
        row.current_index += 1
        row.status = (
            "awaiting_submit_confirmation"
            if row.current_index >= len(fields)
            else "in_progress"
        )
        row.version += 1
        row.updated_at = _utc_now()
        db.commit()
        db.refresh(row)
        return self._form_response(row)

    def confirm_form_submit(
        self,
        db: Session,
        user: User,
        session_id: uuid.UUID,
        request: FormConfirmSubmitRequest,
    ) -> FormSessionResponse:
        row = self._own_form_session(db, user, session_id, lock=True)
        if row.status == "ready_to_submit":
            db.rollback()
            raise _err(
                409,
                "FORM_ALREADY_READY",
                "Form pehle se submit-ready hai",
            )
        if row.status != "awaiting_submit_confirmation":
            db.rollback()
            raise _err(
                409,
                "FORM_INCOMPLETE",
                "Form abhi adhoora hai; saare fields confirm hone ke "
                "baad hi submit-ready hoga",
            )
        row.submit_attempts += 1
        if row.submit_attempts > 20:
            db.commit()
            raise _err(
                429,
                "CONFIRMATION_ATTEMPTS_EXCEEDED",
                "Confirmation ki koshishen bahut ho gayin; "
                "summary dekh kar exact phrase type karo",
            )
        if (request.confirmation_phrase or "").strip() != (
            row.confirmation_phrase
        ):
            # Bina exact phrase ready kabhi nahi; status wahi rahega.
            row.version += 1
            row.updated_at = _utc_now()
            db.commit()
            raise _err(
                409,
                "CONFIRMATION_PHRASE_MISMATCH",
                "Exact confirmation phrase type karo tabhi "
                "submit-ready hoga",
            )
        row.status = "ready_to_submit"
        row.ready_at = _utc_now()
        row.version += 1
        row.updated_at = _utc_now()
        db.commit()
        db.refresh(row)
        return self._form_response(row)

    def _form_response(self, row: FormSaathiSession) -> FormSessionResponse:
        fields = row.fields or []
        masked = row.masked_answers or {}
        summary = [
            MaskedSummaryItem(
                field_id=f["field_id"],
                label=f["label"],
                masked_value=masked.get(f["field_id"]),
                skipped=(
                    f["field_id"] in masked
                    and masked.get(f["field_id"]) is None
                ),
            )
            for f in fields
            if f["field_id"] in masked
        ]
        current_question = None
        pending = None
        if row.status == "in_progress" and row.current_index < len(fields):
            field = fields[row.current_index]
            current_question = FormQuestion(
                field_id=field["field_id"],
                label=field["label"],
                field_type=field["field_type"],
                required=bool(field.get("required")),
                options=list(field.get("options") or []),
                help_text=field.get("help_text"),
                question_hi=question_hi(field),
                position=row.current_index + 1,
                total_fields=len(fields),
            )
            note = "Ek-ek field bharte hain; har jawab pehle confirm hoga."
        elif row.status == "awaiting_field_confirmation":
            field = fields[row.current_index]
            if row.pending_skipped:
                prompt = (
                    f"'{field['label']}' khaali chhod dun? "
                    "Sahi hai? Haan ya na bolo."
                )
            else:
                prompt = (
                    f"Maine suna: {row.pending_masked}. "
                    "Sahi hai? Haan ya na bolo."
                )
            pending = PendingFieldConfirmation(
                field_id=field["field_id"],
                label=field["label"],
                masked_value=row.pending_masked,
                skipped=bool(row.pending_skipped),
                prompt_hi=prompt,
            )
            note = "Jawab abhi final nahi hai; haan bologe tabhi bharega."
        elif row.status == "awaiting_submit_confirmation":
            note = (
                "Saare fields confirm ho gaye. Masked summary dekh lo; "
                "exact confirmation phrase type karoge tabhi "
                "submit-ready hoga. Asal submit backend nahi karega."
            )
        else:
            note = (
                "Form submit-ready hai. Asal page par submit tumhe "
                "khud karna hai; backend ne bahar kuch submit nahi kiya."
            )
        answered = len(masked)
        return FormSessionResponse(
            id=row.id,
            template_id=row.template_id,
            study_session_id=row.study_session_id,
            form_title=row.form_title,
            source_url=row.source_url,
            status=row.status,  # type: ignore[arg-type]
            fields=[FormFieldDef(**f) for f in fields],
            current_question=current_question,
            pending_confirmation=pending,
            masked_answers=dict(masked),
            masked_summary=summary,
            answered_count=answered,
            total_fields=len(fields),
            progress_percent=(
                round(answered * 100 / len(fields)) if fields else 0
            ),
            confirmation_phrase=(
                row.confirmation_phrase
                if row.status == "awaiting_submit_confirmation"
                else None
            ),
            ready_to_submit=row.status == "ready_to_submit",
            note_hi=note,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    # ------------------------------------------------------------ study
    def _study_plan(
        self, fields: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        steps = [
            (
                "Page ko samjho",
                "Pehle poora page/varnan padho; kya manga gaya hai, "
                "ye saaf karo. Samajh na aaye to andaza mat lagao.",
            ),
            (
                "Fields pehchano",
                (
                    f"Is form me {len(fields)} fields mile. Har field "
                    "ka label, type aur zaroori/optional note karo."
                    if fields
                    else "Page se fields padh kar bhejo; bina fields ke "
                    "form shuru nahi hoga."
                ),
            ),
            (
                "Ek-ek karke poochho",
                "Ek samay par ek hi sawaal Hinglish me poochho; "
                "password/OTP/PIN kabhi mat poochho.",
            ),
            (
                "Har jawab confirm karo",
                "Jawab sunkar masked roop me dohrao — 'maine suna ye, "
                "sahi hai?' Haan mile tabhi field final karo, na mile "
                "to wahi field dobara poochho.",
            ),
            (
                "Summary dikhao",
                "Saare fields ke baad masked summary dikhao taaki "
                "galti pakdi ja sake.",
            ),
            (
                "Explicit confirmation ke bina submit nahi",
                "Exact confirmation phrase mile tabhi submit-ready "
                "karo; asal submit user khud page par karega.",
            ),
        ]
        return [
            {"step": i + 1, "title_hi": title, "detail_hi": detail}
            for i, (title, detail) in enumerate(steps)
        ]

    def _link_memory(
        self, db: Session, user: User, study: StudySession, extra: str = ""
    ) -> bool:
        """Consent ho tabhi yaad se jodo; na ho to chupchaap False —
        study is wajah se fail nahi hoga, aur bina consent yaad
        store karne ka jhooth bhi nahi hoga."""
        consent = db.get(MemoryConsent, user.id)
        if consent is None or not consent.memory_enabled:
            return False
        from app.schemas.memory import MemoryCreate
        from app.services.memory_service import MemoryService

        value = _mask_text(
            f"Study: {study.title}. {study.description_masked} {extra}",
            1500,
        )
        try:
            MemoryService().upsert_memory(
                db,
                user,
                MemoryCreate(
                    kind="conversation_summary",
                    # Key me lagatar 10+ digit aa jayein to contains_pii use
                    # phone/long-number samajhkar rok deta tha aur
                    # memory_linked random UUID par kabhi True kabhi
                    # False hota tha (flaky). Underscore se tukde
                    # karke digit-run 8 se upar ja hi nahi sakta.
                    key=(
                        "study_"
                        + "_".join(
                            study.id.hex[i : i + 8]
                            for i in range(0, 32, 8)
                        )
                    ),
                    value=value,
                    source="assistant",
                ),
            )
        except HTTPException:
            return False
        return True

    def create_study_session(
        self, db: Session, user: User, request: StudySessionCreateRequest
    ) -> StudySessionResponse:
        settings = get_settings()
        title = sanitize_label(request.title, 150)
        if not title:
            raise _err(422, "INVALID_STUDY", "Title khaali hai")
        description = request.description.strip()
        fields = (
            normalize_fields(request.fields) if request.fields else []
        )
        self._rate_limit(
            db,
            user,
            "study_session_daily",
            settings.MAX_STUDY_SESSIONS_PER_USER_PER_DAY,
            "Aaj ke study session banane ki seema poori ho gayi",
        )
        row = StudySession(
            user_id=user.id,
            title=title,
            description_masked=_mask_text(description, 4000),
            description_hash=hashlib.sha256(
                description.encode("utf-8")
            ).hexdigest(),
            source_url=sanitize_source_url(request.source_url),
            fields=fields,
            plan=self._study_plan(fields),
            learning_mode="rules_fallback",
            model_trained=False,
            status="ready",
        )
        db.add(row)
        db.flush()
        # Memory link consent par nirbhar hai; upsert apna commit karta
        # hai, isliye study row pehle flush ho chuki hai.
        linked = self._link_memory(db, user, row)
        if linked:
            row.memory_linked = True
        db.commit()
        db.refresh(row)
        return self._study_response(row)

    def get_study_session(
        self, db: Session, user: User, study_id: uuid.UUID
    ) -> StudySessionResponse:
        return self._study_response(
            self._own_study_session(db, user, study_id)
        )

    def study_feedback(
        self,
        db: Session,
        user: User,
        study_id: uuid.UUID,
        request: StudyFeedbackRequest,
    ) -> StudyFeedbackResponse:
        row = self._own_study_session(db, user, study_id, lock=True)
        note = (request.note or "").strip()
        correction = (request.correction or "").strip()
        if request.verdict == "incorrect" and not (note or correction):
            db.rollback()
            raise _err(
                422,
                "FEEDBACK_DETAIL_REQUIRED",
                "Galat tha to kya galat tha, woh bhi batao",
            )
        feedback = Feedback(
            user_id=user.id,
            verdict=request.verdict,
            route="general",
            user_message=_mask_text(f"Study: {row.title}", 500),
            assistant_response=_mask_text(
                "; ".join(s["title_hi"] for s in (row.plan or [])), 1000
            ),
            correction=_mask_text(correction, 1000) or None,
            reason=_mask_text(note, 200) or None,
        )
        db.add(feedback)
        db.flush()
        row.feedback_id = feedback.id
        row.updated_at = _utc_now()
        db.flush()
        linked = self._link_memory(
            db,
            user,
            row,
            extra=f"Feedback: {request.verdict}. {note} {correction}",
        )
        if linked:
            row.memory_linked = True
        db.commit()
        return StudyFeedbackResponse(
            study_session_id=row.id,
            feedback_id=feedback.id,
            verdict=request.verdict,
            memory_linked=bool(row.memory_linked),
            note_hi=(
                "Feedback save ho gaya. Isse koi model train nahi hua; "
                "ye sirf aage sudhaar/eval ke liye record hai."
            ),
        )

    def _study_response(self, row: StudySession) -> StudySessionResponse:
        return StudySessionResponse(
            id=row.id,
            title=row.title,
            description_masked=row.description_masked,
            source_url=row.source_url,
            fields=[FormFieldDef(**f) for f in (row.fields or [])],
            plan=[StudyPlanStep(**s) for s in (row.plan or [])],
            feedback_id=row.feedback_id,
            memory_linked=bool(row.memory_linked),
            note_hi=(
                "Ye on-the-spot study record hai: plan rules se bana "
                "hai (rules_fallback), koi model train nahi hua. "
                "Form isi study ke fields se chal sakta hai."
            ),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
