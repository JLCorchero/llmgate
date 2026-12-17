"""CostBreaker: secuencial, fail-closed y sin estado global (ADR-003, T2a)."""

import math
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from llmgate.gate.domain.cost import (
    CallEstimate,
    CostBreaker,
    CostConfig,
    estimate_call,
)

ROOT = Path(__file__).resolve().parents[2]


def make_config(**overrides: float) -> CostConfig:
    values: dict[str, float] = {
        "max_cost_usd": 0.10,
        "input_usd_per_token": 1e-7,
        "output_usd_per_token": 4e-7,
        "bytes_per_token": 2,
        "overhead_tokens_per_message": 8,
        "overhead_tokens_per_schema": 64,
        "safety_factor": 1.25,
        "drift_abort": 1.5,
    }
    values.update(overrides)
    return CostConfig(**values)  # type: ignore[arg-type]


def est(worst: float) -> CallEstimate:
    return CallEstimate(input_tokens=1, max_tokens=1, worst_case_usd=worst)


# --- CostConfig: validación en la construcción -----------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "max_cost_usd",
        "input_usd_per_token",
        "output_usd_per_token",
        "bytes_per_token",
        "overhead_tokens_per_message",
        "overhead_tokens_per_schema",
    ],
)
@pytest.mark.parametrize("bad", [0, -1])
def test_config_rejects_non_positive_fields(field: str, bad: float) -> None:
    with pytest.raises(ValueError):
        make_config(**{field: bad})


def test_config_rejects_nan_max() -> None:
    with pytest.raises(ValueError):
        make_config(max_cost_usd=float("nan"))


def test_config_rejects_safety_factor_below_one() -> None:
    with pytest.raises(ValueError):
        make_config(safety_factor=0.99)


def test_config_accepts_safety_factor_exactly_one() -> None:
    assert make_config(safety_factor=1.0).safety_factor == 1.0


def test_config_rejects_drift_abort_of_one() -> None:
    with pytest.raises(ValueError):
        make_config(drift_abort=1.0)


def test_config_accepts_drift_abort_just_above_one() -> None:
    assert make_config(drift_abort=1.0000001).drift_abort == 1.0000001


# --- estimate_call: cota de entrada conservadora ---------------------------------------


def test_estimate_single_message_without_schema() -> None:
    cfg = make_config()
    estimate = estimate_call(cfg, ["abc"], has_schema=False, max_tokens=100)
    assert estimate.input_tokens == 2 + 8  # ceil(3 / 2) + overhead por mensaje
    expected = (10 * 1e-7 + 100 * 4e-7) * 1.25
    assert estimate.worst_case_usd == pytest.approx(expected, rel=1e-12)
    assert estimate.max_tokens == 100


def test_estimate_adds_schema_overhead_only_when_schema() -> None:
    cfg = make_config()
    with_schema = estimate_call(cfg, ["abc"], has_schema=True, max_tokens=10)
    assert with_schema.input_tokens == 2 + 8 + 64


def test_estimate_ceil_is_exact_at_byte_boundary() -> None:
    cfg = make_config()
    assert estimate_call(cfg, ["ab"], False, 1).input_tokens == 1 + 8
    assert estimate_call(cfg, ["abc"], False, 1).input_tokens == 2 + 8
    assert estimate_call(cfg, ["abcd"], False, 1).input_tokens == 2 + 8
    assert estimate_call(cfg, ["abcde"], False, 1).input_tokens == 3 + 8


def test_estimate_counts_utf8_bytes_not_characters() -> None:
    cfg = make_config()
    # "ñ" son 2 bytes y "€" son 3 bytes: 1 + 2 tokens, no 2 chars / 2.
    assert estimate_call(cfg, ["ñ", "€"], False, 1).input_tokens == 1 + 2 + 2 * 8


def test_estimate_ceils_per_message_not_on_the_total() -> None:
    cfg = make_config()
    # Dos mensajes de 1 byte: 1 + 1 tokens + 2 overheads, no ceil(2/2) + 2 overheads.
    assert estimate_call(cfg, ["a", "a"], False, 1).input_tokens == 2 + 16


def test_estimate_rejects_zero_max_tokens() -> None:
    with pytest.raises(ValueError):
        estimate_call(make_config(), ["abc"], False, 0)


def test_estimate_rejects_negative_max_tokens() -> None:
    with pytest.raises(ValueError):
        estimate_call(make_config(), ["abc"], False, -1)


def test_estimate_rejects_empty_messages() -> None:
    with pytest.raises(ValueError):
        estimate_call(make_config(), [], False, 10)


# --- CostBreaker: reserve ---------------------------------------------------------------


def test_fresh_breaker_is_empty_and_not_tripped() -> None:
    breaker = CostBreaker(make_config())
    assert breaker.charged_usd == 0.0
    assert breaker.reserved_usd == 0.0
    assert breaker.tripped is False
    assert breaker.trip_reason is None


