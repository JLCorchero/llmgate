"""CLI para crear claves virtuales de proyecto registradas en `budgets` (Fase 3 · T4)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import NoReturn

from llmgate.finops.adapters.litellm_keys import LiteLlmKeyIssuer
from llmgate.finops.adapters.postgres_budgets import PostgresBudgetRegistry
from llmgate.finops.adapters.postgres_store import build_engine
from llmgate.finops.adapters.proxy_catalog import load_catalog
from llmgate.finops.application.create_project_key import ProjectKeyError, create_project_key
from llmgate.finops.domain.project_budget import BudgetRejected, build_project_budget


class _SafeArgumentParser(argparse.ArgumentParser):
    """Parser que nunca repite valores recibidos en sus mensajes de error."""

    def error(self, message: str) -> NoReturn:
        del message
        sys.stderr.write("Error: argumentos inválidos\n")
        raise SystemExit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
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


def _require_env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.stderr.write(f"Error: falta la variable de entorno obligatoria {name}\n")
        return None
    return value


def _parse_budget(raw: str) -> Decimal | None:
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def main(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada CLI. Salida: 0 creada, 1 no creada, 2 estado desconocido."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    master_key = _require_env("LITELLM_MASTER_KEY")
    if master_key is None:
        return 1
    writer_password = _require_env("LLMGATE_WRITER_PASSWORD")
    if writer_password is None:
        return 1

    amount = _parse_budget(args.max_budget)
    if amount is None:
        sys.stderr.write("Error: invalid_budget\n")
        return 1

    catalog = load_catalog(args.proxy_config)
    try:
        budget = build_project_budget(
            project=args.project,
            provenance=args.provenance,
            max_budget_usd=amount,
            period=args.period,
            models=args.models,
            catalog=catalog,
        )
    except BudgetRejected as exc:
        sys.stderr.write(f"Error: {exc.code}\n")
        return 1

    engine = build_engine(host=args.db_host, password=writer_password)
    try:
        registry = PostgresBudgetRegistry(engine)
        issuer = LiteLlmKeyIssuer(args.proxy_url, master_key)
        key = create_project_key(budget, registry, issuer, datetime.now(UTC))
    except ProjectKeyError as exc:
        sys.stderr.write(f"Error: {exc.code}\n")
        return 2 if exc.code == "key_state_unknown" else 1
    finally:
        engine.dispose()

    sys.stdout.write(f"{key}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
