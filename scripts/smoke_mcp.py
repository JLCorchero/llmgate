"""Smoke del servidor MCP de solo lectura por `stdio` contra `llmgate-smoke` (Fase 4 · T3).

Comprueba paridad con la API (CA2a), contraseña inválida (CA2b), caída y recuperación de
PostgreSQL con la sesión abierta (CA2c) y `stderr` limpio (CA2d). Nunca imprime contraseñas,
claves ni el entorno.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from typing import Any

import anyio
import httpx
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult

from llmgate.readmodels.application import mcp_summaries
from llmgate.readmodels.domain.views import PanelExport

ARG_SENTINEL = "SEEDED_SMOKE_MCP_ARG_99"
BAD_PASSWORD_SENTINEL = "SMOKE_MCP_BAD_PW_SENTINEL_42"  # noqa: S105
OUTAGE_UNAVAILABLE_TIMEOUT_S = 5.0
RECOVERY_TIMEOUT_S = 30.0
TOOL_TIMEOUT_S = 15.0
POLL_INTERVAL_S = 0.25

_LOG_LINE_RE = re.compile(
    r"^tool=(?:spend_and_budgets|recent_eval_runs|failed_eval_runs|pii_summary|unknown) "
    r"result=(?:ok|invalid_parameter|unavailable|internal) ms=\d+$"
)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_COMPOSE_NOISE_PREFIXES = (
    "Container ",
    "Network ",
    "Volume ",
    "time=",
)


def _run_compose(
    project: str,
    env_file: str,
    *args: str,
    check: bool = True,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["docker", "compose", "-p", project, "--env-file", env_file, *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
    )


def _wait_for_postgres_healthy(project: str, env_file: str, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        proc = _run_compose(
            project,
            env_file,
            "exec",
            "-T",
            "postgres",
            "sh",
            "-c",
            'pg_isready -U "$POSTGRES_USER" -d llmgate',
            check=False,
        )
        if proc.returncode == 0:
            return
        time.sleep(POLL_INTERVAL_S)
    raise AssertionError(f"postgres no volvió a estar sano en {timeout_s:.0f}s")


def _server_params(
    project: str,
    env_file: str,
    *,
    bad_password: bool = False,
) -> StdioServerParameters:
    args = [
        "compose",
        "-p",
        project,
        "--profile",
        "mcp",
        "--env-file",
        env_file,
        "run",
        "--rm",
        "-i",
        "-T",
        "--no-deps",
    ]
    env: dict[str, str] | None = None
    if bad_password:
        args.extend(["-e", "LLMGATE_READER_PASSWORD"])
        env = dict(os.environ)
        env["LLMGATE_READER_PASSWORD"] = BAD_PASSWORD_SENTINEL
    args.append("mcp")
    return StdioServerParameters(command="docker", args=args, env=env)


def _result_text(result: CallToolResult) -> str:
    parts: list[str] = []
    for block in result.content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return " ".join(parts)


def _assert_error(result: CallToolResult, category: str, context: str) -> None:
    if not result.is_error:
        raise AssertionError(f"{context}: esperaba error {category}, recibió ok")
    text = _result_text(result)
    if category not in text:
        raise AssertionError(f"{context}: esperaba {category!r}, recibió {text!r}")


def _fetch_api_sections(api_url: str) -> dict[str, Any]:
    """Secciones crudas de la API, comprobando que `?limit=100` no deja filas fuera."""
    sections: dict[str, Any] = {}
    section_map = {
        "costs": "costs",
        "budgets": "budgets",
        "fallbacks": "fallbacks",
        "eval-runs": "eval_runs",
        "pii": "pii",
    }
    with httpx.Client(base_url=api_url, timeout=10.0) as client:
        for path, key in section_map.items():
            resp = client.get(f"/api/v1/{path}?limit=100")
            if resp.status_code != 200:
                raise AssertionError(f"API /api/v1/{path}?limit=100 devolvió {resp.status_code}")
            data = resp.json()
            if data["total"] != len(data["items"]):
                raise AssertionError(
                    f"API /api/v1/{path}: {data['total']} filas, solo {len(data['items'])} servidas"
                )
            sections[key] = data
    return sections


def _export_from(sections: dict[str, Any]) -> PanelExport:
    return PanelExport.model_validate(
        {"schema_version": "1.0", "generated_at": datetime.now(UTC).isoformat(), **sections}
    )


async def _call_tool(
    session: ClientSession,
    name: str,
    arguments: dict[str, Any] | None = None,
    timeout_s: float = TOOL_TIMEOUT_S,
) -> CallToolResult:
    with anyio.fail_after(timeout_s):
        return await session.call_tool(name, arguments or {})


async def _check_ca2a_parity(session: ClientSession, api_url: str) -> str:
    raw = _fetch_api_sections(api_url)
    export = _export_from(raw)

    origins = sorted({row.origin for row in export.costs.items})
    has_unassigned = any(row.project == "unassigned" for row in export.costs.items) or any(
        row.project == "unassigned" for row in export.pii.items
    )

    checks: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
        (
            "spend_and_budgets",
            {},
            mcp_summaries.spend_and_budgets(export, project=None).model_dump(mode="json"),
        ),
        (
            "spend_and_budgets",
            {"project": "unassigned"},
            mcp_summaries.spend_and_budgets(export, project="unassigned").model_dump(mode="json"),
        ),
        (
            "recent_eval_runs",
            {},
            mcp_summaries.recent_eval_runs(export, kind=None, limit=5).model_dump(mode="json"),
        ),
        (
            "recent_eval_runs",
            {"limit": 20},
            mcp_summaries.recent_eval_runs(export, kind=None, limit=20).model_dump(mode="json"),
        ),
        (
            "failed_eval_runs",
            {},
            mcp_summaries.failed_eval_runs(export, kind=None, limit=5).model_dump(mode="json"),
        ),
        (
            "failed_eval_runs",
            {"limit": 20},
            mcp_summaries.failed_eval_runs(export, kind=None, limit=20).model_dump(mode="json"),
        ),
        (
            "pii_summary",
            {},
            mcp_summaries.pii_summary(export, project=None).model_dump(mode="json"),
        ),
        (
            "pii_summary",
            {"project": "unassigned"},
            mcp_summaries.pii_summary(export, project="unassigned").model_dump(mode="json"),
        ),
    ]

    # La paridad solo vale si hay señal real: sin estas filas compararía listas vacías.
    if not has_unassigned:
        raise AssertionError("CA2a la base del smoke no tiene filas `unassigned`")
    if not {"real", "simulated"} <= set(origins):
        raise AssertionError(f"CA2a faltan orígenes en la base del smoke: {origins}")
    raw_fail = [i for i in raw["eval_runs"]["items"] if i["verdict"] == "FAIL"]
    if not raw_fail:
        raise AssertionError("CA2a la base del smoke no tiene ejecuciones FAIL")

    for tool_name, args, expected in checks:
        result = await _call_tool(session, tool_name, args)
        if result.is_error:
            raise AssertionError(f"CA2a {tool_name}({args}) devolvió error: {_result_text(result)}")
        actual = result.structured_content
        if not isinstance(actual, dict):
            raise AssertionError(f"CA2a {tool_name}({args}) no devolvió structured_content dict")
        if actual != expected:
            raise AssertionError(
                f"CA2a discrepancia en {tool_name}({args}): actual={actual} != esperado={expected}"
            )
        if tool_name == "failed_eval_runs":
            for item in actual.get("items", []):
                if item.get("verdict") != "FAIL":
                    raise AssertionError(
                        f"CA2a failed_eval_runs devolvió veredicto distinto de FAIL: {item}"
                    )

    # Invariantes contra el JSON crudo de la API, sin pasar por `mcp_summaries`.
    spend = await _call_tool(session, "spend_and_budgets", {})
    if spend.structured_content["totals"] != raw["costs"]["totals"]:
        raise AssertionError("CA2a totales por origen distintos de los de la API")
    failed = await _call_tool(session, "failed_eval_runs", {"limit": 20})
    if failed.structured_content["total_matching"] != len(raw_fail):
        raise AssertionError("CA2a número de FAIL distinto del de la API")
    if [i["run_number"] for i in failed.structured_content["items"]] != [
        i["run_number"] for i in raw_fail[:20]
    ]:
        raise AssertionError("CA2a ejecuciones FAIL distintas de las de la API")

    # Casos negativos de entrada: limit > 20 y argumento extra con centinela.
    bad_limit = await _call_tool(session, "recent_eval_runs", {"limit": 21})
    _assert_error(bad_limit, "invalid_parameter", "recent_eval_runs(limit=21)")

    extra_arg = await _call_tool(session, "spend_and_budgets", {"extra": ARG_SENTINEL})
    _assert_error(extra_arg, "invalid_parameter", "spend_and_budgets(extra=...)")

    return (
        f"4 tools coinciden con API (orígenes={','.join(origins)}, unassigned=sí, "
        f"FAIL={len(raw_fail)})"
    )


async def _check_ca2c_outage(
    session: ClientSession, project: str, env_file: str
) -> tuple[float, float]:
    stopped = False
    try:
        _run_compose(project, env_file, "stop", "postgres")
        stopped = True

        t0 = time.monotonic()
        with anyio.fail_after(OUTAGE_UNAVAILABLE_TIMEOUT_S):
            down_result = await session.call_tool("spend_and_budgets", {})
        unavailable_elapsed = time.monotonic() - t0
        _assert_error(down_result, "unavailable", "spend_and_budgets con postgres parado")
        if unavailable_elapsed >= OUTAGE_UNAVAILABLE_TIMEOUT_S:
            raise AssertionError(
                f"CA2c unavailable tardó {unavailable_elapsed:.2f}s "
                f"(>= {OUTAGE_UNAVAILABLE_TIMEOUT_S}s)"
            )

        t_rec = time.monotonic()
        _run_compose(project, env_file, "start", "postgres")
        _wait_for_postgres_healthy(project, env_file, RECOVERY_TIMEOUT_S)
        stopped = False

        recovered = await _call_tool(session, "spend_and_budgets", {}, timeout_s=RECOVERY_TIMEOUT_S)
        recovery_elapsed = time.monotonic() - t_rec
        if recovered.is_error:
            raise AssertionError(f"CA2c la misma sesión no se recuperó: {_result_text(recovered)}")
        if recovery_elapsed >= RECOVERY_TIMEOUT_S:
            raise AssertionError(
                f"CA2c recuperación tardó {recovery_elapsed:.2f}s (>= {RECOVERY_TIMEOUT_S}s)"
            )
        return unavailable_elapsed, recovery_elapsed
    finally:
        if stopped:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                _run_compose(project, env_file, "start", "postgres", check=False)
                _wait_for_postgres_healthy(project, env_file, RECOVERY_TIMEOUT_S)


async def _run_main_session(
    project: str, env_file: str, api_url: str
) -> tuple[str, float, float, str]:
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as err_file:
        params = _server_params(project, env_file, bad_password=False)
        async with (
            stdio_client(params, errlog=err_file) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            ca2a_detail = await _check_ca2a_parity(session, api_url)
            unavail_s, recov_s = await _check_ca2c_outage(session, project, env_file)
        err_file.seek(0)
        stderr_text = err_file.read()
    return ca2a_detail, unavail_s, recov_s, stderr_text


async def _run_bad_password_session(project: str, env_file: str) -> str:
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as err_file:
        params = _server_params(project, env_file, bad_password=True)
        async with (
            stdio_client(params, errlog=err_file) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            for tool_name in (
                "spend_and_budgets",
                "recent_eval_runs",
                "failed_eval_runs",
                "pii_summary",
            ):
                result = await _call_tool(session, tool_name, {})
                _assert_error(result, "unavailable", f"CA2b {tool_name} con contraseña inválida")
        err_file.seek(0)
        return err_file.read()


def _check_ca2d_stderr(stderr_chunks: list[str]) -> list[str]:
    combined = "\n".join(stderr_chunks)
    forbidden = [
        ARG_SENTINEL,
        BAD_PASSWORD_SENTINEL,
        "Traceback",
        "12345678Z",
        "ES9121000418450200051332",
    ]
    for env_name in ("LLMGATE_READER_PASSWORD", "LLMGATE_WRITER_PASSWORD", "POSTGRES_PASSWORD"):
        value = os.environ.get(env_name, "")
        if value:
            forbidden.append(value)

    for marker in forbidden:
        if marker in combined:
            raise AssertionError("CA2d stderr contiene un valor prohibido")

    if _IPV4_RE.search(combined):
        raise AssertionError("CA2d stderr contiene una dirección IP")

    compose_lines: list[str] = []
    unexpected: list[str] = []
    log_lines = 0
    for raw_line in combined.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _LOG_LINE_RE.match(line):
            log_lines += 1
            continue
        if line.startswith(_COMPOSE_NOISE_PREFIXES):
            compose_lines.append(line)
            continue
        unexpected.append(line)

    if unexpected:
        raise AssertionError(f"CA2d líneas inesperadas en stderr: {unexpected[:5]}")
    if log_lines == 0:
        raise AssertionError("CA2d el servidor no escribió ninguna línea de log en stderr")
    return compose_lines


async def _run_all(project: str, env_file: str, api_url: str) -> None:
    ca2a_detail, unavail_s, recov_s, main_stderr = await _run_main_session(
        project, env_file, api_url
    )
    print(f"SMOKE MCP CA2a OK: {ca2a_detail}")

    bad_pw_stderr = await _run_bad_password_session(project, env_file)
    print("SMOKE MCP CA2b OK")

    print(f"SMOKE MCP CA2c OK: unavailable en {unavail_s:.2f}s, recuperado en {recov_s:.2f}s")

    compose_lines = _check_ca2d_stderr([main_stderr, bad_pw_stderr])
    if compose_lines:
        print(f"SMOKE MCP CA2d OK (líneas de Compose ignoradas: {len(compose_lines)})")
    else:
        print("SMOKE MCP CA2d OK")
    print("SMOKE MCP OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke del servidor MCP por stdio (T3).")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--api-url", required=True)
    args = parser.parse_args()
    try:
        anyio.run(_run_all, args.project, args.env_file, args.api_url)
    except AssertionError as exc:
        print(f"SMOKE MCP FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
