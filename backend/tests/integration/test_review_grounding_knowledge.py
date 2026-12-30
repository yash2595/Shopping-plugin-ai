"""Hissa C: grounded AI review summary + knowledge foundation.

A stub provider stands in for a real model (class name deliberately has no
mock/fake marker and settings.AI_PROVIDER is flipped to a real provider).
Live model calls are NOT verified here — no API key is used.
"""

import uuid

import pytest

from app.ai.contracts import ReviewSummary
from app.ai.mock import MockProvider
from app.deps import get_ai_provider
from app.services import review_service as review_service_module

REVIEWS = [
    {"rating": 5, "text": "Battery lasts all day and sound is clear and loud"},
    {"rating": 4, "text": "Great sound quality, battery backup is strong"},
    {"rating": 2, "text": "Ear cups feel heavy and tight after an hour"},
    {"rating": 5, "text": "Sound clarity is excellent, very comfortable fit"},
]


class GroundedStubProvider:
    """Stands in for a real model provider; returns a mix of claims that
    are supported by REVIEWS and claims that are invented."""

    def __init__(self, summary=None, error=None):
        self.calls = 0
        self.error = error
        self.summary = summary or ReviewSummary(
            overall="Mostly positive in this captured sample.",
            pros=[
                "Clear sound quality",
                "Battery lasts all day",
                "Waterproof with wireless charging",
            ],
            cons=["Heavy and tight ear cups", "Bluetooth keeps disconnecting"],
            themes=["Sound quality", "Battery"],
            caveat="model caveat that must be replaced",
        )

    def summarize_reviews(self, request):
        self.calls += 1
        if self.error:
            raise self.error
        return self.summary


@pytest.fixture
def real_provider_mode(monkeypatch):
    monkeypatch.setattr(review_service_module.settings, "AI_PROVIDER", "gemini")


def _listing(client, headers, title="Grounded Headphones"):
    return client.post(
        "/v1/snapshots",
        headers=headers,
        json={
            "retailer": "amazon",
            "retailer_product_id": uuid.uuid4().hex,
            "title": title,
            "price": "2999",
            "availability": "in_stock",
        },
    ).json()["listing_id"]


def test_grounded_claims_kept_with_evidence_ungrounded_dropped(
    client, auth_headers, real_provider_mode
):
    stub = GroundedStubProvider()
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)

    resp = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert stub.calls == 1
    assert data["kind"] == "ai_grounded"
    assert data["summary_available"] is True
    assert data["pros"] == ["Clear sound quality", "Battery lasts all day"]
    assert data["cons"] == ["Heavy and tight ear cups"]
    assert "Waterproof with wireless charging" not in str(data)
    assert "Bluetooth keeps disconnecting" not in str(data)
    assert data["dropped_claims"] == 2
    assert "model caveat" not in data["caveat"]
    assert "not all reviews" in data["caveat"]

    evidence = {e["claim"]: e for e in data["evidence"]}
    sound = evidence["Clear sound quality"]
    assert sound["kind"] == "pro"
    assert sound["review_refs"] == ["review_1", "review_2"]
    assert sound["support_count"] == 2
    assert any("sound is clear" in q for q in sound["quotes"])
    battery = evidence["Battery lasts all day"]
    assert "review_1" in battery["review_refs"] and battery["quotes"]
    con = evidence["Heavy and tight ear cups"]
    assert con["review_refs"] == ["review_3"]

    # Cached GET: same grounded summary, refs kept, quotes gone (raw review
    # text is never stored).
    got = client.get(f"/v1/listings/{listing}/review-summary", headers=auth_headers)
    assert got.status_code == 200
    g = got.json()
    assert g["kind"] == "ai_grounded" and g["summary_available"] is True
    assert g["pros"] == data["pros"]
    assert all(e["quotes"] == [] for e in g["evidence"])
    assert {e["claim"] for e in g["evidence"]} == set(evidence)

    # The stored grounded summary is searchable knowledge for its owner,
    # with the review summary as its source.
    found = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "sound quality battery"},
    ).json()
    assert found["found"] is True
    assert any(h["source"]["type"] == "review_summary" for h in found["hits"])


