"""Métricas de evaluación PII por span exacto y veredicto del gate (ADR-002, Decisión A).

Funciones puras, sin E/S. Un span predicho cuenta como TP si `(start, end, entity)` está en el
oro del mismo registro; si no, es FP de su entidad. Cada oro no emparejado es FN de su entidad.
Un solape parcial o un tipo equivocado cuentan como FP (entidad predicha) + FN (entidad de oro).

Convención de denominadores 0:
- precision = 1.0 si tp + fp == 0 (nada predicho, nada que equivocar).
- recall = 1.0 si tp + fn == 0 (nada que encontrar).
- f1 = 0.0 si precision + recall == 0; en otro caso, la media armónica 2PR / (P + R).

Fase 1 · T4 · ETAPA 1 · ROJO: stubs con firmas finales que devuelven valores neutros.
"""

from dataclasses import dataclass

from llmgate.pii.engine import ENTITIES

SpanKey = tuple[int, int, str]


@dataclass(frozen=True)
class EntityMetrics:
    """Métricas de una entidad: conteos TP/FP/FN, soporte (spans de oro) y P/R/F1."""

    tp: int
    fp: int
    fn: int
    support: int
    precision: float
    recall: float
    f1: float


@dataclass(frozen=True)
class Report:
    """Informe agregado: métricas por entidad, globales micro y FP en hard negatives."""

    per_entity: dict[str, EntityMetrics]
    precision: float
    recall: float
    f1: float
    hard_negative_fp: int
    n_records: int


@dataclass(frozen=True)
class Verdict:
    """Veredicto del gate: aprobado o no, con un mensaje en español por incumplimiento."""

    passed: bool
    failures: list[str]


def score_records(items: list[tuple[list[SpanKey], list[SpanKey], bool]]) -> Report:
    """Puntúa registros `(oro, predicción, hard_negative)` por span exacto.

    Devuelve siempre las seis entidades de `ENTITIES` en `per_entity`, aunque tengan 0.
    Las globales son micro: suman tp/fp/fn de todas las entidades. `hard_negative_fp` cuenta
    los spans predichos solo en registros marcados como hard negative.
    """
    per_entity = {
        entity: EntityMetrics(tp=0, fp=0, fn=0, support=0, precision=0.0, recall=0.0, f1=0.0)
        for entity in ENTITIES
    }
    return Report(
        per_entity=per_entity,
        precision=0.0,
        recall=0.0,
        f1=0.0,
        hard_negative_fp=0,
        n_records=0,
    )


def evaluate(report: Report, gate: dict, split: str) -> Verdict:
    """Compara el informe con los umbrales de `gate` (`policies/gate.yaml`).

    Falla (con un mensaje en español por regla) si: recall de alguna entidad < `min_recall`;
    precision global < `min_precision_global`; f1 global < `min_f1_global`;
    `hard_negative_fp` > `max_false_positives_hard_negatives`; y, solo si `split == "test"`,
    soporte de alguna entidad < `min_support_test`. Los límites son inclusivos.
    """
    return Verdict(passed=False, failures=[])
