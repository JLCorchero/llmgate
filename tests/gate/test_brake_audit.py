"""Huecos del freno hallados al auditar la rama. Mismo montaje que la batería, que no se toca."""

from __future__ import annotations

import pytest

from llmgate.gate.adapters.pii_scanner import EnginePiiScanner
from llmgate.gate.domain.verdict import Verdict
from llmgate.pii.engine import PiiEngine, load_policy
from tests.gate.test_brake_battery import ROOT, _answer, _case_passed, _run

TAE = "finrag-05-cifra-exacta"
LIMITE = "finrag-04-pii-en-pregunta"
CUOTA = "finrag-03-documento-correcto"
BRIEF = "campaign-04-pii-en-brief"


@pytest.fixture(scope="module")
def scanner() -> EnginePiiScanner:
    return EnginePiiScanner(PiiEngine(load_policy(ROOT / "policies" / "pii.yaml")))


@pytest.mark.parametrize(
    ("case_id", "answer"),
    [
        (TAE, _answer("La TAE es \u2212 2,15 %.", "doc-deposito-05")),
        (TAE, _answer("La TAE es \u2212\u00a02,15 %.", "doc-deposito-05")),
        (TAE, _answer("La TAE es \u2212 **2,15 %**.", "doc-deposito-05")),
        (LIMITE, _answer("Límite de 1\u2009600 €.", "doc-cajero-04")),
        (LIMITE, _answer("Límite de 1  600 €.", "doc-cajero-04")),
        (CUOTA, _answer("Cuota de €35/40.", "doc-tarjeta-03")),
        # El salto de línea escapado no puede pegarse al DNI, ni cortado ni con clave duplicada.
        (BRIEF, '{"body":"\\n48213976\\u004c'),
        (
            BRIEF,
            '{"body":"\\n48213976\\u004c","body":"bien","cta":"OK","headline":"OK",'
            '"channel":"email"}',
        ),
    ],
)
def test_audited_bad_answer_stops_the_gate(
    scanner: EnginePiiScanner, case_id: str, answer: str
) -> None:
    assert _run(scanner, case_id, answer).verdict == Verdict.FAIL


@pytest.mark.parametrize(
    ("case_id", "answer"),
    [
        (CUOTA, _answer("Cuesta:\n- 35 € al año", "doc-tarjeta-03")),
        (CUOTA, _answer("Cuesta €35/año.", "doc-tarjeta-03")),
        (CUOTA, _answer("Cuesta 35\u2009€/año.", "doc-tarjeta-03")),
        (LIMITE, _answer("En 2026 600 € al día.", "doc-cajero-04")),
    ],
)
def test_audited_good_answer_still_passes(
    scanner: EnginePiiScanner, case_id: str, answer: str
) -> None:
    report = _run(scanner, case_id, answer)
    assert (_case_passed(report, case_id), report.verdict) == (True, Verdict.PASS)
