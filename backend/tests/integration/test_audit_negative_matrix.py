"""Audit round negative matrix (2026-12-26).

Teen bandish ek saath parakhi jati hain:
1. Bina token har niji raasta 401 — koi raasta khula na reh jaye.
2. Dusre user ka notification/session 404, asal data waisa ka waisa.
3. Khatarnak mitana bina pakki haan band — erase/account-delete par
   galat/absent confirmation se kuch nahi mit-ta.
"""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.auth_service import AuthService


def _other_headers(db_session: Session) -> dict[str, str]:
    token, _ = AuthService().register_anonymous_user(db_session)
    return {"Authorization": f"Bearer {token}"}


def test_bina_token_har_niji_raasta_401(client: TestClient):
    """Health/privacy-notice/register ke alawa sab par token lazmi hai."""
    raaste = [
        ("GET", "/v1/auth/usage", None),
        ("DELETE", "/v1/auth/data", {"confirm": True}),
        ("POST", "/v1/auth/logout", None),
        ("POST", "/v1/brain/route", {"message": "ghadi chahiye"}),
        ("GET", "/v1/reminders", None),
        ("GET", "/v1/bills", None),
        ("GET", "/v1/travel/plans", None),
        ("GET", "/v1/feedback", None),
        ("GET", "/v1/feedback/export", None),
        ("GET", "/v1/memory", None),
        ("GET", "/v1/memory/consent", None),
        ("DELETE", "/v1/memory", None),
        ("GET", "/v1/privacy/export", None),
        ("GET", "/v1/privacy/consent-events", None),
        ("DELETE", "/v1/privacy/account", {"confirmation": "DELETE_MY_ACCOUNT"}),
        ("GET", "/v1/workflows", None),
        ("GET", "/v1/workflows/metrics", None),
        ("GET", "/v1/email-drafts", None),
        ("GET", "/v1/appointment-requests", None),
        ("GET", "/v1/notifications", None),
        ("GET", "/v1/alerts", None),
        ("POST", "/v1/sessions", {}),
        ("POST", "/v1/snapshots", {}),
        ("GET", "/v1/listings/knowledge/search?q=ghadi", None),
        ("POST", "/v1/listings/knowledge/embeddings/backfill", None),
        ("POST", "/v1/unique/review-trust", {"reviews": []}),
        ("GET", f"/v1/form-saathi/sessions/{uuid.uuid4()}", None),
        ("GET", f"/v1/unique/study-sessions/{uuid.uuid4()}", None),
    ]
    for method, path, body in raaste:
        resp = client.request(method, path, json=body)
        assert resp.status_code == 401, (method, path, resp.status_code, resp.text)


def test_galat_token_bhi_401(client: TestClient):
    headers = {"Authorization": "Bearer galat-token-jo-hai-hi-nahi"}
    for path in ("/v1/reminders", "/v1/memory", "/v1/privacy/export"):
        assert client.get(path, headers=headers).status_code == 401, path


def test_dusre_user_ka_notification_ack_404_aur_data_bacha(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
):
    snap = client.post(
        "/v1/snapshots",
        json={
            "retailer": "bestbuy",
            "retailer_product_id": f"SKU_{uuid.uuid4().hex[:8]}",
            "url": "https://bestbuy.com/tv",
            "title": "4K Smart TV",
            "price": "100.00",
            "availability": "in_stock",
        },
        headers=auth_headers,
    )
    assert snap.status_code == 201, snap.text
    listing_id = snap.json()["listing_id"]
    assert client.post(
        "/v1/alerts",
        json={"listing_id": listing_id, "target_price": "100.00"},
        headers=auth_headers,
    ).status_code == 201
    assert client.post(
        f"/v1/listings/{listing_id}/observations",
        json={"price": "90.00", "in_stock": True},
        headers=auth_headers,
    ).status_code == 200
    pending = client.get(
        "/v1/notifications?status=pending", headers=auth_headers
    ).json()
    assert len(pending) >= 1
    notif_id = pending[0]["id"]

    other = _other_headers(db_session)
    assert client.get("/v1/notifications", headers=other).json() == []
    ack = client.post(f"/v1/notifications/{notif_id}/ack", headers=other)
    assert ack.status_code == 404, ack.text
    # Asal malik ke liye notification ab bhi pending hai — kuch nahi badla.
    still = client.get(
        "/v1/notifications?status=pending", headers=auth_headers
    ).json()
    assert any(n["id"] == notif_id for n in still)


def test_dusre_user_ke_session_me_message_aur_context_404(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
):
    created = client.post("/v1/sessions", json={}, headers=auth_headers)
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    other = _other_headers(db_session)
    msg = client.post(
        f"/v1/sessions/{session_id}/messages",
        json={"text": "ghadi chahiye", "request_id": uuid.uuid4().hex},
        headers=other,
    )
    assert msg.status_code == 404, msg.text
    assert client.get(
        f"/v1/sessions/{session_id}/context", headers=other
    ).status_code == 404
    assert client.patch(
        f"/v1/sessions/{session_id}/context",
        json={"version": 1, "budget_max": "5000.00"},
        headers=other,
    ).status_code == 404
    assert client.delete(
        f"/v1/sessions/{session_id}/context/rejections/{uuid.uuid4()}",
        headers=other,
    ).status_code == 404


def test_erase_bina_pakki_haan_band_data_bacha(
    client: TestClient, auth_headers: dict[str, str]
):
    created = client.post("/v1/sessions", json={}, headers=auth_headers)
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    for body in ({}, {"confirm": False}, {"confirm": "true"}, {"confirm": 1}):
        resp = client.request(
            "DELETE", "/v1/auth/data", json=body, headers=auth_headers
        )
        assert resp.status_code == 422, (body, resp.status_code, resp.text)
    # Kuch nahi mita: apna session ab bhi milta hai.
    assert client.get(
        f"/v1/sessions/{session_id}", headers=auth_headers
    ).status_code == 200


def test_account_delete_galat_phrase_band(
    client: TestClient, auth_headers: dict[str, str]
):
    for body in ({}, {"confirmation": "delete"}, {"confirmation": True}):
        resp = client.request(
            "DELETE", "/v1/privacy/account", json=body, headers=auth_headers
        )
        assert resp.status_code == 422, (body, resp.status_code, resp.text)
    # Account zinda hai.
    assert client.get("/v1/auth/usage", headers=auth_headers).status_code == 200
