"""Tests de infraestructura del servicio `panel` (Fase 3 · T11)."""

from pathlib import Path

import yaml

# Cierre público (C2): el panel no usa cámara, micrófono, ubicación, pagos, USB ni captura.
PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), display-capture=()"
)
ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = ROOT / "docker-compose.yml"
DOCKERFILE_PATH = ROOT / "docker" / "panel" / "Dockerfile"
NGINX_CONF_PATH = ROOT / "docker" / "panel" / "nginx.conf"
DOCKERIGNORE_PATH = ROOT / ".dockerignore"

NODE_IMAGE = (
    "node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400"
)
NGINX_IMAGE = (
    "nginxinc/nginx-unprivileged:stable-alpine"
    "@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03"
)


def _load_compose() -> dict[str, object]:
    return yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))


def test_panel_service_compose_constraints() -> None:
    compose = _load_compose()
    services = compose["services"]
    assert isinstance(services, dict)
    assert "panel" in services, "Falta el servicio `panel` en docker-compose.yml"

    panel = services["panel"]
    assert "profiles" not in panel
    assert not panel.get("volumes")
    assert not panel.get("environment")
    assert "env_file" not in panel
    assert panel.get("depends_on") == {"api": {"condition": "service_healthy"}}
    assert panel.get("ports") == ["127.0.0.1:${PANEL_PORT:-8088}:8080"]
    assert panel.get("build") == {"context": ".", "dockerfile": "docker/panel/Dockerfile"}
    assert "healthcheck" in panel


def test_panel_dockerfile_pins_images_and_uses_safe_install() -> None:
    text = DOCKERFILE_PATH.read_text(encoding="utf-8")
    assert f"FROM {NODE_IMAGE} AS build" in text
    assert f"FROM {NGINX_IMAGE}" in text
    assert "npm ci --ignore-scripts" in text


def test_panel_nginx_headers_and_get_only_proxy() -> None:
    text = NGINX_CONF_PATH.read_text(encoding="utf-8")
    assert "server_tokens off;" in text
    assert "access_log off;" in text
    assert "error_log /dev/stderr crit;" in text
    assert "default-src 'self'" in text
    assert "frame-ancestors 'none'" in text
    assert "unsafe-inline" not in text
    assert "X-Content-Type-Options" in text
    assert 'add_header X-Frame-Options "DENY" always;' in text
    assert f'add_header Permissions-Policy "{PERMISSIONS_POLICY}" always;' in text
    assert "nosniff" in text
    assert "Referrer-Policy" in text
    assert "no-referrer" in text
    assert "proxy_pass http://api:8000;" in text
    assert "if ($request_method != GET)" in text


def test_dockerignore_excludes_secrets_and_node_modules() -> None:
    lines = {
        line.strip().rstrip("/")
        for line in DOCKERIGNORE_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (".env", ".keys", "node_modules", "web/node_modules"):
        assert required in lines, f"Falta {required} en .dockerignore"


def test_vercel_headers_match_the_local_panel() -> None:
    # La demo pública debe llevar la misma política que el panel local.
    import json
    import re

    nginx = NGINX_CONF_PATH.read_text(encoding="utf-8")
    csp = re.search(r'Content-Security-Policy "([^"]+)"', nginx)
    assert csp is not None
    config = json.loads((ROOT / "deploy" / "vercel.json").read_text(encoding="utf-8"))
    (rule,) = config["headers"]
    headers = {item["key"]: item["value"] for item in rule["headers"]}
    assert rule["source"] == "/(.*)"
    assert headers["Content-Security-Policy"] == csp.group(1)
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert re.search(r'add_header X-Frame-Options "DENY"', nginx)
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Permissions-Policy"] == PERMISSIONS_POLICY
    assert "rewrites" not in config and "redirects" not in config
