# Auditoría de cierre · Fase 4 (servidor MCP de solo lectura)

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

## 1. Veredicto
**APROBADO CON CONDICIONES**

La implementación es limpia, fina y fiel a ADR-003 y ADR-005: `make check` pasa en verde al 100 % a 0 € sin red, el flujo TDD se ha respetado sin relajar ningún test entre rojo y verde (`git diff 1093465..3ad468f -- tests/` y `git diff 822d762..656af6e -- tests/` son vacíos), no hay fugas de secretos ni texto libre hacia el asistente, y `stdout` es JSON-RPC puro. No hay hallazgos `P0`, pero sí **4 hallazgos `P1`** (incluidos tres en las áreas de revisión prioritaria) y **4 `P2`** que conviene corregir o decidir antes del merge a `main`.

---

## 2. Hallazgos

### P0
Ninguno.

### P1

1. **[aplicable-directo] `tests/test_architecture.py:438-493` — Regla de arquitectura de `mcp/` implementada como lista negra (en vez de lista blanca) y eludible con imports relativos o dinámicos.**
   - **Fallo concreto:** Incumple T1 CA3, plan v2 (P1.2) y ADR-003 («lista blanca AST»). `mcp_violations()` solo comprueba una lista negra (`MCP_FORBIDDEN_ROOTS` / `MCP_FORBIDDEN_PREFIXES`) y no resuelve imports relativos ni inspecciona `__import__` ni `importlib`. Un módulo en `src/llmgate/mcp/` puede importar `from ..api import app`, `shutil`, `yaml`, `os`, `importlib` o `__import__('socket')` sin disparar fallo.
   - **Comprobado:** Ejecutado `mcp_violations(...)` contra los 6 fragmentos anteriores: todos devolvieron `[]`.
   - **Arreglo mínimo:** Reemplazar `mcp_violations()` por una comprobación de lista blanca con `check_imports` (o equivalente que resuelva imports relativos contra `_package_of(path)` y bloquee `__import__`/`importlib`), permitiendo únicamente la stdlib necesaria (`argparse`, `collections`, `datetime`, `json`, `logging`, `os`, `pathlib`, `sys`, `time`, `typing`), `anyio`, `pydantic`, `sqlalchemy` (solo `Engine`, `create_engine`, `engine`, `pool`), `mcp` (con veto explícito a `mcp.server.mcpserver`) y `llmgate.mcp` / `llmgate.readmodels.{application,domain,ports,adapters.postgres_read}`.

2. **[escalar] `src/llmgate/mcp/tools.py:32-44` — `ToolInput` permite coacción de tipos en `limit` (`True` → `1`, `"5"` → `5`, `5.0` → `5`).**
   - **Fallo concreto:** Sin modo estricto en Pydantic v2, `Limit = Annotated[int, Field(ge=1, le=20)]` acepta booleanos (`True`), cadenas numéricas (`"5"`) y flotantes enteros (`5.0`) en lugar de rechazarlos con `invalid_parameter`.
   - **Comprobado:** Invocado el servidor real por `stdio` (`uv run python -m llmgate.mcp --export ...`): `recent_eval_runs({"limit": True})`, `{"limit": "5"}` y `{"limit": 5.0}` devolvieron `is_error=False` y resultados válidos.
   - **Arreglo mínimo:** Añadir `strict=True` a `ToolInput.model_config` (o `StrictInt` en `Limit`) —se clasifica `escalar` por afectar a un fichero del contrato (`tools.py`)— y añadir casos negativos parametrizados (`True`, `"5"`, `5.0`) en `tests/mcp/test_server.py`.

3. **[aplicable-directo] `tests/infra/test_mcp_compose.py:90-93` — `_check_not_root` no verifica `USER nonroot` en `docker/litellm.Dockerfile` ni normaliza el valor de `user`.**
   - **Fallo concreto:** El servicio `mcp` no declara `user:` en `docker-compose.yml` y confía en el `USER nonroot` final de `docker/litellm.Dockerfile` (que empieza con `USER root` en la línea 3). Si alguien eliminara `USER nonroot` del Dockerfile, `mcp` arrancaría como `root` y `test_mcp_compose.py` seguiría en verde. Además, `user: "ROOT"` o `user: " 0 "` pasan `_check_not_root` porque no normaliza `.strip().lower()`.
   - **Comprobado:** Lectura directa de `tests/infra/test_mcp_compose.py:90-93` y `docker/litellm.Dockerfile:1-25`.
   - **Arreglo mínimo:** Normalizar `str(mcp.get("user", "")).split(":")[0].strip().lower()` en `_check_not_root` (rechazando `"0"`, `"root"`, y valores numéricos `== 0`) y añadir un test que lea `docker/litellm.Dockerfile` y verifique que la última directiva `USER` existe y no es `0`/`root`.

