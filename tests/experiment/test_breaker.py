"""Tests del cortacircuitos del experimento (Fase 3 · T8b · CA10)."""

from decimal import Decimal

import pytest

from llmgate.experiment.domain.breaker import ExperimentBreaker


def test_last_attempt_that_fits_and_first_that_does_not() -> None:
    breaker = ExperimentBreaker(max_cost_usd=Decimal("1.80"), price_drift_abort=Decimal("1.5"))
    r1 = breaker.reserve(Decimal("0.90"))
    r2 = breaker.reserve(Decimal("0.90"))
    r3 = breaker.reserve(Decimal("0.01"))

    assert r1 is not None
    assert r2 is not None
    assert r3 is None
    assert breaker.reserved_usd == Decimal("1.80")
    assert breaker.charged_usd + breaker.reserved_usd <= Decimal("1.80")


def test_known_cost_charges_real_amount_not_worst_case() -> None:
    breaker = ExperimentBreaker(max_cost_usd=Decimal("1.00"), price_drift_abort=Decimal("1.5"))
    res = breaker.reserve(Decimal("0.60"))
    assert res is not None

    breaker.settle(res, Decimal("0.10"))

    assert breaker.charged_usd == Decimal("0.10")
    assert breaker.reserved_usd == Decimal("0")
    # El margen liberado permite reservar otro intento grande.
    res2 = breaker.reserve(Decimal("0.90"))
    assert res2 is not None


def test_unknown_cost_charges_worst_case() -> None:
    breaker = ExperimentBreaker(max_cost_usd=Decimal("1.00"), price_drift_abort=Decimal("1.5"))
    res = breaker.reserve(Decimal("0.40"))
    assert res is not None

    breaker.settle(res, None)

    assert breaker.charged_usd == Decimal("0.40")
    assert breaker.reserved_usd == Decimal("0")


def test_price_drift_trips_breaker_and_blocks_next_reserve() -> None:
    breaker = ExperimentBreaker(max_cost_usd=Decimal("10.00"), price_drift_abort=Decimal("1.5"))
    res = breaker.reserve(Decimal("0.20"))
    assert res is not None

    # 0.31 > 1.5 * 0.20 = 0.30
    breaker.settle(res, Decimal("0.31"))

    assert breaker.tripped is True
    assert breaker.trip_reason == "price_drift"
    assert breaker.reserve(Decimal("0.01")) is None


def test_price_drift_exact_limit_does_not_trip() -> None:
    breaker = ExperimentBreaker(max_cost_usd=Decimal("10.00"), price_drift_abort=Decimal("1.5"))
    res = breaker.reserve(Decimal("0.20"))
    assert res is not None

    # Exactamente 1.5 * 0.20 = 0.30 no supera el límite.
    breaker.settle(res, Decimal("0.30"))

    assert breaker.tripped is False
    assert breaker.charged_usd == Decimal("0.30")


def test_settle_rejects_unknown_or_double_reservation() -> None:
    b1 = ExperimentBreaker(max_cost_usd=Decimal("1.00"), price_drift_abort=Decimal("1.5"))
    b2 = ExperimentBreaker(max_cost_usd=Decimal("1.00"), price_drift_abort=Decimal("1.5"))
    res = b1.reserve(Decimal("0.10"))
    assert res is not None

    with pytest.raises(ValueError):
        b2.settle(res, Decimal("0.05"))
    b1.settle(res, Decimal("0.05"))
    with pytest.raises(ValueError):
        b1.settle(res, Decimal("0.05"))
