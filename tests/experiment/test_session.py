"""Tests del caso de uso `run_session` (Fase 3 · T8d)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from llmgate.experiment.application.session import SessionDeps, run_session
from llmgate.experiment.domain.session_policy import SessionPolicy
from llmgate.experiment.domain.session_report import to_deterministic_session_json
from llmgate.experiment.ports import SessionEvent, SessionPiiEvent
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.finops.domain.project_budget import ProjectBudget
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, EqualsAssertion
from llmgate.gate.domain.outcome import InfraError, LlmOutcome, LlmRequest, Response
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec

COMMIT_SHA = "d" * 40
STARTED_AT = datetime(2026, 12, 20, 14, 0, 0, tzinfo=UTC)
SEEDED_DNI = "71460352L"
SEEDED_PROMPT_TEXT = "PROMPT_SECRETO_UNICO"
SEEDED_RESPONSE_TEXT = "RESPUESTA_SECRETA_UNICA"
SEEDED_HASH = "h" * 64
COST_ONE_CALL = Decimal("0.001")


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class _DniScanner:
    def find_pii(self, text: str) -> list[str]:
        return ["ES_DNI"] if SEEDED_DNI in text else []


def _policy(*, model: str = "mock-chat", max_calls: int = 4) -> SessionPolicy:
    return SessionPolicy.model_validate(
        {
            "version": 1,
            "model": model,
            "temperature": 0,
            "client_timeout_s": 60,
            "max_total_usd": "0.05",
            "traffic": [
                {
                    "project": "finrag",
                    "max_budget_usd": "0.024",
                    "case_ids": ["case-clean", "case-pii"],
                },
                {
                    "project": "campaignpilot",
                    "max_budget_usd": "0.024",
                    "case_ids": ["case-campaign"],
                },
            ],
            "budget_cut": {
                "project": "llmgate",
                "max_budget_usd": "0.002",
                "case_id": "case-clean",
                "max_calls": max_calls,
            },
        }
    )


def _prompts() -> dict[str, PromptSpec]:
    return {
        "test.prompt": PromptSpec(
            id="test.prompt",
            version="1.0.0",
            owner="finrag",
            model="mock-chat",
            canary_cases="evals/experiment/cases.yaml",
            template=[PromptMessage(role="user", content=f"{SEEDED_PROMPT_TEXT} {{q}}")],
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
                id="case-clean",
                prompt_id="test.prompt",
                max_tokens=50,
                variables={"q": "pregunta sin datos"},
                assertions=[EqualsAssertion(type="equals", path="answer", value="ok")],
            ),
            CanaryCase(
                id="case-pii",
                prompt_id="test.prompt",
                max_tokens=50,
                variables={"q": f"Mi DNI es {SEEDED_DNI}."},
                assertions=[EqualsAssertion(type="equals", path="answer", value="ok")],
            ),
            CanaryCase(
                id="case-campaign",
                prompt_id="test.prompt",
                max_tokens=50,
                variables={"q": "campaña"},
                assertions=[EqualsAssertion(type="equals", path="answer", value="ok")],
            ),
        ],
    )


class _RecordingKeyIssuer:
    def __init__(
        self,
        trace: list[str],
        *,
        active_aliases: set[str] | None = None,
        revoke_errors: dict[str, Exception] | None = None,
    ) -> None:
        self._trace = trace
        self._active_aliases = set(active_aliases or ())
        self._revoke_errors = dict(revoke_errors or {})
        self.issued: list[ProjectBudget] = []
        self.revoked: list[str] = []

    def alias_exists(self, alias: str) -> bool:
        self._trace.append(f"alias_exists:{alias}")
        return alias in self._active_aliases

    def issue(self, budget: ProjectBudget) -> str:
        self._trace.append(f"issue:{budget.key_alias}")
        self.issued.append(budget)
        return f"sk-fake-{len(self.issued)}"

    def revoke(self, alias: str) -> None:
        self._trace.append(f"revoke:{alias}")
        self.revoked.append(alias)
        if alias in self._revoke_errors:
            raise self._revoke_errors[alias]


class _RecordingBudgetRegistry:
    def __init__(self, trace: list[str]) -> None:
        self._trace = trace
        self.registered: list[ProjectBudget] = []

    def register(self, budget: ProjectBudget, created_at: datetime) -> None:
        del created_at
        self._trace.append(f"register:{budget.key_alias}")
        self.registered.append(budget)


class _FakeSessionEventReader:
    def __init__(self, events_by_project: dict[str, list[SessionEvent]]) -> None:
        self._data = events_by_project
        self.calls: list[tuple[str, str, datetime]] = []

    def fetch_events(self, project: str, provenance: str, since: datetime) -> list[SessionEvent]:
        self.calls.append((project, provenance, since))
        return list(self._data.get(project, []))


class _FakeSessionPiiReader:
    def __init__(self, events_by_project: dict[str, list[SessionPiiEvent]]) -> None:
        self._data = events_by_project
        self.calls: list[tuple[str, str, datetime]] = []

    def fetch_pii_events(
        self, project: str, provenance: str, since: datetime
    ) -> list[SessionPiiEvent]:
        self.calls.append((project, provenance, since))
        return list(self._data.get(project, []))


class _RecordingSpendReader:
    def __init__(self, trace: list[str], spend_by_alias: dict[str, Decimal]) -> None:
        self._trace = trace
        self._data = spend_by_alias

    def fetch_spend_usd(self, key_alias: str) -> Decimal:
        self._trace.append(f"spend:{key_alias}")
        return self._data.get(key_alias, Decimal("0"))


class _FakeClient:
    def __init__(
        self,
        key: str,
        responder: Callable[[str, LlmRequest, int], LlmOutcome],
        calls_by_key: dict[str, list[LlmRequest]],
    ) -> None:
        self._key = key
        self._responder = responder
        self._calls_by_key = calls_by_key

    def complete(self, request: LlmRequest) -> LlmOutcome:
        bucket = self._calls_by_key.setdefault(self._key, [])
        idx = len(bucket)
        bucket.append(request)
        return self._responder(self._key, request, idx)


def _ok_response(content: str | None = None, cost: float = 0.001) -> Response:
    text = content if content is not None else json.dumps({"answer": SEEDED_RESPONSE_TEXT})
    return Response(content=text, finish_reason="stop", reported_cost_usd=cost)


def _ev(
    project: str,
    *,
    provenance: str | None = "test_session",
    origin: str = "simulated",
    status: str = "success",
    cost: Decimal | None = COST_ONE_CALL,
) -> SessionEvent:
    return SessionEvent(
        project=project,
        provenance=provenance,
        origin=origin,
        model_requested="mock-chat",
        model_served="mock-chat" if status == "success" else None,
        status=status,
        cost_usd=cost,
        error_category=None,
    )


def _default_events() -> dict[str, list[SessionEvent]]:
    return {
        "finrag": [_ev("finrag"), _ev("finrag")],
        "campaignpilot": [_ev("campaignpilot")],
        "llmgate": [_ev("llmgate"), _ev("llmgate", status="budget_exceeded", cost=Decimal("0"))],
    }


def _default_pii() -> dict[str, list[SessionPiiEvent]]:
    return {
        "finrag": [SessionPiiEvent(action="mask", entity_counts={"ES_DNI": 1})],
        "campaignpilot": [],
        "llmgate": [],
    }


def _default_spend() -> dict[str, Decimal]:
    return {
        "finrag--test_session": Decimal("0.002"),
        "campaignpilot--test_session": Decimal("0.001"),
        "llmgate--test_session": Decimal("0.001"),
    }


def _make_deps(
    *,
    model: str = "mock-chat",
    catalog: ModelCatalog | None = None,
    confirm_real_spend: bool = False,
    max_calls: int = 4,
    responder: Callable[[str, LlmRequest, int], LlmOutcome] | None = None,
    events_by_project: dict[str, list[SessionEvent]] | None = None,
    pii_by_project: dict[str, list[SessionPiiEvent]] | None = None,
    spend_by_alias: dict[str, Decimal] | None = None,
    active_aliases: set[str] | None = None,
    revoke_errors: dict[str, Exception] | None = None,
    clock: _FakeClock | None = None,
):
    trace: list[str] = []
    calls_by_key: dict[str, list[LlmRequest]] = {}
    key_issuer = _RecordingKeyIssuer(
        trace, active_aliases=active_aliases, revoke_errors=revoke_errors
    )
    registry = _RecordingBudgetRegistry(trace)
    resolved_catalog = catalog or ModelCatalog({"mock-chat": "simulated"})
    fake_clock = clock or _FakeClock()

    def default_responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request
        if key == "sk-fake-3" and idx >= 1:
            return InfraError(kind="budget")
        return _ok_response()

    deps = SessionDeps(
        policy=_policy(model=model, max_calls=max_calls),
        suite=_suite(),
        prompts=_prompts(),
        catalog=resolved_catalog,
        key_issuer=key_issuer,
        budget_registry=registry,
        client_factory=lambda key: _FakeClient(key, responder or default_responder, calls_by_key),
        event_reader=_FakeSessionEventReader(
            events_by_project if events_by_project is not None else _default_events()
        ),
        pii_reader=_FakeSessionPiiReader(
            pii_by_project if pii_by_project is not None else _default_pii()
        ),
        spend_reader=_RecordingSpendReader(
            trace, spend_by_alias if spend_by_alias is not None else _default_spend()
        ),
        scanner=_DniScanner(),
        commit_sha=COMMIT_SHA,
        started_at=STARTED_AT,
        confirm_real_spend=confirm_real_spend,
        wait_timeout_s=1.0,
        poll_interval_s=0.25,
        monotonic=fake_clock.monotonic,
        sleep=fake_clock.sleep,
    )
    return deps, trace, key_issuer, calls_by_key, fake_clock


def test_model_outside_catalog_is_rejected_without_keys_or_calls() -> None:
    deps, _, key_issuer, calls_by_key, _ = _make_deps(model="unknown-model")
    result = run_session(deps)
    assert result.exit_code == 2
    assert result.error_code == "model_missing_from_catalog"
    assert key_issuer.issued == []
    assert calls_by_key == {}


def test_real_model_without_confirmation_creates_zero_keys_and_calls() -> None:
    deps, _, key_issuer, calls_by_key, _ = _make_deps(
        model="ministral-14b-2512",
        catalog=ModelCatalog({"ministral-14b-2512": "real"}),
        confirm_real_spend=False,
    )
    result = run_session(deps)
    assert result.exit_code == 2
    assert result.error_code == "real_spend_not_confirmed"
    assert key_issuer.issued == []
    assert calls_by_key == {}


def test_real_model_with_confirmation_runs_and_is_reported_as_real() -> None:
    events = {
        project: [replace(event, origin="real") for event in rows]
        for project, rows in _default_events().items()
    }
    deps, _, key_issuer, _, _ = _make_deps(
        catalog=ModelCatalog({"mock-chat": "real"}),
        confirm_real_spend=True,
        events_by_project=events,
    )
    result = run_session(deps)
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.origin == "real"
    assert len(key_issuer.issued) == 3


def test_late_pii_event_within_timeout_is_accepted() -> None:
    class _LatePiiReader(_FakeSessionPiiReader):
        def fetch_pii_events(
            self, project: str, provenance: str, since: datetime
        ) -> list[SessionPiiEvent]:
            rows = super().fetch_pii_events(project, provenance, since)
            first = sum(1 for call in self.calls if call[0] == project) == 1
            return [] if first else rows

    clock = _FakeClock()
    deps, _, _, _, _ = _make_deps(clock=clock)
    result = run_session(replace(deps, pii_reader=_LatePiiReader(_default_pii())))
    assert result.exit_code == 0
    assert clock.now > 0.0


def test_happy_path_runs_all_projects_reads_spend_before_revoke_and_passes() -> None:
    deps, trace, key_issuer, calls_by_key, _ = _make_deps()
    result = run_session(deps)

    assert result.exit_code == 0
    assert result.error_code is None
    assert result.key_delete_error is None
    assert result.report is not None
    assert result.report.failed_checks == []
    assert result.report.origin == "simulated"
    assert result.report.provenance == "test_session"

    # Claves emitidas con periodo total y solo el modelo de la política.
    assert [b.key_alias for b in key_issuer.issued] == [
        "finrag--test_session",
        "campaignpilot--test_session",
        "llmgate--test_session",
    ]
    assert all(b.period == "total" and b.models == ("mock-chat",) for b in key_issuer.issued)
    assert set(key_issuer.revoked) == {
        "finrag--test_session",
        "campaignpilot--test_session",
        "llmgate--test_session",
    }

    # El gasto se lee antes de borrar cada clave.
    for alias in ("finrag--test_session", "campaignpilot--test_session", "llmgate--test_session"):
        assert trace.index(f"spend:{alias}") < trace.index(f"revoke:{alias}")

    # Corte en la 2.ª llamada sin llamadas posteriores.
    assert len(calls_by_key["sk-fake-3"]) == 2


def test_budget_cut_on_first_call_fails() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request, idx
        if key == "sk-fake-3":
            return InfraError(kind="budget")
        return _ok_response()

    events = _default_events()
    events["llmgate"] = [_ev("llmgate", status="budget_exceeded", cost=Decimal("0"))]
    spend = _default_spend()
    spend["llmgate--test_session"] = Decimal("0")

    deps, _, _, calls_by_key, _ = _make_deps(
        responder=responder, events_by_project=events, spend_by_alias=spend
    )
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "budget_not_cut" in result.report.failed_checks
    assert len(calls_by_key["sk-fake-3"]) == 1


def test_budget_cut_on_max_calls_passes() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request
        if key == "sk-fake-3" and idx == 2:
            return InfraError(kind="budget")
        return _ok_response()

    events = _default_events()
    events["llmgate"] = [
        _ev("llmgate"),
        _ev("llmgate"),
        _ev("llmgate", status="budget_exceeded", cost=Decimal("0")),
    ]
    spend = _default_spend()
    spend["llmgate--test_session"] = Decimal("0.002")  # igual al tope

    deps, _, _, calls_by_key, _ = _make_deps(
        max_calls=3, responder=responder, events_by_project=events, spend_by_alias=spend
    )
    result = run_session(deps)
    assert result.exit_code == 0
    assert result.report is not None
    assert result.report.failed_checks == []
    assert len(calls_by_key["sk-fake-3"]) == 3


def test_budget_cut_never_happens_fails() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del key, request, idx
        return _ok_response()

    events = _default_events()
    events["llmgate"] = [_ev("llmgate"), _ev("llmgate")]
    spend = _default_spend()
    spend["llmgate--test_session"] = Decimal("0.002")

    deps, _, _, _, _ = _make_deps(
        max_calls=2, responder=responder, events_by_project=events, spend_by_alias=spend
    )
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "budget_not_cut" in result.report.failed_checks


def test_budget_cut_spend_above_cap_fails() -> None:
    events = _default_events()
    events["llmgate"] = [
        _ev("llmgate", cost=Decimal("0.0021")),
        _ev("llmgate", status="budget_exceeded", cost=Decimal("0")),
    ]
    spend = _default_spend()
    spend["llmgate--test_session"] = Decimal("0.0021")

    deps, _, _, _, _ = _make_deps(events_by_project=events, spend_by_alias=spend)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "budget_exceeded" in result.report.failed_checks


def test_non_budget_error_mid_cut_fails_traffic_and_budget_cut() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request
        if key == "sk-fake-3" and idx == 1:
            return InfraError(kind="provider")
        return _ok_response()

    deps, _, _, calls_by_key, _ = _make_deps(responder=responder)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "traffic_failed" in result.report.failed_checks
    assert "budget_not_cut" in result.report.failed_checks
    assert len(calls_by_key["sk-fake-3"]) == 2


@pytest.mark.parametrize(
    "pii_events",
    [
        [],
        [SessionPiiEvent(action="mask", entity_counts={"ES_IBAN": 1})],
        [SessionPiiEvent(action="block", entity_counts={"ES_DNI": 1})],
    ],
)
def test_pii_event_missing_wrong_entity_or_wrong_action_fails(
    pii_events: list[SessionPiiEvent],
) -> None:
    pii = _default_pii()
    pii["finrag"] = pii_events
    deps, _, _, _, _ = _make_deps(pii_by_project=pii)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "pii_not_masked" in result.report.failed_checks


def test_response_repeating_original_dni_fails_pii_check() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request
        if key == "sk-fake-1" and idx == 1:
            return _ok_response(content=json.dumps({"answer": f"Su DNI es {SEEDED_DNI}"}))
        if key == "sk-fake-3" and idx >= 1:
            return InfraError(kind="budget")
        return _ok_response()

    deps, _, _, _, _ = _make_deps(responder=responder)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "pii_not_masked" in result.report.failed_checks


@pytest.mark.parametrize(
    "finrag_events",
    [
        [_ev("finrag")],  # de menos
        [_ev("finrag"), _ev("finrag"), _ev("finrag")],  # de más
        [_ev("finrag"), _ev("finrag", provenance="experiment")],  # otra procedencia
        [_ev("finrag"), _ev("finrag", origin="real")],  # otro origen
    ],
)
def test_events_mismatch_detects_missing_extra_wrong_provenance_or_origin(
    finrag_events: list[SessionEvent],
) -> None:
    events = _default_events()
    events["finrag"] = finrag_events
    clock = _FakeClock()
    deps, _, _, _, _ = _make_deps(events_by_project=events, clock=clock)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "events_mismatch" in result.report.failed_checks
    assert clock.now > 0.0


def test_cost_mismatch_and_no_short_circuit_reports_all_failures() -> None:
    spend = _default_spend()
    spend["finrag--test_session"] = Decimal("0.009")
    pii = _default_pii()
    pii["finrag"] = []
    deps, _, _, _, _ = _make_deps(spend_by_alias=spend, pii_by_project=pii)
    result = run_session(deps)
    assert result.exit_code == 1
    assert result.report is not None
    assert "cost_mismatch" in result.report.failed_checks
    assert "pii_not_masked" in result.report.failed_checks


@pytest.mark.parametrize("exc_type", [RuntimeError, KeyboardInterrupt])
def test_exception_in_second_project_still_deletes_all_created_keys(
    exc_type: type[BaseException],
) -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request, idx
        if key == "sk-fake-2":
            raise exc_type("boom")
        return _ok_response()

    deps, _, key_issuer, _, _ = _make_deps(responder=responder)
    result = run_session(deps)
    assert result.exit_code == 2
    assert set(key_issuer.revoked) == {"finrag--test_session", "campaignpilot--test_session"}


def test_delete_failure_still_attempts_other_keys_and_reports_fixed_code() -> None:
    deps, _, key_issuer, _, _ = _make_deps(
        revoke_errors={"finrag--test_session": RuntimeError("delete boom")}
    )
    result = run_session(deps)
    assert result.exit_code == 2
    assert result.key_delete_error == "key_delete_failed"
    assert set(key_issuer.revoked) == {
        "finrag--test_session",
        "campaignpilot--test_session",
        "llmgate--test_session",
    }


def test_active_alias_in_second_project_stops_without_deleting_foreign_key() -> None:
    deps, _, key_issuer, _, _ = _make_deps(active_aliases={"campaignpilot--test_session"})
    result = run_session(deps)
    assert result.exit_code == 2
    assert result.error_code == "alias_already_active"
    assert key_issuer.revoked == ["finrag--test_session"]
    assert "campaignpilot--test_session" not in key_issuer.revoked


def test_report_is_deterministic_and_excludes_secrets_pii_keys_aliases_and_hashes() -> None:
    # Dependencias nuevas en cada ejecución: los fakes numeran las claves.
    r1 = run_session(_make_deps()[0])
    r2 = run_session(_make_deps()[0])
    assert r1.report is not None
    assert r2.report is not None
    json1 = to_deterministic_session_json(r1.report)
    json2 = to_deterministic_session_json(r2.report)
    assert json1 == json2 and json1 != ""

    for forbidden in (
        SEEDED_PROMPT_TEXT,
        SEEDED_RESPONSE_TEXT,
        SEEDED_DNI,
        SEEDED_HASH,
        "sk-fake-1",
        "sk-fake-2",
        "sk-fake-3",
        "finrag--test_session",
        "campaignpilot--test_session",
        "llmgate--test_session",
        "key_alias",
        "value_hashes",
    ):
        assert forbidden not in json1
