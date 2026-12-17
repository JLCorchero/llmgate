"""Tests de métricas PII y veredicto del gate (ADR-002, CA4.1 a CA4.3).

Fase 1 · T4 · ETAPA 1 · ROJO: los stubs de `metrics.py` devuelven neutros (métricas a 0 y
veredicto sin fallos), así que estos tests fallan por aserción.
"""

import re
from pathlib import Path

import pytest
import yaml

from llmgate.pii.engine import ENTITIES
from llmgate.pii.metrics import EntityMetrics, Report, Verdict, evaluate, score_records

ROOT = Path(__file__).resolve().parents[2]
GATE = yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text(encoding="utf-8"))
PII_GATE = GATE["pii"]
SUPPORT_OK = PII_GATE["min_support_test"]


def _assert_entity(
    metrics: EntityMetrics,
    *,
    tp: int,
    fp: int,
    fn: int,
    support: int,
    precision: float,
    recall: float,
    f1: float,
) -> None:
    """Comprueba conteos exactos y métricas (floats con tolerancia)."""
    assert (metrics.tp, metrics.fp, metrics.fn, metrics.support) == (tp, fp, fn, support)
    assert metrics.precision == pytest.approx(precision)
    assert metrics.recall == pytest.approx(recall)
    assert metrics.f1 == pytest.approx(f1)


def _assert_global(report: Report, *, precision: float, recall: float, f1: float) -> None:
    """Comprueba las métricas globales micro."""
    assert report.precision == pytest.approx(precision)
    assert report.recall == pytest.approx(recall)
    assert report.f1 == pytest.approx(f1)


# ---------------------------------------------------------------------------
# CA4.1 · score_records: emparejamiento por span exacto
# ---------------------------------------------------------------------------


def test_perfect_match_gives_unit_scores() -> None:
    """Predicción idéntica al oro: P = R = F1 = 1 en cada entidad y en global."""
    gold = [(0, 9, "ES_DNI"), (20, 40, "EMAIL_ADDRESS")]
    report = score_records([(gold, list(gold), False)])

    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=1,
        fp=0,
        fn=0,
        support=1,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )
    _assert_entity(
        report.per_entity["EMAIL_ADDRESS"],
        tp=1,
        fp=0,
        fn=0,
        support=1,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )
    _assert_global(report, precision=1.0, recall=1.0, f1=1.0)
    assert report.n_records == 1
    assert report.hard_negative_fp == 0


def test_one_false_positive_lowers_precision() -> None:
    """Un span extra en la predicción es un FP de su entidad: P = 1/2, R = 1."""
    report = score_records([([(0, 9, "ES_DNI")], [(0, 9, "ES_DNI"), (20, 29, "ES_DNI")], False)])

    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=1,
        fp=1,
        fn=0,
        support=1,
        precision=0.5,
        recall=1.0,
        f1=2 / 3,
    )
    _assert_global(report, precision=0.5, recall=1.0, f1=2 / 3)


def test_one_false_negative_lowers_recall() -> None:
    """Un oro no predicho es un FN de su entidad: P = 1, R = 1/2."""
    report = score_records([([(0, 9, "ES_NIE"), (20, 29, "ES_NIE")], [(0, 9, "ES_NIE")], False)])

    _assert_entity(
        report.per_entity["ES_NIE"],
        tp=1,
        fp=0,
        fn=1,
        support=2,
        precision=1.0,
        recall=0.5,
        f1=2 / 3,
    )
    _assert_global(report, precision=1.0, recall=0.5, f1=2 / 3)


def test_partial_overlap_counts_as_fp_and_fn() -> None:
    """Un solape parcial no empareja: FP de la predicción y FN del oro (P = R = 0, F1 = 0)."""
    report = score_records([([(0, 9, "ES_DNI")], [(0, 8, "ES_DNI")], False)])

    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=0,
        fp=1,
        fn=1,
        support=1,
        precision=0.0,
        recall=0.0,
        f1=0.0,
    )
    _assert_global(report, precision=0.0, recall=0.0, f1=0.0)


