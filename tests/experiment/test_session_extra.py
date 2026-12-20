"""Tests adicionales de la sesión de prueba (Fase 3 · T8d)."""

from __future__ import annotations

import json
from dataclasses import replace

from llmgate.experiment.application.session import run_session
from llmgate.gate.domain.outcome import InfraError, LlmOutcome, LlmRequest, Response
from tests.experiment.test_session import _make_deps


class _DniAndPhoneScanner:
    """Detecta DNI en las variables y un teléfono ficticio en la respuesta."""

    def find_pii(self, text: str) -> list[str]:
        found: list[str] = []
        if "71460352L" in text:
            found.append("ES_DNI")
        if "600123456" in text:
            found.append("ES_PHONE")
        return found


def test_response_with_unrelated_pii_entity_does_not_fail_leak_check() -> None:
    def responder(key: str, request: LlmRequest, idx: int) -> LlmOutcome:
        del request
        if key == "sk-fake-1" and idx == 1:
            return Response(
                content=json.dumps({"answer": "Ejemplo: 600123456"}),
                finish_reason="stop",
                reported_cost_usd=0.001,
            )
        if key == "sk-fake-3" and idx >= 1:
            return InfraError(kind="budget")
        return Response(
            content=json.dumps({"answer": "ok"}),
            finish_reason="stop",
            reported_cost_usd=0.001,
        )

    deps, _, _, _, _ = _make_deps(responder=responder)
    result = run_session(replace(deps, scanner=_DniAndPhoneScanner()))
    assert result.exit_code == 0
    assert result.report is not None
    assert "pii_not_masked" not in result.report.failed_checks
