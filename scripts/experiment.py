"""CLI del experimento de ahorro (Fase 3 · T8b)."""

from __future__ import annotations

import argparse
import os
import re
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import yaml

from llmgate.experiment.adapters.event_reader import PostgresExperimentEventReader
from llmgate.experiment.adapters.litellm_spend import LiteLlmKeySpendReader
from llmgate.experiment.adapters.policy_file import load_experiment_policy
from llmgate.experiment.application.runner import (
    DEFAULT_WAIT_TIMEOUT_S,
    OrchestrationDeps,
    estimate_experiment,
    execute_experiment,
)
from llmgate.experiment.domain.report import to_deterministic_json
from llmgate.finops.adapters.litellm_keys import LiteLlmKeyIssuer
from llmgate.finops.adapters.postgres_budgets import PostgresBudgetRegistry
from llmgate.finops.adapters.postgres_store import build_engine
from llmgate.finops.adapters.proxy_catalog import load_catalog
from llmgate.finops.domain.attribution import ModelCatalog
from llmgate.gate.adapters.litellm_client import ProxyLlmClient
from llmgate.gate.adapters.pii_scanner import EnginePiiScanner
from llmgate.gate.adapters.prompt_files import FilePromptSource
from llmgate.gate.adapters.schema_validator import jsonschema_validate
from llmgate.gate.domain.canary import CanarySuite
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.pii.engine import PiiEngine
from llmgate.pii.engine import load_policy as load_pii_policy

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = REPO_ROOT / "policies" / "experiment.yaml"
DEFAULT_CASES = REPO_ROOT / "evals" / "experiment" / "cases.yaml"
DEFAULT_PROMPTS_DIR = REPO_ROOT / "prompts"
DEFAULT_PROXY_CONFIG = Path("/app/config.yaml")
DEFAULT_PROXY_URL = "http://litellm:4000"
DEFAULT_DB_HOST = "postgres"
DEFAULT_PII_POLICY = REPO_ROOT / "policies" / "pii.yaml"

_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
EXIT_CODES: dict[str, int] = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}


class _SafeArgumentParser(argparse.ArgumentParser):
    """Parser que nunca repite valores recibidos en sus mensajes de error."""

    def error(self, message: str) -> NoReturn:
        del message
        sys.stderr.write("Error: invalid_arguments\n")
        raise SystemExit(2)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    # Sin abreviaturas: `--confirm-real` saltaría la comprobación de repositorio limpio del `.sh`.
    parser = _SafeArgumentParser(
        description="Ejecuta o estima el experimento de ahorro.", allow_abbrev=False
    )
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--confirm-real-spend", action="store_true")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--prompts-dir", type=Path, default=DEFAULT_PROMPTS_DIR)
    parser.add_argument("--proxy-config", type=Path, default=DEFAULT_PROXY_CONFIG)
    parser.add_argument("--proxy-url", default=DEFAULT_PROXY_URL)
    parser.add_argument("--db-host", default=DEFAULT_DB_HOST)
    parser.add_argument("--wait-timeout-s", type=float, default=DEFAULT_WAIT_TIMEOUT_S)
    return parser.parse_args(argv)


def _require_env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.stderr.write(f"Error: missing_env_{name.lower()}\n")
        return None
    return value


def _load_suite(path: Path) -> CanarySuite:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return CanarySuite.model_validate(data)


def _load_prompts(prompts_dir: Path) -> dict[str, PromptSpec]:
    return FilePromptSource(prompts_dir.parent, prompts_dir.name).load_head()


def _load_pii_scanner() -> EnginePiiScanner:
    policy_path = Path(os.environ.get("LLMGATE_PII_POLICY", str(DEFAULT_PII_POLICY)))
    engine = PiiEngine(load_pii_policy(policy_path))
    return EnginePiiScanner(engine)


def _handle_sigterm(signum: int, frame: object) -> None:
    del signum, frame
    raise KeyboardInterrupt


