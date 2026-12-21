"""CLI para importar informes del Eval Gate y del experimento en `eval_runs` (Fase 3 · T9)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from llmgate.finops.adapters.postgres_store import build_engine
from llmgate.readmodels.adapters.postgres_eval_runs import PostgresEvalRunWriter
from llmgate.readmodels.adapters.report_files import load_runs
from llmgate.readmodels.application.import_runs import ImportRunsError, import_eval_runs

DEFAULT_MANIFEST = "/app/docs/phases/fase-2/informes/manifest.json"
DEFAULT_EXPERIMENT = "/app/docs/phases/fase-3/informes/experimento-ahorro.json"


class _SafeArgumentParser(argparse.ArgumentParser):
    """Parser que nunca repite valores recibidos ni acepta abreviaturas."""

    def error(self, message: str) -> NoReturn:
        del message
        sys.stderr.write("invalid_arguments\n")
        raise SystemExit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
        description="Importa informes del Eval Gate y del experimento a `eval_runs`.",
        allow_abbrev=False,
    )
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--experiment", default=DEFAULT_EXPERIMENT)
    parser.add_argument("--db-host", default="postgres")
    parser.add_argument("--db-port", type=int, default=5432)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI. Imprime solo los dos recuentos por `stdout`."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    password = os.environ.get("LLMGATE_WRITER_PASSWORD", "").strip()
    if not password:
        sys.stderr.write("missing_env_llmgate_writer_password\n")
        return 2

    try:
        rows = load_runs(Path(args.manifest), Path(args.experiment))
    except ImportRunsError as exc:
        sys.stderr.write(f"{exc.code}\n")
        return 1

    engine = build_engine(host=args.db_host, password=password, port=args.db_port)
    try:
        summary = import_eval_runs(rows, PostgresEvalRunWriter(engine))
    except ImportRunsError as exc:
        sys.stderr.write(f"{exc.code}\n")
        return 1
    finally:
        engine.dispose()

    sys.stdout.write(f"inserted={summary.inserted} already_imported={summary.already_imported}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
