"""Test de arquitectura por AST: las capas del gate solo importan lo permitido (ADR-003)."""

import ast
import re
from pathlib import Path

import pytest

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

GATE_PACKAGE = ("llmgate", "gate", "domain")
FINOPS = ROOT / "src" / "llmgate" / "finops"
FINOPS_PACKAGE = ("llmgate", "finops", "domain")
# Dominio finops (T2): biblioteca estándar pura; `datetime` y `uuid` solo como tipos.
FINOPS_DOMAIN_ROOTS = STDLIB_PURE | {"datetime", "uuid"}
FINOPS_DOMAIN_PREFIXES = ("llmgate.finops.domain",)
# `threading` solo se admite en `finops/application` para la cola acotada (T3a.1).
FINOPS_APPLICATION_ROOTS = FINOPS_DOMAIN_ROOTS | {"threading"}
FINOPS_APPLICATION_PREFIXES = (*FINOPS_DOMAIN_PREFIXES, "llmgate.finops.ports")
# Relojes y generadores de identificadores aleatorios: fecha e id llegan como datos.
CLOCK_OR_RANDOM_NAMES = frozenset({"now", "utcnow", "today", "uuid1", "uuid4"})


def check_imports(
    source: str,
    allowed_roots: set[str],
    allowed_prefixes: tuple[str, ...],
    package: tuple[str, ...] = GATE_PACKAGE,
) -> list[str]:
    """Devuelve una violación por cada import, `__import__` o uso de `importlib` no permitido.

    Recorre todo el AST (también imports dentro de funciones). Los imports relativos se
    resuelven contra `package`, el paquete del módulo analizado.
    """

    def allowed(module: str) -> bool:
        if module.split(".")[0] in allowed_roots:
            return True
        return any(module == p or module.startswith(p + ".") for p in allowed_prefixes)

    def resolve(node: ast.ImportFrom) -> str:
        if not node.level:
            return node.module or ""
        depth = len(package) - (node.level - 1)
        if depth <= 0:  # sube por encima del paquete raíz: nunca es permitido
            return "." * node.level + (node.module or "")
        parts = list(package[:depth]) + ([node.module] if node.module else [])
        return ".".join(parts)

    violations: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not allowed(alias.name):
                    violations.append(f"L{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = resolve(node)
            if not allowed(module):
                violations.append(f"L{node.lineno}: from {module} import ...")
            for alias in node.names:
                if alias.name in CLOCK_OR_RANDOM_NAMES:
                    violations.append(f"L{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.Attribute) and node.attr in CLOCK_OR_RANDOM_NAMES:
            violations.append(f"L{node.lineno}: uso de .{node.attr}")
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


def _package_of(path: Path) -> tuple[str, ...]:
    """Paquete que contiene el fichero, para resolver sus imports relativos."""
    return path.relative_to(ROOT / "src").parent.parts


def _python_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(directory.rglob("*.py"))


def test_real_domain_layer_has_no_violations() -> None:
    violations: list[str] = []
    for path in _python_files(GATE / "domain"):
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, DOMAIN_ROOTS, DOMAIN_PREFIXES, _package_of(path))
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


def test_real_application_layer_has_no_violations() -> None:
    violations: list[str] = []
    for path in _python_files(GATE / "application"):
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, APPLICATION_ROOTS, APPLICATION_PREFIXES, _package_of(path))
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


def test_gate_domain_still_forbids_datetime() -> None:
    violations = check_imports("from datetime import datetime\n", DOMAIN_ROOTS, DOMAIN_PREFIXES)
    assert len(violations) == 1


def test_finops_domain_allows_datetime_and_uuid_as_types() -> None:
    source = (
        "from datetime import datetime\n"
        "from uuid import UUID\n"
        "STAMP: datetime | None = None\n"
        "def to_utc(value, zone):\n    return value.astimezone(zone)\n"
        "KEY: UUID | None = None\n"
    )
    violations = check_imports(
        source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, package=FINOPS_PACKAGE
    )
    assert violations == []


