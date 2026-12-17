"""Generador determinista del dataset sintético de PII española (stub T2).

Produce registros sintéticos multi-entidad en español para los dominios
``banca`` y ``marketing``, junto con *hard negatives* y un split estratificado
``calibration`` / ``test``.
"""

from dataclasses import dataclass

DEFAULT_SEED: int = 20261217


@dataclass(frozen=True)
class Span:
    """Rango de caracteres etiquetado con una entidad PII dentro de un texto."""

    start: int
    end: int
    entity: str


@dataclass(frozen=True)
class Record:
    """Registro del dataset PII con texto, dominio, spans y marca de hard negative."""

    id: str
    domain: str
    text: str
    spans: tuple[Span, ...]
    hard_negative: bool


def generate(seed: int = DEFAULT_SEED) -> list[Record]:
    """Genera el dataset sintético completo de forma determinista a partir de ``seed``."""
    return []


def split(records: list[Record], seed: int = DEFAULT_SEED) -> dict[str, list[str]]:
    """Divide los registros en ``calibration`` (40 %) y ``test`` (60 %) estratificados."""
    return {"calibration": [], "test": []}


def to_jsonl(records: list[Record]) -> str:
    """Serializa los registros a JSONL con claves ordenadas y UTF-8 sin escapar."""
    return ""


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI: genera ``dataset.jsonl`` y ``split.json`` en ``--out``."""
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
