"""Stub de entorno Alembic para Entrega 1 (ROJO)."""

from alembic import context

if context.is_offline_mode():
    context.configure(url="postgresql+psycopg://localhost/llmgate", literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
