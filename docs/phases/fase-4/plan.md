# Fase 4 · Servidor MCP de solo lectura: plan (v1)

- **Estado:** borrador del Orquestador (2026-12-21), pendiente de la pre-revisión con Neon `high` y del visto bueno del usuario.
- **Fuentes:**
  - SPEC §P4;
  - ADR-001, que fija el SDK oficial `mcp` y las tools de solo lectura;
  - ADR-003, con `mcp/` como adaptador de entrada;
  - las preguntas de desafío de `docs/phases/fase-3/auditoria-bloque-b.md`.
- **Reparto:** un solo bloque en la rama `fase-4-mcp`, con auditoría, fusión y parada con visto bueno. Coste: 0 €, sin modelos de pago.

## Objetivo
Un servidor MCP local que da a un asistente cuatro consultas tipadas sobre los mismos datos que la API y el panel. Reutiliza los casos de uso de `readmodels/` y su lista blanca, y no puede escribir, ejecutar consultas libres ni llamar a modelos.

## Decisiones propuestas (se confirman en ADR-005, T0)
1. **Transporte `stdio` únicamente.**
   - Sin HTTP ni puertos nuevos: no hay superficie de red ni proxy público (invariante 7).
   - El cliente lo arranca con `docker compose run --rm -i mcp`. PostgreSQL sigue sin publicarse en el host.
2. **Dos fuentes, como la API y el export:**
   - **PostgreSQL**, con el rol `llmgate_reader` y su instantánea `REPEATABLE READ` de solo lectura;
   - **un fichero de export ya generado** (`--export dist/panel-export.json`), validado contra el contrato al cargar, para usarlo sin base de datos.
3. **Versión y dependencia:**
   - SDK `mcp` fijado a versión exacta (hoy 2.4.0, donde `FastMCP` pasa a llamarse `MCPServer`);
   - cambio de `pyproject.toml` y `uv.lock` por el Orquestador;
   - T0 comprueba que no rompe las versiones fijadas de FastAPI, Starlette, anyio, pydantic ni `protobuf`/OpenTelemetry.
4. **Salidas con forma fija:** modelos pydantic con `extra="forbid"`, publicados como `outputSchema`, con anotaciones `readOnlyHint=true`, `idempotentHint=true` y `openWorldHint=false`.

## Las 4 tools (SPEC §P4)
| Tool | Entrada (cerrada) | Devuelve |
|---|---|---|
| `spend_and_budgets` | `project?` ∈ {finrag, campaignpilot, llmgate} | Coste conocido y desconocido por origen y presupuestos con su estado, de `readmodels/` |
| `recent_eval_runs` | `kind?` ∈ {eval_gate, experiment}, `limit` 1–20 (5 por defecto) | Últimas ejecuciones con veredicto, casos, modelos, commit y coste |
| `failed_eval_runs` | `limit` 1–20 | Ejecuciones con veredicto `FAIL` o `INCONCLUSIVE` del backend (las «regresiones detectadas»). Nunca se infieren comparando cifras |
| `pii_summary` | `project?` | Eventos y entidades por acción, **separados por origen**. Nunca valores, hashes ni texto |

- **Reglas comunes de las tools:**
  - Lo real y lo simulado nunca se suman: cada cifra lleva su `origin`, como en la API.
  - La agregación vive en `readmodels/application/` y no en el adaptador MCP. Responde a la pregunta 1 de la auditoría del Bloque B: los resúmenes por origen se definen una vez y los reutilizan el MCP y, si hace falta, el panel.
  - Los errores son cerrados (`unavailable`, `invalid_parameter`), sin el texto original ni la traza.
  - El log del servidor va a `stderr` y solo guarda el nombre de la tool, la categoría de error y la duración; nunca los argumentos ni los resultados. `stdout` es solo JSON-RPC.