4. **[aplicable-directo] `scripts/smoke_mcp.py:121-244` y `335-370` — Huecos de paridad y de verificación de `stderr` en el smoke.**
   - **Fallo concreto:**
     - `_fetch_api_export` pide `?limit=100` pero no comprueba `resp["total"] == len(resp["items"])` (una sección con >100 filas compararía datos truncados).
     - `_check_ca2a_parity` calcula `origins` y `has_unassigned` solo para el `print`, sin `assert has_unassigned`, `assert {"real", "simulated"} <= set(origins)` ni comprobar que `failed_eval_runs` tenga al menos una fila; si el smoke dejara de sembrar `unassigned` o `FAIL`, compararía `[] == []` y pasaría.
     - `expected` se calcula llamando a `mcp_summaries.*` (mismo código que ejecuta el servidor): detecta divergencias entre la API y el contenedor MCP, pero no detectaría de forma independiente un bug en `mcp_summaries` (tautología parcial, mitigada hoy por `test_mcp_summaries.py`).
     - `_check_ca2d_stderr` no exige al menos una línea que cumpla `_LOG_LINE_RE`: si el servidor dejara de escribir logs en `stderr`, el check seguiría pasando.
     - `_strip_budget_window_fields` (líneas 143-150) es código muerto: `BudgetState` nunca incluye `window_start`.
   - **Comprobado:** Lectura directa de `scripts/smoke_mcp.py` (no se ejecutó `make smoke`, conforme a las reglas).
   - **Arreglo mínimo:** Añadir `assert data["total"] == len(data["items"])` en `_fetch_api_export`, `assert has_unassigned` y `assert {"real", "simulated"} <= set(origins)` en `_check_ca2a_parity`, exigir `log_lines >= 1` en `_check_ca2d_stderr` y eliminar `_strip_budget_window_fields`.

### P2

1. **[aplicable-directo] `tests/mcp/test_main.py` y `tests/mcp/test_server.py` — Sin test de subproceso `stdio` en `make check` para la pureza de `stdout` (T1 CA3).**
   - **Fallo concreto:** `test_server.py` usa `Client(build_server(...))` en memoria y `test_main.py` sustituye `serve_stdio` con `monkeypatch`. Aunque en esta auditoría se comprobó por `stdio` real que `stdout` es 100 % JSON-RPC, ningún test de `make check` caería si un `print(...)` o librería contaminara `stdout` al arrancar `python -m llmgate.mcp`.
   - **Comprobado:** Lectura de `tests/mcp/test_main.py` y `tests/mcp/test_server.py`; prueba manual por subproceso `stdio` en `mktemp -d`.
   - **Arreglo mínimo:** Añadir un test rápido en `tests/mcp/test_main.py` que lance `sys.executable -m llmgate.mcp --export <tmp>` enviando `initialize` + `tools/list` + `tools/call` y compruebe que todas las líneas de `stdout` son JSON-RPC 2.0 válidas y `stderr` cumple el formato `tool=… result=… ms=…`.

2. **[aplicable-directo] `src/llmgate/mcp/sources.py:25-33` — `load_export_file` hace `stat()` + `read_bytes()` (TOCTOU y vulnerable a ficheros especiales sin tamaño).**
   - **Fallo concreto:** Si se pasa un FIFO o fichero especial (como `/dev/zero`), `stat().st_size` es `0` y `read_bytes()` leería indefinidamente hasta agotar memoria.
   - **Comprobado:** Lectura directa de `src/llmgate/mcp/sources.py:25-33` (supuesto para ficheros especiales; no se probó `/dev/zero`).
   - **Arreglo mínimo:** Comprobar `if not path.is_file(): raise InvalidExport("invalid_export")` y leer acotado con `with path.open("rb") as fh: raw = fh.read(max_bytes + 1)` antes de comprobar `len(raw) > max_bytes`.

