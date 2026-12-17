"""Veredicto tri-estado del Eval Gate y su combinación (dominio puro)."""

from collections.abc import Iterable, Mapping
from enum import StrEnum


class Verdict(StrEnum):
    """Resultado de una comprobación del gate."""

    PASS = "PASS"  # noqa: S105 (nombre de veredicto, no es una contraseña)
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


def exit_code(verdict: Verdict, codes: Mapping[str, int]) -> int:
    """Devuelve el código de salida del veredicto según el mapeo `exit_codes`.

    Lanza `KeyError` si el mapeo no define el veredicto: no hay código por defecto.
    """
    return codes[verdict.value]


def combine(verdicts: Iterable[Verdict]) -> Verdict:
    """Combina veredictos: FAIL domina a INCONCLUSIVE, que domina a PASS.

    Una lista vacía lanza `ValueError`: nunca se aprueba sin evaluar nada.
    """
    items = list(verdicts)
    if not items:
        raise ValueError("combine() necesita al menos un veredicto")
    if Verdict.FAIL in items:
        return Verdict.FAIL
    if Verdict.INCONCLUSIVE in items:
        return Verdict.INCONCLUSIVE
    return Verdict.PASS
