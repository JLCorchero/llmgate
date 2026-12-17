"""Adaptador de validación JSON Schema Draft 2020-12 (T5)."""

from collections.abc import Iterable
from typing import Any

from jsonschema import Draft202012Validator


def _format_path(path: Iterable[str | int]) -> str:
    parts = ["$"]
    for segment in path:
        if isinstance(segment, int):
            parts.append(f"[{segment}]")
        else:
            parts.append(f".{segment}")
    return "".join(parts)


def jsonschema_validate(instance: Any, schema: dict[str, Any]) -> list[str]:
    """Devuelve solo las rutas de error JSON, nunca el valor de la instancia."""
    validator = Draft202012Validator(schema)
    return [_format_path(err.absolute_path) for err in validator.iter_errors(instance)]
