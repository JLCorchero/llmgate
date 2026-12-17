"""Motor de PII: análisis con Presidio y aplicación de la política (ADR-002, Decisión A).

Fase 1 · T3 · ETAPA 1 · ROJO: este fichero es un stub con las firmas finales. Los
métodos devuelven valores neutros y los tests de `tests/pii/test_engine.py` fallan por
aserción. La lógica se implementa en la ETAPA 2.

Los modelos de política viven aquí para que `recognizers.py` los importe sin ciclos.
`PiiEngine` importa `build_analyzer` de forma diferida (dentro de `__init__`).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

# Entidades soportadas por v1 (ADR-002). El orden es el de la tabla de reconocedores.
ENTITIES: tuple[str, ...] = (
    "ES_DNI",
    "ES_NIE",
    "ES_IBAN",
    "ES_CIF",
    "ES_PHONE",
    "EMAIL_ADDRESS",
)


class EntityPolicy(BaseModel):
    """Política de una entidad: acción, umbral de score y placeholder de sustitución."""

    action: Literal["mask", "block"]
    score_threshold: float
    placeholder: str


class PhonePolicy(BaseModel):
    """Parámetros específicos del reconocedor de teléfono (ADR-002)."""

    base_score_without_prefix: float
    base_score_with_prefix: float
    excluded_prefixes: list[str]
    context: list[str]


class PiiPolicy(BaseModel):
    """Política PII completa en ejecución, cargada desde `policies/pii.yaml`."""

    version: int
    language: str
    default_action: Literal["mask", "block"]
    unsupported_call_type: Literal["mask", "block"]
    entities: dict[str, EntityPolicy]
    phone: PhonePolicy


def load_policy(path: str | Path) -> PiiPolicy:
    """Carga la política desde YAML. Stub: devuelve una política vacía sin validar."""
    return PiiPolicy.model_construct(
        version=0,
        language="",
        default_action="mask",
        unsupported_call_type="block",
        entities={},
        phone=None,
    )


@dataclass(frozen=True, order=True)
class DetectedSpan:
    """Un span detectado: offsets en caracteres, entidad y score."""

    start: int
    end: int
    entity: str
    score: float


@dataclass(frozen=True)
class PolicyResult:
    """Resultado de aplicar la política: acción, texto resultante y recuento por entidad."""

    action: Literal["allow", "mask", "block"]
    text: str | None
    counts: dict[str, int]


class PiiEngine:
    """Analiza texto con Presidio y aplica la política. El analizador se construye una vez."""

    def __init__(self, policy: PiiPolicy) -> None:
        self.policy = policy
        # Stub: todavía no se construye el analizador (lo hará build_analyzer en ETAPA 2).
        self._analyzer = None

    def analyze(self, text: str) -> list[DetectedSpan]:
        """Stub: no detecta nada."""
        return []

    def apply_policy(self, text: str, spans: list[DetectedSpan]) -> PolicyResult:
        """Stub: deja pasar el texto sin enmascarar ni bloquear."""
        return PolicyResult(action="allow", text=text, counts={})

    def redact(self, text: str) -> PolicyResult:
        """Analiza y aplica la política en un solo paso."""
        return self.apply_policy(text, self.analyze(text))
