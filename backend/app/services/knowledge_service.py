"""Knowledge: grounded search over the user's own captured data.

Retrieval ke do raaste hain, aur jawab hamesha sach batata hai ki kaunsa
chala (``retrieval_mode``):

1. ``semantic_hybrid`` — jab asli embedding provider configured ho:
   - OpenAI-compatible: ``AI_EMBEDDING_ENDPOINT`` + ``AI_EMBEDDING_MODEL``
     env (key ``AI_EMBEDDING_API_KEY``, na ho to ``AI_CHAT_API_KEY``).
   - Gemini: ``AI_PROVIDER=gemini`` + ``GEMINI_API_KEY`` settings me ho
     (model ``AI_EMBEDDING_MODEL`` env, default ``gemini-embedding-001``).
   Query aur documents ke embeddings bante hain, cosine similarity se
   semantic rank milta hai, lexical score ke saath milkar hybrid rank
   banta hai. Semantic-only hit ke liye cosine >= _SEMANTIC_THRESHOLD
   chahiye, warna kamzor milan jawab me nahi ghusta.
2. ``lexical_fallback`` — bina key/provider ke, ya provider fail/malformed
   ho jaye to. Ye labelled hai: jawab me ``retrieval_mode`` aur
   ``fallback_reason`` saaf dikhta hai, semantic hone ka jhootha daava
   kabhi nahi. Mock/demo mode me bhi yahi chalta hai — nakli embeddings
   kabhi semantic ke naam par nahi jate.

Embeddings ab database me store hote hain (``knowledge_embeddings``
table, content-hash ke saath: text na badle to vector reuse, badle to
dobara banta hai). pgvector extension uplabdh ho to khoj database ke
andar hoti hai — aam dimensions (384/768/1024/1536) par HNSW ANN index
(``vector_backend="pgvector_hnsw"``), dusre dimensions par database me
hi exact cosine (``"pgvector_exact"``), 200-document seema ke bina.
Extension na ho to purana in-process cosine raasta labelled fallback
chalta hai (``"in_process_cosine"``, ek search me zyada se zyada
_MAX_EMBED_DOCUMENTS documents embed hote hain). Kaunsa backend chala,
ye jawab me hamesha dikhta hai; ``documents_scanned`` /
``documents_embedded`` / ``documents_stored`` bhi.

Owner-scoping queries me hi hai: snapshots/observations user_id par,
review summaries summary.owner_id par. Dusre user ka data document set me
aata hi nahi, isliye provider ko bhi sirf caller ka apna text jata hai.
Har hit ke saath source citation (type, id, listing, captured_at) hai aur
jawab sirf hit fields se banta hai; kuch na mile to found=False aur saaf
"nahi mila". Emergency wala sawal aaye to jawab sabse pehle 112 ki
hidayat deta hai, shopping gyaan use nahi chhupata.
"""

import hashlib
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Protocol, Sequence
from urllib.parse import urlsplit

import httpx
from pydantic import Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.knowledge import HNSW_DIMENSIONS, KnowledgeEmbedding
from app.models.product import Listing, PriceObservation, ProductSnapshot
from app.models.review import ReviewSummary as ReviewSummaryRow
from app.schemas.common import BaseSchema
from app.services.emergency_text import EMERGENCY_GUIDANCE, looks_like_emergency
from app.services.review_service import content_words

_MAX_SNAPSHOTS = 500
_MAX_OBSERVATIONS = 500
_MAX_SUMMARIES = 200
_MAX_EMBED_DOCUMENTS = 200
_SNIPPET_CHARS = 240
_EMBED_TIMEOUT_SECONDS = 5.0
_SEMANTIC_THRESHOLD = 0.35
_MAX_EMBEDDING_DIM = 8192


@dataclass
class KnowledgeDocument:
    """One searchable unit built from a single stored row."""

    text: str
    title: str
    source: Dict[str, Any]
    captured_at: Optional[datetime] = None
    # Field lines used verbatim in the extractive answer.
    facts: List[str] = field(default_factory=list)
    # Stored embedding ki pehchan (source row). Na ho to document sirf
    # in-process raaste par jata hai, database me store nahi hota.
    source_type: Optional[str] = None
    source_id: Optional[uuid.UUID] = None
    listing_id: Optional[uuid.UUID] = None

    @property
    def embed_text(self) -> str:
        return f"{self.title}. {self.text}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.embed_text.encode("utf-8")).hexdigest()


class KnowledgeHit(BaseSchema):
    snippet: str
    score: float
    source: Dict[str, Any]
    # Ye hit kis raaste se aaya: lexical shabd-milan, semantic embedding
    # milan, ya dono.
    match: Literal["lexical", "semantic", "hybrid"] = "lexical"
    # Cosine similarity jab semantic chala ho; lexical-only me None.
    semantic_score: Optional[float] = None


