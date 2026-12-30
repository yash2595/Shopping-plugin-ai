"""Unit checks for claim grounding + lexical knowledge search (Hissa C)."""

from app.schemas.review import ReviewItemInput
from app.services.knowledge_service import KnowledgeDocument, search_documents
from app.services.review_service import ground_claims, is_mock_provider
from app.ai.mock import MockProvider


def _review(rating, text):
    return ReviewItemInput(rating=rating, text=text)


def test_pro_claim_not_supported_by_low_rated_review():
    reviews = [
        _review(1, "Battery life is terrible and charging is slow"),
        _review(2, "Battery drains fast, very poor backup"),
    ]
    kept, dropped = ground_claims(["Great battery life"], "pro", reviews)
    assert kept == [] and dropped == 1


def test_con_claim_supported_by_low_rated_review():
    reviews = [_review(2, "Battery drains fast, very poor backup")]
    kept, dropped = ground_claims(["Battery drains fast"], "con", reviews)
    assert dropped == 0
    assert kept[0].review_refs == ["review_1"]
    assert kept[0].support_count == 1
    assert "Battery drains" in kept[0].quotes[0]


def test_unrelated_claim_dropped_and_duplicate_dropped():
    reviews = [_review(5, "Sound is clear and bass is deep")]
    kept, dropped = ground_claims(
        ["Waterproof wireless charging", "Clear sound", "Clear sound"], "pro", reviews
    )
    assert [k.claim for k in kept] == ["Clear sound"]
    assert dropped == 2


def test_mock_detection():
    assert is_mock_provider(MockProvider()) is True

    class FakeProvider:
        pass

    class RealishProvider:
        pass

    assert is_mock_provider(FakeProvider()) is True
    assert is_mock_provider(RealishProvider()) is False


def test_knowledge_search_zero_overlap_and_title_weight():
    docs = [
        KnowledgeDocument(
            text="Blue running shoes; price ₹1999",
            title="Blue running shoes",
            source={"type": "snapshot", "snapshot_id": "s1"},
        ),
        KnowledgeDocument(
            text="Steel water bottle; price ₹499",
            title="Steel water bottle",
            source={"type": "snapshot", "snapshot_id": "s2"},
        ),
    ]
    hits = search_documents(docs, "running shoes price")
    assert len(hits) == 1
    assert hits[0].source["snapshot_id"] == "s1"
    assert search_documents(docs, "quantum telescope") == []
    assert search_documents(docs, "hai kya") == []  # stopwords only
