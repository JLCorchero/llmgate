"""Lectura de informes en disco con SHA-256 y JSON decimal exacto (Fase 3 · T9)."""

import hashlib
import json
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path

from llmgate.readmodels.application.import_runs import (
    ImportRunRow,
    ImportRunsError,
    build_eval_gate_row,
    build_experiment_row,
)


def _read_json_with_sha(path: Path, *, invalid_code: str) -> tuple[Mapping[str, object], str]:
    """Lee los bytes una sola vez, calcula su SHA-256 y los interpreta con `Decimal`."""
    try:
        raw = path.read_bytes()
    except OSError:
        raise ImportRunsError("unreadable_report") from None

    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw.decode("utf-8"), parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise ImportRunsError("invalid_json") from None

    if not isinstance(data, dict):
        raise ImportRunsError(invalid_code)
    return data, digest


def load_eval_gate_runs(manifest_path: Path) -> list[ImportRunRow]:
    """Lee el manifiesto y los informes del Eval Gate, validando todo antes de devolver."""
    manifest, _ = _read_json_with_sha(manifest_path, invalid_code="invalid_report")
    runs_raw = manifest.get("runs")
    if not isinstance(runs_raw, list):
        raise ImportRunsError("invalid_report")

    rows: list[ImportRunRow] = []
    base_dir = manifest_path.parent
    for entry in runs_raw:
        if not isinstance(entry, Mapping):
            raise ImportRunsError("invalid_report")
        run_id = entry.get("run_id")
        if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id <= 0:
            raise ImportRunsError("invalid_report")
        report_path = base_dir / str(run_id) / "eval_gate.json"
        report, digest = _read_json_with_sha(report_path, invalid_code="invalid_report")
        rows.append(build_eval_gate_row(entry, report, computed_sha256=digest))
    return rows


def load_experiment_run(report_path: Path) -> ImportRunRow:
    """Lee y valida el informe del experimento."""
    report, digest = _read_json_with_sha(report_path, invalid_code="invalid_experiment")
    return build_experiment_row(report, computed_sha256=digest)


def load_runs(manifest_path: Path, experiment_path: Path) -> list[ImportRunRow]:
    """Valida todos los informes y los devuelve en un solo lote."""
    gate_rows = load_eval_gate_runs(manifest_path)
    experiment_row = load_experiment_run(experiment_path)
    return [*gate_rows, experiment_row]
