"""Part C round 2: knowledge semantic, memory gehra, review/feedback edge.

Embedding provider yahan stub/MockTransport hai — asli key se live call
NOT VERIFIED hai, sirf raasta aur imaandaar fallback label verify hota hai.
"""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.routers import listings as listings_router
from app.schemas.review import ReviewItemInput
from app.services import knowledge_service as ks
from app.services.knowledge_service import (
    GeminiEmbeddingProvider,
    KnowledgeDocument,
    KnowledgeService,
    OpenAICompatibleEmbeddingProvider,
    cosine_similarity,
    rank_documents,
)
from app.services.review_service import _overall_numbers_ok, ground_claims
import decimal


# -- knowledge: embedding provider raasta ---------------------------------


class StubEmbeddingProvider:
    """Shabd-arth ke hisaab se haath ke bane vectors: 'earbuds' aur
    'headphones' paas hain chahe shabd na milein."""

    name = "stub"
    model = "stub-embed-1"

    def __init__(self, fail=False, malformed=False):
        self.fail = fail
        self.malformed = malformed
        self.seen_texts = []

    def embed(self, texts):
        self.seen_texts.extend(texts)
        if self.fail:
            raise ks.EmbeddingProviderError("provider down")
        vectors = []
        for text in texts:
            lowered = text.lower()
            audio = any(
                w in lowered
                for w in ("earbud", "headphone", "speaker", "sound", "audio")
            )
            vectors.append([1.0, 0.0] if audio else [0.0, 1.0])
        if self.malformed:
            vectors = vectors[:-1]
        return vectors


def _doc(text, title, snap_id):
    return KnowledgeDocument(
        text=text,
        title=title,
        source={"type": "snapshot", "snapshot_id": snap_id, "listing_id": "l1"},
    )


def test_semantic_hit_without_shared_words():
    docs = [
        _doc("Bluetooth Headphones; price ₹2999", "Bluetooth Headphones", "s1"),
        _doc("Steel Water Bottle; price ₹499", "Steel Water Bottle", "s2"),
    ]
    outcome = rank_documents(
        docs, "wireless earbuds", embedding_provider=StubEmbeddingProvider()
    )
    assert outcome.retrieval_mode == "semantic_hybrid"
    assert outcome.fallback_reason is None
    assert outcome.documents_embedded == 2
    assert [h.source["snapshot_id"] for h in outcome.hits] == ["s1"]
    assert outcome.hits[0].match == "semantic"
    assert outcome.hits[0].semantic_score == 1.0


def test_provider_failure_is_labelled_lexical_fallback():
    docs = [_doc("Blue running shoes; price ₹1999", "Blue running shoes", "s1")]
    for provider in (
        StubEmbeddingProvider(fail=True),
        StubEmbeddingProvider(malformed=True),
    ):
        outcome = rank_documents(docs, "running shoes", embedding_provider=provider)
        assert outcome.retrieval_mode == "lexical_fallback"
        assert outcome.fallback_reason == "provider_error"
        assert outcome.hits and outcome.hits[0].match == "lexical"
        assert outcome.hits[0].semantic_score is None


def test_no_provider_is_labelled_lexical_fallback():
    docs = [_doc("Blue running shoes; price ₹1999", "Blue running shoes", "s1")]
    outcome = rank_documents(docs, "running shoes", embedding_provider=None)
    assert outcome.retrieval_mode == "lexical_fallback"
    assert outcome.fallback_reason == "no_embedding_provider"


def test_default_provider_none_without_key(monkeypatch):
    monkeypatch.delenv("AI_EMBEDDING_ENDPOINT", raising=False)
    monkeypatch.delenv("AI_EMBEDDING_MODEL", raising=False)
    monkeypatch.setattr(get_settings(), "AI_PROVIDER", "mock")
    monkeypatch.setattr(get_settings(), "GEMINI_API_KEY", "")
    assert ks.default_embedding_provider() is None


