"""Adaptador para cargar `policies/experiment.yaml` en `ExperimentPolicy`."""

from __future__ import annotations

from pathlib import Path

import yaml

from llmgate.experiment.domain.policy import ExperimentPolicy
from llmgate.experiment.domain.session_policy import SessionPolicy


def load_experiment_policy(path: Path) -> ExperimentPolicy:
    """Lee y valida el fichero YAML de política del experimento."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ExperimentPolicy.model_validate(data)


def load_session_policy(path: Path) -> SessionPolicy:
    """Lee y valida el fichero YAML de política de la sesión de prueba."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return SessionPolicy.model_validate(data)
