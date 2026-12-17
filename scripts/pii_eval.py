"""Evaluación PII contra el dataset y el gate (ADR-002, Decisión A).

CLI: `uv run python scripts/pii_eval.py --split calibration`. Escribe solo métricas en JSON;
nunca escribe textos del dataset ni valores de spans.

Fase 1 · T4 · ETAPA 1 · ROJO: stubs con firmas finales que devuelven valores neutros.
"""

from pathlib import Path
from typing import Any

from llmgate.pii.metrics import Report, score_records

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPLIT = "calibration"
DEFAULT_DATASET = REPO_ROOT / "evals" / "pii" / "dataset.jsonl"
DEFAULT_SPLIT_FILE = REPO_ROOT / "evals" / "pii" / "split.json"
DEFAULT_GATE = REPO_ROOT / "policies" / "gate.yaml"
DEFAULT_POLICY = REPO_ROOT / "policies" / "pii.yaml"


def load_records(dataset_path: Path, split_path: Path, split: str) -> list[dict]:
    """Devuelve los registros del split pedido, en el orden de `dataset_path`."""
    return []


def run(records: list[dict], engine: Any) -> Report:
    """Analiza cada registro con `engine.analyze(text)` y puntúa frente a su oro."""
    return score_records([])


def main(argv: list[str] | None = None, engine: Any = None) -> int:
    """Punto de entrada CLI. Devuelve el código de salida del gate y escribe el informe JSON."""
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