def test_openai_compatible_provider_request_and_parse():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ]
            },
        )

    provider = OpenAICompatibleEmbeddingProvider(
        "https://embed.example.com/v1",
        "embed-model",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )
    assert provider.embed(["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert seen["url"] == "https://embed.example.com/v1/embeddings"
    assert seen["auth"] == "Bearer test-key"


def test_embedding_endpoint_must_be_https_or_localhost():
    with pytest.raises(ks.EmbeddingProviderError):
        OpenAICompatibleEmbeddingProvider("http://evil.example.com/v1", "m")
    # Localhost HTTP (local model) allowed hai.
    OpenAICompatibleEmbeddingProvider("http://127.0.0.1:11434/v1", "m")


def test_gemini_provider_key_in_header_not_url():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        return httpx.Response(
            200, json={"embeddings": [{"values": [0.5, 0.5]}]}
        )

    provider = GeminiEmbeddingProvider(
        "test-key", transport=httpx.MockTransport(handler)
    )
    assert provider.embed(["namaste"]) == [[0.5, 0.5]]
    assert seen["key"] == "test-key"
    assert "test-key" not in seen["url"]


def test_cosine_zero_and_mismatch_vectors():
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert cosine_similarity([1.0], [1.0, 0.0]) == 0.0
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0


# -- knowledge: API par label + cross-user negative ------------------------


def _snapshot(client, headers, title):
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
    ).json()


def test_knowledge_api_labels_lexical_fallback(client, auth_headers, monkeypatch):
    monkeypatch.delenv("AI_EMBEDDING_ENDPOINT", raising=False)
    monkeypatch.delenv("AI_EMBEDDING_MODEL", raising=False)
    monkeypatch.setattr(get_settings(), "AI_PROVIDER", "mock")
    monkeypatch.setattr(get_settings(), "GEMINI_API_KEY", "")
    _snapshot(client, auth_headers, "Thunder Bluetooth Speaker")
    data = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "thunder speaker"},
    ).json()
    assert data["found"] is True
    assert data["retrieval_mode"] == "lexical_fallback"
    assert data["fallback_reason"] == "no_embedding_provider"
    assert data["embedding_provider"] is None
    assert data["vector_backend"] == "none"
    assert data["documents_scanned"] >= 1
    assert data["documents_embedded"] == 0
    assert data["hits"][0]["match"] == "lexical"
    assert data["emergency"] is False


def test_knowledge_semantic_never_leaks_other_user(
    client, auth_headers, monkeypatch
):
    stub = StubEmbeddingProvider()
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=stub),
    )
    _snapshot(client, auth_headers, "Secret Bluetooth Headphones")
    own = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "wireless earbuds"},
    ).json()
    assert own["found"] is True
    assert own["retrieval_mode"] == "semantic_hybrid"
    assert own["embedding_provider"] == "stub"
    assert own["vector_backend"] in (
        "in_process_cosine",
        "pgvector_exact",
        "pgvector_hnsw",
    )
    assert own["hits"][0]["source"]["title"] == "Secret Bluetooth Headphones"

    # Dusra user: na hit, na provider ko malik ka text gaya.
    stub.seen_texts.clear()
    other = {
        "Authorization": "Bearer "
        + client.post("/v1/auth/register").json()["access_token"]
    }
    leaked = client.get(
        "/v1/listings/knowledge/search",
        headers=other,
        params={"q": "wireless earbuds"},
    ).json()
    assert leaked["found"] is False
    assert leaked["hits"] == []
    assert "Secret" not in leaked["answer"]
    assert all("Secret" not in text for text in stub.seen_texts)


def test_knowledge_emergency_query_gets_112_first(client, auth_headers):
    _snapshot(client, auth_headers, "Plain Cotton Tshirt")
    data = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "seene me dard ho raha hai"},
    ).json()
    assert data["emergency"] is True
    assert data["answer"].startswith("Ye emergency lagti hai")
    assert "112" in data["answer"]


# -- memory: contradiction, expiry, summary, context -----------------------


