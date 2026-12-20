"""Comprobaciones del experimento de ahorro (T8b) en el smoke.

Ejecuta el wrapper real `scripts/experiment.sh` contra `llmgate-smoke` usando
`COMPOSE_PROJECT_NAME` y `COMPOSE_ENV_FILES`, con 2 casos y `503_once` en `mock-chat`.
Nunca imprime claves ni textos de prompts o respuestas.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

from llmgate.readmodels.domain.views import ExperimentResult

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "experiment.sh"
SMOKE_DIR = ROOT / "tests" / "experiment" / "smoke"
KEY_ALIAS = "llmgate--experiment"
COST_TOLERANCE_USD = Decimal("1e-9")
FORBIDDEN_MARKERS = (
    "SMOKE_EXP_SYSTEM_MARKER",
    "SMOKE_EXP_PROMPT_MARKER_1",
    "SMOKE_EXP_PROMPT_MARKER_2",
    "mock-ok",
)


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed


def _key_exists(litellm_url: str, master_key: str, alias: str) -> bool:
    query = urllib.parse.urlencode({"key_alias": alias, "return_full_object": "true"})
    status, body = _http_json(
        f"{litellm_url}/key/list?{query}",
        headers={"Authorization": f"Bearer {master_key}"},
    )
    if status != 200 or not isinstance(body, dict):
        raise AssertionError(f"GET /key/list devolvió {status}")
    return any(
        isinstance(item, dict) and item.get("key_alias") == alias for item in body.get("keys", [])
    )


def _reset_mock(mock_url: str) -> None:
    status, _ = _http_json(f"{mock_url}/_reset", method="POST")
    if status != 200:
        raise AssertionError(f"POST /_reset devolvió {status}")


def _set_mock_mode(mock_url: str, modes: dict[str, str]) -> None:
    status, _ = _http_json(f"{mock_url}/_mode", method="POST", payload=modes)
    if status != 200:
        raise AssertionError(f"POST /_mode devolvió {status}")


def run_experiment_smoke(
    project: str,
    env_file: str,
    litellm_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta `scripts/experiment.sh` con `503_once` y valida informe y conciliación."""
    with tempfile.TemporaryDirectory(prefix="llmgate-smoke-exp-") as tmp_dir:
        report_path = Path(tmp_dir) / "experiment.json"
        _reset_mock(mock_url)
        _set_mock_mode(mock_url, {"mock-chat": "503_once"})
        try:
            env = {
                **os.environ,
                "COMPOSE_PROJECT_NAME": project,
                "COMPOSE_ENV_FILES": env_file,
            }
            proc = subprocess.run(  # noqa: S603
                [
                    str(WRAPPER),
                    "--policy",
                    str(SMOKE_DIR / "policy.yaml"),
                    "--cases",
                    str(SMOKE_DIR / "cases.yaml"),
                    "--prompts-dir",
                    str(SMOKE_DIR / "prompts"),
                    "--out",
                    str(report_path),
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
        finally:
            with contextlib.suppress(OSError, urllib.error.URLError, AssertionError):
                _reset_mock(mock_url)

        if proc.returncode != 1:
            raise AssertionError(
                f"experiment.sh esperaba rc=1 (veredicto FAIL), recibido rc={proc.returncode}: "
                f"{proc.stderr.strip()}"
            )
        if not report_path.is_file():
            raise AssertionError("experiment.sh no escribió el informe")

        raw = report_path.read_text(encoding="utf-8")
        for marker in FORBIDDEN_MARKERS:
            if marker in raw:
                raise AssertionError(f"El informe contiene texto prohibido: {marker}")

        data = json.loads(raw)
        result = ExperimentResult.model_validate(data["result"])
        if result.origin != "simulated":
            raise AssertionError(f"origin inesperado: {result.origin}")
        if result.verdict != "FAIL":
            raise AssertionError(
                f"veredicto inesperado: {result.verdict} (motivos={data.get('verdict_reasons')})"
            )

        if result.small.relaunched != 1 or result.small.attempts != 3:
            raise AssertionError(
                f"canary-chat esperaba attempts=3, relaunched=1; "
                f"obtenido attempts={result.small.attempts}, relaunched={result.small.relaunched}"
            )
        if result.reference.relaunched != 0 or result.reference.attempts != 2:
            raise AssertionError(
                f"mock-secondary esperaba attempts=2, relaunched=0; "
                f"obtenido attempts={result.reference.attempts}, "
                f"relaunched={result.reference.relaunched}"
            )

        unknown = {entry.reason: entry.attempts for entry in result.small.unknown_costs}
        if unknown.get("unavailable") != 1:
            raise AssertionError(f"unknown_costs inesperado en small: {unknown!r}")

        recon = data["reconciliation"]
        if recon["ok"] is not True:
            raise AssertionError(f"reconciliation no cuadra: {recon!r}")
        if recon["expected_attempts"] != 5 or recon["events_count"] != 5:
            raise AssertionError(f"recuento de eventos inesperado: {recon!r}")

        known_sum = Decimal(str(recon["known_cost_sum_usd"]))
        spend = Decimal(str(recon["litellm_spend_usd"]))
        if abs(known_sum - spend) > COST_TOLERANCE_USD:
            raise AssertionError(f"desajuste de coste: events={known_sum}, litellm_spend={spend}")

        if _key_exists(litellm_url, master_key, KEY_ALIAS):
            raise AssertionError(f"la clave virtual {KEY_ALIAS} sigue existiendo tras terminar")

        print(
            f"SMOKE EXPERIMENT OK: verdict={result.verdict}, rc={proc.returncode}, "
            f"attempts=5 (relaunched=1), spend={spend} USD, key_deleted=true"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica el experimento de ahorro en el smoke.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--mock-url", required=True)
    args = parser.parse_args()

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("SMOKE EXPERIMENT FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        run_experiment_smoke(
            args.project,
            args.env_file,
            args.litellm_url,
            args.mock_url,
            master_key,
        )
    except AssertionError as exc:
        print(f"SMOKE EXPERIMENT FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