class KnowledgeAnswer(BaseSchema):
    found: bool
    answer: str
    hits: List[KnowledgeHit] = Field(default_factory=list)
    # Kaunsa retrieval asal me chala — imaandaar label, hamesha.
    retrieval_mode: Literal["semantic_hybrid", "lexical_fallback"] = (
        "lexical_fallback"
    )
    embedding_provider: Optional[str] = None
    embedding_model: Optional[str] = None
    # lexical_fallback ki wajah: no_embedding_provider / provider_error
    # (fail ya malformed jawab) / no_documents. Semantic chale to None.
    fallback_reason: Optional[str] = None
    vector_backend: Literal[
        "pgvector_hnsw", "pgvector_exact", "in_process_cosine", "none"
    ] = "none"
    documents_scanned: int = 0
    documents_embedded: int = 0
    # Is user+model ke kul stored embeddings (database khoj ka set).
    documents_stored: int = 0
    emergency: bool = False


class EmbeddingBackfillResult(BaseSchema):
    """Backfill ka imaandaar hisaab: kya bana, kya reuse hua, kya nahi."""

    status: Literal["done", "no_embedding_provider", "provider_error"]
    embedding_provider: Optional[str] = None
    embedding_model: Optional[str] = None
    documents_seen: int = 0
    embeddings_created: int = 0
    embeddings_updated: int = 0
    embeddings_reused: int = 0
    # Source row mit chuki ho to uska stored embedding bhi sync me
    # mit ta hai; ginti yahan saaf dikhti hai.
    embeddings_pruned: int = 0
    documents_stored: int = 0
    vector_backend: Literal[
        "pgvector_hnsw", "pgvector_exact", "in_process_cosine", "none"
    ] = "none"


# -- embedding providers ---------------------------------------------------


class EmbeddingProviderError(Exception):
    """Provider fail hua ya jawab samajh nahi aaya; caller lexical par
    gir jayega, search fail nahi hogi."""


class EmbeddingProvider(Protocol):
    name: str
    model: str

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        """Har text ka ek embedding vector, usi kram me."""
        ...


def _validate_vectors(
    vectors: Any, expected_count: int
) -> List[List[float]]:
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise EmbeddingProviderError("embedding count mismatch")
    cleaned: List[List[float]] = []
    dim: Optional[int] = None
    for vector in vectors:
        if not isinstance(vector, list) or not vector:
            raise EmbeddingProviderError("embedding vector missing")
        if len(vector) > _MAX_EMBEDDING_DIM:
            raise EmbeddingProviderError("embedding dimension too large")
        if dim is None:
            dim = len(vector)
        elif len(vector) != dim:
            raise EmbeddingProviderError("embedding dimensions differ")
        row: List[float] = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingProviderError("embedding value not numeric")
            number = float(value)
            if not math.isfinite(number):
                raise EmbeddingProviderError("embedding value not finite")
            row.append(number)
        cleaned.append(row)
    return cleaned


def _endpoint_is_safe(url: str) -> bool:
    """Operator-configured endpoint bhi HTTPS ho, ya localhost HTTP."""
    parsed = urlsplit(url)
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        return False
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }


class OpenAICompatibleEmbeddingProvider:
    """POST {endpoint}/embeddings wala raasta (OpenAI-compatible API)."""

    name = "openai_compatible"

    def __init__(
        self,
        endpoint: str,
        model: str,
        api_key: str = "",
        transport: Optional[httpx.BaseTransport] = None,
    ):
        base = endpoint.rstrip("/")
        if not base.endswith("/embeddings"):
            base = base + "/embeddings"
        if not _endpoint_is_safe(base):
            raise EmbeddingProviderError("embedding endpoint not allowed")
        self.endpoint = base
        self.model = model
        self._api_key = api_key
        self._transport = transport

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            with httpx.Client(
                timeout=_EMBED_TIMEOUT_SECONDS, transport=self._transport
            ) as client:
                response = client.post(
                    self.endpoint,
                    json={"model": self.model, "input": list(texts)},
                    headers=headers,
                )
                response.raise_for_status()
                payload = response.json()
        except EmbeddingProviderError:
            raise
        except Exception as exc:
            raise EmbeddingProviderError("embedding provider request failed") from exc
        try:
            items = sorted(payload["data"], key=lambda item: item.get("index", 0))
            vectors = [item["embedding"] for item in items]
        except Exception as exc:
            raise EmbeddingProviderError("embedding response malformed") from exc
        return _validate_vectors(vectors, len(texts))


