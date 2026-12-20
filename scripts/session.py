"""CLI de la sesión real de prueba (Fase 3 · T8d)."""

from __future__ import annotations

from llmgate.finops.domain.attribution import ModelCatalog


def main(
    argv: list[str] | None = None,
    *,
    catalog: ModelCatalog | None = None,
) -> int:
    """Stub de Entrega 1 (rojo)."""
    del argv, catalog
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
