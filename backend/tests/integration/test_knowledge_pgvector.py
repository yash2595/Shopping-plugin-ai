"""Knowledge pgvector portion: stored embeddings + database khoj.

Embedded Postgres me pgvector uplabdh hai to asal HNSW/exact raasta
chalta hai; na ho to test imaandaari se skip hota hai (fallback raasta
purane tests me pehle se verify hai). Provider stub hai — asli key se
live embedding call NOT VERIFIED hai.
"""

import time
import uuid

import pytest
from sqlalchemy import select, text

from app.models.knowledge import KnowledgeEmbedding
from app.models.user import User
from app.routers import listings as listings_router
from app.services.knowledge_service import KnowledgeService


class DimProvider:
    """Tay dimension wala stub: audio shabdon par pehla axis garam."""

    name = "stub"

    def __init__(self, dim=768, model=None):
        self.dim = dim
        self.model = model or f"stub-embed-{dim}"
        self.calls = 0
        self.seen_texts = []

    def embed(self, texts):
        self.calls += 1
        self.seen_texts.extend(texts)
        vectors = []
        for txt in texts:
            lowered = txt.lower()
            vec = [0.0] * self.dim
            if any(
                w in lowered
                for w in ("earbud", "headphone", "speaker", "audio")
            ):
                vec[0] = 1.0
            else:
                vec[1] = 1.0
            vectors.append(vec)
        return vectors


def _require_pgvector(db_session):
    present = db_session.execute(
        text("SELECT 1 FROM pg_extension WHERE extname='vector'")
    ).first()
    if not present:
        pytest.skip("pgvector extension is database me nahi hai")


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


def test_pgvector_hnsw_search_stores_and_reuses(
    client, auth_headers, db_session, monkeypatch
):
    _require_pgvector(db_session)
    provider = DimProvider(dim=768)
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=provider),
    )
    _snapshot(client, auth_headers, "Thunder Bluetooth Headphones")
    _snapshot(client, auth_headers, "Steel Water Bottle")

    data = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "wireless earbuds"},
    ).json()
    assert data["found"] is True
    assert data["retrieval_mode"] == "semantic_hybrid"
    assert data["vector_backend"] == "pgvector_hnsw"
    assert data["documents_stored"] >= 2
    assert data["hits"][0]["source"]["title"] == (
        "Thunder Bluetooth Headphones"
    )
    assert data["hits"][0]["match"] in ("semantic", "hybrid")
    assert data["hits"][0]["semantic_score"] == 1.0

    # Dusri khoj: stored vector reuse, document dobara embed nahi hote
    # (sirf query embed hoti hai).
    provider.seen_texts.clear()
    again = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "wireless earbuds"},
    ).json()
    assert again["vector_backend"] == "pgvector_hnsw"
    assert provider.seen_texts == ["wireless earbuds"]


def test_pgvector_exact_for_non_hnsw_dimension(
    client, auth_headers, db_session, monkeypatch
):
    _require_pgvector(db_session)
    provider = DimProvider(dim=3)
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=provider),
    )
    _snapshot(client, auth_headers, "Boom Bluetooth Speaker")
    data = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "audio speaker"},
    ).json()
    assert data["found"] is True
    assert data["vector_backend"] == "pgvector_exact"
    assert data["documents_stored"] >= 1


def test_pgvector_never_leaks_other_user(
    client, auth_headers, db_session, monkeypatch
):
    _require_pgvector(db_session)
    provider = DimProvider(dim=768)
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=provider),
    )
    _snapshot(client, auth_headers, "Secret Bluetooth Headphones")
    own = client.get(
        "/v1/listings/knowledge/search",
        headers=auth_headers,
        params={"q": "wireless earbuds"},
    ).json()
    assert own["found"] is True
    assert own["documents_stored"] >= 1

    provider.seen_texts.clear()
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
    assert leaked["documents_stored"] == 0
    assert "Secret" not in leaked["answer"]
    assert all("Secret" not in t for t in provider.seen_texts)


