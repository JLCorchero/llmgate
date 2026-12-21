"""CLI para exportar el JSON estático del panel desde PostgreSQL (Fase 3 · T9)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import NoReturn

from pydantic import ValidationError

from llmgate.readmodels.adapters.export_json import serialize_export
from llmgate.readmodels.adapters.postgres_read import PostgresReadStore, build_reader_engine
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.ports import ReadStoreUnavailable


class _SafeArgumentParser(argparse.ArgumentParser):
    """Parser que nunca repite valores recibidos ni acepta abreviaturas."""

    def error(self, message: str) -> NoReturn:
        del message
        sys.stderr.write("invalid_arguments\n")
        raise SystemExit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
        description="Exporta el JSON estático del panel en modo de solo lectura.",
        allow_abbrev=False,
    )
    parser.add_argument("--db-host", default="postgres")
    parser.add_argument("--db-port", type=int, default=5432)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI. Escribe el JSON en `stdout` solo cuando está completo."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    password = os.environ.get("LLMGATE_READER_PASSWORD", "").strip()
    if not password:
        sys.stderr.write("missing_env_llmgate_reader_password\n")
        return 2

    engine = build_reader_engine(host=args.db_host, password=password, port=args.db_port)
    try:
        with PostgresReadStore(engine).snapshot() as store:
            export = build_export(store, now=datetime.now(UTC))
        text = serialize_export(export)
    except ReadStoreUnavailable:
        sys.stderr.write("database_unavailable\n")
        return 1
    except ValidationError:
        sys.stderr.write("invalid_data\n")
        return 1
    finally:
        engine.dispose()

    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
