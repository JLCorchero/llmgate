"""Arranque por `stdio`: `python -m llmgate.mcp [--export RUTA]` (Fase 4, ADR-005). Stub de T1.

Sin `--export` lee PostgreSQL con `LLMGATE_READER_PASSWORD` y `LLMGATE_DB_HOST` (por defecto
`postgres`). Ante argumentos, export o configuración inválidos devuelve 2 con un mensaje fijo en
`stderr`, sin reflejar valores ni rutas.
"""

import sys

from mcp.server.lowlevel import Server


def serve_stdio(server: Server) -> None:
    """Sirve por `stdio` hasta que el cliente cierre la entrada."""


def configure_logging() -> None:
    """Silencia los loggers del SDK: `stdout` es solo JSON-RPC y `stderr` lleva una línea propia."""


def main(argv: list[str] | None = None) -> int:
    """Valida la configuración y sirve por `stdio` hasta que el cliente cierre."""
    return 0


if __name__ == "__main__":
    sys.exit(main())
