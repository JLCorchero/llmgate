"""Genera el contrato versionado: OpenAPI de la API, JSON Schema del export (Fase 3 · T7) y
tools del servidor MCP (Fase 4 · T1).

Uso: `python scripts/contract.py <directorio>`. `make contract` lo actualiza en `contracts/`.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llmgate.api.app import create_app
from llmgate.mcp.tools import TOOLS
from llmgate.readmodels.domain.views import PanelExport
from llmgate.readmodels.fakes import InMemoryReadStore


def _without_titles(node: Any) -> Any:
    """Quita los títulos automáticos de los campos; ensucian los tipos generados."""
    if isinstance(node, list):
        return [_without_titles(item) for item in node]
    if not isinstance(node, dict):
        return node
    keep_title = node.get("type") == "object" or "openapi" in node or "version" in node
    return {
        key: _without_titles(value) for key, value in node.items() if key != "title" or keep_title
    }


def render() -> dict[str, str]:
    """Contenido exacto de cada fichero del contrato."""
    app = create_app(InMemoryReadStore(), clock=lambda: datetime.now(UTC))
    documents = _without_titles(
        {
            "openapi.json": app.openapi(),
            "panel-export.schema.json": PanelExport.model_json_schema(mode="serialization"),
        }
    )
    # Las tools van tal cual las anuncia el servidor: el contrato es lo que ve el cliente.
    documents["mcp-tools.json"] = [
        tool.model_dump(by_alias=True, exclude_none=True, mode="json") for tool in TOOLS
    ]
    return {
        name: json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        for name, document in documents.items()
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("uso: contract.py <directorio>", file=sys.stderr)
        return 2
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (target / name).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
