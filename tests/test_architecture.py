"""Test de arquitectura por AST: las capas del gate solo importan lo permitido (ADR-003)."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "src" / "llmgate" / "gate"

STDLIB_PURE = {
    "__future__", "abc", "collections", "dataclasses", "decimal", "enum", "fractions",
    "functools", "itertools", "math", "numbers", "operator", "re", "statistics",
    "string", "types", "typing",
}  # fmt: skip
DOMAIN_ROOTS = STDLIB_PURE | {"pydantic"}
DOMAIN_PREFIXES = ("llmgate.gate.domain",)
APPLICATION_ROOTS = DOMAIN_ROOTS
APPLICATION_PREFIXES = (*DOMAIN_PREFIXES, "llmgate.gate.ports")


def check_imports(
    source: str, allowed_roots: set[str], allowed_prefixes: tuple[str, ...]
) -> list[str]:
    """Devuelve una violación por cada import, `__import__` o uso de `importlib` no permitido.

    Recorre todo el AST (también imports dentro de funciones). Los imports relativos se
    resuelven contra `llmgate.gate.domain`, que es el paquete de cualquier módulo de la capa.
    """
    base = ["llmgate", "gate", "domain"]

    def allowed(module: str) -> bool:
        if module.split(".")[0] in allowed_roots:
            return True
        return any(module == p or module.startswith(p + ".") for p in allowed_prefixes)

    violations: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not allowed(alias.name):
                    violations.append(f"L{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = base[: len(base) - (node.level - 1)]
                module = ".".join(parts + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            if not allowed(module):
                violations.append(f"L{node.lineno}: from {module} import ...")
        elif isinstance(node, ast.Name) and node.id in {"__import__", "importlib"}:
            violations.append(f"L{node.lineno}: uso de {node.id}")
    return violations


def test_socket_import_is_violation() -> None:
    violations = check_imports("import socket\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_from_import_of_os_is_violation() -> None:
    violations = check_imports("from os import path\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_import_inside_function_is_violation() -> None:
    source = "def f():\n    import os\n    return os\n"
    violations = check_imports(source, DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_dunder_import_call_is_violation() -> None:
    violations = check_imports('x = __import__("subprocess")\n', DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) >= 1


def test_importlib_import_is_violation() -> None:
    violations = check_imports("import importlib\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_importlib_use_is_violation() -> None:
    source = "def f(name):\n    return importlib.import_module(name)\n"
    violations = check_imports(source, DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) >= 1


def test_from_urllib_import_is_violation() -> None:
    violations = check_imports("from urllib import request\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_third_party_http_client_is_violation() -> None:
    violations = check_imports("import httpx\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_local_pii_import_in_domain_is_violation() -> None:
    violations = check_imports("from llmgate.pii import engine\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_ports_import_in_domain_is_violation() -> None:
    violations = check_imports(
        "from llmgate.gate.ports import PiiScanner\n", DOMAIN_ROOTS, DOMAIN_PREFIXES
    )
    assert len(violations) == 1


def test_ports_import_is_allowed_in_application() -> None:
    source = "from llmgate.gate.ports import PiiScanner\n"
    assert check_imports(source, APPLICATION_ROOTS, APPLICATION_PREFIXES) == []


def test_valid_domain_module_has_no_violations() -> None:
    source = (
        "from __future__ import annotations\n"
        "import math\n"
        "from dataclasses import dataclass\n"
        "from typing import Protocol\n"
        "import pydantic\n"
        "from llmgate.gate.domain.verdict import Verdict\n"
        "from .verdict import Verdict as Other\n"
    )
    assert check_imports(source, DOMAIN_ROOTS, DOMAIN_PREFIXES) == []


def test_valid_application_module_has_no_violations() -> None:
    source = (
        "from llmgate.gate.domain.verdict import Verdict\n"
        "from llmgate.gate.ports import PromptSource\n"
        "from collections import OrderedDict\n"
    )
    assert check_imports(source, APPLICATION_ROOTS, APPLICATION_PREFIXES) == []


def _python_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(directory.rglob("*.py"))


def test_real_domain_layer_has_no_violations() -> None:
    violations: list[str] = []
    for path in _python_files(GATE / "domain"):
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, DOMAIN_ROOTS, DOMAIN_PREFIXES)
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


def test_real_application_layer_has_no_violations() -> None:
    violations: list[str] = []
    for path in _python_files(GATE / "application"):
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, APPLICATION_ROOTS, APPLICATION_PREFIXES)
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []
