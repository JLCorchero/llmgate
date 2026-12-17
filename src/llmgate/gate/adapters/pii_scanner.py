"""Adaptador de PII sobre el motor real `llmgate.pii` (T3)."""

from llmgate.pii.engine import PiiEngine


class EnginePiiScanner:
    """Implementa `PiiScanner`: devuelve los tipos de entidad, ordenados y sin duplicados."""

    def __init__(self, engine: PiiEngine) -> None:
        self._engine = engine

    def find_pii(self, text: str) -> list[str]:
        return sorted({span.entity for span in self._engine.analyze(text)})