def test_wrong_entity_type_counts_fp_in_predicted_and_fn_in_gold() -> None:
    """Mismo span con otra entidad: FP en ES_NIE (predicha) y FN en ES_DNI (de oro)."""
    report = score_records([([(0, 9, "ES_DNI")], [(0, 9, "ES_NIE")], False)])

    _assert_entity(
        report.per_entity["ES_NIE"],
        tp=0,
        fp=1,
        fn=0,
        support=0,
        precision=0.0,
        recall=1.0,
        f1=0.0,
    )
    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=0,
        fp=0,
        fn=1,
        support=1,
        precision=1.0,
        recall=0.0,
        f1=0.0,
    )
    _assert_global(report, precision=0.0, recall=0.0, f1=0.0)


def test_duplicate_prediction_matches_gold_only_once() -> None:
    """Un oro con dos predicciones idénticas: 1 TP y 1 FP."""
    report = score_records([([(0, 9, "ES_DNI")], [(0, 9, "ES_DNI"), (0, 9, "ES_DNI")], False)])

    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=1,
        fp=1,
        fn=0,
        support=1,
        precision=0.5,
        recall=1.0,
        f1=2 / 3,
    )


def test_micro_aggregation_over_three_records() -> None:
    """Tres registros con varias entidades: conteos y micro-agregación exactos."""
    items = [
        # Registro 1: todo acertado.
        (
            [(0, 9, "ES_DNI"), (20, 40, "EMAIL_ADDRESS")],
            [(0, 9, "ES_DNI"), (20, 40, "EMAIL_ADDRESS")],
            False,
        ),
        # Registro 2: un IBAN extra (FP) y un DNI no detectado (FN).
        (
            [(0, 24, "ES_IBAN"), (30, 39, "ES_DNI")],
            [(0, 24, "ES_IBAN"), (50, 74, "ES_IBAN")],
            False,
        ),
        # Registro 3: un teléfono desplazado (FP + FN) y un CIF acertado.
        (
            [(0, 9, "ES_CIF"), (10, 20, "ES_PHONE"), (30, 40, "ES_PHONE")],
            [(0, 9, "ES_CIF"), (10, 20, "ES_PHONE"), (31, 41, "ES_PHONE")],
            False,
        ),
    ]
    report = score_records(items)

    _assert_entity(
        report.per_entity["ES_DNI"],
        tp=1,
        fp=0,
        fn=1,
        support=2,
        precision=1.0,
        recall=0.5,
        f1=2 / 3,
    )
    _assert_entity(
        report.per_entity["EMAIL_ADDRESS"],
        tp=1,
        fp=0,
        fn=0,
        support=1,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )
    _assert_entity(
        report.per_entity["ES_IBAN"],
        tp=1,
        fp=1,
        fn=0,
        support=1,
        precision=0.5,
        recall=1.0,
        f1=2 / 3,
    )
    _assert_entity(
        report.per_entity["ES_CIF"],
        tp=1,
        fp=0,
        fn=0,
        support=1,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )
    _assert_entity(
        report.per_entity["ES_PHONE"],
        tp=1,
        fp=1,
        fn=1,
        support=2,
        precision=0.5,
        recall=0.5,
        f1=0.5,
    )
    # ES_NIE no aparece en ningún registro: denominadores 0, métricas perfectas.
    _assert_entity(
        report.per_entity["ES_NIE"],
        tp=0,
        fp=0,
        fn=0,
        support=0,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )
    # Global micro: tp = 5, fp = 2 (IBAN, PHONE), fn = 2 (DNI, PHONE).
    _assert_global(report, precision=5 / 7, recall=5 / 7, f1=5 / 7)
    assert report.n_records == 3
    assert report.hard_negative_fp == 0