def _print_estimate(policy_path: Path, cases_path: Path, prompts_dir: Path) -> int:
    try:
        policy = load_experiment_policy(policy_path)
        suite = _load_suite(cases_path)
        prompts = _load_prompts(prompts_dir)
        est = estimate_experiment(policy, suite, prompts)
    except Exception:
        sys.stderr.write("Error: estimate_failed\n")
        return 2

    lines = [
        f"small ({est.small.model}): {est.small.calls} llamadas, "
        f"peor caso={est.small.worst_case_usd:.6f} USD, "
        f"con relanzamientos={est.small.worst_case_with_relaunches_usd:.6f} USD",
        f"reference ({est.reference.model}): {est.reference.calls} llamadas, "
        f"peor caso={est.reference.worst_case_usd:.6f} USD, "
        f"con relanzamientos={est.reference.worst_case_with_relaunches_usd:.6f} USD",
        f"total: peor caso={est.total_worst_case_usd:.6f} USD, "
        f"con relanzamientos={est.total_worst_case_with_relaunches_usd:.6f} USD",
    ]
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def main(
    argv: list[str] | None = None,
    *,
    catalog: ModelCatalog | None = None,
) -> int:
    """Punto de entrada CLI. Salida: 0 PASS, 1 FAIL, 2 INCONCLUSIVE o error."""
    args = _parse_args(argv)
    if args.estimate:
        return _print_estimate(args.policy, args.cases, args.prompts_dir)

    if not isinstance(args.commit, str) or not _COMMIT_RE.fullmatch(args.commit):
        sys.stderr.write("Error: invalid_commit\n")
        return 2

    try:
        policy = load_experiment_policy(args.policy)
        suite = _load_suite(args.cases)
        prompts = _load_prompts(args.prompts_dir)
    except Exception:
        sys.stderr.write("Error: invalid_inputs\n")
        return 2

    if len(suite.cases) != policy.cases_total:
        sys.stderr.write("Error: cases_count_mismatch\n")
        return 2
    if any(case.max_tokens > policy.max_tokens for case in suite.cases):
        sys.stderr.write("Error: max_tokens_exceeded\n")
        return 2

    master_key = _require_env("LITELLM_MASTER_KEY")
    if master_key is None:
        return 2
    writer_password = _require_env("LLMGATE_WRITER_PASSWORD")
    if writer_password is None:
        return 2

    try:
        resolved_catalog = catalog if catalog is not None else load_catalog(args.proxy_config)
    except Exception:
        sys.stderr.write("Error: catalog_load_failed\n")
        return 2

    try:
        scanner = _load_pii_scanner()
    except Exception:
        sys.stderr.write("Error: pii_scanner_init_failed\n")
        return 2

    engine = build_engine(host=args.db_host, password=writer_password)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        deps = OrchestrationDeps(
            policy=policy,
            suite=suite,
            prompts=prompts,
            catalog=resolved_catalog,
            key_issuer=LiteLlmKeyIssuer(args.proxy_url, master_key),
            budget_registry=PostgresBudgetRegistry(engine),
            client_factory=lambda virtual_key: ProxyLlmClient(
                args.proxy_url, virtual_key, timeout_s=policy.timeouts_s.client
            ),
            event_reader=PostgresExperimentEventReader(engine),
            spend_reader=LiteLlmKeySpendReader(args.proxy_url, master_key),
            scanner=scanner,
            validate_schema=jsonschema_validate,
            commit_sha=args.commit,
            started_at=datetime.now(UTC),
            confirm_real_spend=bool(args.confirm_real_spend),
            wait_timeout_s=args.wait_timeout_s,
            monotonic=time.monotonic,
            sleep=time.sleep,
        )
        result = execute_experiment(deps)
    except KeyboardInterrupt:
        sys.stderr.write("Error: interrupted\n")
        return 2
    finally:
        signal.signal(signal.SIGTERM, prev_sigterm)
        engine.dispose()

    if result.error_code is not None:
        sys.stderr.write(f"Error: {result.error_code}\n")
    if result.key_delete_error is not None:
        sys.stderr.write(f"Error: {result.key_delete_error}\n")
    if result.report is not None:
        sys.stdout.write(to_deterministic_json(result.report))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