def test_reserve_within_cap_returns_reservation_and_counts_it() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.05))
    assert reservation is not None
    assert breaker.reserved_usd == 0.05


def test_reserve_exactly_at_cap_is_allowed() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    assert breaker.reserve(est(0.5)) is not None
    assert breaker.reserve(est(0.5)) is not None
    assert breaker.reserved_usd == 1.0


def test_reserve_over_cap_by_1e_minus_12_returns_none_and_keeps_state() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    assert breaker.reserve(est(0.5)) is not None
    assert breaker.reserve(est(0.5 + 1e-12)) is None
    assert breaker.reserved_usd == 0.5
    assert breaker.charged_usd == 0.0
    assert breaker.tripped is False


def test_reserve_on_tripped_breaker_returns_none() -> None:
    breaker = CostBreaker(make_config())
    breaker.trip("budget_422")
    assert breaker.reserve(est(0.001)) is None


# --- CostBreaker: settle ----------------------------------------------------------------


def test_settle_with_none_charges_full_worst_case() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.4))
    assert reservation is not None
    breaker.settle(reservation, None)
    assert breaker.charged_usd == 0.4
    assert breaker.reserved_usd == 0.0


def test_timeout_keeps_full_reservation_against_later_calls() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.4))
    assert reservation is not None
    breaker.settle(reservation, None)
    assert breaker.reserve(est(0.7)) is None  # 0.4 + 0.7 > 1.0
    assert breaker.reserve(est(0.6)) is not None  # 0.4 + 0.6 == 1.0


def test_settle_below_worst_case_charges_worst_case() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.4))
    assert reservation is not None
    breaker.settle(reservation, 0.1)
    assert breaker.charged_usd == 0.4


def test_settle_above_worst_case_within_drift_charges_actual() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.2))
    assert reservation is not None
    breaker.settle(reservation, 0.25)
    assert breaker.charged_usd == 0.25
    assert breaker.tripped is False


def test_drift_exactly_at_abort_threshold_does_not_trip() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=10.0, drift_abort=1.5))
    reservation = breaker.reserve(est(0.2))
    assert reservation is not None
    breaker.settle(reservation, 1.5 * 0.2)
    assert breaker.tripped is False


def test_drift_just_above_abort_threshold_trips_with_price_drift() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=10.0, drift_abort=1.5))
    reservation = breaker.reserve(est(0.2))
    assert reservation is not None
    breaker.settle(reservation, math.nextafter(1.5 * 0.2, math.inf))
    assert breaker.tripped is True
    assert breaker.trip_reason == "price_drift"
    assert breaker.reserve(est(0.001)) is None


def test_settle_twice_raises_value_error() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.1))
    assert reservation is not None
    breaker.settle(reservation, 0.1)
    with pytest.raises(ValueError):
        breaker.settle(reservation, 0.1)


def test_settle_foreign_reservation_raises_value_error() -> None:
    owner = CostBreaker(make_config(max_cost_usd=1.0))
    other = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = owner.reserve(est(0.1))
    assert reservation is not None
    with pytest.raises(ValueError):
        other.settle(reservation, 0.1)


def test_settle_negative_cost_raises_value_error_and_keeps_reservation() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0))
    reservation = breaker.reserve(est(0.1))
    assert reservation is not None
    with pytest.raises(ValueError):
        breaker.settle(reservation, -0.01)
    assert breaker.reserved_usd == 0.1
    breaker.settle(reservation, 0.1)  # sigue liquidable tras el error


def test_settle_over_remaining_gap_keeps_real_cost_and_trips() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0, drift_abort=1.5))
    first = breaker.reserve(est(0.5))
    second = breaker.reserve(est(0.5))
    assert first is not None and second is not None
    breaker.settle(first, 0.7)  # dentro de la deriva (0.7 <= 0.75), pero rebasa el hueco
    assert breaker.charged_usd == 0.7  # no se recorta: refleja el gasto real
    assert breaker.tripped is True
    assert breaker.trip_reason == "cost_cap_exceeded"


def test_next_reserve_after_cap_breach_returns_none() -> None:
    breaker = CostBreaker(make_config(max_cost_usd=1.0, drift_abort=1.5))
    first = breaker.reserve(est(0.5))
    second = breaker.reserve(est(0.5))
    assert first is not None and second is not None
    breaker.settle(first, 0.7)
    assert breaker.reserve(est(0.0001)) is None


# --- CostBreaker: trip ------------------------------------------------------------------


def test_trip_blocks_reserve_and_records_reason() -> None:
    breaker = CostBreaker(make_config())
    breaker.trip("budget_422")
    assert breaker.tripped is True
    assert breaker.trip_reason == "budget_422"
    assert breaker.reserve(est(0.0001)) is None


# --- Hypothesis: garantías (a)-(d) ------------------------------------------------------

worst_values = st.floats(min_value=0.0, max_value=0.2, allow_nan=False, allow_infinity=False)
fractions = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
arbitrary_actuals = st.one_of(
    st.none(),
    st.floats(min_value=0.0, max_value=0.5, allow_nan=False, allow_infinity=False),
)


