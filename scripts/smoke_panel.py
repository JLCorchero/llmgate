"""Smoke del servicio `panel` contra `llmgate-smoke` (Fase 3 · T11).

Verifica cabeceras de seguridad, proxy solo GET, paridad con la API directa y ausencia de URLs
externas invocables o secretos en HTML/JS. Nunca imprime contraseñas ni claves.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

import httpx

_ASSET_RE = re.compile(r"""(?:src|href)=["'](/assets/[^"']+)["']""")
_EXTERNAL_URL_RE = re.compile(r"""https?://[^\s"'`<>)]+""")
_SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{20,}|sk-or-v1-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|"
    r"AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,})"
)
_SAFE_URL_PREFIXES = (
    "http://www.w3.org/",
    "https://www.w3.org/",
    "https://react.dev/",
    "https://reactjs.org/",
)
_ENV_SECRET_NAMES = (
    "LITELLM_MASTER_KEY",
    "LITELLM_SALT_KEY",
    "POSTGRES_PASSWORD",
    "PII_HASH_SALT",
    "LLMGATE_WRITER_PASSWORD",
    "LLMGATE_READER_PASSWORD",
    "PHOENIX_SECRET",
    "PHOENIX_ADMIN_SECRET",
)


PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), display-capture=()"
)


def _check_security_headers(resp: httpx.Response, label: str) -> None:
    headers = {k.lower(): v for k, v in resp.headers.items()}
    csp = headers.get("content-security-policy", "")
    if "default-src 'self'" not in csp or "frame-ancestors 'none'" not in csp:
        raise AssertionError(f"{label}: falta o es incorrecta la cabecera CSP")
    if "unsafe-inline" in csp:
        raise AssertionError(f"{label}: CSP contiene unsafe-inline")
    if headers.get("x-content-type-options", "").lower() != "nosniff":
        raise AssertionError(f"{label}: falta X-Content-Type-Options: nosniff")
    if headers.get("x-frame-options", "").upper() != "DENY":
        raise AssertionError(f"{label}: falta X-Frame-Options: DENY")
    if headers.get("referrer-policy", "").lower() != "no-referrer":
        raise AssertionError(f"{label}: falta Referrer-Policy: no-referrer")
    if headers.get("permissions-policy", "") != PERMISSIONS_POLICY:
        raise AssertionError(f"{label}: falta o es incorrecta la cabecera Permissions-Policy")
    server = headers.get("server", "")
    if re.search(r"nginx/\d", server, re.IGNORECASE):
        raise AssertionError(f"{label}: la cabecera Server expone la versión de nginx")


def _check_bundle_clean(content: str, label: str) -> None:
    urls = _EXTERNAL_URL_RE.findall(content)
    unexpected = [url for url in urls if not url.startswith(_SAFE_URL_PREFIXES)]
    if unexpected:
        raise AssertionError(f"{label}: contiene URL externa no permitida ({unexpected[0]})")
    if _SECRET_RE.search(content):
        raise AssertionError(f"{label}: contiene un posible secreto")
    for env_name in _ENV_SECRET_NAMES:
        value = os.environ.get(env_name, "")
        if value and value in content:
            raise AssertionError(f"{label}: contiene el valor de {env_name}")


def run_panel_smoke(panel_url: str, api_url: str) -> None:
    with (
        httpx.Client(base_url=panel_url, timeout=10.0, follow_redirects=False) as panel,
        httpx.Client(base_url=api_url, timeout=10.0, follow_redirects=False) as api,
    ):
        index = panel.get("/")
        if index.status_code != 200:
            raise AssertionError(f"GET / devolvió {index.status_code}")
        _check_security_headers(index, "GET /")
        _check_bundle_clean(index.text, "index.html")

        assets = sorted(set(_ASSET_RE.findall(index.text)))
        if not assets:
            raise AssertionError("index.html no referencia recursos en /assets/")

        for asset_path in assets:
            asset = panel.get(asset_path)
            if asset.status_code != 200:
                raise AssertionError(f"GET {asset_path} devolvió {asset.status_code}")
            _check_security_headers(asset, f"GET {asset_path}")
            if asset_path.endswith(".js"):
                _check_bundle_clean(asset.text, asset_path)

        missing = panel.get("/no-existe.json")
        if missing.status_code != 404:
            raise AssertionError(f"Una ruta inexistente devolvió {missing.status_code}, no 404")

        via_panel = panel.get("/api/v1/costs?limit=100")
        direct = api.get("/api/v1/costs?limit=100")
        if via_panel.status_code != 200:
            raise AssertionError(f"GET /api/v1/costs vía panel devolvió {via_panel.status_code}")
        if direct.status_code != 200:
            raise AssertionError(f"GET /api/v1/costs directo devolvió {direct.status_code}")
        _check_security_headers(via_panel, "GET /api/v1/costs")
        if via_panel.json() != direct.json():
            raise AssertionError("/api/v1/costs a través del panel difiere de la API directa")

        post_resp = panel.post("/api/v1/costs")
        if post_resp.status_code not in (403, 405):
            raise AssertionError(
                f"POST /api/v1/costs devolvió {post_resp.status_code} (esperado 403 o 405)"
            )

    print("SMOKE PANEL OK")


def _compose(project: str, env_file: str, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["docker", "compose", "-p", project, "--env-file", env_file, *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    ).stdout


def check_api_down(panel_url: str, project: str, env_file: str) -> None:
    """Con la API parada, el panel responde 502 o 504 y su log no guarda la IP del cliente."""
    try:
        _compose(project, env_file, "stop", "api")
        status = httpx.get(f"{panel_url}/api/v1/costs", timeout=15.0).status_code
        if status not in (502, 504):
            raise AssertionError(f"Con la API parada, el panel devolvió {status}")
    finally:
        _compose(project, env_file, "start", "api")
        _compose(project, env_file, "up", "-d", "--no-deps", "--wait", "api")
    logs = _compose(project, env_file, "logs", "--no-color", "panel")
    if re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", logs):
        raise AssertionError("Los logs del panel contienen una dirección IP")
    print("SMOKE PANEL LOGS OK")


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke del panel estático + proxy (T11).")
    parser.add_argument("--panel-url", required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    args = parser.parse_args()
    try:
        run_panel_smoke(args.panel_url, args.api_url)
        check_api_down(args.panel_url, args.project, args.env_file)
    except AssertionError as exc:
        print(f"SMOKE PANEL FAIL: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
