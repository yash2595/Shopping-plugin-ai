"""Hissa C: review analysis + verdict endpoint proof.
Suggestion sirf captured reviews ke numbers par; duplicate/seema saaf
dikhta hai; mock kabhi consensus nahi; dusre user ka data kabhi nahi;
roz ka cap lagta hai. Live model NOT VERIFIED (stub provider hai)."""

import uuid

import pytest

from app.ai.contracts import ReviewSummary
from app.deps import get_ai_provider
from app.services import review_service as review_service_module
from app.services import review_verdict_service as verdict_module

GOOD = [
    {"rating": 5, "text": "Battery backup is excellent and charging is fast"},
    {"rating": 5, "text": "Display screen brightness is superb outdoors"},
    {"rating": 4, "text": "Camera photo quality is great for the price"},
    {"rating": 4, "text": "Battery charging speed is really good daily"},
    {"rating": 5, "text": "Build quality feels sturdy and premium"},
    {"rating": 2, "text": "Heating issue while charging, phone gets hot"},
]

BAD = [
    {"rating": 1, "text": "Battery drains fast and charging is slow"},
    {"rating": 1, "text": "Screen display cracked within a week, damage"},
    {"rating": 2, "text": "Service support is poor, refund never came"},
    {"rating": 2, "text": "Heating problem, phone gets very hot daily"},
    {"rating": 4, "text": "Camera photo quality is decent though"},
]


