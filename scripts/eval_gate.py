"""CLI del Eval Gate (T5).

Ejecuta `run_gate`, escribe el informe JSON y opcionalmente la línea base si el veredicto es PASS.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import yaml

from llmgate.gate.adapters.baseline_file import JsonBaselineStore
from llmgate.gate.adapters.litellm_client import ProxyLlmClient
from llmgate.gate.adapters.pii_evaluator import DatasetPiiEvaluator
from llmgate.gate.adapters.pii_scanner import EnginePiiScanner
from llmgate.gate.adapters.policy_file import load_gate_policy
from llmgate.gate.adapters.prompt_files import FilePromptSource
from llmgate.gate.adapters.render import render_html, render_markdown
from llmgate.gate.adapters.schema_validator import jsonschema_validate
from llmgate.gate.application.run_gate import GateDeps, build_baseline, run_gate
from llmgate.gate.domain.canary import CanarySuite
from llmgate.gate.domain.verdict import Verdict
from llmgate.pii.engine import PiiEngine, load_policy

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROXY_URL = "http://127.0.0.1:4000"
DEFAULT_GATE = REPO_ROOT / "policies" / "gate.yaml"
DEFAULT_PII_POLICY = REPO_ROOT / "policies" / "pii.yaml"
DEFAULT_PROMPTS_DIR = REPO_ROOT / "prompts"
DEFAULT_CASES = REPO_ROOT / "evals" / "canary" / "cases.yaml"
DEFAULT_DATASET = REPO_ROOT / "evals" / "pii" / "dataset.jsonl"
DEFAULT_SPLIT_FILE = REPO_ROOT / "evals" / "pii" / "split.json"
DEFAULT_ADVERSARIAL = REPO_ROOT / "evals" / "pii" / "adversarial.jsonl"
DEFAULT_OUT = REPO_ROOT / "reports" / "eval_gate.json"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ejecuta el Eval Gate completo.")
    parser.add_argument("--base-ref", default="main")
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--write-baseline", type=Path, default=None)
    parser.add_argument("--comment-md", type=Path, default=None)
    parser.add_argument("--html", type=Path, default=None)
    parser.add_argument("--proxy-url", default=DEFAULT_PROXY_URL)
    parser.add_argument("--gate", type=Path, default=DEFAULT_GATE)
    parser.add_argument("--prompts-dir", type=Path, default=DEFAULT_PROMPTS_DIR)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    return parser.parse_args(argv)


def _build_deps(args: argparse.Namespace) -> GateDeps:
    gate_yaml_dict = yaml.safe_load(args.gate.read_text(encoding="utf-8"))
    policy = load_gate_policy(args.gate)
    suite = CanarySuite.model_validate(yaml.safe_load(args.cases.read_text(encoding="utf-8")))

    prompts_path = args.prompts_dir.resolve()
    try:
        rel_prompts = str(prompts_path.relative_to(REPO_ROOT))
        repo_root = REPO_ROOT
    except ValueError:
        repo_root = prompts_path.parent
        rel_prompts = prompts_path.name

    engine = PiiEngine(load_policy(DEFAULT_PII_POLICY))
    canary_key = os.environ.get("LLMGATE_CANARY_KEY", "").strip()
    llm_client = ProxyLlmClient(base_url=args.proxy_url, api_key=canary_key) if canary_key else None

    baseline_path = args.baseline if args.baseline is not None else Path("__nonexistent_baseline__")
    return GateDeps(
        prompt_source=FilePromptSource(repo_root=repo_root, prompts_dir=rel_prompts),
        baseline_store=JsonBaselineStore(baseline_path),
        pii_evaluator=DatasetPiiEvaluator(
            dataset=DEFAULT_DATASET,
            split_file=DEFAULT_SPLIT_FILE,
            adversarial=DEFAULT_ADVERSARIAL,
            gate_yaml_dict=gate_yaml_dict,
            engine=engine,
        ),
        llm_client=llm_client,
        scanner=EnginePiiScanner(engine),
        validate_schema=jsonschema_validate,
        policy=policy,
        suite=suite,
    )


def main(argv: list[str] | None = None, deps: GateDeps | None = None) -> int:
    """Punto de entrada CLI del Eval Gate."""
    args = _parse_args(argv)
    resolved_deps = deps if deps is not None else _build_deps(args)
    report = run_gate(resolved_deps, args.base_ref)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")

    if args.comment_md is not None:
        args.comment_md.parent.mkdir(parents=True, exist_ok=True)
        args.comment_md.write_text(render_markdown(report), encoding="utf-8")
    if args.html is not None:
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(render_html(report), encoding="utf-8")

    if args.write_baseline is not None and report.verdict == Verdict.PASS:
        pii_metrics = resolved_deps.pii_evaluator.evaluate_split("test").metrics
        baseline = build_baseline(report, pii_metrics)
        args.write_baseline.parent.mkdir(parents=True, exist_ok=True)
        args.write_baseline.write_text(baseline.model_dump_json(indent=2) + "\n", encoding="utf-8")

    passed = report.canary.passed_count if report.canary else 0
    total = len(report.canary.results) if report.canary else 0
    charged = report.canary.charged_usd if report.canary else 0.0
    print(f"verdict={report.verdict.value} passed={passed}/{total} cost_usd={charged:.6f}")
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
