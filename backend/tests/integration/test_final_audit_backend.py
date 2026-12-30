"""Final backend audit regression tests.

Har test ek asal break ko band karta hai jo audit me mila tha:
CORS PUT, credential masking, erasure gaps, feedback learning loop,
knowledge stale-prune, export section, creation caps, AI endpoint
fail-closed config.
"""

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from app.config import Settings, get_settings
from app.main import create_app
from app.models.knowledge import KnowledgeEmbedding
from app.models.product import Listing, ProductSnapshot
from app.models.user import User
from app.services.auth_service import AuthService
from app.services.knowledge_service import KnowledgeService
from app.services.text_safety import mask_pii


def _other_headers(db_session):
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def _consent(client, headers, enabled=True):
    return client.post(
        "/v1/memory/consent",
        headers=headers,
        json={"memory_enabled": enabled},
    )


# -- CORS: workflow tool-context PUT preflight ---------------------------


def test_cors_preflight_allows_put_tool_context(monkeypatch):
    monkeypatch.setattr(
        get_settings(), "CORS_ALLOWED_ORIGINS", ("http://localhost:5173",)
    )
    app = create_app()
    with TestClient(app) as client:
        resp = client.options(
            "/v1/workflows/00000000-0000-0000-0000-000000000001/tool-context",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": (
                    "authorization,content-type,x-request-id"
                ),
            },
        )
    assert resp.status_code == 200, resp.text
    assert "PUT" in resp.headers["Access-Control-Allow-Methods"]


# -- credential masking ---------------------------------------------------


def test_mask_pii_hides_labelled_credentials():
    masked, kinds = mask_pii("mera password hunter2hai aur OTP 482913 hai")
    assert "hunter2hai" not in masked
    assert "482913" not in masked
    assert "credential" in kinds
    # Bina value wala aam jumla nahi chhedte.
    plain, _ = mask_pii("password bhool gaya, pin code 110001 hai")
    assert "bhool gaya" in plain
    assert "code 110001" in plain


def test_feedback_credential_never_stored_plain(client, auth_headers):
    resp = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "general",
            "user_message": "mera password hunter2hai hai",
            "correction": "password mat dohrao",
        },
    )
    assert resp.status_code == 201, resp.text
    assert "hunter2hai" not in resp.text
    assert "credential" in resp.json()["pii_masked"]


# -- feedback learning loop -----------------------------------------------


def test_feedback_correction_learns_with_consent(client, auth_headers):
    _consent(client, auth_headers)
    resp = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "shopping",
            "user_message": "shoes dikhao budget me",
            "assistant_response": "10000 wale shoes dikhaye",
            "correction": "mera budget 5000 hai, isse upar mat dikhao",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["learning_applied"] is True
    assert "model train nahi" in body["learning_note"]

    # Agli baar context me wahi correction preference bankar aata hai.
    context = client.get(
        "/v1/memory/context",
        headers=auth_headers,
        params={"q": "shoes budget"},
    )
    assert context.status_code == 200, context.text
    assert "mera budget 5000 hai" in context.json()["context_text"]
    keys = [
        item["key"] for item in context.json()["items"]
    ]
    assert "feedback_correction_shopping" in keys

    # Eval export me bhi correction label ke saath hai.
    export = client.get("/v1/feedback/export", headers=auth_headers)
    assert export.json()["items"][0]["correction"].startswith(
        "mera budget 5000"
    )

    # Feedback delete = wahi learning memory bhi mit ti hai.
    deleted = client.delete(
        f"/v1/feedback/{body['id']}", headers=auth_headers
    )
    assert deleted.status_code == 204
    memories = client.get("/v1/memory", headers=auth_headers).json()
    assert all(
        m["key"] != "feedback_correction_shopping" for m in memories
    )


def test_feedback_no_learning_without_consent(client, auth_headers):
    resp = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "email",
            "correction": "sir ko hamesha formal likho",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["learning_applied"] is False
    assert "consent band" in resp.json()["learning_note"]
    assert client.get("/v1/memory", headers=auth_headers).json() == []
    # Eval record phir bhi hai.
    assert len(client.get("/v1/feedback", headers=auth_headers).json()) == 1


