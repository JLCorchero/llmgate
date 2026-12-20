"""Entorno de migraciones Alembic para la base `llmgate` (Fase 3 · T1)."""

import os

from alembic import context
from sqlalchemy import create_engine, pool, text

from llmgate.finops.adapters.tables import (
    REQUIRED_DATABASE_NAME,
    metadata,
    validate_database_url,
)

target_metadata = metadata


def run_migrations_offline() -> None:
    """Genera el SQL sin abrir conexión ni exigir `LLMGATE_DATABASE_URL`."""
    context.configure(
        url="postgresql+psycopg://localhost/llmgate",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Aplica migraciones verificando que la base real es exactamente `llmgate`."""
    url = validate_database_url(os.environ.get("LLMGATE_DATABASE_URL"))
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.begin() as connection:
            current_db = connection.execute(text("SELECT current_database()")).scalar_one()
            if current_db != REQUIRED_DATABASE_NAME:
                raise ValueError(
                    f"Conexión rechazada: la base actual no es '{REQUIRED_DATABASE_NAME}'"
                ) from None
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
