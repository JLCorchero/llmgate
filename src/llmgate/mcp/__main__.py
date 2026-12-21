"""Arranque por `stdio`: `python -m llmgate.mcp [--export RUTA]` (Fase 4 · T2, ADR-005).

Sin `--export` lee PostgreSQL con `LLMGATE_READER_PASSWORD` y `LLMGATE_DB_HOST` (por defecto
`postgres`). Ante argumentos, export o configuración inválidos devuelve 2 con un mensaje fijo en
`stderr`, sin reflejar valores ni rutas.
"""

import argparse
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import anyio
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from llmgate.mcp.server import build_server
from llmgate.mcp.sources import InvalidExport, build_mcp_engine, load_export_file, postgres_loader
from llmgate.readmodels.adapters.postgres_read import PostgresReadStore


class _BadArguments(Exception):
    """Argumentos no válidos, sin reflejar valores recibidos."""


class _ClosedParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _BadArguments()


def serve_stdio(server: Server) -> None:
    """Sirve por `stdio` hasta que el cliente cierre la entrada."""

    async def _run() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(_run)


def configure_logging() -> None:
    """Silencia los loggers del SDK: `stdout` es solo JSON-RPC y `stderr` lleva una línea propia."""
    logger = logging.getLogger("mcp")
    logger.setLevel(logging.CRITICAL + 1)
    logger.propagate = False
    logger.disabled = True


def main(argv: list[str] | None = None) -> int:
    """Valida la configuración y sirve por `stdio` hasta que el cliente cierre."""
    configure_logging()
    parser = _ClosedParser(prog="llmgate-mcp", exit_on_error=False)
    parser.add_argument("--export", default=None)
    try:
        args = parser.parse_args(argv)
    except (_BadArguments, argparse.ArgumentError):
        print("invalid_arguments", file=sys.stderr, flush=True)
        return 2

    if args.export is not None:
        try:
            export = load_export_file(Path(args.export))
        except InvalidExport:
            print("invalid_export", file=sys.stderr, flush=True)
            return 2
        serve_stdio(build_server(lambda: export))
        return 0

    password = os.environ.get("LLMGATE_READER_PASSWORD", "")
    if not password:
        print("missing LLMGATE_READER_PASSWORD", file=sys.stderr, flush=True)
        return 2
    host = os.environ.get("LLMGATE_DB_HOST") or "postgres"
    engine = build_mcp_engine(host=host, password=password)
    store = PostgresReadStore(engine)
    serve_stdio(build_server(postgres_loader(store, clock=lambda: datetime.now(UTC))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
