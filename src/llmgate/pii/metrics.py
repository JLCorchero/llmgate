"""Métricas de evaluación PII por span exacto y veredicto del gate (ADR-002, Decisión A).

Funciones puras, sin E/S. Un span predicho cuenta como TP si `(start, end, entity)` está en el
oro del mismo registro; si no, es FP de su entidad. Cada oro no emparejado es FN de su entidad.
Un solape parcial o un tipo equivocado cuentan como FP (entidad predicha) + FN (entidad de oro).

Convención de denominadores 0:
- precision = 1.0 si tp + fp == 0 (nada predicho, nada que equivocar).
- recall = 1.0 si tp + fn == 0 (nada que encontrar).
- f1 = 0.0 si precision + recall == 0; en otro caso, la media armónica 2PR / (P + R).
"""

from collections import Counter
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


def _precision(tp: int, fp: int) -> float:
    """Precisión con denominador 0 convertido en 1.0 (nada predicho)."""
    return tp / (tp + fp) if tp + fp else 1.0


def _recall(tp: int, fn: int) -> float:
    """Recall con denominador 0 convertido en 1.0 (nada que encontrar)."""
    return tp / (tp + fn) if tp + fn else 1.0


def _f1(precision: float, recall: float) -> float:
    """Media armónica de precisión y recall; 0.0 si ambas son 0."""
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _entity_metrics(tp: int, fp: int, fn: int, support: int) -> EntityMetrics:
    """Construye las métricas de una entidad a partir de sus conteos."""
    precision = _precision(tp, fp)
    recall = _recall(tp, fn)
    return EntityMetrics(
        tp=tp,
        fp=fp,
        fn=fn,
        support=support,
        precision=precision,
        recall=recall,
        f1=_f1(precision, recall),
    )


def score_records(items: list[tuple[list[SpanKey], list[SpanKey], bool]]) -> Report:
    """Puntúa registros `(oro, predicción, hard_negative)` por span exacto.

    Devuelve siempre las seis entidades de `ENTITIES` en `per_entity`, aunque tengan 0.
    Las globales son micro: suman tp/fp/fn de todas las entidades. `hard_negative_fp` cuenta
    los spans predichos solo en registros marcados como hard negative.
    """
    tp_by_entity: Counter[str] = Counter()
    fp_by_entity: Counter[str] = Counter()
    fn_by_entity: Counter[str] = Counter()
    support_by_entity: Counter[str] = Counter()
    hard_negative_fp = 0

    for gold, predicted, hard_negative in items:
        # Multiconjuntos: un oro empareja una sola vez; un duplicado predicho es FP.
        gold_count = Counter(gold)
        predicted_count = Counter(predicted)
        matched = gold_count & predicted_count

        for (_, _, entity), count in matched.items():
            tp_by_entity[entity] += count
        for (_, _, entity), count in (predicted_count - matched).items():
            fp_by_entity[entity] += count
        for (_, _, entity), count in (gold_count - matched).items():
            fn_by_entity[entity] += count
        for (_, _, entity), count in gold_count.items():
            support_by_entity[entity] += count

        if hard_negative:
            hard_negative_fp += len(predicted)

    per_entity = {
        entity: _entity_metrics(
            tp_by_entity[entity],
            fp_by_entity[entity],
            fn_by_entity[entity],
            support_by_entity[entity],
        )
        for entity in ENTITIES
    }

    total_tp = sum(tp_by_entity.values())
    total_fp = sum(fp_by_entity.values())
    total_fn = sum(fn_by_entity.values())
    global_precision = _precision(total_tp, total_fp)
    global_recall = _recall(total_tp, total_fn)

    return Report(
        per_entity=per_entity,
        precision=global_precision,
        recall=global_recall,
        f1=_f1(global_precision, global_recall),
        hard_negative_fp=hard_negative_fp,
        n_records=len(items),
    )


def evaluate(report: Report, gate: dict, split: str) -> Verdict:
    """Compara el informe con los umbrales de `gate` (`policies/gate.yaml`).

    Falla (con un mensaje en español por regla) si: recall de alguna entidad < `min_recall`;
    precision global < `min_precision_global`; f1 global < `min_f1_global`;
    `hard_negative_fp` > `max_false_positives_hard_negatives`; y, solo si `split == "test"`,
    soporte de alguna entidad < `min_support_test`. Los límites son inclusivos.
    """
    policy = gate["pii"]
    failures: list[str] = []

    for entity in ENTITIES:
        metrics = report.per_entity[entity]
        min_recall = policy["min_recall"][entity]
        if metrics.recall < min_recall:
            failures.append(
                f"{entity}: recall {metrics.recall:.4f} por debajo del mínimo {min_recall}"
            )

    if split == "test":
        for entity in ENTITIES:
            support = report.per_entity[entity].support
            min_support = policy["min_support_test"][entity]
            if support < min_support:
                failures.append(
                    f"{entity}: soporte de test {support} por debajo del mínimo {min_support}"
                )

    min_precision = policy["min_precision_global"]
    if report.precision < min_precision:
        failures.append(
            f"precisión global {report.precision:.4f} por debajo del mínimo {min_precision}"
        )

    min_f1 = policy["min_f1_global"]
    if report.f1 < min_f1:
        failures.append(f"F1 global {report.f1:.4f} por debajo del mínimo {min_f1}")

    max_hard_negative_fp = policy["max_false_positives_hard_negatives"]
    if report.hard_negative_fp > max_hard_negative_fp:
        failures.append(
            f"falsos positivos en hard negatives: {report.hard_negative_fp} "
            f"por encima del máximo {max_hard_negative_fp}"
        )

    return Verdict(passed=not failures, failures=failures)
