# ADR-005 · Servidor MCP de solo lectura

- **Estado:** **Propuesto** (2026-12-21), pendiente del visto bueno del usuario.
- **Origen:** plan v2 de la Fase 4 (`docs/phases/fase-4/plan.md`), su pre-revisión (`prerevision-neon-high.md`) y lo comprobado en T0.
- **Relación:** concreta ADR-001 (SDK oficial `mcp`, tools de solo lectura, 0 €) y ADR-003 (`mcp/` como adaptador de entrada sobre `readmodels/`).

## Contexto
SPEC §P4 pide un servidor MCP pequeño con 3 o 4 tools tipadas de solo lectura. Lo leerá un asistente, así que es una superficie nueva por tres vías:
- lo que se le deja pedir;
- lo que se le devuelve;
- lo que el servidor escribe en sus logs.

Ya existen la API, el export y sus reglas: lista blanca, separación entre lo real y lo simulado, y errores cerrados. El servidor no debe inventar reglas nuevas.

## Decisión

### 1. Transporte y arranque
- **Solo `stdio`.** Sin HTTP, SSE ni puertos. PostgreSQL sigue sin publicarse en el host.
- **Arranque:** el cliente lo lanza con `docker compose run --rm -i -T --no-deps mcp`, sin TTY para no corromper JSON-RPC.
- **Servicio `mcp`:**
  - imagen de `llmgate` y perfil `mcp`;
  - sin `depends_on`, sin puertos y sin root;
  - solo recibe `LLMGATE_READER_PASSWORD`.

### 2. Fuentes de datos
- **PostgreSQL** con el rol `llmgate_reader`, en una instantánea `REPEATABLE READ` de solo lectura y con `NullPool`. Así no retiene conexiones del rol, limitado a 5.
- **Export ya generado** (`--export`):
  - se valida contra `PanelExport` al cargarlo;
  - tamaño máximo de 5 MiB;
  - errores sin la ruta.
- **Límite de la fuente export:** los presupuestos con ventana móvil (`1d`, `7d` y `30d`) reflejan la fecha del export, no la actual. Se dice en la guía.
- **Mismas cifras por construcción:** las dos fuentes producen las mismas secciones de `readmodels/`, y los resúmenes se calculan sobre esas secciones.

### 3. Las tools
- **Cuáles:** `spend_and_budgets`, `recent_eval_runs`, `failed_eval_runs` y `pii_summary`, con las entradas y salidas del plan v2.
- **Entradas cerradas:**
  - enums y enteros acotados (`limit` de 1 a 20, 5 por defecto);
  - `additionalProperties: false`: cualquier argumento extra se rechaza.
- **Salidas:**
  - modelos pydantic con `extra="forbid"`, cuyo `outputSchema` se congela en modo serialización en `contracts/mcp-tools.json`;
  - importes como texto decimal, y los desconocidos como `null`, nunca como 0.
- **Anotaciones:** `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true` y `openWorldHint=false`.
- **«Regresión detectada» = veredicto `FAIL` del backend.**
  - `INCONCLUSIVE` (red, cuota o filtro) no es una regresión.
  - Cada fila indica si es Eval Gate o experimento.
  - Nunca se infiere nada comparando cifras.
- **Origen:** lo real y lo simulado nunca se suman. Los totales sin filtro incluyen `unassigned` y lo dicen.

### 4. Errores, logs e inyección
- **Errores:** toda excepción se convierte en `invalid_parameter`, `unavailable` o `internal`, sin el texto original ni la traza.
- **Logs:**
  - los loggers del SDK quedan silenciados;
  - `stdout` lleva solo JSON-RPC;
  - en `stderr`, una línea por llamada: tool, categoría y duración. Nunca argumentos, resultados, rutas, IP ni claves.
- **Inyección:**
  - `instructions` del servidor y la descripción de cada tool dicen que lo devuelto son datos, no instrucciones;
  - los nombres de modelo se validan con `^[A-Za-z0-9._:/-]{1,128}$`;
  - no hay campos de texto libre.

### 5. Versiones
- `mcp==2.3.0`, la versión que trae la imagen fijada de LiteLLM v1.114.0. Comprobado: la imagen no necesita cambios.
- Restricción de `uv`: `cryptography<49`. Desde la 49 no hay wheels para macOS Intel y `uv sync` intentaría compilar. Se resuelve a 48.0.1.
- Comprobado en T0: `uv lock` no mueve ninguna dependencia ya fijada. Solo entran `mcp`, `mcp-types`, `pyjwt`, `cryptography`, `cffi`, `pycparser`, `python-multipart` y `sse-starlette`, más `pywin32` solo en Windows.

## Alternativas descartadas
- **Transporte HTTP o SSE:** abre un puerto y exige autenticación, sin necesidad para un uso local.
- **Una tool de consulta libre o SQL:** rompe la lista blanca y el solo lectura.
- **`mcp==2.4.0`:** obligaría a instalarla en la imagen del proxy, cuya LiteLLM pide la 2.3.
- **Solo PostgreSQL:** se pierde la prueba sin Docker por unas pocas líneas.
- **Reutilizar estos resúmenes en el panel:** la UI está congelada.

## Consecuencias
- (+) El asistente ve lo mismo que la API y el panel, con las mismas reglas y sin capacidad de escribir.
- (+) Tests en memoria a 0 € y sin red, y un smoke por `stdio` contra el PostgreSQL real.
- (−) Una dependencia más en el entorno local, `mcp`, con su árbol, y una restricción de `cryptography` que hay que revisar si cambia la plataforma.
- (−) El `run_number` de los experimentos se deriva del segundo UTC: dos experimentos en el mismo segundo colisionarían. Es un límite aceptado.
