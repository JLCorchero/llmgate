"""Evaluación PII contra el dataset y el gate (ADR-002, Decisión A).

CLI: `uv run python scripts/pii_eval.py --split calibration`. Escribe solo métricas en JSON;
nunca escribe textos del dataset ni valores de spans.
"""

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from llmgate.pii.engine import PiiEngine, load_policy
from llmgate.pii.metrics import Report, Verdict, evaluate, score_records

REPO_ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("calibration", "test")
DEFAULT_SPLIT = "calibration"
DEFAULT_DATASET = REPO_ROOT / "evals" / "pii" / "dataset.jsonl"
DEFAULT_SPLIT_FILE = REPO_ROOT / "evals" / "pii" / "split.json"
DEFAULT_GATE = REPO_ROOT / "policies" / "gate.yaml"
DEFAULT_POLICY = REPO_ROOT / "policies" / "pii.yaml"


def load_records(dataset_path: Path, split_path: Path, split: str) -> list[dict]:
    """Devuelve los registros del split pedido, en el orden de `dataset_path`."""
    split_info = json.loads(split_path.read_text(encoding="utf-8"))
    wanted_ids = set(split_info[split])
    records = []
    for line in dataset_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record["id"] in wanted_ids:
            records.append(record)
    return records


def run(records: list[dict], engine: Any) -> Report:
    """Analiza cada registro con `engine.analyze(text)` y puntúa frente a su oro."""
    items = []
    for record in records:
        predicted = [(span.start, span.end, span.entity) for span in engine.analyze(record["text"])]
        gold = [(span["start"], span["end"], span["entity"]) for span in record["spans"]]
        items.append((gold, predicted, bool(record["hard_negative"])))
    return score_records(items)


def _report_to_dict(split: str, report: Report, verdict: Verdict) -> dict:
    """Convierte el informe en un dict solo con métricas (sin textos ni valores)."""
    return {
        "split": split,
        "verdict": "PASS" if verdict.passed else "FAIL",
        "failures": verdict.failures,
        "global": {"precision": report.precision, "recall": report.recall, "f1": report.f1},
        "hard_negative_fp": report.hard_negative_fp,
        "n_records": report.n_records,
        "per_entity": {entity: asdict(metrics) for entity, metrics in report.per_entity.items()},
    }


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Define y parsea los argumentos de la CLI."""
    parser = argparse.ArgumentParser(description="Evalúa la detección PII contra el gate.")
    parser.add_argument("--split", choices=SPLITS, default=DEFAULT_SPLIT)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--split-file", type=Path, default=DEFAULT_SPLIT_FILE)
    parser.add_argument("--gate", type=Path, default=DEFAULT_GATE)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.out is None:
        args.out = REPO_ROOT / "reports" / f"pii_eval_{args.split}.json"
    return args


def main(argv: list[str] | None = None, engine: Any = None) -> int:
    """Punto de entrada CLI. Devuelve el código de salida del gate y escribe el informe JSON."""
    args = _parse_args(argv)
    gate = yaml.safe_load(args.gate.read_text(encoding="utf-8"))
    if engine is None:
        engine = PiiEngine(load_policy(args.policy))

    records = load_records(args.dataset, args.split_file, args.split)
    report = run(records, engine)
    verdict = evaluate(report, gate, args.split)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    data = _report_to_dict(args.split, report, verdict)
    args.out.write_text(
        json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    exit_codes = gate["exit_codes"]
    return exit_codes["PASS"] if verdict.passed else exit_codes["FAIL"]


if __name__ == "__main__":
    raise SystemExit(main())
