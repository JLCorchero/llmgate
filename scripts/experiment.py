"""CLI del experimento de ahorro (Fase 3 · T8b, stub Entrega 1)."""

from __future__ import annotations

import argparse
from pathlib import Path

from llmgate.finops.domain.attribution import ModelCatalog

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = REPO_ROOT / "policies" / "experiment.yaml"
DEFAULT_CASES = REPO_ROOT / "evals" / "experiment" / "cases.yaml"
DEFAULT_PROMPTS_DIR = REPO_ROOT / "prompts"
DEFAULT_PROXY_CONFIG = Path("/app/config.yaml")
DEFAULT_PROXY_URL = "http://litellm:4000"
DEFAULT_DB_HOST = "postgres"

EXIT_CODES: dict[str, int] = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ejecuta o estima el experimento de ahorro.")
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--confirm-real-spend", action="store_true")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--prompts-dir", type=Path, default=DEFAULT_PROMPTS_DIR)
    parser.add_argument("--proxy-config", type=Path, default=DEFAULT_PROXY_CONFIG)
    parser.add_argument("--proxy-url", default=DEFAULT_PROXY_URL)
    parser.add_argument("--db-host", default=DEFAULT_DB_HOST)
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    catalog: ModelCatalog | None = None,
) -> int:
    """Stub: devuelve 0 sin comprobar `--confirm-real-spend` ni ejecutar nada."""
    _ = _parse_args(argv)
    del catalog
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
