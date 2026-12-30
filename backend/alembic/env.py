from logging.config import fileConfig
import os
import sys

from sqlalchemy import engine_from_config, pool
from alembic import context

# Ensure backend root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.config import get_settings
from app.models import Base

settings = get_settings()

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Respect passed URL if configured (e.g. during test migrations), otherwise fallback to DIRECT_DATABASE_URL
configured_url = config.get_main_option("sqlalchemy.url")
env_override = os.environ.get("ALEMBIC_DATABASE_URL")
if env_override:
    config.set_main_option("sqlalchemy.url", env_override)
elif not configured_url or "localhost/dbname" in configured_url:
    config.set_main_option("sqlalchemy.url", settings.DIRECT_DATABASE_URL)

target_metadata = Base.metadata

# HNSW expression indexes (ix_knowledge_embeddings_hnsw_*) model me
# ghoshit hain, par migration unhe sirf tab banata hai jab database me
# pgvector extension uplabdh ho (a1b2c3d4e5f7). Bina pgvector wale
# Postgres par (plain postgres image, kuch managed free tier) ye index
# jaan-bujh kar nahi bante aur app labelled in-process fallback chalati
# hai — wo drift nahi hai. Isliye extension na ho to alembic check /
# autogenerate in indexes ko tulna se bahar rakhta hai; extension ho to
# tulna poori hoti hai aur ghayab index drift ke roop me pakda jayega.
_HNSW_INDEX_PREFIX = "ix_knowledge_embeddings_hnsw_"


def _include_object(pgvector_present):
    def include(object_, name, type_, reflected, compare_to):
        if (
            type_ == "index"
            and name is not None
            and name.startswith(_HNSW_INDEX_PREFIX)
            and not pgvector_present
        ):
            return False
        return True

    return include


def _pgvector_present(connection) -> bool:
    if connection.dialect.name != "postgresql":
        return False
    try:
        from sqlalchemy import text

        present = (
            connection.execute(
                text(
                    "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                )
            ).scalar()
            is not None
        )
        # Ye sirf padhne wali jaanch hai; iska autobegin transaction
        # khula reh gaya to alembic ka begin_transaction usi ke andar
        # savepoint banata hai aur connection band hote hi poori
        # migration rollback ho jati hai (fresh DB par table bante
        # hi nahi the). Jaanch ke baad transaction band karo.
        connection.rollback()
        return present
    except Exception:
        # Pata na chale to surakshit raasta: HNSW tulna chhodo, check
        # bina wajah fail na ho. Asal index haalat app runtime me
        # _hnsw_index_present se jaanchti hai.
        connection.rollback()
        return False


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Offline me database se poochh nahi sakte ki pgvector hai ya
        # nahi; HNSW index conditional hai isliye tulna se bahar.
        include_object=_include_object(pgvector_present=False),
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=_include_object(
                pgvector_present=_pgvector_present(connection)
            ),
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
