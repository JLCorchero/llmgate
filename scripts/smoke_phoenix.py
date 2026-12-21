"""Comprobaciones de trazas en Phoenix local en el smoke (Fase 3 · T6).

Se ejecuta desde el anfitrión contra el entorno efímero `llmgate-smoke`,
después de `smoke_fallback.py` y antes de `smoke_outage.py`.
Nunca pasa secretos por la línea de órdenes ni los imprime.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from typing import Any
from uuid import UUID

ALLOWED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "openinference.span.kind",
        "llm.model_name",
        "llmgate.model_requested",
        "llm.token_count.prompt",
        "llm.token_count.completion",
        "llm.token_count.total",
        "llm.cost.total",
        "llmgate.latency_ms",
        "llmgate.status",
        "llmgate.fallback_used",
    }
)

PROJECT_NAME = "llmgate"
EXPERIMENT_ALIAS = "finrag--experiment"
COST_TOLERANCE = 1e-12
HTTP_TIMEOUT_S = 10.0
WAIT_TIMEOUT_S = 35.0
POLL_INTERVAL_S = 0.5
CA4_MAX_LATENCY_S = 2.0
CA4_REQUEST_COUNT = 5

# Textos reales enviados por smoke.py, smoke_budget.py y smoke_fallback.py.
FORBIDDEN_TEXTS: tuple[str, ...] = (
    "12345678Z",
    "ES9121000418450200051332",
    "<ES_DNI>",
    "Consulta finops ok",
    "Stream completo",
    "Stream cortado",
    "Consulta fallback",
    "Error proveedor",
    "Presupuesto agotado",
    "Cierre ordenado",
    "Consulta de estado",
    "Consulta de presupuesto",
    "Prueba presupuesto",
    "Rechazo sin proveedor",
    "Consulta finrag primaria",
    "Consulta finrag fallback",
    "CA3 json",
    "CA3 tool",
    "CA5 ambos caidos",
    "CA6 en pausa",
    "CA6 sondeo recuperacion",
    "usuario 12345678Z",
    "ref 12345678Z",
    "mock_unavailable",
)
CONTROL_TEXT = "mock-primary"

# Excluye las 2 filas sintéticas que smoke_db.py inserta directamente sin pasar por el proxy.
LLM_EVENTS_SQL = (
    "SELECT request_id, call_type, model_requested, COALESCE(model_served, ''), "
    "status, COALESCE(input_tokens::text, ''), COALESCE(output_tokens::text, ''), "
    "COALESCE(cost_usd::text, ''), COALESCE(latency_ms::text, ''), fallback_used "
    "FROM llm_events WHERE model_requested <> 'smoke-db' ORDER BY id;"
)

SECRET_ENV_NAMES = (
    "LITELLM_MASTER_KEY",
    "LITELLM_SALT_KEY",
    "POSTGRES_PASSWORD",
    "PII_HASH_SALT",
    "LLMGATE_WRITER_PASSWORD",
    "LLMGATE_READER_PASSWORD",
    "PHOENIX_ADMIN_SECRET",
    "PHOENIX_SECRET",
)

# Se ejecuta dentro del contenedor phoenix con la lista prohibida por stdin.
SCAN_DATA_SCRIPT = """
import json
import os
import sys

payload = json.load(sys.stdin)
control = payload["control"].encode("utf-8")
forbidden = [(label, text.encode("utf-8")) for label, text in payload["forbidden"]]
data_dir = os.environ.get("PHOENIX_WORKING_DIR", "/data")

scanned = 0
control_found = False
hits = []

for root, _, files in os.walk(data_dir):
    for name in sorted(files):
        path = os.path.join(root, name)
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
        except OSError:
            continue
        scanned += 1
        if control in blob:
            control_found = True
        for label, needle in forbidden:
            if needle and needle in blob:
                hits.append(f"{label} en {name}")