def test_backfill_endpoint_counts_and_reuse(
    client, auth_headers, db_session, monkeypatch
):
    _require_pgvector(db_session)
    provider = DimProvider(dim=768)
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=provider),
    )
    _snapshot(client, auth_headers, "Backfill Bluetooth Speaker")
    first = client.post(
        "/v1/listings/knowledge/embeddings/backfill", headers=auth_headers
    ).json()
    assert first["status"] == "done"
    assert first["embeddings_created"] >= 1
    assert first["documents_stored"] >= 1
    assert first["vector_backend"] in ("pgvector_exact", "pgvector_hnsw")

    second = client.post(
        "/v1/listings/knowledge/embeddings/backfill", headers=auth_headers
    ).json()
    assert second["status"] == "done"
    assert second["embeddings_created"] == 0
    assert second["embeddings_reused"] >= 1


def test_backfill_without_provider_is_honest(client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        listings_router,
        "KnowledgeService",
        lambda: KnowledgeService(embedding_provider=None),
    )
    data = client.post(
        "/v1/listings/knowledge/embeddings/backfill", headers=auth_headers
    ).json()
    assert data["status"] == "no_embedding_provider"
    assert data["embeddings_created"] == 0
    assert data["vector_backend"] == "none"


def test_pgvector_search_over_thousands_of_documents(db_session):
    """Bade data ka proof: 3000 stored documents, database khoj tez aur
    sahi; in-process seema (200) se aage ka document bhi milta hai."""
    _require_pgvector(db_session)
    owner = User()
    other = User()
    db_session.add_all([owner, other])
    db_session.flush()
    dim = 768
    rows = []
    for i in range(3000):
        vec = [0.0] * dim
        vec[1] = 1.0
        rows.append(
            KnowledgeEmbedding(
                user_id=owner.id,
                source_type="snapshot",
                source_id=uuid.uuid4(),
                title=f"Filler product {i}",
                doc_text=f"Filler product {i}; price 100",
                source={
                    "type": "snapshot",
                    "snapshot_id": str(uuid.uuid4()),
                    "title": f"Filler product {i}",
                },
                content_hash=f"{i:064d}"[-64:],
                embedding_model="stub-embed-768",
                embedding_dim=dim,
                embedding=vec,
            )
        )
    target_vec = [0.0] * dim
    target_vec[0] = 1.0
    rows.append(
        KnowledgeEmbedding(
            user_id=owner.id,
            source_type="snapshot",
            source_id=uuid.uuid4(),
            title="Target Bluetooth Headphones",
            doc_text="Target Bluetooth Headphones; price 2999",
            source={
                "type": "snapshot",
                "snapshot_id": str(uuid.uuid4()),
                "title": "Target Bluetooth Headphones",
            },
            content_hash="f" * 64,
            embedding_model="stub-embed-768",
            embedding_dim=dim,
            embedding=target_vec,
        )
    )
    # Dusre user ka waisa hi document — kabhi nahi aana chahiye.
    rows.append(
        KnowledgeEmbedding(
            user_id=other.id,
            source_type="snapshot",
            source_id=uuid.uuid4(),
            title="Other Secret Headphones",
            doc_text="Other Secret Headphones; price 1",
            source={"type": "snapshot", "title": "Other Secret Headphones"},
            content_hash="e" * 64,
            embedding_model="stub-embed-768",
            embedding_dim=dim,
            embedding=target_vec,
        )
    )
    db_session.add_all(rows)
    db_session.flush()

    service = KnowledgeService(embedding_provider=DimProvider(dim=768))
    query_vec = [0.0] * dim
    query_vec[0] = 1.0
    start = time.perf_counter()
    candidates, backend = service._pgvector_candidates(
        db_session, owner.id, DimProvider(dim=768), query_vec, 50
    )
    elapsed_ms = (time.perf_counter() - start) * 1000
    print(
        f"\npgvector khoj: 3001 documents, backend={backend}, "
        f"samay={elapsed_ms:.1f} ms"
    )
    assert backend == "pgvector_hnsw"
    assert candidates[0][0].title == "Target Bluetooth Headphones"
    assert candidates[0][1] == pytest.approx(1.0)
    assert all(
        row.title != "Other Secret Headphones" for row, _ in candidates
    )
    # Bade data par bhi khoj ek second se kahin kam.
    assert elapsed_ms < 1000
    stored = db_session.execute(
        select(KnowledgeEmbedding).where(
            KnowledgeEmbedding.user_id == owner.id
        )
    ).scalars()
    assert len(list(stored)) == 3001
