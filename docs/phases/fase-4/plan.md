# Fase 4 · Servidor MCP de solo lectura: plan (v2)

- **Estado:** **v2 aprobada por el usuario el 2026-12-21** (`mcp==2.3.0`, «regresión» = solo `FAIL`, fuente `--export` con su límite documentado), con la pre-revisión independiente `high` incorporada (`prerevision.md`: 2 P0, 5 P1 y 3 P2).
- **Fuentes:** SPEC §P4, ADR-001 (SDK oficial `mcp`, tools de solo lectura), ADR-003 (`mcp/` como adaptador de entrada) y las preguntas de desafío de `docs/phases/fase-3/auditoria-bloque-b.md`.
- **Reparto:** un solo bloque en la rama `fase-4-mcp`, con auditoría, fusión y parada con visto bueno. Coste: 0 €, sin modelos de pago.

## Cambios de la v2 (por hallazgo)
- **P0.1:**
  - `mcp` se fija a **2.3.0**, la versión que ya trae la imagen fijada de LiteLLM v1.114.0 (comprobado). Así los tests locales y el contenedor usan la misma versión sin tocar `docker/requirements-pii.txt`.
  - Se añade `constraint-dependencies = ["cryptography<49"]` en `[tool.uv]`, porque la 49 y siguientes no tienen wheels para macOS Intel. Probado: la 2.3.0 con `cryptography` 48.0.1 funciona con la misma API.
- **P0.2:** el adaptador cierra la entrada (`additionalProperties: false`) y convierte todo error en una categoría cerrada. Silencia los loggers del SDK y emite una sola línea propia en `stderr`. Se añaden tests en rojo para cada caso (T1).
- **P1.1:**
  - «Regresiones» pasa a significar solo veredicto `FAIL` (ver la decisión 5);
  - la tabla se completa con límites, valores por defecto y enums;
  - `project` admite `unassigned`.
- **P1.2:** sin tocar las vistas congeladas. Los resúmenes se calculan sobre las secciones ya proyectadas, de modo que PostgreSQL y el export dan lo mismo por construcción. Solo se añaden DTO nuevos, y el test de arquitectura es de lista blanca.
- **P1.3:**
  - el cliente lo arranca con `docker compose run --rm -i -T --no-deps mcp`;
  - el servicio no tiene `depends_on`;
  - usa `NullPool`, para no retener conexiones del rol lector, limitado a 5;
  - el smoke mantiene la sesión abierta durante la caída y limpia el perfil `mcp`.
- **P1.4:** el contrato congela el `outputSchema` en modo serialización (importes como texto decimal) con las mismas comprobaciones que el contrato de la API.
- **P1.5:**
  - `instructions` del servidor y descripciones que marcan las salidas como datos, no instrucciones;
  - nombres de modelo validados (`^[A-Za-z0-9._:/-]{1,128}$`);
  - `--export` limitado a 5 MiB y sin reflejar rutas.
- **P2:**
  - `destructiveHint=false` explícito;
  - paridad del smoke con `?limit=100` y sin `window_start`;
  - se retira la idea de reutilizar estos resúmenes en el panel, porque la UI está congelada.

## Decisiones (se confirman en ADR-005, T0)
1. **Transporte `stdio` únicamente.** Sin HTTP ni puertos nuevos. PostgreSQL sigue sin publicarse en el host.
2. **Dos fuentes:**
   - **PostgreSQL**, con `llmgate_reader`, instantánea `REPEATABLE READ` de solo lectura y `NullPool`;
   - **un export ya generado** (`--export`), validado contra el contrato al cargar, para usar el servidor sin Docker ni base.
   - Límite conocido de la segunda fuente: los presupuestos con ventana móvil (`1d`, `7d` y `30d`) reflejan la fecha del export, no la actual.
3. **Versiones:**
   - `mcp==2.3.0` exacto y `cryptography<49` como restricción de `uv`, cambios hechos en la coordinación en `pyproject.toml` y `uv.lock`;
   - ninguna dependencia ya fijada se mueve, comprobado con 2.4.0 y por repetir con 2.3.0 en T0.
4. **Salidas fijas:** modelos pydantic con `extra="forbid"`, publicados como `outputSchema`, con las anotaciones `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true` y `openWorldHint=false`.
5. **«Regresiones detectadas» = ejecuciones con veredicto `FAIL` del backend.**
   - `INCONCLUSIVE` es un fallo de red, cuota o filtro, no una regresión (ADR-003), y se ve en `recent_eval_runs`.
   - Cada fila dice su `kind`: el experimento es una hipótesis de ahorro, no una regresión de prompt.
   - Nunca se infiere nada comparando cifras.

## Las 4 tools (SPEC §P4)
| Tool | Entrada (cerrada; nada más se acepta) | Devuelve |
|---|---|---|
| `spend_and_budgets` | `project?` ∈ {finrag, campaignpilot, llmgate, unassigned} | Totales de coste conocido y desconocido **por origen**, y presupuestos con su estado, sin `window_start` |
| `recent_eval_runs` | `kind?` ∈ {eval_gate, experiment}; `limit` 1–20, 5 por defecto | Últimas ejecuciones: veredicto, casos, modelos, commit y coste |
| `failed_eval_runs` | `kind?` ∈ {eval_gate, experiment}; `limit` 1–20, 5 por defecto | Solo las de veredicto `FAIL`, con su `kind` |
| `pii_summary` | `project?` ∈ {finrag, campaignpilot, llmgate, unassigned} | Eventos y entidades por acción (`mask`, `block`, `reject`), **separados por origen**. Nunca valores, hashes ni texto |