print(json.dumps({"scanned": scanned, "control_found": control_found, "hits": hits}))
"""


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT_S,
) -> tuple[int, Any, str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed, raw


def _compose_cmd(project: str, env_file: str, *args: str) -> list[str]:
    return ["docker", "compose", "-p", project, "--env-file", env_file, *args]


def _run_compose(
    project: str,
    env_file: str,
    *args: str,
    input_text: str | None = None,
    check: bool = True,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        _compose_cmd(project, env_file, *args),
        input=input_text,
        capture_output=True,
        text=True,
        check=check,
        timeout=timeout,
    )


def _psql(project: str, env_file: str, sql: str) -> str:
    script = (
        'PGPASSWORD="$POSTGRES_PASSWORD" psql -v ON_ERROR_STOP=1 -tAc "$1" '
        '-U "$POSTGRES_USER" -d llmgate'
    )
    proc = _run_compose(
        project,
        env_file,
        "exec",
        "-T",
        "postgres",
        "sh",
        "-c",
        script,
        "--",
        sql,
    )
    return proc.stdout


def _fetch_db_rows(project: str, env_file: str) -> list[dict[str, Any]]:
    raw = _psql(project, env_file, LLM_EVENTS_SQL)
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        (
            request_id,
            call_type,
            model_requested,
            model_served,
            status,
            input_tokens,
            output_tokens,
            cost_usd,
            latency_ms,
            fallback_used,
        ) = line.split("|")
        rows.append(
            {
                "request_id": UUID(request_id),
                "trace_id": UUID(request_id).hex,
                "call_type": call_type,
                "model_requested": model_requested,
                "model_served": model_served or None,
                "status": status,
                "input_tokens": int(input_tokens) if input_tokens else None,
                "output_tokens": int(output_tokens) if output_tokens else None,
                "cost_usd": Decimal(cost_usd) if cost_usd else None,
                "latency_ms": int(latency_ms) if latency_ms else None,
                "fallback_used": fallback_used in ("t", "true", "True"),
            }
        )
    return rows


def _fetch_all_projects(phoenix_url: str, headers: dict[str, str]) -> tuple[list[str], str]:
    names: list[str] = []
    raw_chunks: list[str] = []
    cursor: str | None = None
    while True:
        params = {"limit": "100"}
        if cursor:
            params["cursor"] = cursor
        url = f"{phoenix_url}/v1/projects?{urllib.parse.urlencode(params)}"
        status, body, raw = _http_json(url, headers=headers)
        if status != 200 or not isinstance(body, dict):
            raise AssertionError(f"Phoenix /v1/projects respondió {status}")
        raw_chunks.append(raw)
        for proj in body.get("data", []):
            name = proj.get("name")
            if isinstance(name, str) and name:
                names.append(name)
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return names, "\n".join(raw_chunks)


def _fetch_project_spans(
    phoenix_url: str,
    headers: dict[str, str],
    project_name: str,
) -> tuple[list[dict[str, Any]], str]:
    spans: list[dict[str, Any]] = []
    raw_chunks: list[str] = []
    cursor: str | None = None
    encoded = urllib.parse.quote(project_name, safe="")
    while True:
        params = {"limit": "100"}
        if cursor:
            params["cursor"] = cursor
        url = f"{phoenix_url}/v1/projects/{encoded}/spans?{urllib.parse.urlencode(params)}"
        status, body, raw = _http_json(url, headers=headers)
        if status != 200 or not isinstance(body, dict):
            raise AssertionError(f"Phoenix /v1/projects/{project_name}/spans respondió {status}")
        raw_chunks.append(raw)
        spans.extend(body.get("data", []))
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return spans, "\n".join(raw_chunks)


def _forbidden_pairs(extra_secrets: dict[str, str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = [(f"texto:{t}", t) for t in FORBIDDEN_TEXTS]
    for name, value in extra_secrets.items():
        if value:
            pairs.append((f"secreto:{name}", value))
    return pairs


def _check_unauthenticated(phoenix_url: str) -> None:
    for path in ("/v1/projects", f"/v1/projects/{PROJECT_NAME}/spans"):
        status, _, _ = _http_json(f"{phoenix_url}{path}")
        if status != 401:
            raise AssertionError(
                f"Phoenix {path} sin credenciales respondió {status} (esperado 401)"
            )


def _check_spans_match_db(
    rows: list[dict[str, Any]],
    spans: list[dict[str, Any]],
    *,
    project: str = "",
    env_file: str = "",
) -> None:
    if not any(r["status"] != "success" for r in rows):
        raise AssertionError("CA3: falta al menos una petición fallida en llm_events")
    if not any(r["fallback_used"] for r in rows):
        raise AssertionError("CA3: falta al menos una petición con fallback en llm_events")
    if not any(r["call_type"] == "embedding" for r in rows):
        raise AssertionError("CA3: falta al menos un embedding en llm_events")

    rows_by_trace = {r["trace_id"]: r for r in rows}
    if len(rows_by_trace) != len(rows):
        raise AssertionError("CA3: request_id duplicados en llm_events")

    spans_by_trace: dict[str, dict[str, Any]] = {}
    for span in spans:
        ctx = span.get("context") or {}
        trace_id = str(ctx.get("trace_id") or "").lower()
        if not trace_id:
            raise AssertionError("CA3: span sin context.trace_id")
        if trace_id in spans_by_trace:
            raise AssertionError(f"CA3: trace_id duplicado en Phoenix: {trace_id}")
        spans_by_trace[trace_id] = span

    if set(rows_by_trace) != set(spans_by_trace):
        missing_ids = sorted(set(rows_by_trace) - set(spans_by_trace))
        extra_in_phoenix = len(set(spans_by_trace) - set(rows_by_trace))
        sample = [
            f"{rows_by_trace[tid]['call_type']}/{rows_by_trace[tid]['status']}"
            f"/{rows_by_trace[tid]['model_requested']}/fb={rows_by_trace[tid]['fallback_used']}"
            for tid in missing_ids[:10]
        ]
        lost_lines: list[str] = []
        if project and env_file:
            logs = _run_compose(
                project, env_file, "logs", "--no-color", "litellm", "litellm-block", check=False
            ).stdout
            for line in logs.splitlines():
                if "llmgate_traces_lost" in line or "llmgate_phoenix_disabled" in line:
                    lost_lines.append(line.strip())
        raise AssertionError(
            f"CA3: desajuste entre llm_events ({len(rows_by_trace)}) y Phoenix "
            f"({len(spans_by_trace)}): faltan={len(missing_ids)}, sobran={extra_in_phoenix}; "
            f"muestra={sample}; avisos={lost_lines}"
        )

    for trace_id, row in rows_by_trace.items():
        span = spans_by_trace[trace_id]
        if span.get("name") != "llm_request":
            raise AssertionError(f"CA3: nombre de span inesperado: {span.get('name')!r}")
        if span.get("parent_id") not in (None, ""):
            raise AssertionError(f"CA3: el span {trace_id} no es raíz")
        expected_code = "OK" if row["status"] == "success" else "ERROR"
        if span.get("status_code") != expected_code:
            raise AssertionError(
                f"CA3: status_code en {trace_id}: {span.get('status_code')!r} != {expected_code!r}"
            )
        if expected_code == "ERROR" and span.get("status_message") not in (None, ""):
            raise AssertionError(f"CA3: status_message no vacío en span fallido {trace_id}")
        if span.get("events"):
            raise AssertionError(f"CA3: span {trace_id} contiene events no permitidos")

        attrs = span.get("attributes") or {}
        if not isinstance(attrs, dict):
            raise AssertionError(f"CA3: attributes no es un objeto en {trace_id}")
        unknown = set(attrs) - ALLOWED_ATTRIBUTES
        if unknown:
            raise AssertionError(f"CA3: atributos fuera de lista blanca: {sorted(unknown)}")

        expected_kind = "EMBEDDING" if row["call_type"] == "embedding" else "LLM"
        # En la API REST de Phoenix 23.2.0, openinference.span.kind sale en span["span_kind"].
        actual_kind = span.get("span_kind")
        if actual_kind != expected_kind:
            raise AssertionError(
                f"CA3: span_kind inesperado en {trace_id}: {actual_kind!r} != {expected_kind!r}"
            )
        expected_model = row["model_served"] or row["model_requested"]
        if attrs.get("llm.model_name") != expected_model:
            raise AssertionError(
                f"CA3: llm.model_name en {trace_id}: "
                f"{attrs.get('llm.model_name')!r} != {expected_model!r}"
            )
        if attrs.get("llmgate.model_requested") != row["model_requested"]:
            raise AssertionError(f"CA3: model_requested distinto en {trace_id}")
        if attrs.get("llmgate.status") != row["status"]:
            raise AssertionError(f"CA3: status distinto en {trace_id}")
        if attrs.get("llmgate.fallback_used") is not row["fallback_used"]:
            raise AssertionError(f"CA3: fallback_used distinto en {trace_id}")

        _check_optional_eq(attrs, "llm.token_count.prompt", row["input_tokens"], trace_id)
        _check_optional_eq(attrs, "llm.token_count.completion", row["output_tokens"], trace_id)
        expected_total = (
            row["input_tokens"] + row["output_tokens"]
            if row["input_tokens"] is not None and row["output_tokens"] is not None
            else None
        )
        _check_optional_eq(attrs, "llm.token_count.total", expected_total, trace_id)
        _check_optional_eq(attrs, "llmgate.latency_ms", row["latency_ms"], trace_id)

        if row["cost_usd"] is None:
            if "llm.cost.total" in attrs:
                raise AssertionError(f"CA3: llm.cost.total presente siendo nulo en {trace_id}")
        else:
            if "llm.cost.total" not in attrs:
                raise AssertionError(f"CA3: falta llm.cost.total en {trace_id}")
            diff = abs(float(attrs["llm.cost.total"]) - float(row["cost_usd"]))
            if diff > COST_TOLERANCE:
                raise AssertionError(f"CA3: llm.cost.total difiere en {diff} para {trace_id}")


def _check_optional_eq(
    attrs: dict[str, Any],
    key: str,
    expected: int | None,
    trace_id: str,
) -> None:
    if expected is None:
        if key in attrs:
            raise AssertionError(f"CA3: {key} presente siendo nulo en {trace_id}")
    elif attrs.get(key) != expected:
        raise AssertionError(f"CA3: {key} en {trace_id}: {attrs.get(key)!r} != {expected!r}")


def _check_api_no_leaks(raw_api_text: str, pairs: list[tuple[str, str]]) -> None:
    for label, text in pairs:
        if text and text in raw_api_text:
            raise AssertionError(f"CA3: fuga en la respuesta de la API de Phoenix ({label})")


def _check_phoenix_data_no_leaks(
    project: str,
    env_file: str,
    pairs: list[tuple[str, str]],
) -> int:
    payload = json.dumps({"control": CONTROL_TEXT, "forbidden": pairs})
    proc = _run_compose(
        project,
        env_file,
        "exec",
        "-T",
        "phoenix",
        "python3",
        "-c",
        SCAN_DATA_SCRIPT,
        input_text=payload,
        timeout=60.0,
    )
    result = json.loads(proc.stdout.strip())
    if not result.get("control_found"):
        raise AssertionError(
            f"CA3: el texto de control {CONTROL_TEXT!r} no apareció en /data "
            f"(escaneados={result.get('scanned')})"
        )
    hits = result.get("hits") or []
    if hits:
        raise AssertionError(f"CA3: fuga en ficheros de datos de Phoenix: {', '.join(hits)}")
    return int(result.get("scanned", 0))


def _phoenix_memory_usage(project: str, env_file: str) -> str:
    cid = _run_compose(project, env_file, "ps", "-q", "phoenix").stdout.strip()
    if not cid:
        return "desconocida"
    proc = subprocess.run(  # noqa: S603
        ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", cid],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=15.0,
    )
    return proc.stdout.strip() or "desconocida"


def _check_phoenix_stopped_ca4(
    project: str,
    env_file: str,
    litellm_url: str,
    master_key: str,
    phoenix_secrets: list[str],
) -> None:
    _run_compose(project, env_file, "stop", "phoenix", timeout=30.0)

    master_headers = {"Authorization": f"Bearer {master_key}"}
    status, key_body, _ = _http_json(
        f"{litellm_url}/key/generate",
        method="POST",
        payload={
            "key_alias": EXPERIMENT_ALIAS,
            "models": ["mock-primary", "mock-secondary"],
            "max_budget": 1.0,
        },
        headers=master_headers,
    )
    if status != 200 or not isinstance(key_body, dict) or not key_body.get("key"):
        raise AssertionError(f"CA4: /key/generate respondió {status}")
    exp_key = str(key_body["key"])
    exp_headers = {"Authorization": f"Bearer {exp_key}"}

    max_latency = 0.0
    try:
        for idx in range(CA4_REQUEST_COUNT):
            t0 = time.monotonic()
            req_status, _, _ = _http_json(
                f"{litellm_url}/v1/chat/completions",
                method="POST",
                payload={
                    "model": "mock-primary",
                    "messages": [{"role": "user", "content": f"CA4 phoenix caido #{idx}"}],
                    "max_tokens": 16,
                },
                headers=exp_headers,
            )
            elapsed = time.monotonic() - t0
            max_latency = max(max_latency, elapsed)
            if req_status != 200:
                raise AssertionError(f"CA4: petición #{idx} devolvió {req_status} (esperado 200)")
            if elapsed >= CA4_MAX_LATENCY_S:
                raise AssertionError(
                    f"CA4: petición #{idx} tardó {elapsed:.3f}s (>= {CA4_MAX_LATENCY_S}s)"
                )

        deadline = time.monotonic() + WAIT_TIMEOUT_S
        count_sql = (
            "SELECT count(*) FROM llm_events "
            "WHERE project = 'finrag' AND provenance = 'experiment';"
        )
        row_count = 0
        while time.monotonic() < deadline:
            raw = _psql(project, env_file, count_sql).strip()
            row_count = int(raw) if raw.isdigit() else 0
            if row_count == CA4_REQUEST_COUNT:
                break
            time.sleep(POLL_INTERVAL_S)
        if row_count != CA4_REQUEST_COUNT:
            raise AssertionError(
                f"CA4: se esperaban {CA4_REQUEST_COUNT} filas en llm_events, hay {row_count}"
            )
    finally:
        with contextlib.suppress(Exception):
            _http_json(
                f"{litellm_url}/key/delete",
                method="POST",
                payload={"key_aliases": [EXPERIMENT_ALIAS]},
                headers=master_headers,
            )

    logs = _run_compose(project, env_file, "logs", "--no-color", "litellm").stdout
    for secret in [exp_key, *phoenix_secrets]:
        if secret and secret in logs:
            raise AssertionError("CA4: secreto filtrado en logs de litellm")
    for bad_token in ("Connection refused", "Name or service not known", "Max retries exceeded"):
        if bad_token in logs:
            raise AssertionError(
                f"CA4: texto de error de conexión en logs de litellm ({bad_token})"
            )

    print(
        f"SMOKE PHOENIX CA4 OK: {CA4_REQUEST_COUNT}/5 200, "
        f"latencia max {max_latency:.3f}s, {CA4_REQUEST_COUNT} filas"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica trazas en Phoenix local (T6)")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--phoenix-url", required=True)
    parser.add_argument("--litellm-url", required=True)
    args = parser.parse_args()

    admin_secret = os.environ.get("PHOENIX_ADMIN_SECRET", "")
    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not admin_secret or not master_key:
        print("SMOKE FAIL: faltan PHOENIX_ADMIN_SECRET o LITELLM_MASTER_KEY", file=sys.stderr)
        return 1

    phoenix_url = args.phoenix_url.rstrip("/")
    litellm_url = args.litellm_url.rstrip("/")
    headers = {"Authorization": f"Bearer {admin_secret}"}

    extra_secrets = {name: os.environ.get(name, "") for name in SECRET_ENV_NAMES}
    pairs = _forbidden_pairs(extra_secrets)

    _check_unauthenticated(phoenix_url)

    deadline = time.monotonic() + WAIT_TIMEOUT_S
    rows: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    raw_api_parts: list[str] = []
    while time.monotonic() < deadline:
        rows = _fetch_db_rows(args.project, args.env_file)
        project_names, proj_raw = _fetch_all_projects(phoenix_url, headers)
        raw_api_parts = [proj_raw]
        spans = []
        other_spans = 0
        for name in project_names:
            proj_spans, spans_raw = _fetch_project_spans(phoenix_url, headers, name)
            raw_api_parts.append(spans_raw)
            if name == PROJECT_NAME:
                spans = proj_spans
            else:
                other_spans += len(proj_spans)
        if other_spans > 0:
            raise AssertionError(
                f"CA3: aparecieron {other_spans} spans fuera del proyecto {PROJECT_NAME!r}"
            )
        if rows and len(spans) == len(rows):
            break
        time.sleep(POLL_INTERVAL_S)

    _check_spans_match_db(rows, spans, project=args.project, env_file=args.env_file)
    _check_api_no_leaks("\n".join(raw_api_parts), pairs)
    scanned_files = _check_phoenix_data_no_leaks(args.project, args.env_file, pairs)
    mem_usage = _phoenix_memory_usage(args.project, args.env_file)

    print(
        f"SMOKE PHOENIX CA3 OK: {len(spans)} spans = {len(rows)} filas, "
        f"ficheros={scanned_files}, mem={mem_usage}"
    )

    _check_phoenix_stopped_ca4(
        args.project,
        args.env_file,
        litellm_url,
        master_key,
        [extra_secrets["PHOENIX_ADMIN_SECRET"], extra_secrets["PHOENIX_SECRET"]],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
