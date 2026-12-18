"""Almacén de la línea base de `main` como fichero JSON (T3).

Ausente → `None` (la caducidad la resuelve GitHub). Corrupto o con esquema inválido →
`ValueError`, que traduce el caso de uso (T5).
"""

from pathlib import Path

from pydantic import ValidationError

from llmgate.gate.domain.report import Baseline


class JsonBaselineStore:
    """Implementa `BaselineStore` leyendo un JSON validado con `Baseline`."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> Baseline | None:
        if not self._path.is_file():
            return None
        text = self._path.read_text(encoding="utf-8")
        try:
            return Baseline.model_validate_json(text)
        except ValidationError as exc:
            raise ValueError(f"línea base inválida en {self._path.name}") from exc