## Tickets
### T0 · Comprobación y ADR-005 (Orquestador)
- CA1: `mcp` exacto instalado en un entorno desechable; la API real del SDK coincide con la del plan (`MCPServer`, `ToolAnnotations`, cliente en memoria).
- CA2: `uv lock` no mueve ninguna dependencia fijada de las fases anteriores. Si mueve alguna, la decisión pasa al usuario antes de seguir.
- CA3: ADR-005 recoge transporte, fuentes, anotaciones, logs y lo que queda fuera, con el visto bueno del usuario.

### T1 · Contrato MCP congelado (Orquestador, ruta protegida)
- CA1: las vistas de resumen por origen viven en `readmodels/domain/views.py`; las tablas existentes no cambian.
- CA2: `contracts/mcp-tools.json` guarda nombre, descripción, `inputSchema`, `outputSchema` y anotaciones de las 4 tools. `make check` falla si el servidor diverge.
- CA3: tests en rojo (Entrega 1) para:
  - las cuatro tools;
  - entradas fuera de rango;
  - `real` y `simulated` separados;
  - errores cerrados;
  - ausencia de campos sensibles;
  - logs sin argumentos;
  - un test de arquitectura que impida a `mcp/` importar adaptadores de escritura, `finops/` o `gate/`.

### T2 · Servidor y casos de uso (implementador)
- CA1: `src/llmgate/mcp/` como adaptador fino sobre `readmodels/`. Los tests en memoria pasan con `InMemoryReadStore` y con la fuente de export.
- CA2: la misma consulta da las mismas cifras por las dos fuentes.
- CA3: `make check` en verde, sin red ni Docker.

### T3 · Servicio, smoke y guía
- CA1: servicio `mcp` en Compose:
  - perfil `mcp`, imagen de `llmgate`;
  - solo `LLMGATE_READER_PASSWORD`;
  - sin puertos y con el usuario sin root.
- CA2: `make smoke` arranca el servidor por `stdio` contra el PostgreSQL del smoke y comprueba:
  - que las 4 tools devuelven lo mismo que la API;
  - que el rol es el lector;
  - que con PostgreSQL parado responde `unavailable` en menos de 5 s;
  - que `stderr` no contiene argumentos, IP ni valores.
- CA3: `docs/guia-mcp.md` explica cómo registrarlo en un cliente MCP local, sus límites y cómo quitarlo.

**Cierre:**
- `make check` y `make smoke`;
- auditoría con Neon `medium` en un worker nuevo;
- documentación y notas de Obsidian;
- PR con visto bueno;
- parada.

## Fuera de alcance (YAGNI)
- Transporte HTTP o SSE, autenticación OAuth, despliegue remoto y recursos o prompts MCP.
- Tools que escriban, creen claves, cambien presupuestos o lancen evaluaciones.
- Consultas libres o SQL, búsqueda de texto y acceso a `llm_events` fila a fila.
- Republicar la demo de Vercel. Es opcional y va aparte, con la auditoría de seguridad repetida sobre el cambio.

## Riesgos
- **Instrucciones dentro de los datos:** los nombres de modelo vienen de la configuración, pero acaban en la respuesta que lee un asistente. Las salidas no llevan texto libre de usuarios, y la guía y la descripción de cada tool dicen que los datos no son instrucciones.
- **Dependencias del SDK:** `mcp` arrastra `starlette`, `uvicorn` y OpenTelemetry. T0 decide antes de escribir código.
- **`run_number` de los experimentos:** se deriva del segundo UTC; colisionaría si hubiera dos experimentos en el mismo segundo. Se documenta en ADR-005 como límite aceptado (pregunta 2 de la auditoría B).

## Después de la Fase 4 (no forma parte de este plan)
El **cierre público** del proyecto, con visto bueno aparte, incluye:
- una nueva auditoría de seguridad del repositorio completo, con `gitleaks`;
- la limpieza prevista en `AGENTS.md`, que también cubre los mensajes de commit con jerga;
- archivar `AGENTS.md` y `MEMORY.md` en Obsidian.

También queda pendiente la política de no retención de datos de OpenRouter, antes de cualquier tráfico real.
