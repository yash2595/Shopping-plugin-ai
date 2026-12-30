"""Knowledge embeddings: user ke apne documents ke vector, database me.

Embedding portable ``ARRAY(Float)`` me store hota hai taaki schema har
Postgres par chale. pgvector extension uplabdh ho to migration usi array
par expression HNSW index banata hai (``embedding::vector(N)``) aur khoj
database ke andar hoti hai; extension na ho to app tootti nahi, purana
in-process cosine raasta labelled fallback chalta hai.

Har row owner-scoped hai (user_id FK CASCADE): dusre user ka document
khoj ke set me aata hi nahi, account delete par row bhi mit ti hai.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# In dimensions par migration HNSW (ANN) expression index banata hai.
# pgvector HNSW ki seema 2000 dimension hai; usse bade vector (jaise
# 3072) database me exact cosine se khoje jate hain, labelled.
HNSW_DIMENSIONS = (384, 768, 1024, 1536)


class KnowledgeEmbedding(Base):
    """Ek searchable document ka stored embedding (ek model ke liye)."""

    __tablename__ = "knowledge_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "source_type",
            "source_id",
            "embedding_model",
            name="uq_knowledge_embeddings_owner_source_model",
        ),
        Index(
            "ix_knowledge_embeddings_user_model_dim",
            "user_id",
            "embedding_model",
            "embedding_dim",
        ),
        # HNSW expression indexes migration banata hai jab pgvector ho;
        # yahan ghoshit hain taaki pgvector wale database par alembic
        # check ki tulna poori ho aur ghayab index drift pakda jaye.
        # Bina pgvector wale database me ye index jaan-bujh kar nahi
        # bante: alembic env ka include_object unhe tulna se bahar
        # rakhta hai, isliye check unhe missing/drift nahi bolta — app
        # labelled in-process fallback par chalti hai.
        *(
            Index(
                f"ix_knowledge_embeddings_hnsw_{dim}",
                text(f"(embedding::vector({dim})) vector_cosine_ops"),
                postgresql_using="hnsw",
                postgresql_where=text(f"embedding_dim = {dim}"),
            )
            for dim in HNSW_DIMENSIONS
        ),
        Index(
            "ix_knowledge_embeddings_user_source",
            "user_id",
            "source_type",
            "source_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    listing_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    doc_text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[Dict[str, Any]] = mapped_column(JSONB, nullable=False)
    captured_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Document text badle to hash badlega aur embedding dobara banega;
    # hash waisa ka waisa ho to purana vector reuse hota hai.
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding_dim: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[List[float]] = mapped_column(
        ARRAY(Float), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    user: Mapped["User"] = relationship("User")  # noqa: F821
