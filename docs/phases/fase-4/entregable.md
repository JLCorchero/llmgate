# Fase 4 · Entregable: servidor MCP de solo lectura

- **Rama:** `fase-4-mcp`, local y sin subir. **Fecha:** 2026-12-21.
- **Estado:**
  - T0–T3 hechos;
  - `make check` en verde y `make smoke` en verde (346 s, 0 contenedores) tras el último commit de código (`656af6e`);
  - ADR-005 aceptado por el usuario.
  - Pendientes: la auditoría de cierre, las notas privadas del proyecto y el PR a `main`, que se fusiona con visto bueno.
- **Gasto:** 0 €. Sin llamadas a modelos.

## Qué se entrega
| Ticket | Pieza | Ficheros principales |
|---|---|---|
| T0 | SDK `mcp==2.3.0` (el de la imagen del proxy), `cryptography<49` para macOS Intel y ADR-005 | `pyproject.toml`, `uv.lock`, `docs/adr/ADR-005-servidor-mcp.md` |
| T1 | Contrato: vistas aditivas, `contracts/mcp-tools.json` y tests en rojo | `readmodels/domain/views.py`, `src/llmgate/mcp/tools.py`, `scripts/contract.py`, `tests/mcp/`, `tests/readmodels/test_mcp_summaries.py` |
| T2 | Resúmenes, servidor `stdio` de bajo nivel, fuentes PostgreSQL y export, arranque | `readmodels/application/mcp_summaries.py`, `src/llmgate/mcp/` |
| T3 | Servicio `mcp` en Compose, smoke por `stdio` y guía | `docker-compose.yml`, `scripts/smoke_mcp.py`, `scripts/smoke.sh`, `docs/guia-mcp.md`, `tests/infra/test_mcp_compose.py` |

## Las 4 tools
- **`spend_and_budgets(project?)`:** coste conocido y desconocido por origen, y presupuestos con su estado.
- **`recent_eval_runs(kind?, limit)`:** últimas ejecuciones; `limit` de 1 a 20, 5 por defecto.
- **`failed_eval_runs(kind?, limit)`:** regresiones = solo veredicto `FAIL`.
- **`pii_summary(project?)`:** eventos y entidades por origen y acción.

## Qué comprueba el smoke
- Las 4 tools coinciden con la API (`?limit=100`), con datos reales, simulados y `unassigned`.
- Una contraseña incorrecta da `unavailable` en las 4 tools y no se imprime.
- Con PostgreSQL parado y la sesión abierta: `unavailable` en 0,03 s; la misma sesión se recupera en 1,7 s.
- `stderr` solo lleva `tool=… result=… ms=…` (más 4 líneas de Compose), sin centinelas, contraseñas, IP, trazas ni PII.

## Decisiones
- Servidor de bajo nivel en lugar de `MCPServer`: entrada cerrada sin parches y sin trazas en `stderr`.
- Los resúmenes se calculan sobre las secciones del panel, así que PostgreSQL y el export dan las mismas cifras por construcción.

## Hallazgos y límites
- **Smoke intermitente en el paso 11** (anterior a esta fase): una ejecución no encontró el evento de auditoría en los logs de `litellm`; la siguiente, sin cambios, pasó. Hipótesis sin comprobar: el driver de logs `local` de Docker rota y el evento queda fuera.
- Con `--export`, las ventanas móviles de presupuesto reflejan la fecha del export.
- El `run_number` de los experimentos se deriva del segundo UTC.
