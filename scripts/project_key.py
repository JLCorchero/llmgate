"""CLI para crear claves virtuales de proyecto registradas en `budgets` (Fase 3 · T4).

Stub mínimo para la Entrega 1 (rojo).
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crea una clave virtual de proyecto en LiteLLM y registra su presupuesto."
    )
    parser.add_argument("--project", required=True)
    parser.add_argument("--provenance", default=None)
    parser.add_argument("--max-budget", required=True)
    parser.add_argument("--period", required=True)
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--proxy-url", required=True)
    parser.add_argument("--proxy-config", required=True)
    parser.add_argument("--db-host", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Stub mínimo: devuelve 99 para fallar por aserción en rojo."""
    parser = _build_parser()
    parser.parse_args(list(argv) if argv is not None else None)
    return 99


if __name__ == "__main__":
    raise SystemExit(main())
