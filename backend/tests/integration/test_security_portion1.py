"""Portion 1 (security) regression tests.

Covers fail-closed config, per-IP rate limits, security headers,
catalogue-poisoning resistance, alert cap, and schema bounds that used
to produce 500s instead of 422s.
"""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session


def test_config_fails_closed_without_strong_job_secret():
    from app.config import Settings

    for env in ("development", "production"):
        with pytest.raises(ValidationError):
            Settings(ENV=env, JOB_SECRET="", _env_file=None)
        with pytest.raises(ValidationError):
            Settings(ENV=env, JOB_SECRET="dev-job-secret-token", _env_file=None)
    # Test environment and a strong secret both start fine.
    assert Settings(ENV="test", JOB_SECRET="", _env_file=None).ENV == "test"
    assert (
        Settings(ENV="development", JOB_SECRET="x" * 40, AI_DEMO_MODE=True, _env_file=None).ENV
        == "development"
    )


def test_security_headers_on_success_and_error(client: TestClient):
    for response in (client.get("/health"), client.get("/no-such-route")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["cache-control"] == "no-store"
    # API CSP sakht rehti hai, lekin page CSP apni script/style rokegi
    # nahi — wahi galti live page ko blank kar rahi thi.
    assert "default-src 'none'" in client.get("/health").headers[
        "content-security-policy"
    ]
    page_csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self'" in page_csp
    assert "default-src 'none'" not in page_csp


def test_register_rate_limit_per_ip(client: TestClient, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "REGISTER_RATE_LIMIT_PER_HOUR", 2)
    assert client.post("/v1/auth/register").status_code == 201
    assert client.post("/v1/auth/register").status_code == 201
    limited = client.post("/v1/auth/register")
    assert limited.status_code == 429
    assert limited.headers["x-content-type-options"] == "nosniff"


def test_internal_secret_non_ascii_is_401_not_500(client: TestClient):
    # Raw non-ASCII bytes, as a real client could send them.
    response = client.post(
        "/internal/jobs/run", headers={"X-Job-Secret": b"s\xc3\xa9cret"}
    )
    assert response.status_code == 401


def _snapshot(client, headers, title, url, price="500.00"):
    return client.post(
        "/v1/snapshots",
        headers=headers,
        json={
            "retailer": "amazon",
            "retailer_product_id": "B0SECURITY1",
            "title": title,
            "url": url,
            "price": price,
            "availability": "in_stock",
        },
    )


def test_snapshot_cannot_deface_shared_listing(
    client: TestClient, auth_headers: dict, db_session: Session
):
    from app.models.product import Listing
    from app.services.auth_service import AuthService

    first = _snapshot(
        client, auth_headers, "Real Product", "https://www.amazon.in/dp/B0SECURITY1"
    )
    assert first.status_code == 201, first.text

    other_token, _ = AuthService().register_anonymous_user(db_session)
    other = {"Authorization": f"Bearer {other_token}"}
    second = _snapshot(
        client, other, "Attacker Title", "https://evil.example.test/phish", "499.00"
    )
    assert second.status_code == 201, second.text

    listing = db_session.get(Listing, first.json()["listing_id"])
    assert listing.title == "Real Product"
    assert listing.url == "https://www.amazon.in/dp/B0SECURITY1"


def test_private_catalogue_url_is_not_stored():
    from app.services.snapshot_service import SnapshotService

    for bad in (
        "https://169.254.169.254/latest/meta-data",
        "https://localhost:8443/admin",
        "https://127.0.0.1/dp/x",
        "https://10.0.0.5/dp/x",
        "https://www.amazon.in:8443/dp/x",
    ):
        assert SnapshotService.public_product_url(bad) is None, bad
    assert (
        SnapshotService.public_product_url("https://www.amazon.in/dp/B0X?tag=track")
        == "https://www.amazon.in/dp/B0X"
    )


def test_alert_cap_enforced_on_direct_create(
    client: TestClient, auth_headers: dict, monkeypatch
):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "MAX_ACTIVE_ALERTS_PER_USER", 1)
    listing_ids = []
    for suffix in ("A", "B"):
        snap = client.post(
            "/v1/snapshots",
            headers=auth_headers,
            json={
                "retailer": "amazon",
                "retailer_product_id": f"B0ALERTCAP{suffix}",
                "title": f"Product {suffix}",
                "price": "500.00",
                "availability": "in_stock",
            },
        )
        assert snap.status_code == 201, snap.text
        listing_ids.append(snap.json()["listing_id"])

    first = client.post(
        "/v1/alerts",
        headers=auth_headers,
        json={"listing_id": listing_ids[0], "target_price": "400.00"},
    )
    assert first.status_code == 201, first.text
    second = client.post(
        "/v1/alerts",
        headers=auth_headers,
        json={"listing_id": listing_ids[1], "target_price": "400.00"},
    )
    assert second.status_code == 429


def test_overflowing_and_naive_inputs_are_422_not_500(
    client: TestClient, auth_headers: dict
):
    huge_price = client.post(
        "/v1/snapshots",
        headers=auth_headers,
        json={
            "retailer": "amazon",
            "retailer_product_id": "B0HUGEPRICE",
            "title": "Huge",
            "price": "1e30",
            "availability": "in_stock",
        },
    )
    assert huge_price.status_code == 422

    snap = _snapshot(client, auth_headers, "Real Product", None)
    assert snap.status_code == 201, snap.text
    listing_id = snap.json()["listing_id"]
    naive = client.post(
        f"/v1/listings/{listing_id}/observations",
        headers=auth_headers,
        json={"price": "450.00", "in_stock": True, "captured_at": "2026-01-01T00:00:00"},
    )
    assert naive.status_code == 422
    backdated = client.post(
        f"/v1/listings/{listing_id}/observations",
        headers=auth_headers,
        json={
            "price": "450.00",
            "in_stock": True,
            "captured_at": "2020-01-01T00:00:00+00:00",
        },
    )
    assert backdated.status_code == 422