def test_per_entity_always_contains_the_six_entities() -> None:
    """`per_entity` tiene siempre las seis entidades, también sin registros."""
    empty_report = score_records([])
    assert set(empty_report.per_entity) == set(ENTITIES)
    assert len(empty_report.per_entity) == 6
    assert empty_report.n_records == 0
    _assert_global(empty_report, precision=1.0, recall=1.0, f1=1.0)

    one_entity = score_records([([(0, 9, "ES_DNI")], [(0, 9, "ES_DNI")], False)])
    assert set(one_entity.per_entity) == set(ENTITIES)


# ---------------------------------------------------------------------------
# CA4.1 bis · Denominadores 0
# ---------------------------------------------------------------------------


def test_entity_without_gold_nor_predictions_is_perfect() -> None:
    """Sin oro ni predicción para ES_NIE: P = R = F1 = 1 (tp + fp == 0 y tp + fn == 0)."""
    report = score_records([([(0, 9, "ES_DNI")], [(0, 9, "ES_DNI")], False)])

    _assert_entity(
        report.per_entity["ES_NIE"],
        tp=0,
        fp=0,
        fn=0,
        support=0,
        precision=1.0,
        recall=1.0,
        f1=1.0,
    )


def test_predictions_without_gold_give_zero_precision() -> None:
    """Predicción de ES_NIE sin oro: P = 0, R = 1 (sin oro), F1 = 0."""
    report = score_records([([], [(0, 9, "ES_NIE")], False)])

    _assert_entity(
        report.per_entity["ES_NIE"],
        tp=0,
        fp=1,
        fn=0,
        support=0,
        precision=0.0,
        recall=1.0,
        f1=0.0,
    )


def test_gold_without_predictions_gives_zero_recall() -> None:
    """Oro de IBAN sin predicción: P = 1 (nada predicho), R = 0, F1 = 0."""
    report = score_records([([(0, 24, "ES_IBAN")], [], False)])

    _assert_entity(
        report.per_entity["ES_IBAN"],
        tp=0,
        fp=0,
        fn=1,
        support=1,
        precision=1.0,
        recall=0.0,
        f1=0.0,
    )


# ---------------------------------------------------------------------------
# CA4.2 · hard_negative_fp
# ---------------------------------------------------------------------------


def test_hard_negative_fp_counts_only_predictions_in_hard_negative_records() -> None:
    """Solo cuentan los spans predichos en registros hard negative (2 + 1 = 3)."""
    items = [
        ([], [(0, 9, "ES_DNI"), (20, 29, "ES_NIE")], True),
        ([(0, 9, "ES_DNI")], [(0, 9, "ES_DNI"), (50, 59, "ES_DNI")], False),
        ([], [(0, 9, "EMAIL_ADDRESS")], True),
    ]
    report = score_records(items)

    assert report.hard_negative_fp == 3
    assert report.n_records == 3
    # El FP del registro positivo cuenta en ES_DNI, pero no en hard_negative_fp.
    assert report.per_entity["ES_DNI"].fp == 2


def test_hard_negative_without_predictions_counts_zero() -> None:
    """Un hard negative sin predicciones no aporta FP de hard negative."""
    report = score_records([([], [], True)])

    assert report.hard_negative_fp == 0
    assert report.n_records == 1


# ---------------------------------------------------------------------------
# CA4.3 · evaluate con el gate real
# ---------------------------------------------------------------------------


def _report(
    *,
    precision: float = 1.0,
    f1: float = 1.0,
    hard_negative_fp: int = 0,
    recalls: dict[str, float] | None = None,
    supports: dict[str, int] | None = None,
) -> Report:
    """Informe sintético. `evaluate` solo lee recall, support, precision, f1 y hard_negative_fp."""
    recalls = recalls or {}
    supports = supports or {}
    per_entity = {
        entity: EntityMetrics(
            tp=0,
            fp=0,
            fn=0,
            support=supports.get(entity, SUPPORT_OK[entity]),
            precision=1.0,
            recall=recalls.get(entity, 1.0),
            f1=1.0,
        )
        for entity in ENTITIES
    }
    return Report(
        per_entity=per_entity,
        precision=precision,
        recall=1.0,
        f1=f1,
        hard_negative_fp=hard_negative_fp,
        n_records=100,
    )