def test_all_claims_ungrounded_falls_back_to_sample_stats(
    client, auth_headers, real_provider_mode
):
    stub = GroundedStubProvider(
        summary=ReviewSummary(
            overall="Everyone loves the waterproof wireless charging.",
            pros=["Waterproof with wireless charging"],
            cons=["Bluetooth keeps disconnecting"],
            themes=["Gaming performance"],
            caveat="x",
        )
    )
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)
    data = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    ).json()
    assert data["kind"] == "sample_stats"
    assert data["summary_available"] is False
    assert data["pros"] == [] and data["cons"] == [] and data["themes"] == []
    assert data["dropped_claims"] == 3
    assert "none of the generated claims could be verified" in data["caveat"]


def test_mock_provider_never_presented_as_consensus(
    client, auth_headers, real_provider_mode
):
    # Even with AI_PROVIDER flipped to a real provider, a mock provider
    # instance must not produce pros/cons consensus.
    client.app.dependency_overrides[get_ai_provider] = lambda: MockProvider()
    listing = _listing(client, auth_headers)
    data = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    ).json()
    assert data["kind"] == "sample_stats"
    assert data["summary_available"] is False
    assert data["pros"] == [] and data["cons"] == []
    assert "mock mode" in data["caveat"]


def test_mock_mode_setting_blocks_model_call(client, auth_headers):
    # Default settings AI_PROVIDER=mock: provider must not even be called.
    stub = GroundedStubProvider()
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)
    data = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    ).json()
    assert stub.calls == 0
    assert data["kind"] == "sample_stats" and data["summary_available"] is False


def test_thin_review_data_summary_unavailable(client, auth_headers, real_provider_mode):
    stub = GroundedStubProvider()
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)
    data = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={
            "reviews": [
                {"rating": 5, "text": "good"},
                {"rating": 4, "text": "nice ok"},
                {"rating": 3, "text": "average"},
            ]
        },
    ).json()
    assert stub.calls == 0
    assert data["kind"] == "sample_stats"
    assert data["summary_available"] is False
    assert "enough detail" in data["caveat"]


def test_provider_failure_falls_back_to_sample_stats(
    client, auth_headers, real_provider_mode
):
    stub = GroundedStubProvider(error=RuntimeError("provider down"))
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)
    resp = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["kind"] == "sample_stats" and data["summary_available"] is False
    assert "provider unavailable" in data["caveat"]
    assert data["sample_size"] == 4


def test_invented_percentage_in_overall_is_replaced(
    client, auth_headers, real_provider_mode
):
    stub = GroundedStubProvider(
        summary=ReviewSummary(
            overall="92% of buyers recommend this and 500 users rated it perfect.",
            pros=["Clear sound quality"],
            cons=[],
            themes=[],
            caveat="x",
        )
    )
    client.app.dependency_overrides[get_ai_provider] = lambda: stub
    listing = _listing(client, auth_headers)
    data = client.post(
        f"/v1/listings/{listing}/review-summary",
        headers=auth_headers,
        json={"reviews": REVIEWS},
    ).json()
    assert data["summary_available"] is True
    assert "%" not in data["overall"] and "500" not in data["overall"]
    assert "verified against review evidence" in data["overall"]


def test_knowledge_search_returns_source_and_no_cross_user_leak(client, auth_headers):
    snap = client.post(
        "/v1/snapshots",
        headers=auth_headers,
        json={
            "retailer": "flipkart",
            "retailer_product_id": uuid.uuid4().hex,
            "title": "Zebronics Thunder Bluetooth Speaker",
            "price": "1499",
            "availability": "in_stock",
        },
    ).json()

    resp = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "thunder speaker price"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is True
    hit = data["hits"][0]
    assert hit["source"]["type"] == "snapshot"
    assert hit["source"]["snapshot_id"] == snap["snapshot_id"]
    assert hit["source"]["listing_id"] == snap["listing_id"]
    assert "1499" in hit["snippet"]
    assert snap["snapshot_id"] in data["answer"]

    # Another user must not see this private capture.
    other = {"Authorization": "Bearer " + client.post("/v1/auth/register").json()["access_token"]}
    leaked = client.get(
        "/v1/listings/knowledge/search",
        headers=other,
        params={"q": "thunder speaker price"},
    ).json()
    assert leaked["found"] is False
    assert leaked["hits"] == []
    assert "Zebronics" not in leaked["answer"]


def test_knowledge_no_match_says_not_found(client, auth_headers):
    _listing(client, auth_headers, title="Plain Cotton Tshirt")
    data = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "quantum telescope warranty period"},
    ).json()
    assert data["found"] is False
    assert data["hits"] == []
    assert "Nahi mila" in data["answer"]