3. **[escalar] `scripts/contract.py:39` y `tests/mcp/test_server.py:86` — Divergencia cosmética de `title` entre `list_tools()` y `contracts/mcp-tools.json`, y validación de salidas solo con Pydantic.**
   - **Fallo concreto:** `scripts/contract.py` aplica `_without_titles()` al escribir `contracts/mcp-tools.json`, pero `TOOLS` en `tools.py` mantiene `title` en propiedades, de modo que `list_tools()` en vivo no es idéntico byte a byte a `contracts/mcp-tools.json`. Además, `test_server.py:86` valida `structured_content` con `model.model_validate(...)` (que en Pydantic acepta `float` en `Usd`) en vez de `jsonschema.validate(..., tool.output_schema)`.
   - **Comprobado:** Ejecutado `list_tools()` por `stdio` (`exact_match_with_contract=False` en las 4 tools solo por `title`) y validado manualmente con `jsonschema.validate` contra `contracts/mcp-tools.json` (las 4 tools validaron correctamente).
   - **Arreglo mínimo:** Añadir `jsonschema.validate(result.structured_content, tool.output_schema)` en `test_server.py` (`jsonschema` ya está en `dev`) y, opcionalmente, alinear `title` en `tools.py` o documentar la diferencia.

4. **[escalar] `src/llmgate/mcp/sources.py:42-55` — `build_mcp_engine` fija `connect_timeout=2` pero no `statement_timeout`.**
   - **Fallo concreto:** Si PostgreSQL acepta la conexión TCP pero una consulta se bloquea, no hay límite de tiempo a nivel de consulta en `psycopg`.
   - **Comprobado:** Lectura directa de `src/llmgate/mcp/sources.py:42-55` (supuesto ante bloqueo de consulta; no se probó contra PostgreSQL).
   - **Arreglo mínimo:** Añadir `"options": "-c statement_timeout=4000"` en `connect_args` de `build_mcp_engine`.

---

## 3. Tabla de criterios de aceptación (CA)

| Ticket / CA | Prueba existente | ¿Cae si se rompe? | Huecos |
|---|---|---|---|
| **T0 CA1** (`mcp==2.3.0`, `cryptography<49`, alineado con imagen) | `pyproject.toml`, `uv.lock`, comprobación T0 en ADR-005 | Sí (entorno local y `make smoke`) | Versión de `mcp` dentro de la imagen no verificada en esta auditoría (sin Docker). |
| **T0 CA2** (`uv lock` no mueve dependencias fijadas) | `git diff main...HEAD -- uv.lock` (solo entran 9 paquetes nuevos) | Sí | Ninguno. |
| **T0 CA3** (ADR-005 aceptado) | `docs/adr/ADR-005-servidor-mcp.md` (`14b7795`) | N/A (doc) | Ninguno. |
| **T1 CA1** (DTO aditivos sin tocar vistas/contrato del panel) | `tests/readmodels/test_views.py::test_frozen_contract_files_match_the_code`, `scripts/check_types.sh`, diff vacío en `openapi.json`/`panel-export.schema.json`/`web/` | Sí | Ninguno. |
| **T1 CA2** (`contracts/mcp-tools.json`, deriva, sensibles, `additionalProperties: false`) | `tests/readmodels/test_views.py` (`test_frozen_contract_files_match_the_code`, `test_mcp_*`) | Sí | Divergencia cosmética de `title` respecto a `list_tools()` (P2.3). |
| **T1 CA3** (tests en rojo con fronteras: 4 tools, `limit` 0/1/20/21, enums, extra, real/simulado, `unassigned`, solo `FAIL`, errores cerrados, `stderr`, `stdout`, `Usd`, `ModelName`, export >5 MiB, arquitectura lista blanca) | `tests/readmodels/test_mcp_summaries.py`, `tests/mcp/test_server.py`, `tests/mcp/test_sources.py`, `tests/mcp/test_main.py`, `tests/readmodels/test_views.py`, `tests/test_architecture.py` | Parcial | **3 huecos:** (1) `test_architecture.py` es lista negra, no lista blanca (P1.1); (2) no hay test de `stdout` solo JSON-RPC por subproceso `stdio` en `make check` (P2.1); (3) faltan negativos de tipo (`limit=True/"5"/5.0`, P1.2) y validación `jsonschema` contra `outputSchema` (P2.3). |
| **T2 CA1** (`mcp/` adaptador fino, tests en memoria y export) | `tests/mcp/test_server.py`, `tests/mcp/test_sources.py`, `tests/mcp/test_main.py` | Sí | Regla AST de `mcp/` demasiado permisiva (P1.1). |
| **T2 CA2** (paridad entre fuentes por construcción) | `tests/mcp/test_sources.py` (`test_valid_export_round_trips`, `test_each_load_reads_inside_one_snapshot_with_the_clock`) + `tests/readmodels/test_mcp_summaries.py` | Sí | Ambas fuentes pasan por `PanelExport` -> `mcp_summaries`. |
| **T2 CA3** (`make check` en verde, sin red ni Docker) | `make check` ejecutado en esta auditoría | Sí | Ninguno. |
| **T3 CA1** (Compose: perfil `mcp`, imagen `llmgate`, solo `LLMGATE_READER_PASSWORD`, sin puertos/`depends_on`/root) | `tests/infra/test_mcp_compose.py` (10 tests + 18 mutaciones negativas) | Parcial | `_check_not_root` no comprueba el `USER` final de `docker/litellm.Dockerfile` ni normaliza mayúsculas/espacios (P1.3). |
| **T3 CA2** (`make smoke`: paridad API `?limit=100`, `unassigned`, contraseña inválida, caída/recuperación <5 s, `stderr` limpio, limpieza perfil `mcp`) | `scripts/smoke_mcp.py`, `scripts/smoke.sh`, `tests/infra/test_mcp_compose.py::test_smoke_cleanup_includes_mcp_profile` | Parcial | Faltan aserciones de no-truncamiento (`total == len(items)`), presencia real de `unassigned`/orígenes y `>= 1` línea de log en `stderr`; `_strip_budget_window_fields` muerto (P1.4). |
| **T3 CA3** (`docs/guia-mcp.md`) | Revisión directa + prueba real de `uv run --directory ... --export ...` desde fuera del repo | Sí | Clara, segura y coherente; la nota de `--project-directory`/`--directory` está bien planteada. |