def test_finops_domain_forbids_pydantic_and_gate_imports() -> None:
    for source in ("import pydantic\n", "from llmgate.gate.domain.cost import CostConfig\n"):
        violations = check_imports(
            source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, package=FINOPS_PACKAGE
        )
        assert len(violations) == 1


def test_relative_import_inside_finops_domain_is_allowed() -> None:
    violations = check_imports(
        "from .event import LlmEvent\n",
        FINOPS_DOMAIN_ROOTS,
        FINOPS_DOMAIN_PREFIXES,
        package=FINOPS_PACKAGE,
    )
    assert violations == []


def test_relative_import_of_finops_adapters_from_domain_is_violation() -> None:
    violations = check_imports(
        "from ..adapters.tables import llm_events\n",
        FINOPS_DOMAIN_ROOTS,
        FINOPS_DOMAIN_PREFIXES,
        package=FINOPS_PACKAGE,
    )
    assert len(violations) == 1


@pytest.mark.parametrize(
    "source",
    [
        "from datetime import datetime\nNOW = datetime.now()\n",
        "from datetime import datetime\nNOW = datetime.utcnow()\n",
        "from datetime import datetime\nTODAY = datetime.today()\n",
        "from datetime import date\nTODAY = date.today()\n",
        "import uuid\nIDENT = uuid.uuid1()\n",
        "import uuid\nIDENT = uuid.uuid4()\n",
        "from uuid import uuid4\nIDENT = uuid4()\n",
        "from uuid import uuid1 as make_id\n",
        "from datetime import datetime as dt\nNOW = dt.now()\n",
        "import datetime\nNOW = datetime.datetime.now()\n",
        "from datetime import datetime\nCLOCK = datetime.now\n",
    ],
)
def test_finops_domain_forbids_clock_and_random_identifiers(source: str) -> None:
    violations = check_imports(
        source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, package=FINOPS_PACKAGE
    )
    assert len(violations) >= 1


def test_package_of_follows_each_file() -> None:
    assert _package_of(FINOPS / "domain" / "event.py") == FINOPS_PACKAGE
    assert _package_of(FINOPS / "domain" / "sub" / "x.py") == (*FINOPS_PACKAGE, "sub")
    assert _package_of(GATE / "domain" / "__init__.py") == GATE_PACKAGE


def test_relative_import_from_nested_package_uses_its_own_package() -> None:
    nested = (*FINOPS_PACKAGE, "sub")
    allowed = check_imports(
        "from ..event import LlmEvent\n", FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, nested
    )
    assert allowed == []
    escaped = check_imports(
        "from ...adapters import tables\n", FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, nested
    )
    assert escaped == ["L1: from llmgate.finops.adapters import ..."]


def test_threading_is_only_allowed_in_finops_application() -> None:
    source = "import threading\n"
    assert (
        check_imports(
            source,
            FINOPS_APPLICATION_ROOTS,
            FINOPS_APPLICATION_PREFIXES,
            package=("llmgate", "finops", "application"),
        )
        == []
    )
    assert (
        len(check_imports(source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, FINOPS_PACKAGE)) == 1
    )
    assert (
        len(
            check_imports(
                source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, ("llmgate", "finops")
            )
        )
        == 1
    )