class GeminiEmbeddingProvider:
    """Gemini batchEmbedContents REST raasta. Key sirf header me jati hai,
    URL me kabhi nahi."""

    name = "gemini"
    _BASE = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-embedding-001",
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self._api_key = api_key
        self.model = model.removeprefix("models/")
        self._transport = transport

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        url = f"{self._BASE}/{self.model}:batchEmbedContents"
        body = {
            "requests": [
                {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": text}]},
                }
                for text in texts
            ]
        }
        try:
            with httpx.Client(
                timeout=_EMBED_TIMEOUT_SECONDS, transport=self._transport
            ) as client:
                response = client.post(
                    url,
                    json=body,
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": self._api_key,
                    },
                )
                response.raise_for_status()
                payload = response.json()
        except Exception as exc:
            raise EmbeddingProviderError("embedding provider request failed") from exc
        try:
            vectors = [item["values"] for item in payload["embeddings"]]
        except Exception as exc:
            raise EmbeddingProviderError("embedding response malformed") from exc
        return _validate_vectors(vectors, len(texts))


def default_embedding_provider() -> Optional[EmbeddingProvider]:
    """Configured asli provider, warna None (lexical fallback).

    Mock/demo me kabhi nakli provider nahi banta. Config yahan env se
    padhi jati hai kyunki settings me embedding fields abhi nahi hain;
    woh jud jayein to yahi factory unhe padhegi.
    """
    endpoint = os.environ.get("AI_EMBEDDING_ENDPOINT", "").strip()
    model = os.environ.get("AI_EMBEDDING_MODEL", "").strip()
    if endpoint and model:
        api_key = os.environ.get("AI_EMBEDDING_API_KEY", "").strip() or os.environ.get(
            "AI_CHAT_API_KEY", ""
        ).strip()
        try:
            return OpenAICompatibleEmbeddingProvider(endpoint, model, api_key)
        except EmbeddingProviderError:
            return None
    try:
        from app.config import get_settings

        settings = get_settings()
    except Exception:
        return None
    gemini_key = (getattr(settings, "GEMINI_API_KEY", "") or "").strip()
    if getattr(settings, "AI_PROVIDER", "mock") == "gemini" and gemini_key:
        return GeminiEmbeddingProvider(gemini_key, model or "gemini-embedding-001")
    return None


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


# -- lexical ranking (fallback + hybrid ka ek hissa) -----------------------


def _snippet(text: str, query_words: set) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= _SNIPPET_CHARS:
        return clean
    lowered = clean.lower()
    positions = [lowered.find(w) for w in query_words if lowered.find(w) >= 0]
    start = max(0, (min(positions) if positions else 0) - 60)
    return ("…" if start else "") + clean[start : start + _SNIPPET_CHARS] + "…"


# Intent words that appear in nearly every document's facts; they say what
# the user wants to know, not which product they mean, so they must not
# create matches by themselves.
_GENERIC_QUERY_WORDS = {
    "price", "cost", "keemat", "daam", "availability", "available",
    "stock", "observed", "captured", "retailer",
}

_SOURCE_PRIORITY = {"snapshot": 3, "review_summary": 2, "price_observation": 1}


def _lexical_scores(
    documents: Sequence[KnowledgeDocument], query: str
) -> Dict[int, float]:
    """Document index -> lexical score. Zero-overlap docs never score,
    and a multi-word query needs at least two matched words (or a title
    match) so one generic word cannot drag in unrelated products."""
    query_words = content_words(query) - _GENERIC_QUERY_WORDS
    scores: Dict[int, float] = {}
    if not query_words:
        return scores
    for idx, doc in enumerate(documents):
        title_words = content_words(doc.title)
        body_words = content_words(doc.text)
        matched = query_words & (title_words | body_words)
        if not matched:
            continue
        if len(query_words) >= 2 and len(matched) < 2 and not (query_words & title_words):
            continue
        score = len(matched) / len(query_words)
        if query_words & title_words:
            score += 0.5 * len(query_words & title_words) / len(query_words)
        scores[idx] = score
    return scores


def _sort_key(documents, idx, score):
    doc = documents[idx]
    return (
        score,
        _SOURCE_PRIORITY.get(doc.source.get("type", ""), 0),
        doc.captured_at or datetime.min.replace(tzinfo=None),
    )


def search_documents(
    documents: Sequence[KnowledgeDocument], query: str, limit: int = 5
) -> List[KnowledgeHit]:
    """Shuddh lexical ranking (fallback raasta; purana vyavhaar waisa hi)."""
    query_words = content_words(query) - _GENERIC_QUERY_WORDS
    scores = _lexical_scores(documents, query)
    ranked = sorted(
        scores.items(),
        key=lambda pair: _sort_key(documents, pair[0], pair[1]),
        reverse=True,
    )
    return [
        KnowledgeHit(
            snippet=_snippet(documents[idx].text, query_words),
            score=round(score, 3),
            source=documents[idx].source,
            match="lexical",
        )
        for idx, score in ranked[:limit]
    ]


