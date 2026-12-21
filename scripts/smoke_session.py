"""Comprobaciones de la sesión real de prueba (T8d) en el smoke.

Ejecuta el wrapper real `scripts/session.sh` contra `llmgate-smoke` con modelos
simulados de `litellm/config.yaml`. Verifica enmascarado de PII en `mock-llm`,
corte real por presupuesto antes de llegar al proveedor, borrado de claves e
informe sin textos, DNI, claves ni alias.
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
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "session.sh"
SMOKE_DIR = ROOT / "tests" / "experiment" / "smoke"
KEY_ALIASES = (
    "finrag--test_session",
    "campaignpilot--test_session",
    "llmgate--test_session",
)
SYNTHETIC_DNI = "71460352L"
DNI_MARKER = "<ES_DNI>"
FORBIDDEN_REPORT_MARKERS = (
    "SMOKE_EXP_SYSTEM_MARKER",
    "SMOKE_SESSION_CLEAN_MARKER",
    "SMOKE_SESSION_DNI_MARKER",
    "SMOKE_SESSION_CAMPAIGN_MARKER",
    "SMOKE_SESSION_CUT_MARKER",
    SYNTHETIC_DNI,
    "mock-ok",
    "sk-",
    *KEY_ALIASES,
    "key_alias",
    "value_hashes",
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


def _get_mock_requests(mock_url: str) -> list[dict[str, Any]]:
    status, body = _http_json(f"{mock_url}/_requests")
    if status != 200 or not isinstance(body, list):
        raise AssertionError(f"GET /_requests devolvió {status}")
    return body


def run_session_smoke(
    project: str,
    env_file: str,
    litellm_url: str,
    mock_url: str,
    master_key: str,
) -> None:
    """Ejecuta `scripts/session.sh` y valida PII, corte de presupuesto, borrado e informe."""
    with tempfile.TemporaryDirectory(prefix="llmgate-smoke-session-") as tmp_dir:
        report_path = Path(tmp_dir) / "session.json"
        _reset_mock(mock_url)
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
                    str(SMOKE_DIR / "session_policy.yaml"),
                    "--cases",
                    str(SMOKE_DIR / "session_cases.yaml"),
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
            mock_requests = _get_mock_requests(mock_url)
        finally:
            with contextlib.suppress(OSError, urllib.error.URLError, AssertionError):
                _reset_mock(mock_url)

        if proc.returncode != 0:
            detail = ""
            if report_path.is_file():
                try:
                    parsed = json.loads(report_path.read_text(encoding="utf-8"))
                    detail = f", failed_checks={parsed.get('failed_checks')!r}"
                except json.JSONDecodeError:
                    detail = ""
            raise AssertionError(
                f"session.sh esperaba rc=0, recibido rc={proc.returncode}{detail}: "
                f"{proc.stderr.strip()}"
            )
        if not report_path.is_file():
            raise AssertionError("session.sh no escribió el informe")

        raw = report_path.read_text(encoding="utf-8")
        for marker in FORBIDDEN_REPORT_MARKERS:
            if marker in raw:
                raise AssertionError(f"El informe contiene texto prohibido: {marker}")

        data = json.loads(raw)
        if data.get("failed_checks") != []:
            raise AssertionError(f"failed_checks no vacío: {data.get('failed_checks')!r}")

        projects = {item["project"]: item for item in data["projects"]}
        cut = projects["llmgate"]
        if cut["responses"] < 1 or cut["budget_rejections"] != 1:
            raise AssertionError(f"corte de presupuesto inesperado: {cut!r}")

        total_responses = sum(int(item["responses"]) for item in data["projects"])
        if len(mock_requests) != total_responses:
            raise AssertionError(
                f"mock-llm recibió {len(mock_requests)} peticiones, "
                f"esperadas {total_responses} (el rechazo 422 no debe llegar)"
            )

        serialized_requests = json.dumps(mock_requests)
        if SYNTHETIC_DNI in serialized_requests:
            raise AssertionError("mock-llm recibió el DNI sintético sin enmascarar")
        if DNI_MARKER not in serialized_requests:
            raise AssertionError(f"mock-llm no recibió el marcador {DNI_MARKER}")

        for alias in KEY_ALIASES:
            if _key_exists(litellm_url, master_key, alias):
                raise AssertionError(f"la clave virtual {alias} sigue existiendo tras terminar")

        print(
            f"SMOKE SESSION OK: rc={proc.returncode}, "
            f"cut_calls={cut['calls']}, cut_responses={cut['responses']}, "
            f"mock_requests={len(mock_requests)}, keys_deleted=3"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica la sesión real de prueba en el smoke.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--litellm-url", required=True)
    parser.add_argument("--mock-url", required=True)
    args = parser.parse_args()

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("SMOKE SESSION FAIL: falta LITELLM_MASTER_KEY", file=sys.stderr)
        return 1
    try:
        run_session_smoke(
            args.project,
            args.env_file,
            args.litellm_url,
            args.mock_url,
            master_key,
        )
    except AssertionError as exc:
        print(f"SMOKE SESSION FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