def test_real_finops_layers_have_no_violations() -> None:
    violations: list[str] = []
    for layer, roots, prefixes in (
        ("domain", FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES),
        ("application", FINOPS_APPLICATION_ROOTS, FINOPS_APPLICATION_PREFIXES),
    ):
        for path in _python_files(FINOPS / layer):
            source = path.read_text(encoding="utf-8")
            found = check_imports(source, roots, prefixes, _package_of(path))
            violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    ports_path = FINOPS / "ports.py"
    if ports_path.is_file():
        source = ports_path.read_text(encoding="utf-8")
        found = check_imports(
            source, FINOPS_DOMAIN_ROOTS, FINOPS_DOMAIN_PREFIXES, _package_of(ports_path)
        )
        violations.extend(f"{ports_path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


# --- readmodels (Fase 3 · T7) -----------------------------------------------------------------

READMODELS = ROOT / "src" / "llmgate" / "readmodels"
READMODELS_DOMAIN_ROOTS = FINOPS_DOMAIN_ROOTS | {"pydantic"}
READMODELS_DOMAIN_PREFIXES = ("llmgate.readmodels.domain", "llmgate.finops.domain")
READMODELS_APPLICATION_PREFIXES = (
    *READMODELS_DOMAIN_PREFIXES,
    "llmgate.readmodels.ports",
    "llmgate.readmodels.application",
)


@pytest.mark.parametrize(
    ("layer", "prefixes"),
    [
        ("domain", READMODELS_DOMAIN_PREFIXES),
        ("application", READMODELS_APPLICATION_PREFIXES),
    ],
)
def test_readmodels_layers_only_import_what_is_allowed(
    layer: str, prefixes: tuple[str, ...]
) -> None:
    files = _python_files(READMODELS / layer)
    assert len(files) >= 2
    violations: list[str] = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, READMODELS_DOMAIN_ROOTS, prefixes, _package_of(path))
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


@pytest.mark.parametrize(
    "source",
    [
        "import fastapi\n",
        "import sqlalchemy\n",
        "from llmgate.api import schemas\n",
        "from llmgate.finops.adapters import tables\n",
        "from datetime import datetime\nx = datetime.now()\n",
    ],
)
def test_readmodels_reject_frameworks_clock_and_adapters(source: str) -> None:
    package = ("llmgate", "readmodels", "application")
    found = check_imports(source, READMODELS_DOMAIN_ROOTS, READMODELS_APPLICATION_PREFIXES, package)
    assert len(found) == 1


# --- experiment (Fase 3 · T8b) ----------------------------------------------------------------

EXPERIMENT = ROOT / "src" / "llmgate" / "experiment"
EXPERIMENT_DOMAIN_ROOTS = READMODELS_DOMAIN_ROOTS
EXPERIMENT_DOMAIN_PREFIXES = (
    "llmgate.experiment.domain",
    "llmgate.gate.domain",
    "llmgate.finops.domain",
    "llmgate.readmodels.domain",
)
EXPERIMENT_APPLICATION_PREFIXES = (
    *EXPERIMENT_DOMAIN_PREFIXES,
    "llmgate.experiment.ports",
    "llmgate.gate.ports",
    "llmgate.finops.application.create_project_key",
    "llmgate.finops.ports",
)


@pytest.mark.parametrize(
    ("layer", "prefixes"),
    [
        ("domain", EXPERIMENT_DOMAIN_PREFIXES),
        ("application", EXPERIMENT_APPLICATION_PREFIXES),
    ],
)
def test_experiment_layers_only_import_what_is_allowed(
    layer: str, prefixes: tuple[str, ...]
) -> None:
    files = _python_files(EXPERIMENT / layer)
    assert len(files) >= 1
    violations: list[str] = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        found = check_imports(source, EXPERIMENT_DOMAIN_ROOTS, prefixes, _package_of(path))
        violations.extend(f"{path.relative_to(ROOT)}: {item}" for item in found)
    assert violations == []


def test_experiment_ports_only_imports_what_is_allowed() -> None:
    ports_path = EXPERIMENT / "ports.py"
    assert ports_path.is_file()
    source = ports_path.read_text(encoding="utf-8")
    found = check_imports(
        source, EXPERIMENT_DOMAIN_ROOTS, EXPERIMENT_DOMAIN_PREFIXES, _package_of(ports_path)
    )
    assert found == []