def _consent(client, headers, enabled=True, delete_existing=False):
    return client.post(
        "/v1/memory/consent",
        headers=headers,
        json={"memory_enabled": enabled, "delete_existing": delete_existing},
    )


def _add(client, headers, kind, key, value, **extra):
    return client.post(
        "/v1/memory",
        headers=headers,
        json={"kind": kind, "key": key, "value": value, **extra},
    )


def test_preference_contradiction_replaces_alias(client, auth_headers):
    _consent(client, auth_headers)
    _add(client, auth_headers, "preference", "pasand_rang", "kaala rang pasand hai")
    created = _add(
        client, auth_headers, "preference", "favourite_colour", "neela rang pasand hai"
    )
    assert created.status_code == 201
    assert created.json()["replaced_keys"] == ["pasand_rang"]
    listed = client.get("/v1/memory", headers=auth_headers).json()
    assert [m["key"] for m in listed] == ["favourite_colour"]
    context = client.get(
        "/v1/memory/context", headers=auth_headers, params={"q": "rang"}
    ).json()
    assert "kaala" not in context["context_text"]
    assert "neela" in context["context_text"]


def test_memory_expiry_defaults_and_ttl(client, auth_headers):
    _consent(client, auth_headers)
    preference = _add(
        client, auth_headers, "preference", "budget", "budget 2000 hai"
    ).json()
    assert preference["expires_at"] is None
    summary = _add(
        client,
        auth_headers,
        "conversation_summary",
        "pichli_baat",
        "user ne shoes ki baat ki thi",
    ).json()
    assert summary["expires_at"] is not None
    expires = datetime.fromisoformat(summary["expires_at"])
    delta = expires - datetime.now(timezone.utc)
    assert timedelta(days=89) < delta < timedelta(days=91)


def test_expired_memory_purged_and_never_in_context(
    client, auth_headers, db_session
):
    _consent(client, auth_headers)
    created = _add(
        client,
        auth_headers,
        "conversation_summary",
        "purani_baat",
        "user ne kal shoes ki baat ki thi",
        ttl_days=1,
    ).json()
    from app.models.brain import UserMemory

    row = db_session.get(UserMemory, uuid.UUID(created["id"]))
    row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    context = client.get("/v1/memory/context", headers=auth_headers).json()
    assert context["expired_purged"] == 1
    assert context["items"] == []
    assert client.get("/v1/memory", headers=auth_headers).json() == []
    assert (
        client.get(f"/v1/memory/{created['id']}", headers=auth_headers).status_code
        == 404
    )


def test_update_ttl_and_clear_expiry(client, auth_headers):
    _consent(client, auth_headers)
    created = _add(
        client,
        auth_headers,
        "conversation_summary",
        "baat",
        "user ne shoes ki baat ki thi",
    ).json()
    assert created["expires_at"] is not None
    cleared = client.patch(
        f"/v1/memory/{created['id']}",
        headers=auth_headers,
        json={"clear_expiry": True},
    ).json()
    assert cleared["expires_at"] is None
    with_ttl = client.patch(
        f"/v1/memory/{created['id']}",
        headers=auth_headers,
        json={"ttl_days": 7},
    ).json()
    assert with_ttl["expires_at"] is not None


def test_summarize_conversation_stores_extractive_summary(client, auth_headers):
    payload = {
        "messages": [
            {"role": "user", "text": "Mujhe kaala rang bahut pasand hai, shoes chahiye"},
            {"role": "user", "text": "Mera budget 2000 hai aur number 9876543210 hai"},
            {"role": "assistant", "text": "Theek hai, maine teen options dikhaya hai"},
            {"role": "user", "text": "ok"},
        ]
    }
    # Consent bina summary bhi store nahi hogi.
    assert client.post(
        "/v1/memory/summarize", headers=auth_headers, json=payload
    ).status_code == 403

    _consent(client, auth_headers)
    created = client.post(
        "/v1/memory/summarize", headers=auth_headers, json=payload
    )
    assert created.status_code == 201
    body = created.json()
    assert body["summary_method"] == "extractive_local"
    assert body["created"] is True
    assert body["statements_kept"] >= 2
    value = body["memory"]["value"]
    assert "kaala rang" in value
    assert "9876543210" not in value  # PII masked
    assert body["memory"]["kind"] == "conversation_summary"
    assert body["memory"]["expires_at"] is not None

    again = client.post("/v1/memory/summarize", headers=auth_headers, json=payload)
    assert again.status_code == 200
    assert again.json()["created"] is False
    listed = client.get(
        "/v1/memory", headers=auth_headers, params={"kind": "conversation_summary"}
    ).json()
    assert len(listed) == 1