@dataclass
class _RankOutcome:
    hits: List[KnowledgeHit]
    retrieval_mode: str
    fallback_reason: Optional[str]
    documents_embedded: int


def rank_documents(
    documents: Sequence[KnowledgeDocument],
    query: str,
    limit: int = 5,
    embedding_provider: Optional[EmbeddingProvider] = None,
) -> _RankOutcome:
    """Hybrid ranking jab provider ho, warna labelled lexical fallback."""
    if embedding_provider is None or not documents:
        return _RankOutcome(
            hits=search_documents(documents, query, limit=limit),
            retrieval_mode="lexical_fallback",
            fallback_reason=(
                "no_embedding_provider" if embedding_provider is None else "no_documents"
            ),
            documents_embedded=0,
        )
    embed_docs = list(documents[:_MAX_EMBED_DOCUMENTS])
    try:
        vectors = embedding_provider.embed(
            [query] + [f"{doc.title}. {doc.text}" for doc in embed_docs]
        )
        vectors = _validate_vectors(vectors, len(embed_docs) + 1)
    except EmbeddingProviderError:
        return _RankOutcome(
            hits=search_documents(documents, query, limit=limit),
            retrieval_mode="lexical_fallback",
            fallback_reason="provider_error",
            documents_embedded=0,
        )
    except Exception:
        return _RankOutcome(
            hits=search_documents(documents, query, limit=limit),
            retrieval_mode="lexical_fallback",
            fallback_reason="provider_error",
            documents_embedded=0,
        )

    query_vector, doc_vectors = vectors[0], vectors[1:]
    lexical = _lexical_scores(documents, query)
    query_words = content_words(query) - _GENERIC_QUERY_WORDS
    combined: Dict[int, tuple] = {}
    for idx, doc in enumerate(documents):
        semantic = (
            cosine_similarity(query_vector, doc_vectors[idx])
            if idx < len(doc_vectors)
            else None
        )
        lex = lexical.get(idx, 0.0)
        semantic_hit = semantic is not None and semantic >= _SEMANTIC_THRESHOLD
        if not semantic_hit and idx not in lexical:
            continue
        # Hybrid score: semantic mazbooti + lexical pakad, dono 0..~1.5.
        score = lex + (max(semantic, 0.0) if semantic_hit else 0.0)
        if semantic_hit and idx in lexical:
            match = "hybrid"
        elif semantic_hit:
            match = "semantic"
        else:
            match = "lexical"
        combined[idx] = (score, match, semantic)
    ranked = sorted(
        combined.items(),
        key=lambda pair: _sort_key(documents, pair[0], pair[1][0]),
        reverse=True,
    )
    hits = [
        KnowledgeHit(
            snippet=_snippet(documents[idx].text, query_words),
            score=round(score, 3),
            source=documents[idx].source,
            match=match,  # type: ignore[arg-type]
            semantic_score=round(semantic, 3) if semantic is not None else None,
        )
        for idx, (score, match, semantic) in ranked[:limit]
    ]
    return _RankOutcome(
        hits=hits,
        retrieval_mode="semantic_hybrid",
        fallback_reason=None,
        documents_embedded=len(embed_docs),
    )


_AUTO_PROVIDER = object()


