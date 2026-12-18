"""Tests de la CLI `scripts/eval_gate.py` (T5)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from llmgate.gate.adapters.render import MARKER
from llmgate.gate.application.run_gate import GateDeps
from llmgate.gate.domain.canary import CanaryCase, CanarySuite, JsonSchemaAssertion
from llmgate.gate.domain.outcome import Response
from llmgate.gate.domain.policy import GatePolicy
from llmgate.gate.domain.prompts import PromptMessage, PromptSpec
from llmgate.gate.fakes import (
    FakeBaselineStore,
    FakeLlmClient,
    FakePiiEvaluator,
    FakePiiScanner,
    FakePromptSource,
)
from llmgate.gate.ports import AdversarialResult, PiiEvalResult
from scripts import eval_gate


def _make_deps(*, passed_pii: bool = True, llm_client: FakeLlmClient | None = None) -> GateDeps:
    policy = GatePolicy.model_validate(
        {
            "exit_codes": {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2},
            "canary": {
                "max_cost_usd_per_run": 0.10,
                "max_cases_total": 12,
                "min_cases_pass": 1,
                "max_tokens_per_case": 400,
                "input_token_estimate": {
                    "bytes_per_token": 2,
                    "overhead_tokens_per_message": 8,
                    "overhead_tokens_per_schema": 64,
                },
                "cost_safety_factor": 1.25,
                "price_drift_abort": 1.5,
                "model_pricing": {
                    "canary-chat": {"input_usd_per_token": 1.0e-7, "output_usd_per_token": 4.0e-7}
                },
                "temperature": 0.0,
            },
            "regression_tolerance": {"pii_metrics_pp": 0, "canary_cases": 1},
            "adversarial": {"max_false_positives_false_friends": 0},
        }
    )
    prompt = PromptSpec(
        id="demo.prompt",
        version="1.0.0",
        owner="finrag",
        model="canary-chat",
        canary_cases="cases.yaml",
        template=[PromptMessage(role="user", content="Hola {q}")],
        output_schema={"type": "object", "required": ["ok"]},
    )
    suite = CanarySuite(
        version=1,
        cases=[
            CanaryCase(
                id="c1",
                prompt_id="demo.prompt",
                max_tokens=50,
                variables={"q": "x"},
                assertions=[JsonSchemaAssertion(type="json_schema")],
            )
        ],
    )
    return GateDeps(
        prompt_source=FakePromptSource({"demo.prompt": prompt}, {"main": {"demo.prompt": prompt}}),
        baseline_store=FakeBaselineStore(None),
        pii_evaluator=FakePiiEvaluator(
            split_results={
                "test": PiiEvalResult(
                    passed_pii, [] if passed_pii else ["pii_fail"], {"f1.global": 1.0}
                )
            },
            adversarial_result=AdversarialResult(0, {}),
        ),
        llm_client=llm_client,
        scanner=FakePiiScanner(),
        validate_schema=lambda inst, schema: [] if isinstance(inst, dict) else ["$"],
        policy=policy,
        suite=suite,
    )


@pytest.mark.parametrize(
    ("passed_pii", "has_client", "expected_code"),
    [
        (True, True, 0),
        (False, True, 1),
        (True, False, 2),
    ],
)
def test_cli_returns_expected_exit_code(
    tmp_path: Path,
    passed_pii: bool,
    has_client: bool,
    expected_code: int,
) -> None:
    out_file = tmp_path / "report.json"
    client = (
        FakeLlmClient([Response(content=json.dumps({"ok": True}), finish_reason="stop")])
        if has_client
        else None
    )
    deps = _make_deps(passed_pii=passed_pii, llm_client=client)

    code = eval_gate.main(
        ["--base-ref", "main", "--out", str(out_file)],
        deps=deps,
    )

    assert code == expected_code
    assert out_file.is_file()


def test_cli_without_canary_key_returns_2_and_does_not_leak_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("LLMGATE_CANARY_KEY", raising=False)
    out_file = tmp_path / "report.json"
    deps = _make_deps(llm_client=None)

    code = eval_gate.main(["--base-ref", "main", "--out", str(out_file)], deps=deps)

    assert code == 2
    captured = capsys.readouterr()
    assert "INCONCLUSIVE" in captured.out


def test_cli_write_baseline_only_on_pass(tmp_path: Path) -> None:
    baseline_pass = tmp_path / "baseline_pass.json"
    baseline_fail = tmp_path / "baseline_fail.json"
    out_file = tmp_path / "report.json"

    deps_pass = _make_deps(
        passed_pii=True,
        llm_client=FakeLlmClient(
            [Response(content=json.dumps({"ok": True}), finish_reason="stop")]
        ),
    )
    assert (
        eval_gate.main(
            [
                "--base-ref",
                "main",
                "--out",
                str(out_file),
                "--write-baseline",
                str(baseline_pass),
            ],
            deps=deps_pass,
        )
        == 0
    )
    assert baseline_pass.is_file()

    deps_fail = _make_deps(passed_pii=False, llm_client=FakeLlmClient([]))
    assert (
        eval_gate.main(
            [
                "--base-ref",
                "main",
                "--out",
                str(out_file),
                "--write-baseline",
                str(baseline_fail),
            ],
            deps=deps_fail,
        )
        == 1
    )
    assert not baseline_fail.exists()


def test_cli_never_leaks_canary_key_in_out_or_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    canary_token = "sk-virtual-canary-999"  # noqa: S105 - valor ficticio de test
    monkeypatch.setenv("LLMGATE_CANARY_KEY", canary_token)
    out_file = tmp_path / "report.json"
    deps = _make_deps(
        passed_pii=True,
        llm_client=FakeLlmClient(
            [Response(content=json.dumps({"ok": True}), finish_reason="stop")]
        ),
    )

    eval_gate.main(["--base-ref", "main", "--out", str(out_file)], deps=deps)

    captured = capsys.readouterr()
    assert canary_token not in captured.out
    assert canary_token not in captured.err
    assert canary_token not in out_file.read_text(encoding="utf-8")


CANARY_KEY = "sk-virtual-canary-999"


def _deps_false_friend() -> GateDeps:
    base = _make_deps(passed_pii=True, llm_client=None)
    return dataclasses.replace(
        base,
        pii_evaluator=FakePiiEvaluator(
            split_results={"test": PiiEvalResult(True, [], {"f1.global": 1.0})},
            adversarial_result=AdversarialResult(1, {}),
        ),
    )


def _deps_without_key() -> GateDeps:
    return _make_deps(llm_client=None)


class _CorruptBaselineStore:
    def load(self) -> None:
        raise ValueError("línea base corrupta")


def _deps_corrupt_baseline() -> GateDeps:
    base = _make_deps(llm_client=FakeLlmClient([]))
    return dataclasses.replace(base, baseline_store=_CorruptBaselineStore())


def _deps_canary_pass() -> GateDeps:
    return _make_deps(
        passed_pii=True,
        llm_client=FakeLlmClient(
            [Response(content=json.dumps({"ok": True}), finish_reason="stop")]
        ),
    )


@pytest.mark.parametrize(
    "build",
    [_deps_false_friend, _deps_without_key, _deps_corrupt_baseline, _deps_canary_pass],
)
def test_pii_metrics_are_reported_on_every_evaluated_path(tmp_path: Path, build: object) -> None:
    out_file = tmp_path / "report.json"

    eval_gate.main(["--base-ref", "main", "--out", str(out_file)], deps=build())  # type: ignore[operator]

    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["pii_metrics"] == {"f1.global": 1.0}


def test_cli_writes_comment_and_html_with_marker_and_never_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LLMGATE_CANARY_KEY", CANARY_KEY)
    comment = tmp_path / "comment.md"
    html_file = tmp_path / "report.html"
    out_file = tmp_path / "report.json"
    deps = _make_deps(
        passed_pii=True,
        llm_client=FakeLlmClient(
            [Response(content=json.dumps({"ok": True}), finish_reason="stop")]
        ),
    )

    code = eval_gate.main(
        [
            "--base-ref",
            "main",
            "--out",
            str(out_file),
            "--comment-md",
            str(comment),
            "--html",
            str(html_file),
        ],
        deps=deps,
    )

    assert code == 0
    assert comment.is_file()
    assert html_file.is_file()
    md_text = comment.read_text(encoding="utf-8")
    html_text = html_file.read_text(encoding="utf-8")
    assert md_text.startswith(MARKER)
    assert html_text.startswith("<!DOCTYPE html>")
    captured = capsys.readouterr()
    for text in (
        md_text,
        html_text,
        out_file.read_text(encoding="utf-8"),
        captured.out,
        captured.err,
    ):
        assert CANARY_KEY not in text


@pytest.mark.parametrize(
    ("passed_pii", "has_client", "expected_code"),
    [(False, True, 1), (True, False, 2)],
)
def test_cli_writes_comment_and_html_also_on_fail_and_inconclusive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    passed_pii: bool,
    has_client: bool,
    expected_code: int,
) -> None:
    monkeypatch.delenv("LLMGATE_CANARY_KEY", raising=False)
    comment = tmp_path / "comment.md"
    html_file = tmp_path / "report.html"
    deps = _make_deps(
        passed_pii=passed_pii,
        llm_client=FakeLlmClient([]) if has_client else None,
    )

    code = eval_gate.main(
        [
            "--base-ref",
            "main",
            "--out",
            str(tmp_path / "report.json"),
            "--comment-md",
            str(comment),
            "--html",
            str(html_file),
        ],
        deps=deps,
    )

    assert code == expected_code
    assert comment.is_file()
    assert html_file.is_file()
    assert comment.read_text(encoding="utf-8").startswith(MARKER)
    assert html_file.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_cli_write_baseline_reuses_report_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El split `test` se evalúa una sola vez aunque se escriba la línea base."""
    deps = _make_deps(
        passed_pii=True,
        llm_client=FakeLlmClient(
            [Response(content=json.dumps({"ok": True}), finish_reason="stop")]
        ),
    )
    evaluate = deps.pii_evaluator.evaluate_split
    calls: list[str] = []
    monkeypatch.setattr(
        deps.pii_evaluator, "evaluate_split", lambda split: calls.append(split) or evaluate(split)
    )
    baseline = tmp_path / "baseline.json"
    out = tmp_path / "report.json"

    args = ["--base-ref", "main", "--out", str(out), "--write-baseline", str(baseline)]
    assert eval_gate.main(args, deps=deps) == 0

    assert calls == ["test"]
    report = json.loads(out.read_text(encoding="utf-8"))
    assert json.loads(baseline.read_text(encoding="utf-8"))["pii_metrics"] == report["pii_metrics"]