def test_summarize_nothing_salient_stores_nothing(client, auth_headers):
    _consent(client, auth_headers)
    resp = client.post(
        "/v1/memory/summarize",
        headers=auth_headers,
        json={"messages": [{"role": "user", "text": "haan theek hai bhai"}]},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "nothing_to_summarize"
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_summarize_emergency_not_stored(client, auth_headers):
    _consent(client, auth_headers)
    resp = client.post(
        "/v1/memory/summarize",
        headers=auth_headers,
        json={
            "messages": [
                {"role": "user", "text": "mujhe shoes pasand hain, budget hai"},
                {"role": "user", "text": "seene me dard ho raha hai, saans nahi aa rahi"},
            ]
        },
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "emergency_not_stored"
    assert "112" in resp.json()["error"]["message"]
    assert client.get("/v1/memory", headers=auth_headers).json() == []


def test_context_uses_memory_and_marks_last_used(client, auth_headers):
    _consent(client, auth_headers)
    _add(client, auth_headers, "preference", "budget", "shoes ka budget 2000 hai")
    _add(client, auth_headers, "preference", "pasand_rang", "kaala rang pasand hai")
    context = client.get(
        "/v1/memory/context",
        headers=auth_headers,
        params={"q": "shoes dikhao"},
    ).json()
    assert context["memory_enabled"] is True
    assert context["emergency"] is False
    keys = [item["key"] for item in context["items"]]
    assert "budget" in keys and "pasand_rang" in keys
    budget_item = next(i for i in context["items"] if i["key"] == "budget")
    assert budget_item["why"] == "matched_words"
    assert budget_item["relevance"] > 0
    assert "[preference:budget]" in context["context_text"]
    listed = client.get("/v1/memory", headers=auth_headers).json()
    assert all(m["last_used_at"] is not None for m in listed)


def test_context_empty_when_consent_revoked_but_list_still_own(
    client, auth_headers
):
    _consent(client, auth_headers)
    _add(client, auth_headers, "preference", "budget", "budget 2000 hai")
    _consent(client, auth_headers, enabled=False, delete_existing=False)
    context = client.get(
        "/v1/memory/context", headers=auth_headers, params={"q": "budget"}
    ).json()
    assert context["memory_enabled"] is False
    assert context["items"] == []
    assert context["context_text"] == ""
    # User apni yaad dekh/mita sakta hai, bas istemal band hai.
    assert len(client.get("/v1/memory", headers=auth_headers).json()) == 1


def test_context_never_leaks_other_user_and_emergency_empty(
    client, auth_headers
):
    _consent(client, auth_headers)
    _add(client, auth_headers, "preference", "budget", "budget 2000 hai")
    other = {
        "Authorization": "Bearer "
        + client.post("/v1/auth/register").json()["access_token"]
    }
    _consent(client, other)
    context = client.get(
        "/v1/memory/context", headers=other, params={"q": "budget"}
    ).json()
    assert context["items"] == []
    assert "2000" not in context["context_text"]

    emergency = client.get(
        "/v1/memory/context",
        headers=auth_headers,
        params={"q": "seene me dard ho raha hai"},
    ).json()
    assert emergency["emergency"] is True
    assert emergency["items"] == []
    assert "112" in emergency["guidance"]


# -- feedback: pagination + export imaandaari -------------------------------


def test_feedback_export_pagination_and_truncation(client, auth_headers):
    for idx in range(3):
        resp = client.post(
            "/v1/feedback",
            headers=auth_headers,
            json={
                "verdict": "incorrect",
                "route": "emergency" if idx == 0 else "shopping",
                "user_message": f"sawal number {idx}",
                "correction": f"sahi jawab {idx}",
            },
        )
        assert resp.status_code == 201

    page1 = client.get(
        "/v1/feedback/export", headers=auth_headers, params={"limit": 2}
    ).json()
    assert page1["count"] == 2
    assert page1["total"] == 3
    assert page1["truncated"] is True
    # Purana pehle: emergency wala pehla feedback sabse pehle.
    assert page1["items"][0]["route"] == "emergency"
    assert page1["items"][0]["user_message"] == "sawal number 0"

    page2 = client.get(
        "/v1/feedback/export",
        headers=auth_headers,
        params={"limit": 2, "offset": 2},
    ).json()
    assert page2["count"] == 1
    assert page2["total"] == 3
    assert page2["truncated"] is False

    listed = client.get(
        "/v1/feedback", headers=auth_headers, params={"limit": 1, "offset": 1}
    ).json()
    assert len(listed) == 1


# -- review grounding edge ---------------------------------------------------


def _review(rating, text):
    return ReviewItemInput(rating=rating, text=text)


def test_claim_with_invented_number_dropped():
    reviews = [_review(5, "Battery lasts all day, sound is clear")]
    kept, dropped = ground_claims(["Battery lasts 48 hours"], "pro", reviews)
    assert kept == [] and dropped == 1
    reviews_with_number = [_review(5, "Battery lasts 48 hours easily")]
    kept, dropped = ground_claims(
        ["Battery lasts 48 hours"], "pro", reviews_with_number
    )
    assert dropped == 0 and kept[0].support_count == 1


def test_negated_review_does_not_support_pro():
    reviews = [_review(4, "Battery is not good, drains very fast")]
    kept, dropped = ground_claims(["Good battery"], "pro", reviews)
    assert kept == [] and dropped == 1


def test_con_claim_with_not_charging_still_supported():
    reviews = [_review(2, "Battery not charging, drains fast every day")]
    kept, dropped = ground_claims(["Battery drains fast"], "con", reviews)
    assert dropped == 0
    assert kept[0].review_refs == ["review_1"]


def test_duplicate_reviews_count_once_for_support():
    reviews = [
        _review(5, "Sound is clear and bass is deep"),
        _review(5, "Sound is clear and bass is deep"),
        _review(4, "Clear sound, comfortable fit all day"),
    ]
    kept, _ = ground_claims(["Clear sound"], "pro", reviews)
    assert kept[0].support_count == 2
    assert kept[0].review_refs == ["review_1", "review_3"]


def test_claim_html_and_pii_never_plain():
    reviews = [
        _review(5, "Sound is clear, call me on 9876543210 for details")
    ]
    kept, _ = ground_claims(
        ["<b>Clear sound</b> 9876543210"], "pro", reviews
    )
    # Number review me hai isliye claim bacha, par HTML/PII plain nahi gaya.
    assert kept
    assert "<b>" not in kept[0].claim
    assert "9876543210" not in kept[0].claim
    assert "9876543210" not in kept[0].quotes[0]


def test_non_string_and_overlong_claims_dropped_not_crash():
    reviews = [_review(5, "Sound is clear and bass is deep")]
    kept, dropped = ground_claims(
        [None, 42, "Clear sound " + "x" * 300, "Clear sound"], "pro", reviews
    )
    assert [k.claim for k in kept] == ["Clear sound"]
    assert dropped == 3


def test_overall_percent_word_rejected():
    assert _overall_numbers_ok(
        "Ninety percent of buyers love it", 4, decimal.Decimal("4.00")
    ) is False
    assert _overall_numbers_ok(
        "Mostly positive in this captured sample", 4, decimal.Decimal("4.00")
    ) is True