def _listing(client, headers, title="Verdict Phone"):
    response = client.post(
        "/v1/snapshots",
        headers=headers,
        json={
            "retailer": "amazon",
            "retailer_product_id": uuid.uuid4().hex,
            "title": title,
            "price": "14999",
            "availability": "in_stock",
            "url": "https://www.amazon.in/verdict-phone/dp/B009",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["listing_id"]


def _verdict(client, headers, listing, **body):
    return client.post(
        f"/v1/listings/{listing}/review-verdict", headers=headers, json=body
    )


def test_verdict_lena_chahiye_with_evidence_and_budget(client, auth_headers):
    listing = _listing(client, auth_headers)
    response = _verdict(
        client,
        auth_headers,
        listing,
        reviews=GOOD,
        budget_inr="16000.00",
        price_inr="14999.00",
        use_case="camera aur battery dono chahiye",
        displayed_total_reviews=9999,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["suggestion"] == "lena_chahiye"
    assert data["suggestion_label"] == "Lena chahiye"
    assert data["reviews_received"] == 6
    assert data["reviews_analyzed"] == 6
    assert data["duplicates_removed"] == 0
    assert data["truncated"] is False
    assert data["analysis_limit"] == 30
    assert data["average_rating_in_sample"] == "4.17"
    assert data["rating_distribution"] == {
        "star_1": 0, "star_2": 1, "star_3": 0, "star_4": 2, "star_5": 3,
    }
    # Mock mode: AI summary ka daava nahi, lexical themes evidence ke saath.
    assert data["summary_available"] is False
    assert data["summary_kind"] == "lexical_themes"
    assert data["pros"] and all(p["review_refs"] for p in data["pros"])
    assert data["common_praise"]
    assert any("Heating" in c for c in data["common_complaints"])
    assert "budget" in data["budget_note"] and "andar" in data["budget_note"]
    assert "camera" in data["use_case_note"]
    assert "9999" in data["caveat"]


def test_verdict_nahi_when_negative_reviews_dominate(client, auth_headers):
    listing = _listing(client, auth_headers)
    data = _verdict(client, auth_headers, listing, reviews=BAD).json()
    assert data["suggestion"] == "nahi"
    assert data["negative_share"] == 0.8
    assert data["cons"] and all(c["review_refs"] for c in data["cons"])
    assert data["common_complaints"]


def test_verdict_soch_kar_thin_sample_and_over_budget(client, auth_headers):
    listing = _listing(client, auth_headers)
    thin = _verdict(
        client, auth_headers, listing, reviews=GOOD[:2]
    ).json()
    assert thin["suggestion"] == "soch_kar"
    assert any("bahut kam" in r for r in thin["reasons"])

    over = _verdict(
        client,
        auth_headers,
        listing,
        reviews=GOOD,
        budget_inr="10000.00",
        price_inr="14999.00",
    ).json()
    assert over["suggestion"] == "soch_kar"
    assert "zyada hai" in over["budget_note"]


def test_verdict_dedupe_and_truncation_numbers_are_exact(client, auth_headers):
    listing = _listing(client, auth_headers)
    unique = [
        {"rating": 5, "text": f"Battery backup review number {i} is great"}
        for i in range(35)
    ]
    reviews = unique + [unique[0], unique[1], {"rating": 5, "text": "   "}]
    data = _verdict(client, auth_headers, listing, reviews=reviews).json()
    assert data["reviews_received"] == 38
    assert data["duplicates_removed"] == 2
    assert data["unusable_removed"] == 1
    assert data["reviews_analyzed"] == 30
    assert data["truncated"] is True
    assert "Seema lagi" in data["caveat"]


def test_verdict_owner_scoping(client, auth_headers):
    listing = _listing(client, auth_headers)
    # Unknown listing 404, dusre user ke liye not-seen 409.
    assert _verdict(
        client, auth_headers, uuid.uuid4(), reviews=GOOD
    ).status_code == 404
    other = client.post("/v1/auth/register").json()["access_token"]
    response = _verdict(
        client,
        {"Authorization": "Bearer " + other},
        listing,
        reviews=GOOD,
    )
    assert response.status_code == 409


def test_verdict_daily_rate_limit(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        verdict_module.settings, "MAX_REVIEW_VERDICTS_PER_USER_PER_DAY", 2
    )
    listing = _listing(client, auth_headers)
    assert _verdict(client, auth_headers, listing, reviews=GOOD).status_code == 200
    assert _verdict(client, auth_headers, listing, reviews=GOOD).status_code == 200
    limited = _verdict(client, auth_headers, listing, reviews=GOOD)
    assert limited.status_code == 429


class GroundedStubProvider:
    """Real model ka stand-in; ek invented claim jaan-boojh kar hai."""

    def summarize_reviews(self, request):
        return ReviewSummary(
            overall="Mostly positive in this captured sample.",
            pros=["Battery backup excellent", "Waterproof wireless charging"],
            cons=["Heating issue while charging"],
            themes=["Battery"],
            caveat="model caveat",
        )


def test_verdict_uses_grounded_ai_summary_when_real_provider(
    client, auth_headers, monkeypatch
):
    monkeypatch.setattr(review_service_module.settings, "AI_PROVIDER", "gemini")
    client.app.dependency_overrides[get_ai_provider] = (
        lambda: GroundedStubProvider()
    )
    listing = _listing(client, auth_headers)
    data = _verdict(client, auth_headers, listing, reviews=GOOD).json()
    assert data["summary_available"] is True
    assert data["summary_kind"] == "ai_grounded"
    claims = [p["claim"] for p in data["pros"]]
    assert claims == ["Battery backup excellent"]
    assert "Waterproof" not in str(data)
    assert data["dropped_claims"] >= 1
    assert data["suggestion"] == "lena_chahiye"


def test_verdict_validation_bounds(client, auth_headers):
    listing = _listing(client, auth_headers)
    # Rating seema se bahar / khaali list: 422, kuch invent nahi hota.
    assert _verdict(
        client, auth_headers, listing,
        reviews=[{"rating": 9, "text": "too good"}],
    ).status_code == 422
    assert _verdict(
        client, auth_headers, listing, reviews=[]
    ).status_code == 422
    too_many = [
        {"rating": 5, "text": f"review {i} battery great"} for i in range(101)
    ]
    assert _verdict(
        client, auth_headers, listing, reviews=too_many
    ).status_code == 422
