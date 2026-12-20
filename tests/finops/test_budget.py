"""Estado del presupuesto y suma de costes (T2 · CA3, CA4): casos antes, en y después del límite."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from llmgate.finops.domain.budget import CostSummary, budget_status, summarize_costs
from llmgate.finops.domain.event import LlmEvent

LIMIT = Decimal("5.00")


@pytest.mark.parametrize(
    ("spent", "expected"),
    [
        (Decimal("0"), "ok"),
        (Decimal("3.999999999999"), "ok"),
        (Decimal("4.00"), "warning"),
        (Decimal("4.999999999999"), "warning"),
        (Decimal("5.00"), "exceeded"),
        (Decimal("5.000000000001"), "exceeded"),
    ],
)
def test_budget_status_at_each_threshold(spent: Decimal, expected: str) -> None:
    assert budget_status(spent, LIMIT) == expected


@pytest.mark.parametrize(
    ("spent", "limit"),
    [
        (Decimal("1"), Decimal("0")),
        (Decimal("1"), Decimal("-5")),
        (Decimal("-0.01"), LIMIT),
        (Decimal("NaN"), LIMIT),
        (Decimal("Infinity"), LIMIT),
        (Decimal("1"), Decimal("Infinity")),
    ],
)
def test_invalid_budget_inputs_raise_value_error(spent: Decimal, limit: Decimal) -> None:
    with pytest.raises(ValueError):
        budget_status(spent, limit)


def _event(cost: Decimal | None, origin: str, number: int) -> LlmEvent:
    return LlmEvent(
        origin=origin,  # type: ignore[arg-type]
        provenance="eval_gate",
        request_id=UUID(int=number),
        occurred_at=datetime(2026, 12, 19, 10, 30, tzinfo=UTC),
        project="finrag",
        call_type="chat",
        model_requested="real-chat-model",
        model_served=None,
        status="success",
        input_tokens=10,
        output_tokens=5,
        cost_usd=cost,
        latency_ms=100,
        fallback_used=False,
        error_category=None,
    )


def test_summary_sums_known_costs_and_counts_unknown_apart() -> None:
    events = [
        _event(Decimal("0.0012"), "real", 1),
        _event(None, "real", 2),
        _event(Decimal("0"), "real", 3),
        _event(Decimal("0.5000"), "real", 4),
    ]
    assert summarize_costs(events) == CostSummary(known_usd=Decimal("0.5012"), unknown_count=1)


@pytest.mark.parametrize("origin", ["real", "simulated"])
def test_costs_of_a_single_origin_are_summed(origin: str) -> None:
    events = [_event(Decimal("0.01"), origin, 1), _event(Decimal("0.02"), origin, 2)]
    assert summarize_costs(events) == CostSummary(known_usd=Decimal("0.03"), unknown_count=0)


def test_summary_without_events_is_zero_known_and_zero_unknown() -> None:
    assert summarize_costs([]) == CostSummary(known_usd=Decimal("0"), unknown_count=0)


def test_mixing_origins_raises_even_if_the_costs_are_unknown() -> None:
    with pytest.raises(ValueError):
        summarize_costs([_event(None, "real", 1), _event(None, "simulated", 2)])


def test_mixing_real_and_simulated_costs_raises() -> None:
    events = [_event(Decimal("0.01"), "real", 1), _event(Decimal("0.02"), "simulated", 2)]
    with pytest.raises(ValueError):
        summarize_costs(events)
