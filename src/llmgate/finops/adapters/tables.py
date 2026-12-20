"""Stub de metadata y guarda de base de datos para Entrega 1 (ROJO)."""

from sqlalchemy import MetaData

REQUIRED_DATABASE_NAME = "llmgate"

metadata = MetaData()


def validate_database_url(url: str | None) -> str:
    """Normaliza `LLMGATE_DATABASE_URL` y exige la base exacta `llmgate`.

    Stub mínimo para Entrega 1 (ROJO).
    """
    return "" if url is None else url
