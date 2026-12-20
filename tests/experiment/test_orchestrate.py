"""Tests del caso de uso de composición real `execute_experiment` (Fase 3 · T8b)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from llmgate.experiment.adapters.policy_file import load_experiment_policy
from llmgate.experiment.application.runner import OrchestrationDeps, execute_experiment
from llmgate.experiment.fakes import FakeEventReader, FakeExperimentLlmClient, FakeKeySpendReader
from llmgate.experiment.ports import EXPERIMENT_KEY_ALIAS, ExperimentEvent
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, EqualsAssertion
from llmgate.gate.domain.outcome import Response
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMIT_SHA = "c" * 40
STARTED_AT = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
OK_CONTENT = json.dumps({"answer": "ok"})
# Por debajo del corte por deriva de precio de los dos modelos (el del pequeño es 0,000055 $).
FAKE_COST_USD = 0.00003


class _NoPiiScanner:
    def find_pii(self, text: str) -> list[str]:
        del text
        return []


def _noop_validate_schema(data: Any, schema: dict[str, Any]) -> list[str]:
    del data, schema
    return []


def _policy():
    return load_experiment_policy(REPO_ROOT / "policies" / "experiment.yaml")


def _prompts() -> dict[str, PromptSpec]:
    return {
        "test.prompt": PromptSpec(
            id="test.prompt",
            version="1.0.0",
            owner="finrag",
            model="test-model",
            canary_cases="evals/experiment/cases.yaml",
            template=[PromptMessage(role="user", content="{q}")],
            output_schema={
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
            },
        )
    }


def _suite() -> CanarySuite:
    return CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="case-1",
                prompt_id="test.prompt",
                max_tokens=50,
                variables={"q": "hola"},
                assertions=[EqualsAssertion(type="equals", path="answer", value="ok")],
            )
        ],
    )


class _RecordingKeyIssuer:
    def __init__(
        self,
        events: list[str],
        *,
        alias_active: bool = False,
        revoke_error: Exception | None = None,
    ) -> None:
        self._events = events
        self._alias_active = alias_active
        self._revoke_error = revoke_error
        self.issued_budgets: list[ProjectBudget] = []
        self.revoked_aliases: list[str] = []

    def alias_exists(self, alias: str) -> bool:
        self._events.append(f"alias_exists:{alias}")
        return self._alias_active

    def issue(self, budget: ProjectBudget) -> str:
        self._events.append(f"key_issue:{budget.key_alias}")
        self.issued_budgets.append(budget)
        return "sk-virt-fake-experiment"

    def revoke(self, alias: str) -> None:
        self._events.append(f"key_delete:{alias}")
        self.revoked_aliases.append(alias)
        if self._revoke_error is not None:
            raise self._revoke_error


class _RecordingBudgetRegistry:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self.registered: list[ProjectBudget] = []

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        del created_at
        self._events.append(f"budget_register:{budget.key_alias}")
        self.registered.append(budget)


class _RecordingEventReader(FakeEventReader):
    def __init__(self, events: list[str], snapshots: list[list[ExperimentEvent]]) -> None:
        super().__init__(snapshots)
        self._trace = events

    def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
        self._trace.append("read_events")
        return super().fetch_events(since)


class _RecordingSpendReader(FakeKeySpendReader):
    def __init__(self, events: list[str], values: list[Decimal]) -> None:
        super().__init__(values)
        self._trace = events

    def fetch_spend_usd(self, key_alias: str) -> Decimal:
        self._trace.append(f"read_spend:{key_alias}")
        return super().fetch_spend_usd(key_alias)


def _matching_events() -> list[ExperimentEvent]:
    policy = _policy()
    small = policy.models.small.name
    ref = policy.models.reference.name
    return [
        ExperimentEvent(
            model_requested=m,
            model_served=m,
            cost_usd=Decimal("0.001"),
            error_category=None,
        )
        for m in (small, ref) * 3
    ]


def _make_deps(
    trace: list[str],
    catalog: ModelCatalog,
    *,
    confirm_real_spend: bool = False,
    alias_active: bool = False,
    revoke_error: Exception | None = None,
    run_error: Exception | None = None,
    reconcile_error: Exception | None = None,
) -> tuple[OrchestrationDeps, _RecordingKeyIssuer, _RecordingBudgetRegistry, list[str]]:
    policy = _policy()
    issuer = _RecordingKeyIssuer(trace, alias_active=alias_active, revoke_error=revoke_error)
    registry = _RecordingBudgetRegistry(trace)
    llm_keys_seen: list[str] = []

    def client_factory(virtual_key: str) -> FakeExperimentLlmClient:
        llm_keys_seen.append(virtual_key)
        trace.append("client_created")

        def responder(req: Any, idx: int) -> Response:
            del req, idx
            trace.append("llm_call")
            if run_error is not None:
                raise run_error
            return Response(
                content=OK_CONTENT, finish_reason="stop", reported_cost_usd=FAKE_COST_USD
            )

        return FakeExperimentLlmClient(responder)

    class _MaybeFailingEventReader(_RecordingEventReader):
        def fetch_events(self, since: datetime) -> list[ExperimentEvent]:
            if reconcile_error is not None:
                raise reconcile_error
            return super().fetch_events(since)

    events = _matching_events()
    deps = OrchestrationDeps(
        policy=policy,
        suite=_suite(),
        prompts=_prompts(),
        catalog=catalog,
        key_issuer=issuer,
        budget_registry=registry,
        client_factory=client_factory,
        event_reader=_MaybeFailingEventReader(trace, [events]),
        spend_reader=_RecordingSpendReader(trace, [Decimal("0.006")]),
        scanner=_NoPiiScanner(),
        validate_schema=_noop_validate_schema,
        commit_sha=COMMIT_SHA,
        started_at=STARTED_AT,
        confirm_real_spend=confirm_real_spend,
        monotonic=lambda: 0.0,
        sleep=lambda _: None,
    )
    return deps, issuer, registry, llm_keys_seen


def _simulated_catalog() -> ModelCatalog:
    policy = _policy()
    return ModelCatalog(
        {policy.models.small.name: "simulated", policy.models.reference.name: "simulated"}
    )


def _real_catalog() -> ModelCatalog:
    policy = _policy()
    return ModelCatalog({policy.models.small.name: "real", policy.models.reference.name: "real"})


def test_execution_order_creates_scoped_key_reads_spend_before_delete() -> None:
    policy = _policy()
    trace: list[str] = []
    deps, issuer, registry, _ = _make_deps(trace, _simulated_catalog())

    outcome = execute_experiment(deps)

    assert outcome.report is not None
    assert len(issuer.issued_budgets) == 1
    budget = issuer.issued_budgets[0]
    assert budget.key_alias == EXPERIMENT_KEY_ALIAS
    assert budget.max_budget_usd == policy.budget.max_cost_usd
    assert budget.period == "total"
    assert set(budget.models) == {policy.models.small.name, policy.models.reference.name}
    assert len(registry.registered) == 1

    # Orden exacto: clave -> llamadas -> lectura de eventos/gasto -> borrado de clave.
    idx_issue = trace.index(f"key_issue:{EXPERIMENT_KEY_ALIAS}")
    idx_first_call = trace.index("llm_call")
    idx_read_events = trace.index("read_events")
    idx_read_spend = trace.index(f"read_spend:{EXPERIMENT_KEY_ALIAS}")
    idx_delete = trace.index(f"key_delete:{EXPERIMENT_KEY_ALIAS}")
    assert idx_issue < idx_first_call < idx_read_events < idx_delete
    assert idx_read_spend < idx_delete
    assert issuer.revoked_aliases == [EXPERIMENT_KEY_ALIAS]


def test_key_deleted_when_run_raises_and_exit_code_is_2() -> None:
    trace: list[str] = []
    deps, issuer, _, _ = _make_deps(trace, _simulated_catalog(), run_error=RuntimeError("boom"))

    outcome = execute_experiment(deps)

    assert outcome.exit_code == 2
    assert issuer.revoked_aliases == [EXPERIMENT_KEY_ALIAS]


def test_key_deleted_when_reconcile_raises_and_exit_code_is_2() -> None:
    trace: list[str] = []
    deps, issuer, _, _ = _make_deps(
        trace, _simulated_catalog(), reconcile_error=RuntimeError("db boom")
    )

    outcome = execute_experiment(deps)

    assert outcome.exit_code == 2
    assert issuer.revoked_aliases == [EXPERIMENT_KEY_ALIAS]


def test_key_delete_failure_reports_fixed_code_and_nonzero_exit() -> None:
    trace: list[str] = []
    deps, issuer, _, _ = _make_deps(
        trace, _simulated_catalog(), revoke_error=RuntimeError("proxy down")
    )

    outcome = execute_experiment(deps)

    assert outcome.exit_code != 0
    assert outcome.key_delete_error == "key_delete_failed"
    assert issuer.revoked_aliases == [EXPERIMENT_KEY_ALIAS]


def test_alias_already_active_stops_with_zero_calls() -> None:
    trace: list[str] = []
    deps, issuer, _, llm_keys = _make_deps(trace, _simulated_catalog(), alias_active=True)

    outcome = execute_experiment(deps)

    assert outcome.exit_code != 0
    assert "llm_call" not in trace
    assert llm_keys == []
    assert issuer.issued_budgets == []


def test_policy_model_missing_from_catalog_fails_even_with_confirm() -> None:
    policy = _policy()
    trace: list[str] = []
    # Falta el modelo de referencia en el catálogo.
    incomplete_catalog = ModelCatalog({policy.models.small.name: "simulated"})
    deps, issuer, _, _ = _make_deps(trace, incomplete_catalog, confirm_real_spend=True)

    outcome = execute_experiment(deps)

    assert outcome.exit_code != 0
    assert issuer.issued_budgets == []
    assert "llm_call" not in trace


def test_mixed_real_and_simulated_catalog_rejected_even_with_confirm() -> None:
    policy = _policy()
    mixed_catalog = ModelCatalog(
        {policy.models.small.name: "simulated", policy.models.reference.name: "real"}
    )
    # Sin confirmación: rechazado y 0 llamadas.
    trace_no_confirm: list[str] = []
    deps_no_confirm, issuer_nc, _, _ = _make_deps(
        trace_no_confirm, mixed_catalog, confirm_real_spend=False
    )
    out_nc = execute_experiment(deps_no_confirm)
    assert out_nc.exit_code != 0
    assert issuer_nc.issued_budgets == []
    assert "llm_call" not in trace_no_confirm

    # Con confirmación: también rechazado porque no son comparables.
    trace_confirm: list[str] = []
    deps_confirm, issuer_c, _, _ = _make_deps(trace_confirm, mixed_catalog, confirm_real_spend=True)
    out_c = execute_experiment(deps_confirm)
    assert out_c.exit_code != 0
    assert issuer_c.issued_budgets == []
    assert "llm_call" not in trace_confirm


def test_both_real_without_confirm_rejected_with_zero_calls() -> None:
    trace: list[str] = []
    deps, issuer, _, _ = _make_deps(trace, _real_catalog(), confirm_real_spend=False)

    outcome = execute_experiment(deps)

    assert outcome.exit_code != 0
    assert issuer.issued_budgets == []
    assert "llm_call" not in trace


def test_both_real_with_confirm_continues() -> None:
    trace: list[str] = []
    deps, issuer, _, _ = _make_deps(trace, _real_catalog(), confirm_real_spend=True)

    outcome = execute_experiment(deps)

    assert len(issuer.issued_budgets) == 1
    assert "llm_call" in trace
    assert issuer.revoked_aliases == [EXPERIMENT_KEY_ALIAS]
    assert outcome.report is not None
