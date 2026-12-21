"""Servidor MCP de bajo nivel con entradas y errores cerrados (Fase 4 · T2, ADR-005)."""

import json
import sys
import time
from collections.abc import Callable

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from pydantic import BaseModel, ValidationError

from llmgate.mcp.tools import INSTRUCTIONS, TOOL_SPECS, TOOLS, ToolInput
from llmgate.readmodels.application import mcp_summaries as summaries
from llmgate.readmodels.domain.views import PanelExport
from llmgate.readmodels.ports import ReadStoreUnavailable

ERROR_CODES = ("invalid_parameter", "unavailable", "internal")


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _error(code: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=code)],
        isError=True,
    )


def _dispatch(name: str, export: PanelExport, parsed: ToolInput) -> BaseModel:
    if name == "spend_and_budgets":
        return summaries.spend_and_budgets(export, project=parsed.project)
    if name == "recent_eval_runs":
        return summaries.recent_eval_runs(export, kind=parsed.kind, limit=parsed.limit)
    if name == "failed_eval_runs":
        return summaries.failed_eval_runs(export, kind=parsed.kind, limit=parsed.limit)
    return summaries.pii_summary(export, project=parsed.project)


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
        start = time.monotonic()
        log_name = params.name if params.name in TOOL_SPECS else "unknown"
        result_code = "internal"
        try:
            spec = TOOL_SPECS.get(params.name)
            if spec is None:
                result_code = "invalid_parameter"
                return _error(result_code)
            _, input_model, _ = spec
            try:
                parsed = input_model.model_validate(params.arguments or {})
            except ValidationError:
                result_code = "invalid_parameter"
                return _error(result_code)

            export = await anyio.to_thread.run_sync(load)
            payload = _dispatch(params.name, export, parsed).model_dump(mode="json")
            result_code = "ok"
            return types.CallToolResult(
                content=[
                    types.TextContent(
                        type="text",
                        text=json.dumps(payload, ensure_ascii=False),
                    )
                ],
                structuredContent=payload,
            )
        except ReadStoreUnavailable:
            result_code = "unavailable"
            return _error(result_code)
        except Exception:
            result_code = "internal"
            return _error(result_code)
        finally:
            ms = int((time.monotonic() - start) * 1000)
            log(f"tool={log_name} result={result_code} ms={ms}")

    return Server(
        "llmgate",
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