def test_compliant_report_passes_without_failures() -> None:
    """Un informe que cumple todos los umbrales (soporte en test incluido) pasa."""
    verdict = evaluate(_report(), GATE, "test")

    assert isinstance(verdict, Verdict)
    assert verdict.passed is True
    assert verdict.failures == []


@pytest.mark.parametrize("entity", ENTITIES)
def test_recall_below_threshold_fails_naming_the_entity(entity: str) -> None:
    """Recall de una entidad 0,001 por debajo de su umbral: FAIL con un solo mensaje."""
    threshold = PII_GATE["min_recall"][entity]
    verdict = evaluate(_report(recalls={entity: threshold - 0.001}), GATE, "test")

    assert verdict.passed is False
    assert len(verdict.failures) == 1
    assert entity in verdict.failures[0]
    assert re.search(r"recall|sensibilidad", verdict.failures[0], re.IGNORECASE)


@pytest.mark.parametrize("entity", ENTITIES)
def test_recall_exactly_at_threshold_passes(entity: str) -> None:
    """Límite inclusivo: recall igual al umbral pasa."""
    verdict = evaluate(_report(recalls={entity: PII_GATE["min_recall"][entity]}), GATE, "test")

    assert verdict.passed is True
    assert verdict.failures == []


def test_global_precision_below_threshold_fails() -> None:
    """Precision global 0,001 por debajo de 0,95: FAIL con un solo mensaje."""
    verdict = evaluate(_report(precision=0.949), GATE, "test")

    assert verdict.passed is False
    assert len(verdict.failures) == 1
    assert re.search(r"precisi[oó]n", verdict.failures[0], re.IGNORECASE)


def test_global_precision_exactly_at_threshold_passes() -> None:
    """Límite inclusivo: precision global igual a 0,95 pasa."""
    verdict = evaluate(_report(precision=PII_GATE["min_precision_global"]), GATE, "test")

    assert verdict.passed is True
    assert verdict.failures == []


def test_global_f1_below_threshold_fails() -> None:
    """F1 global 0,001 por debajo de 0,93: FAIL con un solo mensaje."""
    verdict = evaluate(_report(f1=0.929), GATE, "test")

    assert verdict.passed is False
    assert len(verdict.failures) == 1
    assert re.search(r"f1", verdict.failures[0], re.IGNORECASE)


def test_global_f1_exactly_at_threshold_passes() -> None:
    """Límite inclusivo: F1 global igual a 0,93 pasa."""
    verdict = evaluate(_report(f1=PII_GATE["min_f1_global"]), GATE, "test")

    assert verdict.passed is True
    assert verdict.failures == []


def test_one_hard_negative_false_positive_fails() -> None:
    """hard_negative_fp = 1 con máximo 0: FAIL con un solo mensaje."""
    verdict = evaluate(_report(hard_negative_fp=1), GATE, "test")

    assert verdict.passed is False
    assert len(verdict.failures) == 1
    assert re.search(r"negativ", verdict.failures[0], re.IGNORECASE)


@pytest.mark.parametrize("entity", ENTITIES)
def test_insufficient_support_fails_on_test_split(entity: str) -> None:
    """Soporte de test 1 por debajo del mínimo: FAIL nombrando la entidad."""
    supports = {entity: PII_GATE["min_support_test"][entity] - 1}
    verdict = evaluate(_report(supports=supports), GATE, "test")

    assert verdict.passed is False
    assert len(verdict.failures) == 1
    assert entity in verdict.failures[0]


@pytest.mark.parametrize("entity", ENTITIES)
def test_insufficient_support_is_ignored_on_calibration(entity: str) -> None:
    """El mínimo de soporte solo se exige en `test`; en `calibration` no falla."""
    supports = {entity: PII_GATE["min_support_test"][entity] - 1}
    verdict = evaluate(_report(supports=supports), GATE, "calibration")

    assert verdict.passed is True
    assert verdict.failures == []
