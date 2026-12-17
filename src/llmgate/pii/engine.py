"""Motor de PII: análisis con Presidio y aplicación de la política (ADR-002, Decisión A).

Los modelos de política viven aquí para que `recognizers.py` los importe sin ciclos.
`PiiEngine` importa `recognizers` de forma diferida (dentro de `__init__`).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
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
    """Carga y valida la política desde YAML (`yaml.safe_load` + Pydantic)."""
    raw = Path(path).read_text(encoding="utf-8")
    return PiiPolicy.model_validate(yaml.safe_load(raw))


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


def _resolve_overlaps(candidates: list[DetectedSpan]) -> list[DetectedSpan]:
    """Acepta candidatos por orden (-score, -longitud, inicio, fin, entidad) sin solapes."""
    ordered = sorted(
        candidates,
        key=lambda c: (-c.score, -(c.end - c.start), c.start, c.end, c.entity),
    )
    accepted: list[DetectedSpan] = []
    for candidate in ordered:
        if all(candidate.end <= a.start or a.end <= candidate.start for a in accepted):
            accepted.append(candidate)
    return sorted(accepted, key=lambda s: (s.start, s.end, s.entity))


class PiiEngine:
    """Analiza texto con Presidio y aplica la política. El analizador se construye una vez."""

    def __init__(self, policy: PiiPolicy) -> None:
        # Importación diferida: recognizers importa este módulo y evita el ciclo.
        from llmgate.pii import recognizers

        self.policy = policy
        self._analyzer = recognizers.build_analyzer(policy)

    def analyze(self, text: str) -> list[DetectedSpan]:
        """Detecta entidades, filtra por umbral de su política y resuelve solapes."""
        results = self._analyzer.analyze(
            text=text, language=self.policy.language, entities=list(ENTITIES)
        )
        candidates = [
            DetectedSpan(start=r.start, end=r.end, entity=r.entity_type, score=r.score)
            for r in results
            if r.score >= self.policy.entities[r.entity_type].score_threshold
        ]
        return _resolve_overlaps(candidates)

    def apply_policy(self, text: str, spans: list[DetectedSpan]) -> PolicyResult:
        """Aplica la política: `block` prevalece sobre `mask`; si no, sustituye por placeholder."""
        if not spans:
            return PolicyResult(action="allow", text=text, counts={})
        counts: dict[str, int] = {}
        for span in spans:
            counts[span.entity] = counts.get(span.entity, 0) + 1
        if any(self.policy.entities[span.entity].action == "block" for span in spans):
            return PolicyResult(action="block", text=None, counts=counts)
        # De derecha a izquierda: los offsets de los spans anteriores no cambian.
        redacted = text
        for span in sorted(spans, key=lambda s: s.start, reverse=True):
            placeholder = self.policy.entities[span.entity].placeholder
            redacted = redacted[: span.start] + placeholder + redacted[span.end :]
        return PolicyResult(action="mask", text=redacted, counts=counts)

    def redact(self, text: str) -> PolicyResult:
        """Analiza y aplica la política en un solo paso."""
        return self.apply_policy(text, self.analyze(text))