---

## 4. Comprobaciones ejecutadas y alcance no cubierto

**Comprobado en esta auditoría (coste 0 €, sin red ni Docker, árbol limpio al terminar):**
- `make check`: **OK** (esqueleto/higiene, `ruff check`, `ruff format --check` sobre 282 ficheros, `pytest -q` 100 % verde, `scripts/check_types.sh`, `eslint`, `tsc --noEmit`, `vite build`).
- Revisión TDD: `git diff 1093465..3ad468f -- tests/` y `git diff 822d762..656af6e -- tests/` vacíos (cero relajación de tests).
- Integridad de rutas protegidas e infraestructura: cero cambios en `contracts/openapi.json`, `contracts/panel-export.schema.json`, `web/`, `litellm/` (`default_on: true`, `turn_off_message_logging: true`, `num_retries: 0` intactos) y `docker/`; `uv.lock` solo añade los 9 paquetes documentados en ADR-005.
- Prueba en vivo por `stdio` en `mktemp -d` (eliminado al salir) con `uv run --directory <repo> python -m llmgate.mcp --export <tmp>/export.json` desde fuera del repo: `initialize` (con `instructions` anti-inyección), `list_tools`, llamadas a las 4 tools, validación con `jsonschema.validate` contra `contracts/mcp-tools.json`, pruebas de bordes/coacción de tipos (`True`, `"5"`, `5.0`, `0`, `21`, extra con centinela, tool desconocida), pureza de `stdout` (100 % JSON-RPC 2.0) y formato limpio de `stderr`.
- Lectura y ejecución de las 4 funciones de `mcp_summaries` sobre `dist/release/panel-export.json`: carga y responde sin errores (1 origen, 4 presupuestos, 9 ejecuciones, 4 `FAIL`, 1 grupo PII).
- Prueba de bypass de `mcp_violations` en `tests/test_architecture.py` (6/6 bypass confirmados).

**No comprobado (por reglas de la auditoría):**
- `make smoke`, Docker Compose real, PostgreSQL real (`llmgate_reader`, `REPEATABLE READ`, caída/recuperación) ni la versión de `mcp` dentro de la imagen construida.
- `gitleaks`.