@pytest.mark.parametrize(
    "source",
    [
        "import fastapi\n",
        "import sqlalchemy\n",
        "import httpx\n",
        "import yaml\n",
        "from llmgate.experiment import adapters\n",
        "from llmgate.experiment.adapters import event_reader\n",
        "from llmgate.finops.adapters import tables\n",
        "from datetime import datetime\nx = datetime.now()\n",
    ],
)
def test_experiment_reject_frameworks_clock_and_adapters(source: str) -> None:
    package = ("llmgate", "experiment", "application")
    found = check_imports(source, EXPERIMENT_DOMAIN_ROOTS, EXPERIMENT_APPLICATION_PREFIXES, package)
    assert len(found) == 1


# --- mcp (Fase 4 · T1, ADR-005; lista blanca tras la auditoría de cierre) -------------------

MCP = ROOT / "src" / "llmgate" / "mcp"
# Adaptador de entrada fino: solo el SDK, los casos de uso de `readmodels/` y el lector de BD.
MCP_ROOTS = STDLIB_PURE | {
    "argparse", "datetime", "json", "logging", "os", "pathlib", "sys", "time",
    "anyio", "pydantic", "sqlalchemy", "mcp",
}  # fmt: skip
MCP_PREFIXES = (
    "llmgate.mcp",
    "llmgate.readmodels.application",
    "llmgate.readmodels.domain",
    "llmgate.readmodels.ports",
    "llmgate.readmodels.adapters.postgres_read",
)
MCP_VETOED = ("mcp.server.mcpserver", "mcp.server.fastmcp")
WRITE_SQL = re.compile(r"\b(insert|update|delete|drop|alter|truncate|grant|create)\b\s", re.I)


def mcp_violations(
    source: str, package: tuple[str, ...] = ("llmgate", "mcp"), *, clock: bool = False
) -> list[str]:
    """Lista blanca de imports de `mcp/`, más el veto al `MCPServer` de alto nivel (ADR-005).

    `clock=True` solo para `__main__.py`, la raíz de composición que lee el reloj.
    """
    found = check_imports(source, MCP_ROOTS, MCP_PREFIXES, package)
    if clock:
        found = [item for item in found if not item.endswith("uso de .now")]
    for node in ast.walk(ast.parse(source)):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            modules = [node.module or ""]
        found += [
            f"L{node.lineno}: {m}"
            for m in modules
            if any(m == v or m.startswith(v + ".") for v in MCP_VETOED)
        ]
    return found


def test_mcp_package_is_a_thin_read_only_adapter() -> None:
    files = _python_files(MCP)
    assert len(files) >= 4
    violations: list[str] = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        found = mcp_violations(source, _package_of(path), clock=path.name == "__main__.py")
        violations += [f"{path.name}: {item}" for item in found]
        violations += [f"{path.name}: SQL" for _ in WRITE_SQL.finditer(source)]
    assert violations == []


@pytest.mark.parametrize(
    "source",
    [
        "from fastapi import FastAPI\n",
        "import llmgate.api.app\n",
        "from llmgate.finops.adapters import tables\n",
        "from mcp.server.mcpserver import MCPServer\n",
        "import socket\n",
        "from ..api import app\n",
        "import shutil\n",
        "import yaml\n",
        "import importlib\n",
        'x = __import__("socket")\n',
        "import subprocess\n",
        "from llmgate.readmodels.adapters import import_runs\n",
        "from datetime import datetime\nx = datetime.now()\n",
    ],
)
def test_mcp_rule_rejects_anything_outside_the_allow_list(source: str) -> None:
    assert len(mcp_violations(source)) >= 1


def test_mcp_rule_allows_the_sdk_readmodels_and_relative_imports() -> None:
    source = (
        "from mcp import types\nfrom mcp.server.lowlevel import Server\n"
        "from llmgate.readmodels.application import mcp_summaries\n"
        "from llmgate.readmodels.adapters.postgres_read import PostgresReadStore\n"
        "from .tools import TOOLS\nimport anyio\nfrom sqlalchemy.pool import NullPool\n"
    )
    assert mcp_violations(source) == []


def test_mcp_composition_root_may_read_the_clock() -> None:
    source = "from datetime import UTC, datetime\nx = datetime.now(UTC)\n"
    assert mcp_violations(source, clock=True) == []
