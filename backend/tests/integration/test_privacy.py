"""Privacy portion tests: account delete, consent record, data export.

Har test me do users hain — ek ka data mit te / export hote waqt
dusre ka data bilkul safe rehna chahiye, shared listing samet.
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.alert import AlertNotification, PriceAlert
from app.models.brain import Feedback, MemoryConsent, UserMemory
from app.models.context import RejectedProduct, ShoppingContext
from app.models.privacy import ConsentEvent
from app.models.product import Listing, PriceObservation, ProductSnapshot
from app.models.review import ReviewSummary
from app.models.session import (
    AIConversation,
    AIDispatch,
    AIEvent,
    Message,
)
from app.models.session import (
    Session as ChatSession,
)
from app.models.usage import UsageCounter
from app.models.user import AuthToken, ExternalIdentity, User
from app.models.workflow import (
    WorkflowPendingAction,
    WorkflowRun,
    WorkflowToolContext,
)
from app.services.auth_service import AuthService

OWNER_MODELS = [
    ConsentEvent,
    MemoryConsent,
    UserMemory,
    Feedback,
    WorkflowPendingAction,
    WorkflowToolContext,
    WorkflowRun,
    AlertNotification,
    PriceAlert,
    ShoppingContext,
    PriceObservation,
    ProductSnapshot,
    AIDispatch,
    AIEvent,
    AIConversation,
    Message,
    ChatSession,
    UsageCounter,
    AuthToken,
    ExternalIdentity,
]


def _register(client, db_session):
    token = client.post("/v1/auth/register").json()["access_token"]
    user = AuthService().authenticate_token(db_session, token)
    return {"Authorization": f"Bearer {token}"}, token, user.id


def _seed(db, user_id, marker, listing):
    """Ek user ki har owner table me ek row, marker ke saath."""
    now = datetime.now(timezone.utc)
    session = ChatSession(user_id=user_id, title=f"{marker} session")
    db.add(session)
    db.flush()
    context = ShoppingContext(
        user_id=user_id,
        session_id=session.id,
        budget_max=Decimal("5000"),
        preferences={"marker": marker},
    )
    alert = PriceAlert(
        user_id=user_id, listing_id=listing.id, target_price=Decimal("90")
    )
    workflow = WorkflowRun(
        user_id=user_id,
        workflow_key=f"{marker}-workflow",
        skill="shopping",
        intent="buy",
        goal=f"{marker} goal",
        status="paused",
        state_json='{"step": 1}',
    )
    db.add_all([context, alert, workflow])
    db.flush()
    db.add_all(
        [
            ExternalIdentity(
                issuer="https://identity.example.test",
                subject=f"{marker}-subject",
                user_id=user_id,
            ),
            MemoryConsent(user_id=user_id, memory_enabled=True, consented_at=now),
            ConsentEvent(
                user_id=user_id,
                consent_type="memory",
                action="granted",
                previous_enabled=False,
                new_enabled=True,
            ),
            UserMemory(
                user_id=user_id,
                kind="preference",
                key="pasand_rang",
                value=f"{marker} rang",
            ),
            Feedback(user_id=user_id, verdict="correct", user_message=f"{marker} fb"),
            WorkflowToolContext(
                workflow_run_id=workflow.id,
                user_id=user_id,
                context_json=f'{{"marker": "{marker}"}}',
            ),
            WorkflowPendingAction(
                workflow_run_id=workflow.id,
                user_id=user_id,
                step_id="step-1",
                tool="open_offer",
                status="pending",
                command_json='{"index": 0}',
                expires_at=now + timedelta(minutes=30),
            ),
            AlertNotification(
                alert_id=alert.id,
                user_id=user_id,
                arm_count=1,
                payload={"marker": marker},
            ),
            RejectedProduct(
                context_id=context.id, listing_id=listing.id, reason=marker
            ),
            ProductSnapshot(
                user_id=user_id,
                listing_id=listing.id,
                captured_price=Decimal("100"),
                availability="in_stock",
                missing_fields=[],
            ),
            PriceObservation(
                listing_id=listing.id,
                user_id=user_id,
                price=Decimal("100"),
                in_stock=True,
            ),
            Message(
                session_id=session.id,
                user_id=user_id,
                role="user",
                content=f"{marker} message",
                request_id=f"{marker}-req",
            ),
            AIConversation(
                conversation_id=f"{marker}-conv",
                user_id=user_id,
                session_id=session.id,
                version=1,
                schema_version=1,
                checkpoint=f"{marker} checkpoint",
            ),
            AIEvent(
                conversation_id=f"{marker}-conv",
                event_id=f"{marker}-event",
                user_id=user_id,
                session_id=session.id,
                payload_hash="a" * 64,
                expected_version=0,
                status="complete",
                lease_token=uuid.uuid4(),
                lease_until=now,
                result={"marker": marker},
            ),
            AIDispatch(
                dispatch_id=f"{marker}-dispatch",
                conversation_id=f"{marker}-conv",
                user_id=user_id,
                session_id=session.id,
                kind="browser",
                payload={"marker": marker},
                origin="https://www.amazon.in",
                version=1,
                deadline_at=now + timedelta(minutes=5),
            ),
            ReviewSummary(
                listing_id=listing.id,
                reviews_hash=hashlib.sha256(marker.encode()).hexdigest(),
                sample_size=3,
                average_rating_in_sample=Decimal("4.00"),
                summary={"owner_id": str(user_id), "marker": marker},
            ),
            UsageCounter(user_id=user_id, day=now.date(), key="ai_daily", count=3),
        ]
    )
    db.commit()
    return {"session_id": session.id, "workflow_id": workflow.id}


def _count(db, model, user_id):
    return db.scalar(
        select(func.count()).select_from(model).where(model.user_id == user_id)
    )


def _listing(db):
    listing = Listing(
        retailer="amazon",
        retailer_product_id=uuid.uuid4().hex,
        title="Shared listing",
        url="https://www.amazon.in/dp/example",
    )
    db.add(listing)
    db.commit()
    return listing


# -- account delete --------------------------------------------------------


def test_account_delete_requires_auth_and_explicit_confirmation(client, db_session):
    headers, _, _ = _register(client, db_session)
    assert (
        client.request(
            "DELETE",
            "/v1/privacy/account",
            json={"confirmation": "DELETE_MY_ACCOUNT"},
        ).status_code
        == 401
    )
    for body in (
        {},
        {"confirmation": "delete_my_account"},
        {"confirmation": "DELETE"},
        {"confirmation": True},
        {"confirmation": "DELETE_MY_ACCOUNT", "user_id": "someone-else"},
    ):
        assert (
            client.request(
                "DELETE", "/v1/privacy/account", headers=headers, json=body
            ).status_code
            == 422
        ), body
    # Galat confirmation par account bilkul safe hai.
    assert client.get("/v1/auth/usage", headers=headers).status_code == 200


def test_account_delete_removes_everything_own_and_spares_other(client, db_session):
    owner_headers, _, owner_id = _register(client, db_session)
    other_headers, _, other_id = _register(client, db_session)
    listing = _listing(db_session)
    _seed(db_session, owner_id, "ownmarker", listing)
    _seed(db_session, other_id, "othmarker", listing)
    for model in OWNER_MODELS:
        assert _count(db_session, model, owner_id) >= 1, model.__tablename__

    response = client.request(
        "DELETE",
        "/v1/privacy/account",
        headers=owner_headers,
        json={"confirmation": "DELETE_MY_ACCOUNT"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] is True
    assert body["external_identity_provider_account_deleted"] is False
    assert "does not delete" in body["notice"]
    assert "fresh, empty" in body["notice"]
    assert body["deleted_counts"]["users"] == 1
    assert body["deleted_counts"]["external_identities"] == 1
    assert body["deleted_counts"]["consent_events"] == 1
    assert body["deleted_counts"]["usage_counters"] == 1

    # Apna sab gaya, identity samet; token ab kaam nahi karta.
    db_session.expire_all()
    assert db_session.get(User, owner_id) is None
    for model in OWNER_MODELS:
        assert _count(db_session, model, owner_id) == 0, model.__tablename__
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(ReviewSummary)
            .where(ReviewSummary.summary["owner_id"].astext == str(owner_id))
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(RejectedProduct)
            .join(
                ShoppingContext,
                RejectedProduct.context_id == ShoppingContext.id,
            )
            .where(ShoppingContext.user_id == owner_id)
        )
        == 0
    )
    assert client.get("/v1/auth/usage", headers=owner_headers).status_code == 401
    assert client.get("/v1/privacy/export", headers=owner_headers).status_code == 401

    # Dusra user aur shared listing bilkul safe.
    assert db_session.get(User, other_id) is not None
    assert db_session.get(Listing, listing.id) is not None
    for model in OWNER_MODELS:
        assert _count(db_session, model, other_id) >= 1, model.__tablename__
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(ReviewSummary)
            .where(ReviewSummary.summary["owner_id"].astext == str(other_id))
        )
        == 1
    )
    assert client.get("/v1/auth/usage", headers=other_headers).status_code == 200
    assert client.get("/v1/memory", headers=other_headers).status_code == 200


def test_account_delete_is_atomic_on_failure(client, db_session):
    from app.services.privacy_service import PrivacyService

    _, _, owner_id = _register(client, db_session)
    listing = _listing(db_session)
    _seed(db_session, owner_id, "ownmarker", listing)

    original_execute = db_session.execute
    calls = {"n": 0}

    def flaky_execute(stmt, *args, **kwargs):
        calls["n"] += 1
        # Lock + kuch deletes ke baad beech me failure.
        if calls["n"] == 6:
            raise RuntimeError("simulated mid-delete failure")
        return original_execute(stmt, *args, **kwargs)

    db_session.execute = flaky_execute
    try:
        with pytest.raises(RuntimeError):
            PrivacyService().delete_account(db_session, owner_id)
    finally:
        db_session.execute = original_execute
    # Rollback: aadha mita account nahi bacha.
    db_session.expire_all()
    assert db_session.get(User, owner_id) is not None
    for model in OWNER_MODELS:
        assert _count(db_session, model, owner_id) >= 1, model.__tablename__


# -- consent record ----------------------------------------------------------


def test_consent_events_record_grant_revoke_and_cleanup(client, db_session):
    headers, _, _ = _register(client, db_session)
    other_headers, _, _ = _register(client, db_session)

    def consent(enabled, delete_existing=False, hdrs=headers):
        return client.post(
            "/v1/memory/consent",
            headers=hdrs,
            json={
                "memory_enabled": enabled,
                "delete_existing": delete_existing,
            },
        )

    assert consent(True).json()["memory_enabled"] is True
    created = client.post(
        "/v1/memory",
        headers=headers,
        json={"kind": "preference", "key": "pasand_rang", "value": "neela"},
    )
    assert created.status_code == 201, created.text

    # Consent band, delete_existing nahi: yaad padi hai par istemal band.
    assert consent(False).json()["deleted_memories"] == 0
    assert len(client.get("/v1/memory", headers=headers).json()) == 1
    context = client.get(
        "/v1/memory/context", headers=headers, params={"q": "rang"}
    ).json()
    assert context["memory_enabled"] is False
    assert context["items"] == []
    blocked = client.post(
        "/v1/memory",
        headers=headers,
        json={"kind": "preference", "key": "budget", "value": "5000"},
    )
    assert blocked.status_code == 403

    # Consent band + delete_existing: purani yaad pakka saaf.
    revoked = consent(False, delete_existing=True)
    assert revoked.json()["deleted_memories"] == 1
    assert client.get("/v1/memory", headers=headers).json() == []
    assert consent(True).json()["memory_enabled"] is True

    page = client.get("/v1/privacy/consent-events", headers=headers)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 4
    assert body["has_more"] is False
    assert [e["action"] for e in body["items"]] == [
        "granted",
        "revoked",
        "revoked",
        "granted",
    ]
    cleanup_event = body["items"][1]
    assert cleanup_event["consent_type"] == "memory"
    assert cleanup_event["delete_existing"] is True
    assert cleanup_event["deleted_count"] == 1
    assert cleanup_event["previous_enabled"] is False
    assert cleanup_event["new_enabled"] is False
    assert body["items"][3]["previous_enabled"] is False
    assert body["items"][3]["new_enabled"] is True

    # Pagination aur filter, cap ke saath.
    first = client.get(
        "/v1/privacy/consent-events",
        headers=headers,
        params={"limit": 2, "offset": 0},
    ).json()
    assert len(first["items"]) == 2 and first["has_more"] is True
    rest = client.get(
        "/v1/privacy/consent-events",
        headers=headers,
        params={"limit": 2, "offset": 2},
    ).json()
    assert len(rest["items"]) == 2 and rest["has_more"] is False
    assert {e["id"] for e in first["items"]}.isdisjoint(
        {e["id"] for e in rest["items"]}
    )
    filtered = client.get(
        "/v1/privacy/consent-events",
        headers=headers,
        params={"consent_type": "cloud_processing"},
    ).json()
    assert filtered["total"] == 0 and filtered["items"] == []
    assert (
        client.get(
            "/v1/privacy/consent-events",
            headers=headers,
            params={"limit": 201},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/v1/privacy/consent-events",
            headers=headers,
            params={"consent_type": "bogus"},
        ).status_code
        == 422
    )

    # Dusre user ko apna record hi milega (khaali), pehle ka nahi.
    other_page = client.get("/v1/privacy/consent-events", headers=other_headers).json()
    assert other_page["total"] == 0
    assert client.get("/v1/privacy/consent-events").status_code == 401


def test_data_erasure_also_clears_consent_history(client, db_session):
    headers, _, _ = _register(client, db_session)
    client.post("/v1/memory/consent", headers=headers, json={"memory_enabled": True})
    assert (
        client.get("/v1/privacy/consent-events", headers=headers).json()["total"] == 1
    )
    erased = client.request(
        "DELETE", "/v1/auth/data", headers=headers, json={"confirm": True}
    )
    assert erased.status_code == 204
    assert (
        client.get("/v1/privacy/consent-events", headers=headers).json()["total"] == 0
    )
    # Account phir bhi zinda hai — ye account delete nahi hai.
    assert client.get("/v1/auth/usage", headers=headers).status_code == 200


# -- data export -------------------------------------------------------------


def _all_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _all_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _all_keys(item)


def test_export_contains_only_own_data_with_caps_and_headers(client, db_session):
    owner_headers, owner_token, owner_id = _register(client, db_session)
    other_headers, _, other_id = _register(client, db_session)
    listing = _listing(db_session)
    _seed(db_session, owner_id, "ownmarker", listing)
    _seed(db_session, other_id, "othmarker", listing)
    # Cap test ke liye dusri yaad.
    db_session.add(
        UserMemory(
            user_id=owner_id,
            kind="preference",
            key="budget",
            value="ownmarker budget",
        )
    )
    db_session.commit()
    token_hash = db_session.scalar(
        select(AuthToken.token_hash).where(AuthToken.user_id == owner_id)
    )

    assert client.get("/v1/privacy/export").status_code == 401
    assert (
        client.get(
            "/v1/privacy/export", headers=owner_headers, params={"limit": 0}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/v1/privacy/export",
            headers=owner_headers,
            params={"limit": 1001},
        ).status_code
        == 422
    )

    response = client.get(
        "/v1/privacy/export", headers=owner_headers, params={"limit": 1}
    )
    assert response.status_code == 200, response.text
    disposition = response.headers["Content-Disposition"]
    assert disposition.startswith("attachment;")
    assert "vaani-data-export-" in disposition
    assert ".json" in disposition
    assert response.headers["Cache-Control"] == "no-store"

    # Dusre user ka kuch bhi nahi — na marker, na id, na raaz.
    assert "ownmarker" in response.text
    assert "othmarker" not in response.text
    assert str(other_id) not in response.text
    assert owner_token not in response.text
    assert token_hash not in response.text
    body = response.json()
    assert not (
        {"token_hash", "lease_token", "claim_token", "payload_hash", "receipt_hash"}
        & set(_all_keys(body))
    )

    assert body["profile"]["id"] == str(owner_id)
    assert body["memory_consent"]["memory_enabled"] is True
    assert body["limits"]["max_rows_per_section"] == 1
    sections = body["sections"]
    for name in (
        "external_identities",
        "auth_tokens",
        "consent_events",
        "memories",
        "shopping_contexts",
        "rejected_products",
        "price_alerts",
        "alert_notifications",
        "product_snapshots",
        "price_observations",
        "sessions",
        "messages",
        "ai_conversations",
        "ai_events",
        "ai_dispatches",
        "workflow_runs",
        "workflow_tool_contexts",
        "workflow_pending_actions",
        "review_summaries",
        "feedback",
        "usage_counters",
    ):
        assert name in sections, name
        assert sections[name]["total"] >= 1, name
        assert sections[name]["returned"] == 1, name
    # Cap imaandaar hai: 2 yaadein, limit 1 -> truncated saaf dikha.
    assert sections["memories"]["total"] == 2
    assert sections["memories"]["truncated"] is True
    assert "memories" in body["truncated_sections"]
    assert sections["external_identities"]["items"][0]["subject"] == (
        "ownmarker-subject"
    )
    assert sections["product_snapshots"]["items"][0]["listing"]["title"] == (
        "Shared listing"
    )
    assert sections["workflow_runs"]["items"][0]["state"] == {"step": 1}

    # Bina cap dabaye poora export truncated nahi hai.
    full = client.get("/v1/privacy/export", headers=owner_headers).json()
    assert full["sections"]["memories"]["returned"] == 2
    assert full["truncated_sections"] == []
    # Dusra user apna hi export payega.
    other_export = client.get("/v1/privacy/export", headers=other_headers)
    assert "othmarker" in other_export.text
    assert "ownmarker" not in other_export.text


def test_privacy_notice_describes_export_consent_and_account_delete(client):
    notice = client.get("/v1/auth/privacy").json()
    assert "/v1/privacy/export" in notice["data_export"]
    assert "/v1/privacy/consent-events" in notice["consent_history"]
    assert "DELETE_MY_ACCOUNT" in notice["account_deletion"]
    assert (
        "does not delete your account at an external identity"
        in (notice["account_deletion"])
    )
    assert "delete_existing=true" in notice["consent_off_cleanup"]
