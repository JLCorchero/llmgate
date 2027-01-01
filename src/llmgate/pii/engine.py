"""Motor de PII: análisis con Presidio y aplicación de la política (ADR-002, Decisión A).

Los modelos de política viven aquí para que `recognizers.py` los importe sin ciclos.
`PiiEngine` importa `recognizers` de forma diferida (dentro de `__init__`).
"""

from bisect import bisect_left, insort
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


def _priority(span: DetectedSpan) -> tuple[float, int, int, int, str]:
    """Orden de preferencia entre candidatos: -score, -longitud, inicio, fin, entidad."""
    return (-span.score, -(span.end - span.start), span.start, span.end, span.entity)


def _overlaps(a: DetectedSpan, b: DetectedSpan) -> bool:
    return a.start < b.end and b.start < a.end


def is_free(accepted: list[DetectedSpan], span: DetectedSpan) -> bool:
    """Si `span` no se solapa con ninguno. `accepted` va ordenada y no tiene solapes."""
    at = bisect_left(accepted, span)
    return not any(_overlaps(span, near) for near in accepted[max(0, at - 1) : at + 1])


def add_if_free(accepted: list[DetectedSpan], span: DetectedSpan) -> bool:
    """Inserta `span` en su sitio si no se solapa con ninguno; devuelve si ha entrado."""
    free = is_free(accepted, span)
    if free:
        insort(accepted, span)
    return free


def _resolve_overlaps(candidates: list[DetectedSpan]) -> list[DetectedSpan]:
    """Acepta candidatos por orden de preferencia sin solapes."""
    accepted: list[DetectedSpan] = []
    for candidate in sorted(candidates, key=_priority):
        add_if_free(accepted, candidate)
    return accepted


def _overlap_groups(candidates: list[DetectedSpan]) -> list[tuple[int, int, DetectedSpan]]:
    """Grupos de solape transitivo: (inicio, fin, candidato que va primero en preferencia)."""
    groups: list[tuple[int, int, DetectedSpan]] = []
    for span in sorted(candidates):
        if groups and span.start < groups[-1][1]:
            start, end, best = groups[-1]
            groups[-1] = (start, max(end, span.end), min(best, span, key=_priority))
        else:
            groups.append((span.start, span.end, span))
    return groups


class PiiEngine:
    """Analiza texto con Presidio y aplica la política. El analizador se construye una vez."""

    def __init__(self, policy: PiiPolicy) -> None:
        # Importación diferida: recognizers importa este módulo y evita el ciclo.
        from llmgate.pii import recognizers

        self.policy = policy
        self._analyzer = recognizers.build_analyzer(policy)

    def candidates(self, text: str) -> list[DetectedSpan]:
        """Candidatos que superan el umbral de su política, antes de resolver solapes."""
        results = self._analyzer.analyze(
            text=text, language=self.policy.language, entities=list(ENTITIES)
        )
        return [
            DetectedSpan(start=r.start, end=r.end, entity=r.entity_type, score=r.score)
            for r in results
            if r.score >= self.policy.entities[r.entity_type].score_threshold
        ]

    def analyze(self, text: str) -> list[DetectedSpan]:
        """Candidatos sin solapes."""
        return _resolve_overlaps(self.candidates(text))

    def blocks(self, entity: str) -> bool:
        """Indica si la política de la entidad es `block`."""
        return self.policy.entities[entity].action == "block"

    def audited_spans(self, candidates: list[DetectedSpan]) -> list[DetectedSpan]:
        """Lo que se audita: las ganadoras del solape y las entidades `block` que perdían."""
        audited = _resolve_overlaps(candidates)
        # Por entidad: dos `block` distintas que pierden en el mismo sitio se registran las dos.
        for entity in sorted({c.entity for c in candidates if self.blocks(c.entity)}):
            known = [w for w in audited if w.entity == entity]
            for span in sorted((c for c in candidates if c.entity == entity), key=_priority):
                if add_if_free(known, span):
                    audited.append(span)
        return sorted(audited)

    def apply_policy(self, text: str, candidates: list[DetectedSpan]) -> PolicyResult:
        """Aplica la política a los candidatos, que pueden solaparse.

        `block` prevalece aunque la entidad pierda el solape. Al enmascarar, cada grupo de
        solapados se sustituye entero por un solo marcador.
        """
        spans = self.audited_spans(candidates)
        if not spans:
            return PolicyResult(action="allow", text=text, counts={})
        counts: dict[str, int] = {}
        for span in spans:
            counts[span.entity] = counts.get(span.entity, 0) + 1
        if any(self.blocks(span.entity) for span in spans):
            return PolicyResult(action="block", text=None, counts=counts)
        # De derecha a izquierda: los offsets de los spans anteriores no cambian.
        redacted = text
        for start, end, best in reversed(_overlap_groups(candidates)):
            placeholder = self.policy.entities[best.entity].placeholder
            redacted = redacted[:start] + placeholder + redacted[end:]
        return PolicyResult(action="mask", text=redacted, counts=counts)

    def redact(self, text: str) -> PolicyResult:
        """Analiza y aplica la política en un solo paso."""
        return self.apply_policy(text, self.candidates(text))
