"""Servidor MCP de bajo nivel con entradas y errores cerrados (Fase 4, ADR-005). Stub de T1."""

import sys
from collections.abc import Callable

from mcp import types
from mcp.server.lowlevel import Server

from llmgate.mcp.tools import INSTRUCTIONS, TOOLS
from llmgate.readmodels.domain.views import PanelExport

ERROR_CODES = ("invalid_parameter", "unavailable", "internal")


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def build_server(
    load: Callable[[], PanelExport], *, log: Callable[[str], None] = _stderr
) -> Server:
    """Servidor con las 4 tools.

    `load` devuelve las secciones (PostgreSQL o export) y `log` recibe una línea por llamada:
    `tool=<nombre|unknown> result=<ok|código> ms=<entero>`, sin argumentos ni resultados.
    """

    async def list_tools(ctx: object, params: object) -> types.ListToolsResult:
        return types.ListToolsResult(tools=TOOLS)

    async def call_tool(ctx: object, params: types.CallToolRequestParams) -> types.CallToolResult:
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="stub")], isError=True
        )

    return Server(
        "llmgate",
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
