"""Gestión de claves virtuales efímeras de LiteLLM para el Eval Gate y el smoke (solo stdlib)."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

MAX_ALLOWED_BUDGET_USD = 0.10


def _sanitize_error(text: str, *secrets: str) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


def _post_json(
    url: str,
    payload: dict[str, Any],
    master_key: str,
) -> dict[str, Any]:
    if not url.startswith(("http://", "https://")):
        raise ValueError("La URL del proxy debe usar http:// o https://")
    req = urllib.request.Request(  # noqa: S310 - esquema validado arriba
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {master_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8")
        data = json.loads(raw) if raw else {}
        if not isinstance(data, dict):
            raise ValueError("Respuesta JSON inesperada del proxy")
        return data


def _write_key_0600(path: Path, key: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, key.encode("utf-8"))
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


def _cmd_generate(args: argparse.Namespace) -> int:
    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("Error: falta LITELLM_MASTER_KEY en el entorno", file=sys.stderr)
        return 1

    budget = float(args.max_budget)
    if not math.isfinite(budget) or budget <= 0 or budget > MAX_ALLOWED_BUDGET_USD:
        print(
            f"Error: max-budget debe estar en (0, {MAX_ALLOWED_BUDGET_USD:.2f}]",
            file=sys.stderr,
        )
        return 1

    base_url = args.proxy_url.rstrip("/")
    payload = {
        "models": list(args.models),
        "max_budget": budget,
        "duration": args.duration,
    }
    try:
        data = _post_json(f"{base_url}/key/generate", payload, master_key)
    except urllib.error.HTTPError as exc:
        print(
            f"Error HTTP al generar clave virtual: status={exc.code}",
            file=sys.stderr,
        )
        return 1
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(
            f"Error al generar clave virtual: {_sanitize_error(str(exc), master_key)}",
            file=sys.stderr,
        )
        return 1

    virtual_key = data.get("key")
    if not isinstance(virtual_key, str) or not virtual_key:
        print("Error: la respuesta de /key/generate no contiene 'key'", file=sys.stderr)
        return 1

    _write_key_0600(args.out, virtual_key)
    return 0


def _cmd_delete(args: argparse.Namespace) -> int:
    key_file: Path = args.key_file
    if not key_file.exists():
        return 0

    master_key = os.environ.get("LITELLM_MASTER_KEY", "").strip()
    if not master_key:
        print("Error: falta LITELLM_MASTER_KEY en el entorno", file=sys.stderr)
        return 1

    virtual_key = key_file.read_text(encoding="utf-8").strip()
    if not virtual_key:
        key_file.unlink(missing_ok=True)
        return 0

    base_url = args.proxy_url.rstrip("/")
    try:
        _post_json(f"{base_url}/key/delete", {"keys": [virtual_key]}, master_key)
    except urllib.error.HTTPError as exc:
        print(
            f"Error HTTP al borrar clave virtual: status={exc.code}",
            file=sys.stderr,
        )
        return 1
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(
            f"Error al borrar clave virtual: {_sanitize_error(str(exc), master_key, virtual_key)}",
            file=sys.stderr,
        )
        return 1

    key_file.unlink(missing_ok=True)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Genera o borra claves virtuales efímeras en LiteLLM Proxy."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Genera una clave virtual acotada.")
    gen.add_argument("--proxy-url", required=True)
    gen.add_argument("--models", nargs="+", required=True)
    gen.add_argument("--max-budget", type=float, required=True)
    gen.add_argument("--duration", default="15m")
    gen.add_argument("--out", type=Path, required=True)

    delete = sub.add_parser("delete", help="Borra la clave virtual indicada y su fichero.")
    delete.add_argument("--proxy-url", required=True)
    delete.add_argument("--key-file", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "generate":
        return _cmd_generate(args)
    if args.command == "delete":
        return _cmd_delete(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
