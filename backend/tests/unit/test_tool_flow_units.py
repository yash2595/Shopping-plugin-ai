"""Hissa C unit proof: saare 7 tool handlers wired hain, offers saaf
hote hain (ganda URL/duplicate/invented keemat nahi), review taiyaari
duplicate/seema exact ginti hai."""

from app.schemas.review import ReviewItemInput
from app.services.review_verdict_service import prepare_reviews
from app.services.workflow_tool_handlers import (
    BROWSER_ACTION_TOOLS,
    TOOL_NAMES,
    WorkflowToolHandlers,
    clean_offers,
)


def test_all_tools_have_handlers():
    assert set(TOOL_NAMES) == {
        "market_search",
        "open_offer",
        "scroll_to_reviews",
        "capture_reviews",
        "analyze_reviews",
        "compare_offers",
        "doctor_search",
        # Dangerous integration tools: gate ke peeche asal service.
        "send_email",
        "book_appointment",
    }
    registry = WorkflowToolHandlers.__dict__
    for tool in TOOL_NAMES:
        assert tool in registry, f"{tool} handler wired nahi hai"
    assert set(BROWSER_ACTION_TOOLS) == {
        "open_offer",
        "scroll_to_reviews",
        "capture_reviews",
        "doctor_search",
    }


def test_clean_offers_strips_tracking_dedupes_and_drops_junk():
    offers = clean_offers(
        [
            {
                "title": "Shoes <b>Red</b>",
                "retailer": "amazon",
                "url": "https://www.amazon.in/shoes/dp/B1?tag=track#frag",
                "price_inr": "999.00",
            },
            {
                "title": "Shoes Red",
                "retailer": "amazon",
                "url": "https://www.amazon.in/shoes/dp/B1",
                "price_inr": "999.00",
            },
            {"title": "Bad URL offer", "url": "http://127.0.0.1/admin"},
            {"title": "", "price_inr": "10"},
            "not-a-dict",
            {"title": "No price offer", "url": "https://www.flipkart.com/x/p/1"},
        ]
    )
    titles = [o["title"] for o in offers]
    assert titles == ["Shoes Red", "Bad URL offer", "No price offer"]
    assert offers[0]["url"] == "https://www.amazon.in/shoes/dp/B1"
    assert offers[1]["url"] is None  # private/http URL kabhi store nahi
    assert offers[2]["price_inr"] is None  # keemat invent nahi hui


def test_prepare_reviews_exact_counts():
    reviews = [
        ReviewItemInput(rating=5, text=f"Battery review {i} great")
        for i in range(32)
    ] + [
        ReviewItemInput(rating=5, text="Battery review 0 great"),
        ReviewItemInput(rating=5, text="   "),
    ]
    usable, prep = prepare_reviews(reviews)
    assert len(usable) == 30
    assert prep == {
        "received": 34,
        "duplicates_removed": 1,
        "unusable_removed": 1,
        "text_clipped": 0,
        "truncated": True,
        "limit": 30,
    }
