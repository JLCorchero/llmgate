"""Adaptador para cargar `policies/gate.yaml` en `GatePolicy` (T5)."""

from pathlib import Path

import yaml

from llmgate.gate.domain.policy import GatePolicy


def load_gate_policy(path: Path) -> GatePolicy:
    """Lee y valida el fichero YAML de política del gate."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return GatePolicy.model_validate(data)
