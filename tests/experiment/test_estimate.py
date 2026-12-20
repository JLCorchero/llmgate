"""Tests de estimación sin red con valores calculados a mano (Fase 3 · T8b)."""

from __future__ import annotations

from decimal import Decimal

from llmgate.experiment.application.runner import estimate_experiment
from llmgate.experiment.domain.policy import (
    ExperimentBudget,
    ExperimentCriteria,
    ExperimentModels,
    ExperimentModelSpec,
    ExperimentPolicy,
    ExperimentRelaunch,
    ExperimentTimeouts,
)
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, EqualsAssertion
from llmgate.gate.domain.policy import InputTokenEstimate
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec


def _small_policy() -> ExperimentPolicy:
    return ExperimentPolicy(
        version=1,
        cases_file="evals/experiment/cases.yaml",
        cases_total=2,
        repetitions=2,
        min_correct_per_case=2,
        temperature=0.0,
        max_tokens=100,
        models=ExperimentModels(
            small=ExperimentModelSpec(
                name="small-m",
                provider_model="mock/small",
                input_usd_per_token=Decimal("0.000001"),
                output_usd_per_token=Decimal("0.000002"),
            ),
            reference=ExperimentModelSpec(
                name="ref-m",
                provider_model="mock/ref",
                input_usd_per_token=Decimal("0.00001"),
                output_usd_per_token=Decimal("0.00002"),
            ),
        ),
        criteria=ExperimentCriteria(
            reference_min_cases=1,
            small_min_cases=1,
            small_max_case_gap=1,
            small_min_responses=2,
            min_savings_ratio=Decimal("0.50"),
            confidence_level=0.95,
        ),
        relaunch=ExperimentRelaunch(max_per_repetition=2),
        budget=ExperimentBudget(
            max_cost_usd=Decimal("10.00"),
            input_token_estimate=InputTokenEstimate(
                bytes_per_token=2,
                overhead_tokens_per_message=8,
                overhead_tokens_per_schema=64,
            ),
            cost_safety_factor=Decimal("1.25"),
            price_drift_abort=Decimal("1.5"),
        ),
        timeouts_s=ExperimentTimeouts(proxy=10.0, client=20.0),
    )


def test_estimate_experiment_matches_hand_calculated_values() -> None:
    # 1 mensaje renderizado: "abcd" (4 bytes) -> ceil(4/2) = 2 tokens de texto
    # + 8 overhead mensaje + 64 overhead esquema = 74 input_tokens.
    # max_tokens = 100, safety_factor = 1.25.
    #
    # small: (74 * 1e-6 + 100 * 2e-6) * 1.25 = (0.000074 + 0.000200) * 1.25 = 0.0003425
    # ref:   (74 * 1e-5 + 100 * 2e-5) * 1.25 = (0.000740 + 0.002000) * 1.25 = 0.003425
    #
    # 2 casos * 2 repeticiones = 4 llamadas por modelo.
    # Con relanzamientos (1 + max_per_repetition = 3 intentos/rep): 12 intentos por modelo.
    prompts = {
        "p1": PromptSpec(
            id="p1",
            version="1.0.0",
            owner="finrag",
            model="small-m",
            canary_cases="evals/experiment/cases.yaml",
            template=[PromptMessage(role="user", content="{q}")],
            output_schema={"type": "object"},
        )
    }
    suite = CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="c1",
                prompt_id="p1",
                max_tokens=100,
                variables={"q": "abcd"},
                assertions=[EqualsAssertion(type="equals", path="a", value="1")],
            ),
            CanaryCase(
                id="c2",
                prompt_id="p1",
                max_tokens=100,
                variables={"q": "abcd"},
                assertions=[EqualsAssertion(type="equals", path="a", value="1")],
            ),
        ],
    )

    estimate = estimate_experiment(_small_policy(), suite, prompts)

    expected_small_call = Decimal("0.0003425")
    expected_ref_call = Decimal("0.003425")

    assert estimate.small.model == "small-m"
    assert estimate.small.calls == 4
    assert estimate.small.worst_case_usd == expected_small_call * 4
    assert estimate.small.worst_case_with_relaunches_usd == expected_small_call * 12

    assert estimate.reference.model == "ref-m"
    assert estimate.reference.calls == 4
    assert estimate.reference.worst_case_usd == expected_ref_call * 4
    assert estimate.reference.worst_case_with_relaunches_usd == expected_ref_call * 12

    assert estimate.total_worst_case_usd == (expected_small_call + expected_ref_call) * 4
    assert (
        estimate.total_worst_case_with_relaunches_usd
        == (expected_small_call + expected_ref_call) * 12
    )
