"""Unique round backend proof: review-trust, price-guardian,
generic form saathi (do anjaane form), on-the-spot study.

Core modules parallel ban rahe hain; yahan adapter par fixture core
lagakar backend wiring proof hoti hai, aur stub/absent core par
imaandaar 503 bhi. Nakli result kabhi accept nahi hota.
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update

from app.config import Settings, get_settings
from app.models.brain import MemoryConsent, UserMemory
from app.models.product import Listing, PriceObservation
from app.models.unique import FormSaathiSession, StudySession
from app.models.user import AuthToken
from app.services import unique_core_adapter as core_adapter
from app.services.auth_service import AuthService
from app.services.form_crypto import (
    FormDecryptionError,
    decrypt_answers,
)
from app.services.maintenance_service import MaintenanceService

PLAIN_NAME = "Ramesh Kumar Gupta"
PLAIN_MOBILE = "9876543210"
PLAIN_EMAIL = "ramesh.gupta@example.com"


def _second_user(db_session):
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _user_id(db_session, headers):
    token = headers["Authorization"].split(" ", 1)[1]
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return db_session.scalar(
        select(AuthToken.user_id).where(AuthToken.token_hash == token_hash)
    )


def _fake_core(monkeypatch, **overrides):
    available = {
        "review_trust": True,
        "price_guardian": True,
        "form_saathi_template": True,
    }
    available.update(overrides.pop("available", {}))
    monkeypatch.setattr(
        "app.services.unique_service.core_adapter.availability",
        lambda: dict(available),
    )
    for name, func in overrides.items():
        monkeypatch.setattr(
            f"app.services.unique_service.core_adapter.{name}", func
        )


def _make_listing(db_session):
    listing = Listing(
        retailer="example-store",
        retailer_product_id=f"SKU-{uuid.uuid4().hex[:12]}",
        title="Fixture Phone",
        url="https://example.com/phone",
    )
    db_session.add(listing)
    db_session.flush()
    now = datetime.now(timezone.utc)
    rows = [
        (Decimal("12000.00"), "accepted", now - timedelta(days=40)),
        (Decimal("15000.00"), "accepted", now - timedelta(days=10)),
        (Decimal("9999.00"), "accepted", now - timedelta(days=1)),
        (Decimal("1.00"), "pending", now),
        (Decimal("2.00"), "rejected", now),
    ]
    for price, obs_status, captured in rows:
        db_session.add(
            PriceObservation(
                listing_id=listing.id,
                price=price,
                in_stock=True,
                source="snapshot",
                captured_at=captured,
                recorded_at=captured,
                status=obs_status,
            )
        )
    db_session.commit()
    return listing


def _answer_and_confirm(client, headers, session_id, value=None, skip=False):
    payload = {"skip": True} if skip else {"value": value}
    answered = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json=payload,
        headers=headers,
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["status"] == "awaiting_field_confirmation"
    confirmed = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-field",
        json={"confirmed": True},
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    return confirmed.json()


# --------------------------------------------------------------- auth / 503


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/v1/unique/review-trust", {"reviews": []}),
        ("GET", f"/v1/listings/{uuid.uuid4()}/price-guardian", None),
        (
            "POST",
            f"/v1/listings/{uuid.uuid4()}/price-guardian/alert",
            {"target_price": "100.00"},
        ),
        ("POST", "/v1/form-saathi/sessions", {"fields": []}),
        ("GET", f"/v1/form-saathi/sessions/{uuid.uuid4()}", None),
        ("POST", "/v1/unique/study-sessions", {"title": "x"}),
        ("GET", f"/v1/unique/study-sessions/{uuid.uuid4()}", None),
    ],
)
def test_unique_endpoints_require_auth(client, method, path, body):
    response = client.request(method, path, json=body)
    assert response.status_code == 401


def test_core_absent_is_honest_503_not_fake_result(
    client, auth_headers, db_session, monkeypatch
):
    _fake_core(
        monkeypatch,
        available={
            "review_trust": False,
            "price_guardian": False,
            "form_saathi_template": False,
        },
    )
    listing = _make_listing(db_session)
    trust = client.post(
        "/v1/unique/review-trust",
        json={"reviews": [{"rating": 5, "text": "Bahut badhiya hai"}]},
        headers=auth_headers,
    )
    assert trust.status_code == 503
    assert trust.json()["error"]["code"] == "CORE_UNAVAILABLE"
    assert "trust_score" not in trust.text
    guardian = client.get(
        f"/v1/listings/{listing.id}/price-guardian", headers=auth_headers
    )
    assert guardian.status_code == 503
    template = client.post(
        "/v1/form-saathi/sessions",
        json={"template_id": "college"},
        headers=auth_headers,
    )
    assert template.status_code == 503


# --------------------------------------------------------------- review trust


def test_review_trust_fixture_core_masked_evidence_no_false_accusation(
    client, auth_headers, monkeypatch
):
    captured = {}

    def fake_analyze(payload):
        captured.update(payload)
        return {
            "reviews_analyzed": 999,
            "trust_score": 42.0,
            "trust_level": "low",
            "verdict_hi": "Kuch reviews dohraaye hue lagte hain",
            "signals": [
                {
                    "code": "duplicate_text",
                    "label_hi": "Ek jaisa text baar-baar",
                    "severity": "high",
                    "evidence": [
                        f"Sampark {PLAIN_EMAIL} ya {PLAIN_MOBILE} par karo"
                    ],
                },
                {
                    "code": "fake_seller",
                    "label_hi": "Seller fake hai",
                    "severity": "high",
                    "evidence": [],
                },
            ],
            "caveat_hi": "Sirf bheje gaye reviews par hai",
        }

    _fake_core(monkeypatch, analyze_review_trust=fake_analyze)
    response = client.post(
        "/v1/unique/review-trust",
        json={
            "reviews": [
                {
                    "rating": 5,
                    "text": "Bahut badhiya product hai, paisa vasool",
                    "verified_purchase": True,
                    "reviewed_at": "2026-12-01T10:00:00Z",
                },
                {"rating": 5, "text": "Bahut badhiya product hai"},
            ],
            "displayed_total_reviews": 1200,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reviews_received"] == 2
    assert body["reviews_analyzed"] == 2  # core ka 999 nahi mana gaya
    assert body["trust_score"] == 42.0
    assert body["evidence_masked"] is True
    codes = [s["code"] for s in body["signals"]]
    assert codes == ["duplicate_text"]  # bina saboot ilzaam gira
    assert PLAIN_EMAIL not in response.text
    assert PLAIN_MOBILE not in response.text
    assert len(captured["reviews"]) == 2


def test_review_trust_bounds(client, auth_headers, monkeypatch):
    _fake_core(
        monkeypatch,
        analyze_review_trust=lambda payload: {
            "reviews_analyzed": 1,
            "trust_score": None,
            "trust_level": "insufficient_data",
            "verdict_hi": "Data kam hai",
            "signals": [],
            "caveat_hi": "Kam reviews",
        },
    )
    too_many = client.post(
        "/v1/unique/review-trust",
        json={
            "reviews": [
                {"rating": 5, "text": "ok"} for _ in range(101)
            ]
        },
        headers=auth_headers,
    )
    assert too_many.status_code == 422
    bad_rating = client.post(
        "/v1/unique/review-trust",
        json={"reviews": [{"rating": 6, "text": "ok"}]},
        headers=auth_headers,
    )
    assert bad_rating.status_code == 422
    future = client.post(
        "/v1/unique/review-trust",
        json={
            "reviews": [
                {
                    "rating": 5,
                    "text": "ok",
                    "reviewed_at": "2999-01-01T00:00:00Z",
                }
            ]
        },
        headers=auth_headers,
    )
    assert future.status_code == 422
    extra = client.post(
        "/v1/unique/review-trust",
        json={
            "reviews": [{"rating": 5, "text": "ok", "author": "koi"}]
        },
        headers=auth_headers,
    )
    assert extra.status_code == 422


def test_review_trust_rate_limit(client, auth_headers, monkeypatch):
    _fake_core(
        monkeypatch,
        analyze_review_trust=lambda payload: {
            "reviews_analyzed": 1,
            "trust_score": 80,
            "trust_level": "high",
            "verdict_hi": "Theek lagta hai",
            "signals": [],
            "caveat_hi": "Sample chhota hai",
        },
    )
    monkeypatch.setattr(
        get_settings(), "MAX_REVIEW_TRUST_PER_USER_PER_DAY", 1
    )
    payload = {"reviews": [{"rating": 4, "text": "Achha hai"}]}
    first = client.post(
        "/v1/unique/review-trust", json=payload, headers=auth_headers
    )
    second = client.post(
        "/v1/unique/review-trust", json=payload, headers=auth_headers
    )
    assert first.status_code == 200
    assert second.status_code == 429


# --------------------------------------------------------------- price guardian


def test_price_guardian_uses_only_accepted_history(
    client, auth_headers, db_session, monkeypatch
):
    listing = _make_listing(db_session)
    captured = {}

    def fake_guardian(payload):
        captured.update(payload)
        return {
            "advice": "watch",
            "confidence": "medium",
            "fake_discount_suspected": True,
            "fake_discount_signals": [
                "Keemat pehle badhai, phir discount dikhaya"
            ],
            "reasons_hi": ["History me achanak uchhaal hai"],
            "suggested_target_price": "9500.00",
        }

    _fake_core(monkeypatch, analyze_price_guardian=fake_guardian)
    response = client.get(
        f"/v1/listings/{listing.id}/price-guardian"
        "?claimed_mrp=20000&claimed_discount_percent=50",
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["observation_count"] == 3  # pending/rejected nahi gine
    assert Decimal(body["current_price"]) == Decimal("9999.00")
    assert Decimal(body["lowest_price"]) == Decimal("9999.00")
    assert Decimal(body["highest_price"]) == Decimal("15000.00")
    assert body["fake_discount_suspected"] is True
    assert body["history_source"] == "accepted_price_observations"
    assert [h["price"] for h in captured["history"]] == [
        "12000.00",
        "15000.00",
        "9999.00",
    ]
    missing = client.get(
        f"/v1/listings/{uuid.uuid4()}/price-guardian",
        headers=auth_headers,
    )
    assert missing.status_code == 404


def test_price_guardian_alert_owner_scoped_duplicate_and_cap(
    client, auth_headers, db_session
):
    listing = _make_listing(db_session)
    other_headers = _second_user(db_session)
    created = client.post(
        f"/v1/listings/{listing.id}/price-guardian/alert",
        json={"target_price": "9000.00"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["alert"]["status"] == "active"
    duplicate = client.post(
        f"/v1/listings/{listing.id}/price-guardian/alert",
        json={"target_price": "8000.00"},
        headers=auth_headers,
    )
    assert duplicate.status_code == 409
    # Dusra user apna alert laga sakta hai; pehle ka alert use nahi mila.
    other = client.post(
        f"/v1/listings/{listing.id}/price-guardian/alert",
        json={"target_price": "8500.00"},
        headers=other_headers,
    )
    assert other.status_code == 201
    assert other.json()["alert"]["id"] != created.json()["alert"]["id"]
    missing = client.post(
        f"/v1/listings/{uuid.uuid4()}/price-guardian/alert",
        json={"target_price": "100.00"},
        headers=auth_headers,
    )
    assert missing.status_code == 404
    invalid = client.post(
        f"/v1/listings/{listing.id}/price-guardian/alert",
        json={"target_price": "-5"},
        headers=auth_headers,
    )
    assert invalid.status_code == 422


# --------------------------------------------------------------- form saathi: anjaana form 1


LIBRARY_FIELDS = [
    {"label": "Member ka poora naam", "field_type": "text", "required": True},
    {"label": "Mobile number", "field_type": "phone", "required": True},
    {
        "label": "Pasandeeda kitaab category",
        "field_type": "select",
        "required": True,
        "options": ["Kahani", "Science", "History"],
        "sensitive": False,
    },
    {
        "label": "Guardian email (agar hai)",
        "field_type": "email",
        "required": False,
    },
]


def test_generic_unknown_form_library_full_confirmation_loop(
    client, auth_headers, db_session
):
    created = client.post(
        "/v1/form-saathi/sessions",
        json={
            "fields": LIBRARY_FIELDS,
            "form_title": "Library Membership Form",
            "source_url": "https://library.example.org/join?token=raaz",
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    session_id = body["id"]
    assert body["template_id"] == "custom"
    assert body["source_url"] == "https://library.example.org/join"
    assert "raaz" not in created.text
    assert body["current_question"]["position"] == 1
    assert "batao" in body["current_question"]["question_hi"]

    # Jawab final nahi: confirmation par ruka, answered_count 0.
    answered = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json={"value": PLAIN_NAME},
        headers=auth_headers,
    )
    assert answered.status_code == 200
    pending = answered.json()
    assert pending["status"] == "awaiting_field_confirmation"
    assert pending["answered_count"] == 0
    assert pending["pending_confirmation"]["masked_value"] == "R***"
    assert "Sahi hai" in pending["pending_confirmation"]["prompt_hi"]
    assert PLAIN_NAME not in answered.text

    # Confirmation pending me dusra jawab 409.
    blocked = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json={"value": "kuch aur"},
        headers=auth_headers,
    )
    assert blocked.status_code == 409

    # Na bola: wahi field dobara.
    rejected = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-field",
        json={"confirmed": False},
        headers=auth_headers,
    )
    assert rejected.json()["status"] == "in_progress"
    assert rejected.json()["current_question"]["position"] == 1
    assert rejected.json()["answered_count"] == 0

    # Dobara jawab + haan: field final, agli field.
    after_name = _answer_and_confirm(
        client, auth_headers, session_id, PLAIN_NAME
    )
    assert after_name["answered_count"] == 1
    assert after_name["current_question"]["field_type"] == "phone"
    assert PLAIN_NAME not in str(after_name)

    after_mobile = _answer_and_confirm(
        client, auth_headers, session_id, PLAIN_MOBILE
    )
    assert PLAIN_MOBILE not in str(after_mobile)
    assert after_mobile["masked_answers"][
        after_mobile["fields"][1]["field_id"]
    ] == "********10"

    after_category = _answer_and_confirm(
        client, auth_headers, session_id, "science"
    )
    assert after_category["current_question"]["required"] is False

    # Optional skip bhi confirmation se guzarta hai.
    skipped = _answer_and_confirm(
        client, auth_headers, session_id, skip=True
    )
    assert skipped["status"] == "awaiting_submit_confirmation"
    assert skipped["ready_to_submit"] is False
    assert skipped["confirmation_phrase"] == "HAAN SUBMIT KARO"

    # Bina/galat phrase 409, ready kabhi nahi.
    for phrase in ["", "haan", "HAAN SUBMIT"]:
        wrong = client.post(
            f"/v1/form-saathi/sessions/{session_id}/confirm-submit",
            json={"confirmation_phrase": phrase},
            headers=auth_headers,
        )
        assert wrong.status_code == 409
        state = client.get(
            f"/v1/form-saathi/sessions/{session_id}",
            headers=auth_headers,
        ).json()
        assert state["ready_to_submit"] is False

    ready = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-submit",
        json={"confirmation_phrase": "HAAN SUBMIT KARO"},
        headers=auth_headers,
    )
    assert ready.status_code == 200, ready.text
    ready_body = ready.json()
    assert ready_body["status"] == "ready_to_submit"
    assert ready_body["ready_to_submit"] is True
    assert ready_body["external_submit_done"] is False
    assert PLAIN_NAME not in ready.text
    assert PLAIN_MOBILE not in ready.text

    # PII at rest: ciphertext me plain nahi, decrypt sirf andar.
    row = db_session.get(FormSaathiSession, uuid.UUID(session_id))
    assert row.answers_encrypted.startswith("v1:")
    assert PLAIN_NAME not in row.answers_encrypted
    assert PLAIN_MOBILE not in row.answers_encrypted
    plain = decrypt_answers(
        row.answers_encrypted,
        user_id=row.user_id,
        session_id=row.id,
        template_id=row.template_id,
    )
    assert PLAIN_NAME in plain.values()
    assert f"+91{PLAIN_MOBILE}" in plain.values()
    # Tamper pakda jata hai.
    tampered = row.answers_encrypted[:-4] + "AAAA"
    with pytest.raises(FormDecryptionError):
        decrypt_answers(
            tampered,
            user_id=row.user_id,
            session_id=row.id,
            template_id=row.template_id,
        )


def test_form_other_user_404_and_validation(
    client, auth_headers, db_session
):
    other_headers = _second_user(db_session)
    created = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=auth_headers,
    )
    session_id = created.json()["id"]
    for method, path, payload in [
        ("GET", f"/v1/form-saathi/sessions/{session_id}", None),
        (
            "POST",
            f"/v1/form-saathi/sessions/{session_id}/answer",
            {"value": "x"},
        ),
        (
            "POST",
            f"/v1/form-saathi/sessions/{session_id}/confirm-submit",
            {"confirmation_phrase": "HAAN SUBMIT KARO"},
        ),
    ]:
        response = client.request(
            method, path, json=payload, headers=other_headers
        )
        assert response.status_code == 404

    # Adhoora form submit-ready 409, pending bina confirm-field 409.
    early_submit = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-submit",
        json={"confirmation_phrase": "HAAN SUBMIT KARO"},
        headers=auth_headers,
    )
    assert early_submit.status_code == 409
    early_confirm = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-field",
        json={"confirmed": True},
        headers=auth_headers,
    )
    assert early_confirm.status_code == 409
    # Zaroori field skip 422.
    skip_required = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json={"skip": True},
        headers=auth_headers,
    )
    assert skip_required.status_code == 422

    # Credential field kabhi collect nahi.
    credential = client.post(
        "/v1/form-saathi/sessions",
        json={
            "fields": [
                {"label": "Apna password likho", "field_type": "text"}
            ]
        },
        headers=auth_headers,
    )
    assert credential.status_code == 422
    # http source_url 422, 51 fields 422.
    bad_url = client.post(
        "/v1/form-saathi/sessions",
        json={
            "fields": LIBRARY_FIELDS,
            "source_url": "http://example.com/form",
        },
        headers=auth_headers,
    )
    assert bad_url.status_code == 422
    too_many = client.post(
        "/v1/form-saathi/sessions",
        json={
            "fields": [
                {"label": f"Field {i}", "field_type": "text"}
                for i in range(51)
            ]
        },
        headers=auth_headers,
    )
    assert too_many.status_code == 422


def test_form_answer_type_validation(client, auth_headers):
    created = client.post(
        "/v1/form-saathi/sessions",
        json={
            "fields": [
                {"label": "Email pata", "field_type": "email"},
                {
                    "label": "Course chuno",
                    "field_type": "select",
                    "options": ["BSc", "BCom"],
                },
            ]
        },
        headers=auth_headers,
    )
    session_id = created.json()["id"]
    bad_email = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json={"value": "ye-email-nahi-hai"},
        headers=auth_headers,
    )
    assert bad_email.status_code == 422
    assert "ye-email-nahi-hai" not in bad_email.text
    _answer_and_confirm(client, auth_headers, session_id, PLAIN_EMAIL)
    bad_option = client.post(
        f"/v1/form-saathi/sessions/{session_id}/answer",
        json={"value": "MBBS"},
        headers=auth_headers,
    )
    assert bad_option.status_code == 422


def test_form_template_fixture_core(client, auth_headers, monkeypatch):
    _fake_core(
        monkeypatch,
        get_form_template=lambda template_id: {
            "form_title": "College Admission",
            "confirmation_phrase": "HAAN SUBMIT KARO",
            "fields": [
                {"label": "Student naam", "field_type": "text"},
                {"label": "Mobile", "field_type": "phone"},
            ],
        },
    )
    created = client.post(
        "/v1/form-saathi/sessions",
        json={"template_id": "college"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["template_id"] == "college"
    assert created.json()["total_fields"] == 2


def test_form_encryption_not_configured_503(
    client, auth_headers, monkeypatch
):
    monkeypatch.setattr(
        "app.services.unique_service.encryption_configured", lambda: False
    )
    response = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=auth_headers,
    )
    assert response.status_code == 503
    assert (
        response.json()["error"]["code"]
        == "FORM_ENCRYPTION_NOT_CONFIGURED"
    )


# --------------------------------------------------------------- study + anjaana form 2


HOSTEL_FIELDS = [
    {"label": "Hostel room number", "field_type": "number"},
    {"label": "Shikayat ki date", "field_type": "date"},
    {
        "label": "Shikayat ka varnan",
        "field_type": "textarea",
        "required": True,
    },
    {
        "label": "Warden ko pehle bataya?",
        "field_type": "checkbox",
        "required": False,
        "sensitive": False,
    },
]


def test_study_then_unknown_hostel_form_and_feedback_memory(
    client, auth_headers, db_session
):
    other_headers = _second_user(db_session)
    study = client.post(
        "/v1/unique/study-sessions",
        json={
            "title": "Hostel shikayat page",
            "description": (
                "Ye naya page hai jahan hostel ki shikayat bharni hai. "
                f"Mera number {PLAIN_MOBILE} hai, page par room number, "
                "date aur varnan manga gaya hai."
            ),
            "source_url": "https://hostel.example.edu/complaint?x=1",
            "fields": HOSTEL_FIELDS,
        },
        headers=auth_headers,
    )
    assert study.status_code == 201, study.text
    study_body = study.json()
    assert study_body["learning_mode"] == "rules_fallback"
    assert study_body["model_trained"] is False
    assert study_body["model_used"] is False
    assert study_body["memory_linked"] is False  # consent nahi hai
    assert PLAIN_MOBILE not in study.text
    assert len(study_body["plan"]) == 6
    study_id = study_body["id"]

    other_get = client.get(
        f"/v1/unique/study-sessions/{study_id}", headers=other_headers
    )
    assert other_get.status_code == 404

    # Form study ke fields se chalta hai (dusra anjaana form).
    created = client.post(
        "/v1/form-saathi/sessions",
        json={"study_session_id": study_id},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    assert created.json()["template_id"] == "study"
    assert created.json()["total_fields"] == 4
    _answer_and_confirm(client, auth_headers, session_id, "204")
    _answer_and_confirm(client, auth_headers, session_id, "20/12/2026")
    _answer_and_confirm(
        client,
        auth_headers,
        session_id,
        "Room me paani nahi aa raha, kal se dikkat hai",
    )
    done = _answer_and_confirm(client, auth_headers, session_id, "haan")
    assert done["status"] == "awaiting_submit_confirmation"
    ready = client.post(
        f"/v1/form-saathi/sessions/{session_id}/confirm-submit",
        json={"confirmation_phrase": "HAAN SUBMIT KARO"},
        headers=auth_headers,
    )
    assert ready.json()["ready_to_submit"] is True

    # Feedback: incorrect bina detail 422, detail ke saath save,
    # model train ka daava nahi.
    bad_feedback = client.post(
        f"/v1/unique/study-sessions/{study_id}/feedback",
        json={"verdict": "incorrect"},
        headers=auth_headers,
    )
    assert bad_feedback.status_code == 422
    feedback = client.post(
        f"/v1/unique/study-sessions/{study_id}/feedback",
        json={
            "verdict": "incorrect",
            "correction": f"Room number pehle poochhna tha {PLAIN_MOBILE}",
        },
        headers=auth_headers,
    )
    assert feedback.status_code == 200, feedback.text
    assert feedback.json()["model_trained"] is False
    assert PLAIN_MOBILE not in feedback.text
    other_feedback = client.post(
        f"/v1/unique/study-sessions/{study_id}/feedback",
        json={"verdict": "correct"},
        headers=other_headers,
    )
    assert other_feedback.status_code == 404


def test_study_memory_link_only_with_consent(
    client, auth_headers, db_session
):
    user_id = _user_id(db_session, auth_headers)
    db_session.add(
        MemoryConsent(user_id=user_id, memory_enabled=True)
    )
    db_session.commit()
    study = client.post(
        "/v1/unique/study-sessions",
        json={
            "title": "Ration card sudhaar page",
            "description": "Naya page hai, naam aur pata sudharna hai",
            "fields": [
                {"label": "Parivar mukhiya naam", "field_type": "text"}
            ],
        },
        headers=auth_headers,
    )
    assert study.status_code == 201, study.text
    assert study.json()["memory_linked"] is True
    memories = db_session.scalars(
        select(UserMemory).where(UserMemory.user_id == user_id)
    ).all()
    assert len(memories) == 1
    assert "Ration card" in memories[0].value


# --------------------------------------------------------------- privacy / retention / health / config


def test_privacy_export_masked_and_account_erasure(
    client, auth_headers, db_session
):
    other_headers = _second_user(db_session)
    created = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=auth_headers,
    )
    session_id = created.json()["id"]
    _answer_and_confirm(client, auth_headers, session_id, PLAIN_NAME)
    study = client.post(
        "/v1/unique/study-sessions",
        json={
            "title": "Library page study",
            "description": f"Library form hai, number {PLAIN_MOBILE}",
            "fields": LIBRARY_FIELDS,
        },
        headers=auth_headers,
    )
    assert study.status_code == 201
    other_form = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=other_headers,
    )
    assert other_form.status_code == 201

    export = client.get("/v1/privacy/export", headers=auth_headers)
    assert export.status_code == 200
    assert PLAIN_NAME not in export.text
    assert PLAIN_MOBILE not in export.text
    sections = export.json()["sections"]
    form_section = sections["form_saathi_sessions"]
    assert form_section["total"] == 1
    assert "answers_encrypted" not in str(form_section)
    assert sections["study_sessions"]["total"] == 1
    assert "description_hash" not in str(sections["study_sessions"])

    deleted = client.request(
        "DELETE",
        "/v1/privacy/account",
        json={"confirmation": "DELETE_MY_ACCOUNT"},
        headers=auth_headers,
    )
    assert deleted.status_code == 200, deleted.text
    counts = deleted.json()["deleted_counts"]
    assert counts["form_saathi_sessions"] == 1
    assert counts["study_sessions"] == 1
    assert (
        db_session.get(FormSaathiSession, uuid.UUID(session_id)) is None
    )
    # Dusre user ka form bacha raha.
    other_state = client.get(
        f"/v1/form-saathi/sessions/{other_form.json()['id']}",
        headers=other_headers,
    )
    assert other_state.status_code == 200


def test_retention_deletes_old_incomplete_ready_and_study(
    client, auth_headers, db_session
):
    created = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=auth_headers,
    )
    old_id = uuid.UUID(created.json()["id"])
    fresh = client.post(
        "/v1/form-saathi/sessions",
        json={"fields": LIBRARY_FIELDS},
        headers=auth_headers,
    )
    fresh_id = uuid.UUID(fresh.json()["id"])
    study = client.post(
        "/v1/unique/study-sessions",
        json={
            "title": "Purana study",
            "description": "Purana varnan",
            "fields": LIBRARY_FIELDS,
        },
        headers=auth_headers,
    )
    study_id = uuid.UUID(study.json()["id"])
    long_ago = datetime.now(timezone.utc) - timedelta(days=200)
    db_session.execute(
        update(FormSaathiSession)
        .where(FormSaathiSession.id == old_id)
        .values(updated_at=long_ago)
    )
    db_session.execute(
        update(StudySession)
        .where(StudySession.id == study_id)
        .values(updated_at=long_ago)
    )
    db_session.commit()
    result = MaintenanceService().run_cleanup_job(db_session)
    assert result.deleted_form_saathi_sessions >= 1
    assert result.deleted_study_sessions >= 1
    db_session.expire_all()
    assert db_session.get(FormSaathiSession, old_id) is None
    assert db_session.get(FormSaathiSession, fresh_id) is not None
    assert db_session.get(StudySession, study_id) is None


def test_health_unique_block_without_secret(client):
    response = client.get("/health")
    assert response.status_code == 200
    unique = response.json()["unique"]
    assert unique["form_saathi_encryption_configured"] is True
    assert unique["form_saathi_generic_fields_available"] is True
    assert unique["study_learning_mode"] == "rules_fallback"
    assert unique["study_model_trained"] is False
    assert "FORM_SAATHI_ENCRYPTION_KEY" not in response.text


def test_config_form_key_fail_closed():
    base = {
        "ENV": "production",
        "JOB_SECRET": "x" * 40,
        "DATABASE_URL": "postgresql+psycopg://u:p@db.internal:5432/saarthi",
        "AI_PROVIDER": "gemini",
        "GEMINI_API_KEY": "test-key-not-real",
        "AI_RUNTIME_ENABLED": True,
        "AI_RUNTIME_PROVIDER": "local",
    }
    # Key na ho: app config banta hai par feature band (503) rehta hai,
    # haalat health me dikhti hai — plain store kabhi nahi.
    without_key = Settings(
        _env_file=None, **base, FORM_SAATHI_ENCRYPTION_KEY=None
    )
    assert without_key.form_saathi_encryption_configured is False
    # Galat roop ki key: aadha-config, app start hi nahi hogi.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            **base,
            FORM_SAATHI_ENCRYPTION_KEY="ye-32-byte-key-nahi-hai",
        )
    with_key = Settings(
        _env_file=None,
        **base,
        FORM_SAATHI_ENCRYPTION_KEY=(
            "dGVzdC1vbmx5LWZvcm0tc2FhdGhpLWtleS0zMmJ5dGU"
        ),
    )
    assert with_key.form_saathi_encryption_configured is True
    # Secret repr me kabhi nahi.
    assert "dGVzdC1vbmx5" not in repr(with_key)


def test_core_adapter_contract_names():
    # Adapter contract ke naam pakke hain taaki parent integration
    # me core module judte hi wiring chal jaye.
    assert core_adapter._MODULES["review_trust"] == (
        "shopping_ai.review_trust",
        "analyze_review_trust",
    )
    assert core_adapter._MODULES["price_guardian"] == (
        "shopping_ai.price_guardian",
        "analyze_price_guardian",
    )
    assert core_adapter._MODULES["form_saathi_template"] == (
        "shopping_ai.form_saathi",
        "template_fields",
    )


def test_real_core_wiring_when_core_present(
    client, auth_headers, db_session
):
    """Asal ai core juda ho to teeno flow bina fixture ke chalein.
    Core na ho to skip — 503 wala proof upar alag se hai."""
    available = core_adapter.availability()
    if not all(available.values()):
        pytest.skip(f"core abhi juda nahi: {available}")
    reviews = [
        {
            "rating": 5,
            "text": "bahut badhiya product hai paisa vasool",
            "verified_purchase": True,
            "reviewed_at": "2026-12-01T10:00:00Z",
        }
        for _ in range(6)
    ]
    trust = client.post(
        "/v1/unique/review-trust",
        json={"reviews": reviews},
        headers=auth_headers,
    )
    assert trust.status_code == 200, trust.text
    assert trust.json()["trust_score"] is not None
    assert trust.json()["signals"]
    assert trust.json()["signals"][0]["certainty"] in {
        "shak",
        "pakka_sanket",
    }

    listing = _make_listing(db_session)
    guardian = client.get(
        f"/v1/listings/{listing.id}/price-guardian"
        "?claimed_mrp=20000&claimed_discount_percent=50",
        headers=auth_headers,
    )
    assert guardian.status_code == 200, guardian.text
    assert guardian.json()["advice"] in {
        "buy_now",
        "wait",
        "watch",
        "insufficient_data",
    }
    assert guardian.json()["guardian_note_hi"]

    template = client.post(
        "/v1/form-saathi/sessions",
        json={"template_id": "college"},
        headers=auth_headers,
    )
    assert template.status_code == 201, template.text
    field_types = [f["field_type"] for f in template.json()["fields"]]
    assert "phone" in field_types  # core mobile -> backend phone
    assert "pincode" in field_types