def test_correct_feedback_makes_no_preference(client, auth_headers):
    _consent(client, auth_headers)
    resp = client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={"verdict": "correct", "route": "shopping"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["learning_applied"] is False
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_feedback_learning_owner_scoped(client, auth_headers, db_session):
    _consent(client, auth_headers)
    client.post(
        "/v1/feedback",
        headers=auth_headers,
        json={
            "verdict": "incorrect",
            "route": "travel",
            "correction": "mujhe train pasand hai flight nahi",
        },
    )
    other = _other_headers(db_session)
    _consent(client, other)
    context = client.get(
        "/v1/memory/context",
        headers=other,
        params={"q": "train flight"},
    )
    assert "train pasand" not in context.json()["context_text"]


# -- erasure gaps ----------------------------------------------------------


def test_erase_data_removes_calendar_travel_integrations(
    client, auth_headers, db_session
):
    other = _other_headers(db_session)
    for headers in (auth_headers, other):
        assert client.post(
            "/v1/reminders",
            headers=headers,
            json={
                "title": "Doctor",
                "remind_at": "2027-01-15T09:00:00+05:30",
                "recurrence": "none",
            },
        ).status_code == 201
        assert client.post(
            "/v1/bills",
            headers=headers,
            json={
                "name": "Bijli",
                "kind": "bill",
                "amount_inr": 850,
                "due_date": "2027-01-15",
                "recurrence": "monthly",
            },
        ).status_code == 201
        assert client.post(
            "/v1/travel/plans",
            headers=headers,
            json={
                "mode": "train",
                "origin": "Delhi",
                "destination": "Jaipur",
                "travel_date": "2027-02-01",
                "travellers": 1,
                "confirmed": True,
            },
        ).status_code == 201
        assert client.post(
            "/v1/email-drafts",
            headers=headers,
            json={
                "recipient_email": "sir@example.com",
                "subject": "Report",
                "body_text": "Namaste sir",
            },
        ).status_code == 201
        assert client.post(
            "/v1/appointment-requests",
            headers=headers,
            json={
                "provider_name": "City Clinic",
                "reason": "jaanch",
                "preferred_start": "2027-01-15T10:00:00+05:30",
                "preferred_end": "2027-01-15T11:00:00+05:30",
            },
        ).status_code == 201

    erased = client.request(
        "DELETE", "/v1/auth/data", headers=auth_headers, json={"confirm": True}
    )
    assert erased.status_code == 204, erased.text

    assert client.get("/v1/reminders", headers=auth_headers).json()[
        "reminders"
    ] == []
    assert client.get("/v1/bills", headers=auth_headers).json()["bills"] == []
    assert client.get("/v1/travel/plans", headers=auth_headers).json()[
        "plans"
    ] == []
    assert client.get("/v1/email-drafts", headers=auth_headers).json() == []
    assert (
        client.get("/v1/appointment-requests", headers=auth_headers).json()
        == []
    )
    # Dusre user ka data bilkul safe.
    assert len(
        client.get("/v1/reminders", headers=other).json()["reminders"]
    ) == 1
    assert len(client.get("/v1/email-drafts", headers=other).json()) == 1


# -- knowledge stale prune + export ----------------------------------------


class _StubProvider:
    name = "stub"
    model = "stub-model"

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_knowledge_sync_prunes_deleted_source(
    client, auth_headers, db_session
):
    user = db_session.scalars(select(User)).first()
    listing = Listing(
        retailer="amazon",
        retailer_product_id=f"p-{uuid.uuid4().hex[:8]}",
        title="Shoes",
    )
    db_session.add(listing)
    db_session.flush()
    snapshot = ProductSnapshot(
        user_id=user.id,
        listing_id=listing.id,
        captured_price=Decimal("999"),
        availability="in_stock",
    )
    db_session.add(snapshot)
    db_session.flush()
    alive = KnowledgeEmbedding(
        user_id=user.id,
        source_type="snapshot",
        source_id=snapshot.id,
        listing_id=listing.id,
        title="Shoes",
        doc_text="Shoes price 999",
        source={"type": "snapshot"},
        content_hash="a" * 64,
        embedding_model="stub-model",
        embedding_dim=2,
        embedding=[1.0, 0.0],
    )
    stale = KnowledgeEmbedding(
        user_id=user.id,
        source_type="snapshot",
        source_id=uuid.uuid4(),  # source row hai hi nahi
        title="Purana",
        doc_text="mita hua document text",
        source={"type": "snapshot"},
        content_hash="b" * 64,
        embedding_model="stub-model",
        embedding_dim=2,
        embedding=[0.0, 1.0],
    )
    db_session.add_all([alive, stale])
    db_session.commit()

    counts = KnowledgeService().sync_embeddings(
        db_session, user.id, [], _StubProvider()
    )
    db_session.commit()
    assert counts["pruned"] == 1
    remaining = db_session.scalars(select(KnowledgeEmbedding)).all()
    assert [row.id for row in remaining] == [alive.id]

    # Export me knowledge section hai, vector nahi.
    export = client.get("/v1/privacy/export", headers=auth_headers)
    assert export.status_code == 200, export.text
    section = export.json()["sections"]["knowledge_embeddings"]
    assert section["total"] == 1
    assert section["items"][0]["doc_text"] == "Shoes price 999"
    assert "embedding" not in section["items"][0]


# -- creation caps ----------------------------------------------------------


def test_creation_caps_return_429(client, auth_headers, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "MAX_FEEDBACK_PER_USER_PER_DAY", 1)
    monkeypatch.setattr(settings, "MAX_SESSIONS_PER_USER_PER_DAY", 1)
    monkeypatch.setattr(settings, "MAX_EMAIL_DRAFTS_PER_USER_PER_DAY", 1)
    monkeypatch.setattr(settings, "MAX_APPOINTMENTS_PER_USER_PER_DAY", 1)

    payload = {"verdict": "correct", "route": "general"}
    assert client.post(
        "/v1/feedback", headers=auth_headers, json=payload
    ).status_code == 201
    assert client.post(
        "/v1/feedback", headers=auth_headers, json=payload
    ).status_code == 429

    assert client.post(
        "/v1/sessions", headers=auth_headers, json={}
    ).status_code == 201
    assert client.post(
        "/v1/sessions", headers=auth_headers, json={}
    ).status_code == 429

    draft = {
        "recipient_email": "sir@example.com",
        "subject": "Report",
        "body_text": "Namaste",
    }
    assert client.post(
        "/v1/email-drafts", headers=auth_headers, json=draft
    ).status_code == 201
    assert client.post(
        "/v1/email-drafts", headers=auth_headers, json=draft
    ).status_code == 429

    appointment = {
        "provider_name": "City Clinic",
        "reason": "jaanch",
        "preferred_start": "2027-01-15T10:00:00+05:30",
        "preferred_end": "2027-01-15T11:00:00+05:30",
    }
    assert client.post(
        "/v1/appointment-requests", headers=auth_headers, json=appointment
    ).status_code == 201
    assert client.post(
        "/v1/appointment-requests", headers=auth_headers, json=appointment
    ).status_code == 429


def test_workflow_creation_cap(client, auth_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "MAX_WORKFLOWS_PER_USER_PER_DAY", 1)
    payload = {
        "goal": "shoes kharidna hai",
        "skill": "shopping",
        "intent": "requirements",
    }
    first = client.post("/v1/workflows", headers=auth_headers, json=payload)
    assert first.status_code in (200, 201), first.text
    second = client.post("/v1/workflows", headers=auth_headers, json=payload)
    assert second.status_code == 429, second.text


# -- AI endpoint fail-closed config -----------------------------------------


def test_ai_endpoints_must_be_https_in_production():
    with pytest.raises(ValidationError):
        Settings(
            ENV="production",
            JOB_SECRET="x" * 40,
            DATABASE_URL="postgresql+psycopg://u:p@db.example.com/app",
            AI_RUNTIME_ENABLED=True,
            AI_RUNTIME_PROVIDER="chat",
            AI_PROVIDER="gemini",
            GEMINI_API_KEY="test-key",
            AI_CHAT_ENDPOINT="http://model.example.com/v1/chat",
            AI_CHAT_MODEL="m",
        )
    with pytest.raises(ValidationError):
        Settings(
            ENV="test",
            AI_CHAT_ENDPOINT="https://user:pass@model.example.com/v1?k=1",
        )
    with pytest.raises(ValidationError):
        Settings(ENV="test", AI_LOCAL_ENDPOINT="ftp://localhost:11434")
    # Localhost http dev/test me chalta hai (local fake server).
    ok = Settings(
        ENV="test",
        AI_CHAT_ENDPOINT="http://127.0.0.1:9999/v1/chat/completions",
    )
    assert ok.AI_CHAT_ENDPOINT.startswith("http://127.0.0.1")