@settings(max_examples=300, deadline=None)
@given(steps=st.lists(st.tuples(worst_values, st.one_of(st.none(), fractions)), max_size=40))
def test_guarantee_b_no_overrun_when_real_costs_do_not_exceed_worst(
    steps: list[tuple[float, float | None]],
) -> None:
    # (b): costes reales <= peor caso o None => charged + reserved <= max en todo momento.
    cap = 0.1
    breaker = CostBreaker(make_config(max_cost_usd=cap))
    for worst, fraction in steps:
        reservation = breaker.reserve(est(worst))
        if reservation is not None:
            actual = None if fraction is None else fraction * worst
            breaker.settle(reservation, actual)
        assert breaker.charged_usd + breaker.reserved_usd <= cap
    assert breaker.tripped is False


@settings(max_examples=300, deadline=None)
@given(steps=st.lists(st.tuples(worst_values, arbitrary_actuals), max_size=40))
def test_guarantees_a_c_d_with_arbitrary_real_costs(
    steps: list[tuple[float, float | None]],
) -> None:
    cap = 0.1
    breaker = CostBreaker(make_config(max_cost_usd=cap))
    for worst, actual in steps:
        reservation = breaker.reserve(est(worst))
        if reservation is None:
            # (c): sin disparo, el rechazo solo puede venir del tope.
            assert breaker.tripped or breaker.charged_usd + breaker.reserved_usd + worst > cap
            continue
        # (a): una reserva admitida nunca deja el total por encima del tope.
        assert breaker.charged_usd + breaker.reserved_usd <= cap
        excess_before = max(0.0, breaker.charged_usd + breaker.reserved_usd - cap)
        breaker.settle(reservation, actual)
        excess_after = max(0.0, breaker.charged_usd + breaker.reserved_usd - cap)
        # (d): el exceso crece como mucho en actual - worst de esta liquidación.
        overage = 0.0 if actual is None else max(0.0, actual - worst)
        assert excess_after - excess_before <= overage + 1e-12
        # (c): si hay exceso, el breaker está disparado y ningún reserve prospera.
        if excess_after > 0:
            assert breaker.tripped is True
            assert breaker.reserve(est(0.0)) is None


@settings(max_examples=300, deadline=None)
@given(
    messages=st.lists(st.text(max_size=60), min_size=1, max_size=4),
    max_tokens=st.integers(min_value=1, max_value=400),
    fractions_list=st.lists(st.one_of(st.none(), fractions), min_size=1, max_size=20),
)
def test_guarantee_b_with_estimate_call_and_costs_not_above_worst(
    messages: list[str], max_tokens: int, fractions_list: list[float | None]
) -> None:
    cfg = make_config()
    breaker = CostBreaker(cfg)
    for fraction in fractions_list:
        estimate = estimate_call(cfg, messages, has_schema=True, max_tokens=max_tokens)
        reservation = breaker.reserve(estimate)
        if reservation is not None:
            actual = None if fraction is None else fraction * estimate.worst_case_usd
            breaker.settle(reservation, actual)
        assert breaker.charged_usd + breaker.reserved_usd <= cfg.max_cost_usd


# --- Valores reales de policies/gate.yaml (canary) --------------------------------------


def test_canary_policy_values_bound_the_run_at_the_documented_cap() -> None:
    gate = yaml.safe_load((ROOT / "policies" / "gate.yaml").read_text(encoding="utf-8"))
    canary = gate["canary"]
    pricing = canary["model_pricing"]["canary-chat"]
    estimate_cfg = canary["input_token_estimate"]
    cfg = CostConfig(
        max_cost_usd=canary["max_cost_usd_per_run"],
        input_usd_per_token=pricing["input_usd_per_token"],
        output_usd_per_token=pricing["output_usd_per_token"],
        bytes_per_token=estimate_cfg["bytes_per_token"],
        overhead_tokens_per_message=estimate_cfg["overhead_tokens_per_message"],
        overhead_tokens_per_schema=estimate_cfg["overhead_tokens_per_schema"],
        safety_factor=canary["cost_safety_factor"],
        drift_abort=canary["price_drift_abort"],
    )
    assert cfg.max_cost_usd == 0.10
    assert cfg.safety_factor == 1.25

    # Caso de tamaño máximo: 100 bytes UTF-8 + overhead de mensaje + esquema, 400 tokens de salida.
    estimate = estimate_call(cfg, ["x" * 100], has_schema=True, max_tokens=400)
    assert estimate.input_tokens == 50 + 8 + 64
    assert estimate.worst_case_usd == pytest.approx(2.1525e-4, rel=1e-9)

    # 464 llamadas de peor caso caben en 0,10 $; la 465.ª supera el tope.
    breaker = CostBreaker(cfg)
    for _ in range(464):
        assert breaker.reserve(estimate) is not None
    assert breaker.reserve(estimate) is None