- **Reglas comunes de las tools:**
  - Lo real y lo simulado nunca se suman. Sin filtro de proyecto, los totales incluyen `unassigned` y lo dicen.
  - La agregación vive en `readmodels/application/` y trabaja sobre las secciones existentes; `mcp/` solo adapta.
  - Los errores son cerrados (`invalid_parameter`, `unavailable`, `internal`), sin el texto original ni la traza.
  - `stdout` lleva solo JSON-RPC. En `stderr` va una línea por llamada con la tool, la categoría y la duración; nunca argumentos, resultados, rutas ni IP.

## Tickets
### T0 · Comprobación y ADR-005 (coordinación)
- CA1: en un entorno desechable, `mcp==2.3.0` con `cryptography<49` ofrece la API del plan, y la imagen de LiteLLM trae exactamente 2.3.0.
- CA2: `uv lock` no mueve ninguna dependencia fijada. Si alguna se mueve, se consulta al usuario.
- CA3: ADR-005 (transporte, fuentes, versiones, anotaciones, errores, logs, «regresión» y lo que queda fuera) con visto bueno del usuario.

### T1 · Contrato MCP congelado y tests en rojo (coordinación, ruta protegida)
- CA1: DTO nuevos de resumen en `views.py`. No cambian las 5 secciones existentes, `PanelExport`, `openapi.json`, `panel-export.schema.json` ni `web/src/contract.ts`; `make contract` lo comprueba.
- CA2: `contracts/mcp-tools.json` recoge nombre, descripción, `inputSchema` y `outputSchema` en modo serialización, y anotaciones. `make check` falla si el servidor diverge, si aparece un campo sensible o si algún objeto no lleva `additionalProperties: false`.
- CA3: tests en rojo (Entrega 1), cada uno con su frontera:
  - las 4 tools;
  - `limit` 0, 1, 20 y 21;
  - `kind` y `project` fuera del enum, y un argumento extra con centinela;
  - real y simulado separados;
  - `unassigned`;
  - solo `FAIL` en `failed_eval_runs`;
  - errores cerrados ante una excepción inesperada con centinela, sin traza ni centinela en `stderr`;
  - `stdout` solo con JSON-RPC;
  - importes como texto decimal y desconocidos como `null`;
  - nombres de modelo inválidos rechazados;
  - export de más de 5 MiB o inválido rechazado sin reflejar la ruta;
  - test de arquitectura de lista blanca para `mcp/`.

### T2 · Servidor y casos de uso (implementador)
- CA1: `src/llmgate/mcp/` es un adaptador fino sobre `readmodels/application/`. Los tests en memoria pasan con `InMemoryReadStore` y con la fuente de export.
- CA2: la misma consulta da las mismas cifras por las dos fuentes, construidas desde las mismas secciones.
- CA3: `make check` en verde, sin red ni Docker.

### T3 · Servicio, smoke y guía
- CA1: servicio `mcp` en Compose:
  - perfil `mcp`, imagen de `llmgate`;
  - solo `LLMGATE_READER_PASSWORD`;
  - sin puertos, sin `depends_on` y sin root.
- CA2: `make smoke` arranca el servidor por `stdio` contra el PostgreSQL del smoke y comprueba:
  - que las 4 tools coinciden con la API (`?limit=100`, sin `window_start`), incluidas las filas `unassigned`;
  - que una contraseña inválida falla;
  - que, con la sesión abierta y PostgreSQL parado, responde `unavailable` en menos de 5 s y se recupera al volver;
  - que `stderr` no contiene el centinela, IP, contraseñas, PII ni trazas;
  - que el apagado limpia el perfil `mcp`.
- CA3: `docs/guia-mcp.md` explica cómo registrarlo en un cliente MCP local, con Docker o con `uv run` y `--export`, sus límites y cómo quitarlo.

**Cierre:**
- `make check` y `make smoke`;
- auditoría independiente `medium` en una sesión nueva;
- documentación y notas privadas del proyecto;
- PR con visto bueno;
- parada.

## Fuera de alcance (YAGNI)
- Transporte HTTP o SSE, OAuth, despliegue remoto, y recursos o prompts MCP.
- Tools que escriban, creen claves, cambien presupuestos o lancen evaluaciones.
- Consultas libres, SQL y búsqueda de texto.
- Cambios en la API, el panel o la demo de Vercel.

## Riesgos
- **Instrucciones dentro de los datos:** se mitigan con la validación de nombres de modelo, las `instructions` y descripciones, y salidas sin texto libre.
- **`run_number` de los experimentos:** se deriva del segundo UTC. Es un límite aceptado y se documenta en ADR-005.
- **Versiones distintas entre local y la imagen:** algunas dependencias ya difieren (Starlette, pydantic), igual que en la Fase 3. El smoke corre dentro de la imagen y es lo que manda.

## Después de la Fase 4 (no forma parte de este plan)
- **Cierre público del proyecto**, con visto bueno aparte:
  - nueva auditoría de seguridad del repositorio con `gitleaks`;
  - la limpieza prevista en `AGENTS.md`;
  - el archivo privado del contexto operativo.
- **Antes de cualquier tráfico real:** la política de no retención de datos de OpenRouter.
