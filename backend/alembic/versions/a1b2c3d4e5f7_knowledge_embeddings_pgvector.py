"""Knowledge embeddings table + pgvector HNSW indexes (jab uplabdh ho).

Surakshit migration: embedding portable ARRAY(Float) column me hai, isliye
table har Postgres par banti hai. pgvector extension banane ki koshish
savepoint ke andar hoti hai — extension na mile (purana Postgres, bina
permission) to migration fail nahi hoti, sirf HNSW index nahi bante aur
app labelled in-process fallback par chalti hai.

Revision ID: a1b2c3d4e5f7
Revises: f2a3b4c5d6e7
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# app.models.knowledge.HNSW_DIMENSIONS se milta hua; migration purane
# code par bhi chale isliye yahan dohra likha hai.
_HNSW_DIMENSIONS = (384, 768, 1024, 1536)


def _pgvector_ready(bind) -> bool:
    """Extension hai ya ban sakta hai to True; warna bina tode False."""
    bind.execute(sa.text("SAVEPOINT saarthi_pgvector"))
    try:
        bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    except Exception:
        bind.execute(sa.text("ROLLBACK TO SAVEPOINT saarthi_pgvector"))
        bind.execute(sa.text("RELEASE SAVEPOINT saarthi_pgvector"))
        return False
    bind.execute(sa.text("RELEASE SAVEPOINT saarthi_pgvector"))
    return True


def upgrade() -> None:
    op.create_table(
        "knowledge_embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("doc_text", sa.Text(), nullable=False),
        sa.Column("source", postgresql.JSONB(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("embedding_model", sa.String(200), nullable=False),
        sa.Column("embedding_dim", sa.Integer(), nullable=False),
        sa.Column("embedding", postgresql.ARRAY(sa.Float()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "source_type",
            "source_id",
            "embedding_model",
            name="uq_knowledge_embeddings_owner_source_model",
        ),
    )
    op.create_index(
        "ix_knowledge_embeddings_user_model_dim",
        "knowledge_embeddings",
        ["user_id", "embedding_model", "embedding_dim"],
    )
    op.create_index(
        "ix_knowledge_embeddings_user_source",
        "knowledge_embeddings",
        ["user_id", "source_type", "source_id"],
    )

    bind = op.get_bind()
    if _pgvector_ready(bind):
        # Expression HNSW index: array ko usi dimension ke vector me
        # badalkar ANN khoj. Partial predicate dimension pakka karta hai,
        # isliye dusre dimension ki row cast me kabhi nahi phansti.
        for dim in _HNSW_DIMENSIONS:
            bind.execute(
                sa.text(
                    f"CREATE INDEX ix_knowledge_embeddings_hnsw_{dim} "
                    "ON knowledge_embeddings USING hnsw "
                    f"((embedding::vector({dim})) vector_cosine_ops) "
                    f"WHERE embedding_dim = {dim}"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    for dim in _HNSW_DIMENSIONS:
        bind.execute(
            sa.text(
                f"DROP INDEX IF EXISTS ix_knowledge_embeddings_hnsw_{dim}"
            )
        )
    op.drop_index(
        "ix_knowledge_embeddings_user_source",
        table_name="knowledge_embeddings",
    )
    op.drop_index(
        "ix_knowledge_embeddings_user_model_dim",
        table_name="knowledge_embeddings",
    )
    op.drop_table("knowledge_embeddings")
    # Extension jaan-bujh kar nahi hataya: dusri cheezein use kar sakti
    # hain, aur hatane se unka kaam toot sakta hai.
