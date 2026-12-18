"""Veredicto tri-estado: códigos de salida y combinación (ADR-003, T2a)."""

import pytest

from llmgate.gate.domain.verdict import Verdict, combine, exit_code

CODES = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}


def test_verdict_members_are_the_three_states() -> None:
    assert [v.value for v in Verdict] == ["PASS", "FAIL", "INCONCLUSIVE"]


@pytest.mark.parametrize(
    ("verdict", "code"),
    [(Verdict.PASS, 0), (Verdict.FAIL, 1), (Verdict.INCONCLUSIVE, 2)],
)
def test_exit_code_reads_the_mapping(verdict: Verdict, code: int) -> None:
    assert exit_code(verdict, CODES) == code


def test_exit_code_uses_the_mapping_not_hardcoded_values() -> None:
    custom = {"PASS": 10, "FAIL": 11, "INCONCLUSIVE": 12}
    assert exit_code(Verdict.FAIL, custom) == 11


def test_exit_code_missing_key_raises_key_error() -> None:
    with pytest.raises(KeyError):
        exit_code(Verdict.PASS, {"FAIL": 1, "INCONCLUSIVE": 2})


@pytest.mark.parametrize(
    ("verdicts", "expected"),
    [
        ([Verdict.PASS], Verdict.PASS),
        ([Verdict.PASS, Verdict.PASS], Verdict.PASS),
        ([Verdict.INCONCLUSIVE], Verdict.INCONCLUSIVE),
        ([Verdict.PASS, Verdict.INCONCLUSIVE], Verdict.INCONCLUSIVE),
        ([Verdict.FAIL], Verdict.FAIL),
        ([Verdict.FAIL, Verdict.PASS, Verdict.PASS], Verdict.FAIL),
        ([Verdict.INCONCLUSIVE, Verdict.FAIL], Verdict.FAIL),
        ([Verdict.FAIL, Verdict.INCONCLUSIVE], Verdict.FAIL),
    ],
)
def test_combine_priority_fail_then_inconclusive_then_pass(
    verdicts: list[Verdict], expected: Verdict
) -> None:
    assert combine(verdicts) == expected


def test_combine_accepts_any_iterable() -> None:
    assert combine(v for v in [Verdict.PASS, Verdict.FAIL]) == Verdict.FAIL


def test_combine_empty_list_raises_value_error() -> None:
    with pytest.raises(ValueError):
        combine([])


def test_combine_empty_generator_raises_value_error() -> None:
    with pytest.raises(ValueError):
        combine(v for v in [])