**Valoración de limitaciones conocidas:**
- *Ventanas móviles con `--export`* y *`run_number` por segundo UTC*: **aceptables** para Fase 4; están documentadas con honestidad en ADR-005 y `docs/guia-mcp.md`.
- *Fallo intermitente del paso 11 del smoke*: **aceptable** para cerrar Fase 4 (preexistente y ajeno al MCP), pero conviene investigarlo o fijar `max-size` / captura determinista antes del cierre público para evitar falsos rojos en regresiones.
- *Sin `gitleaks`*: **aceptable** mientras el repo siga privado, siempre que sea paso bloqueante antes de la apertura pública.

---

## 5. Preguntas de desafío

1. **Validación diferida de `ModelName` con `--export`:** `PanelExport` (congelado) usa `EvalRunRow.models: list[str]`, mientras `EvalRunItem.models` valida `ModelName`. Si un fichero `--export` contiene un nombre de modelo malicioso en la fila 6, `load_export_file()` arranca sin error, `recent_eval_runs(limit=5)` responde `ok` y `recent_eval_runs(limit=10)` falla con `internal`. ¿Preferimos validar todos los `eval_runs.items[*].models` al cargar en `load_export_file()` (fallo rápido `invalid_export` en el arranque) en lugar de descubrirlo tarde como `internal`?
2. **Paridad no tautológica en `smoke_mcp.py`:** Como `smoke_mcp.py` calcula el resultado esperado importando `mcp_summaries.*`, un error de agregación en `mcp_summaries` se cancelaría a ambos lados del `==` en el smoke. ¿Compensa validar al menos un invariante directo contra el JSON crudo de la API (p. ej., `spend_and_budgets({}).totals == api_costs["totals"]` y el conteo de `verdict == "FAIL"` en `api_eval_runs["items"]`) para que el smoke compruebe también la semántica sin depender del propio módulo probado?
3. **Resiliencia ante consultas lentas o bloqueadas en PostgreSQL:** `build_mcp_engine` usa `NullPool` y `connect_timeout=2`, lo cual resuelve caídas de red/contenedor, pero deja sin cota una consulta lenta o bloqueada en `REPEATABLE READ`. ¿Añadimos `statement_timeout` (p. ej. 4 s) en `connect_args` para garantizar la cota de respuesta `< 5 s` también ante degradación de la base, o asumimos BD local sin contención?

---

## Resolución (coordinación, 2026-12-21)

Decisión del usuario: aplicar los 7 arreglos y validar los nombres de modelo al cargar el export. Una sola ronda: no hubo `P0`. Commit `9e9b202`; `make check` en verde y `make smoke` en verde (338 s, 0 contenedores). Los tests nuevos de código fallan sin el arreglo (comprobado con `git stash` de los ficheros de producción y del contrato).

| Hallazgo | Resolución |
|---|---|
| P1.1 regla de `mcp/` como lista negra | Lista blanca con `check_imports` (imports relativos, `__import__` e `importlib`), veto al `MCPServer` y reloj permitido solo en `__main__.py`; 13 casos negativos. |
| P1.2 coacción de tipos en `limit` | `strict=True` en `ToolInput`; el esquema publicado no cambia. Casos `True`, `"5"`, `5.0` y `project=1`. |
| P1.3 no root sin comprobar en la imagen | `_check_not_root` normaliza el valor; test del `USER` final de `docker/litellm.Dockerfile` con sus negativos. |
| P1.4 huecos del smoke | Sin truncado (`total == len(items)`), señal exigida (`unassigned`, dos orígenes, `FAIL`), invariantes contra el JSON crudo de la API, al menos una línea de log y fuera el código muerto. |
| P2.1 `stdout` sin test por subproceso | Test con `python -m llmgate.mcp --export` real: `stdout` solo JSON-RPC 2.0 y `stderr` solo líneas propias. |
| P2.2 lectura del export | Solo ficheros regulares, lectura acotada a `max_bytes + 1`; tests de directorio, FIFO y fichero que crece. |
| P2.3 títulos y validación de salidas | `contracts/mcp-tools.json` es ahora idéntico a `list_tools()`; salidas validadas con `jsonschema` contra su `outputSchema`. |
| P2.4 `statement_timeout` | Sin cambio: el rol `llmgate_reader` ya lo tiene a 5 s (`docker/postgres-init/02-roles.sh:37`). |
| Desafío 1 | Aplicado: los nombres de modelo se validan al cargar el export (`invalid_export` al arrancar). |
| Desafío 2 | Aplicado dentro de P1.4 (invariantes contra el JSON crudo). |
| Desafío 3 | Cubierto por el `statement_timeout` del rol (P2.4). |