class KnowledgeService:
    """Builds the caller's own document set and answers from it only."""

    def __init__(self, embedding_provider: Any = _AUTO_PROVIDER):
        # Default: configured provider khud dhoondho (na mile to lexical).
        # Explicit None = provider band, hamesha lexical. Test apna stub
        # provider de sakta hai.
        self._embedding_provider = (
            None if embedding_provider is _AUTO_PROVIDER else embedding_provider
        )
        self._provider_resolved = embedding_provider is not _AUTO_PROVIDER

    def _provider(self) -> Optional[EmbeddingProvider]:
        if not self._provider_resolved:
            self._embedding_provider = default_embedding_provider()
            self._provider_resolved = True
        return self._embedding_provider

    def build_documents(self, db: Session, user_id: uuid.UUID) -> List[KnowledgeDocument]:
        docs: List[KnowledgeDocument] = []

        # Sirf zaroori columns: full ORM rows (JSONB payload samet)
        # 1200 tak load karna bekaar bhaari tha.
        snapshots = db.execute(
            select(
                ProductSnapshot.id,
                ProductSnapshot.captured_price,
                ProductSnapshot.availability,
                ProductSnapshot.created_at,
                Listing.id,
                Listing.title,
                Listing.retailer,
            )
            .join(Listing, ProductSnapshot.listing_id == Listing.id)
            .where(ProductSnapshot.user_id == user_id)
            .order_by(ProductSnapshot.created_at.desc(), ProductSnapshot.id.desc())
            .limit(_MAX_SNAPSHOTS)
        ).all()
        for snap_id, price, availability, created_at, listing_id, title, retailer in snapshots:
            facts = [
                f"{title} ({retailer})",
                f"price ₹{price}",
                f"availability {availability}",
            ]
            docs.append(
                KnowledgeDocument(
                    text="; ".join(facts),
                    title=title,
                    source={
                        "type": "snapshot",
                        "snapshot_id": str(snap_id),
                        "listing_id": str(listing_id),
                        "title": title,
                        "retailer": retailer,
                        "captured_at": created_at.isoformat() if created_at else None,
                    },
                    captured_at=created_at,
                    facts=facts,
                    source_type="snapshot",
                    source_id=snap_id,
                    listing_id=listing_id,
                )
            )

        observations = db.execute(
            select(
                PriceObservation.id,
                PriceObservation.price,
                PriceObservation.in_stock,
                PriceObservation.captured_at,
                Listing.id,
                Listing.title,
                Listing.retailer,
            )
            .join(Listing, PriceObservation.listing_id == Listing.id)
            .where(PriceObservation.user_id == user_id)
            .order_by(
                PriceObservation.captured_at.desc(), PriceObservation.id.desc()
            )
            .limit(_MAX_OBSERVATIONS)
        ).all()
        for obs_id, price, in_stock, captured_at, listing_id, title, retailer in observations:
            facts = [
                f"{title} ({retailer})",
                f"observed price ₹{price}",
                "in stock" if in_stock else "out of stock",
            ]
            docs.append(
                KnowledgeDocument(
                    text="; ".join(facts),
                    title=title,
                    source={
                        "type": "price_observation",
                        "observation_id": str(obs_id),
                        "listing_id": str(listing_id),
                        "title": title,
                        "retailer": retailer,
                        "captured_at": captured_at.isoformat() if captured_at else None,
                    },
                    captured_at=captured_at,
                    facts=facts,
                    source_type="price_observation",
                    source_id=obs_id,
                    listing_id=listing_id,
                )
            )

        summaries = db.execute(
            select(
                ReviewSummaryRow.id,
                ReviewSummaryRow.listing_id,
                ReviewSummaryRow.summary,
                ReviewSummaryRow.created_at,
            )
            .where(ReviewSummaryRow.summary["owner_id"].astext == str(user_id))
            .order_by(ReviewSummaryRow.created_at.desc(), ReviewSummaryRow.id.desc())
            .limit(_MAX_SUMMARIES)
        ).all()
        listing_ids = {row.listing_id for row in summaries}
        titles = {}
        if listing_ids:
            titles = dict(
                db.execute(
                    select(Listing.id, Listing.title).where(
                        Listing.id.in_(listing_ids)
                    )
                ).all()
            )
        for row in summaries:
            data = row.summary or {}
            parts = [data.get("overall", "")]
            parts += [f"pro: {p}" for p in data.get("pros", [])]
            parts += [f"con: {c}" for c in data.get("cons", [])]
            parts += [f"theme: {t}" for t in data.get("themes", [])]
            text = "; ".join(p for p in parts if p)
            if not text:
                continue
            title = titles.get(row.listing_id, "")
            docs.append(
                KnowledgeDocument(
                    text=f"{title}; {text}" if title else text,
                    title=title,
                    source={
                        "type": "review_summary",
                        "review_summary_id": str(row.id),
                        "listing_id": str(row.listing_id),
                        "title": title,
                        "kind": data.get("kind", "sample_stats"),
                        "captured_at": row.created_at.isoformat() if row.created_at else None,
                    },
                    captured_at=row.created_at,
                    facts=[text],
                    source_type="review_summary",
                    source_id=row.id,
                    listing_id=row.listing_id,
                )
            )

        return docs


    # -- stored embeddings + pgvector khoj --------------------------------

    @staticmethod
    def pgvector_available(db: Session) -> bool:
        """Extension sach me hai ya nahi — andaza nahi, database se poochho."""
        try:
            return bool(
                db.execute(
                    text(
                        "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                    )
                ).first()
            )
        except Exception:
            db.rollback()
            return False

    @staticmethod
    def _hnsw_index_present(db: Session, dim: int) -> bool:
        try:
            return bool(
                db.execute(
                    text(
                        "SELECT 1 FROM pg_indexes WHERE indexname = :name"
                    ),
                    {"name": f"ix_knowledge_embeddings_hnsw_{dim}"},
                ).first()
            )
        except Exception:
            db.rollback()
            return False

    def _stored_count(
        self, db: Session, user_id: uuid.UUID, model: str
    ) -> int:
        return int(
            db.execute(
                select(func.count())
                .select_from(KnowledgeEmbedding)
                .where(
                    KnowledgeEmbedding.user_id == user_id,
                    KnowledgeEmbedding.embedding_model == model,
                )
            ).scalar()
            or 0
        )

    def sync_embeddings(
        self,
        db: Session,
        user_id: uuid.UUID,
        documents: Sequence[KnowledgeDocument],
        provider: EmbeddingProvider,
    ) -> Dict[str, int]:
        """Documents ke embedding database me bharo/update karo.

        Content-hash waisa ka waisa ho to purana vector reuse (provider
        call nahi), text badla ho to dobara banta hai, naya document ho
        to banta hai. Provider fail ho to EmbeddingProviderError upar
        jata hai — aadha kaam flush nahi hota.
        """
        storable = [
            doc
            for doc in documents
            if doc.source_type and doc.source_id is not None
        ]
        existing = {
            (row.source_type, row.source_id): row
            for row in db.execute(
                select(KnowledgeEmbedding).where(
                    KnowledgeEmbedding.user_id == user_id,
                    KnowledgeEmbedding.embedding_model == provider.model,
                )
            ).scalars()
        }
        counts = {"created": 0, "updated": 0, "reused": 0}
        pending: List[KnowledgeDocument] = []
        for doc in storable:
            row = existing.get((doc.source_type, doc.source_id))
            if row is not None and row.content_hash == doc.content_hash:
                counts["reused"] += 1
            else:
                pending.append(doc)
        # Provider call batch me; pehle saare vector, phir hi likho.
        vectors: List[List[float]] = []
        batch = 100
        for start in range(0, len(pending), batch):
            chunk = pending[start : start + batch]
            got = provider.embed([doc.embed_text for doc in chunk])
            vectors.extend(_validate_vectors(got, len(chunk)))
        for doc, vector in zip(pending, vectors):
            row = existing.get((doc.source_type, doc.source_id))
            if row is None:
                row = KnowledgeEmbedding(
                    user_id=user_id,
                    source_type=doc.source_type,
                    source_id=doc.source_id,
                    embedding_model=provider.model,
                )
                db.add(row)
                counts["created"] += 1
            else:
                counts["updated"] += 1
            row.listing_id = doc.listing_id
            row.title = doc.title
            row.doc_text = doc.text
            row.source = doc.source
            row.captured_at = doc.captured_at
            row.content_hash = doc.content_hash
            row.embedding_dim = len(vector)
            row.embedding = [float(v) for v in vector]
        if pending:
            db.flush()
        counts["pruned"] = self._prune_stale_embeddings(
            db, user_id, provider.model, existing, storable
        )
        counts["stored"] = self._stored_count(db, user_id, provider.model)
        return counts

    def _prune_stale_embeddings(
        self, db, user_id, model, existing, storable
    ) -> int:
        """Source mit chuka ho to stored embedding bhi mitao.

        Pehle retention/erasure se snapshot/observation/review mit
        jata tha par uska doc_text + vector knowledge_embeddings me
        pada rehta tha aur pgvector khoj use wapas la sakti thi.
        Documents list capped hai (500/500/200), isliye sirf list se
        gayab hona kaafi nahi — asal source row ka hona jaancha jata
        hai, owner-scope ke saath. Source zinda ho to row bachi
        rehti hai chahe is baar ki capped list me na aayi ho.
        """
        live_keys = {
            (doc.source_type, doc.source_id) for doc in storable
        }
        stale = [
            row
            for key, row in existing.items()
            if key not in live_keys
        ]
        if not stale:
            return 0
        by_type: Dict[str, List[uuid.UUID]] = {}
        for row in stale:
            by_type.setdefault(row.source_type, []).append(row.source_id)
        alive: set = set()
        checks = {
            "snapshot": (
                select(ProductSnapshot.id).where(
                    ProductSnapshot.user_id == user_id
                )
            ),
            "price_observation": (
                select(PriceObservation.id).where(
                    PriceObservation.user_id == user_id
                )
            ),
            "review_summary": (
                select(ReviewSummaryRow.id).where(
                    ReviewSummaryRow.summary["owner_id"].astext
                    == str(user_id)
                )
            ),
        }
        models = {
            "snapshot": ProductSnapshot,
            "price_observation": PriceObservation,
            "review_summary": ReviewSummaryRow,
        }
        for source_type, ids in by_type.items():
            stmt = checks.get(source_type)
            if stmt is None:
                # Agyaat source type: mitane ka saboot nahi, chhodo.
                alive.update((source_type, i) for i in ids)
                continue
            found = db.execute(
                stmt.where(models[source_type].id.in_(ids))
            ).scalars()
            alive.update((source_type, i) for i in found)
        pruned = 0
        for row in stale:
            if (row.source_type, row.source_id) not in alive:
                db.delete(row)
                pruned += 1
        if pruned:
            db.flush()
        return pruned

    def backfill_embeddings(
        self, db: Session, user_id: uuid.UUID
    ) -> EmbeddingBackfillResult:
        """Purane documents ke embedding bharo. Provider na ho to
        imaandaar status, nakli semantic kabhi nahi."""
        provider = self._provider()
        documents = self.build_documents(db, user_id)
        if provider is None:
            return EmbeddingBackfillResult(
                status="no_embedding_provider",
                documents_seen=len(documents),
            )
        try:
            counts = self.sync_embeddings(db, user_id, documents, provider)
        except Exception:
            db.rollback()
            return EmbeddingBackfillResult(
                status="provider_error",
                embedding_provider=provider.name,
                embedding_model=provider.model,
                documents_seen=len(documents),
            )
        db.commit()
        backend = "in_process_cosine"
        if self.pgvector_available(db):
            backend = "pgvector_exact"
        return EmbeddingBackfillResult(
            status="done",
            embedding_provider=provider.name,
            embedding_model=provider.model,
            documents_seen=len(documents),
            embeddings_created=counts["created"],
            embeddings_updated=counts["updated"],
            embeddings_reused=counts["reused"],
            embeddings_pruned=counts.get("pruned", 0),
            documents_stored=counts["stored"],
            vector_backend=backend,  # type: ignore[arg-type]
        )

    def _pgvector_candidates(
        self,
        db: Session,
        user_id: uuid.UUID,
        provider: EmbeddingProvider,
        query_vector: Sequence[float],
        candidate_limit: int,
    ) -> tuple:
        """Database ke andar cosine khoj. (rows, backend) wapas.

        Rows: (KnowledgeEmbedding, cosine). Owner + model + dimension
        filter query me hi hai — dusre user ki row set me aati hi nahi.
        HNSW dimension par expression index wala raasta, warna database
        me exact cosine; dono me 200-document seema nahi hai.
        """
        dim = len(query_vector)
        vector_literal = "[" + ",".join(
            repr(float(v)) for v in query_vector
        ) + "]"
        use_hnsw = dim in HNSW_DIMENSIONS and self._hnsw_index_present(
            db, dim
        )
        if use_hnsw:
            distance_sql = (
                f"embedding::vector({dim}) <=> CAST(:qv AS vector({dim}))"
            )
            backend = "pgvector_hnsw"
        else:
            distance_sql = "embedding::vector <=> CAST(:qv AS vector)"
            backend = "pgvector_exact"
        found = db.execute(
            text(
                "SELECT id, " + distance_sql + " AS distance "
                "FROM knowledge_embeddings "
                "WHERE user_id = :user_id "
                "AND embedding_model = :model "
                "AND embedding_dim = :dim "
                "ORDER BY distance LIMIT :candidate_limit"
            ),
            {
                "qv": vector_literal,
                "user_id": str(user_id),
                "model": provider.model,
                "dim": dim,
                "candidate_limit": candidate_limit,
            },
        ).all()
        if not found:
            return [], backend
        rows_by_id = {
            row.id: row
            for row in db.execute(
                select(KnowledgeEmbedding).where(
                    KnowledgeEmbedding.id.in_([row_id for row_id, _ in found]),
                    KnowledgeEmbedding.user_id == user_id,
                )
            ).scalars()
        }
        return (
            [
                (rows_by_id[row_id], 1.0 - float(dist))
                for row_id, dist in found
                if row_id in rows_by_id
            ],
            backend,
        )

    def _answer_pgvector(
        self,
        db: Session,
        user_id: uuid.UUID,
        query: str,
        limit: int,
        documents: List[KnowledgeDocument],
        provider: EmbeddingProvider,
    ) -> Optional[tuple]:
        """Stored embeddings par database khoj. Provider fail ho to None
        (caller labelled lexical fallback chalega)."""
        try:
            counts = self.sync_embeddings(db, user_id, documents, provider)
            query_vector = _validate_vectors(
                provider.embed([query]), 1
            )[0]
        except Exception:
            db.rollback()
            return None
        db.commit()
        candidate_limit = max(limit * 10, 50)
        try:
            candidates, backend = self._pgvector_candidates(
                db, user_id, provider, query_vector, candidate_limit
            )
        except Exception:
            db.rollback()
            return None

        # Candidate documents par lexical score bhi, taaki hybrid rank
        # purane vyavhaar jaisa rahe; saath me current documents ke
        # lexical-only hit bhi merge hote hain (semantic top me na ho
        # tab bhi shabd-milan wala hit ghayab nahi hota).
        cand_docs = [
            KnowledgeDocument(
                text=row.doc_text,
                title=row.title,
                source=row.source,
                captured_at=row.captured_at,
                source_type=row.source_type,
                source_id=row.source_id,
                listing_id=row.listing_id,
            )
            for row, _cos in candidates
        ]
        cand_lexical = _lexical_scores(cand_docs, query)
        query_words = content_words(query) - _GENERIC_QUERY_WORDS
        merged: Dict[tuple, tuple] = {}
        for idx, (row, cosine) in enumerate(candidates):
            semantic_hit = cosine >= _SEMANTIC_THRESHOLD
            lex = cand_lexical.get(idx, 0.0)
            if not semantic_hit and idx not in cand_lexical:
                continue
            score = lex + (max(cosine, 0.0) if semantic_hit else 0.0)
            if semantic_hit and idx in cand_lexical:
                match = "hybrid"
            elif semantic_hit:
                match = "semantic"
            else:
                match = "lexical"
            doc = cand_docs[idx]
            merged[(row.source_type, str(row.source_id))] = (
                score,
                KnowledgeHit(
                    snippet=_snippet(doc.text, query_words),
                    score=round(score, 3),
                    source=doc.source,
                    match=match,  # type: ignore[arg-type]
                    semantic_score=round(cosine, 3),
                ),
                doc,
            )
        doc_lexical = _lexical_scores(documents, query)
        for idx, lex in doc_lexical.items():
            doc = documents[idx]
            key = (doc.source_type, str(doc.source_id))
            if key in merged or doc.source_type is None:
                continue
            merged[key] = (
                lex,
                KnowledgeHit(
                    snippet=_snippet(doc.text, query_words),
                    score=round(lex, 3),
                    source=doc.source,
                    match="lexical",
                ),
                doc,
            )
        ranked = sorted(
            merged.values(),
            key=lambda item: (
                item[0],
                _SOURCE_PRIORITY.get(item[2].source.get("type", ""), 0),
                item[2].captured_at or datetime.min.replace(tzinfo=None),
            ),
            reverse=True,
        )
        hits = [hit for _score, hit, _doc in ranked[:limit]]
        return hits, backend, counts

    def answer(self, db: Session, user_id: uuid.UUID, query: str, limit: int = 5) -> KnowledgeAnswer:
        emergency = looks_like_emergency(query)
        documents = self.build_documents(db, user_id)
        provider = self._provider()

        hits: Optional[List[KnowledgeHit]] = None
        vector_backend = "none"
        documents_scanned = len(documents)
        documents_embedded = 0
        documents_stored = 0
        semantic = False
        fallback_reason: Optional[str] = None

        if provider is not None and documents and self.pgvector_available(db):
            outcome_pg = self._answer_pgvector(
                db, user_id, query, limit, documents, provider
            )
            if outcome_pg is not None:
                hits, vector_backend, counts = outcome_pg
                semantic = True
                documents_stored = counts["stored"]
                documents_scanned = max(len(documents), documents_stored)
                documents_embedded = counts["stored"]
            else:
                fallback_reason = "provider_error"
        if hits is None:
            outcome = rank_documents(
                documents, query, limit=limit, embedding_provider=provider
            )
            hits = outcome.hits
            semantic = outcome.retrieval_mode == "semantic_hybrid"
            fallback_reason = outcome.fallback_reason
            vector_backend = "in_process_cosine" if semantic else "none"
            documents_embedded = outcome.documents_embedded
            if provider is not None:
                # Stored set ka hisaab fallback me bhi imaandaar dikhe.
                try:
                    documents_stored = self._stored_count(
                        db, user_id, provider.model
                    )
                except Exception:
                    db.rollback()
                    documents_stored = 0
        common = dict(
            retrieval_mode="semantic_hybrid" if semantic else "lexical_fallback",  # type: ignore[arg-type]
            embedding_provider=provider.name if semantic and provider else None,
            embedding_model=provider.model if semantic and provider else None,
            fallback_reason=fallback_reason,
            vector_backend=vector_backend,  # type: ignore[arg-type]
            documents_scanned=documents_scanned,
            documents_embedded=documents_embedded,
            documents_stored=documents_stored,
            emergency=emergency,
        )
        prefix = (EMERGENCY_GUIDANCE + "\n") if emergency else ""
        if not hits:
            return KnowledgeAnswer(
                found=False,
                answer=prefix + (
                    "Nahi mila: aapke captured products/snapshots me is sawal ka "
                    "koi grounded jawab nahi hai. Main bahar ka gyaan invent nahi karunga."
                ),
                hits=[],
                **common,
            )
        lines = []
        for hit in hits:
            src = hit.source
            when = src.get("captured_at") or "unknown time"
            lines.append(
                f"- {hit.snippet} [source: {src.get('type')} "
                f"{src.get('snapshot_id') or src.get('observation_id') or src.get('review_summary_id')}, "
                f"listing {src.get('listing_id')}, {when}]"
            )
        return KnowledgeAnswer(
            found=True,
            answer=prefix + "Aapke captured data se mila:\n" + "\n".join(lines),
            hits=hits,
            **common,
        )
