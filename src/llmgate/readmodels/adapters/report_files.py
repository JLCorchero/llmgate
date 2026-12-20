"""Lectura de informes en disco con SHA-256 y JSON decimal exacto (Fase 3 · T9)."""

from pathlib import Path

from llmgate.readmodels.application.import_runs import ImportRunRow


def load_eval_gate_runs(manifest_path: Path) -> list[ImportRunRow]:
    """Stub de Entrega 1 (ROJO): lee el manifiesto y los informes del Eval Gate."""
    del manifest_path
    return []


def load_experiment_run(report_path: Path) -> ImportRunRow | None:
    """Stub de Entrega 1 (ROJO): lee el informe del experimento."""
    del report_path
    return None


def load_runs(manifest_path: Path, experiment_path: Path) -> list[ImportRunRow]:
    """Stub de Entrega 1 (ROJO): valida todos los informes y los devuelve en un solo lote."""
    del manifest_path, experiment_path
    return []
