# Fase 3 · Auditoría de cierre del Bloque B

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

Auditor: revisor independiente `medium`, sesión nueva y de solo lectura (2026-12-21), sobre `1a6d50d`. Informe original; al final, cómo se resolvió cada hallazgo.


## 1. Veredicto
**APROBADO CON CONDICIONES**

No hay ningún `P0` que bloquee la seguridad, la privacidad ni la publicación estática actual (`https://llmgate-panel.vercel.app` coincide byte a byte con `dist/release.sha256` y sirve las cabeceras de `deploy/vercel.json`, `make check` pasa completo, el contrato está congelado sin deriva, el TDD se cumplió sin relajar tests y las 3 configuraciones de LiteLLM conservan `default_on: true`, `turn_off_message_logging: true`, `num_retries: 0` y `fail_closed_budget_enforcement: true`). Se condiciona el cierre a corregir **1 hallazgo P1 (`aplicable-directo`)** en la franja KPI del panel.

---

## 2. Hallazgos

### P0
Ninguno.

### P1
1. **`aplicable-directo` — `web/src/components/KpiStrip.tsx:118-124` (`BudgetsTile`) y `web/src/components/KpiStrip.tsx:157-170` (`PiiTile`): mezcla de datos `real` y `simulated` y suma de métricas en el cliente**
   - **Fallo concreto:** `PiiTile` suma `row.events` y `entry.count` sobre todas las filas de `state.data.items` agrupando solo por `action`, sin separar `row.origin`. `BudgetsTile` cuenta igualmente `row.status` sobre todos los presupuestos sin distinguir `real` de `simulated`. En la foto publicada hoy (`dist/release/panel-export.json`) todas las filas son `origin: "real"`, por lo que el defecto no se ve en Vercel; sin embargo, en el panel local conectado a la API —o en cualquier export futuro que incluya simulaciones con `mock-llm`— la franja superior sumará eventos y presupuestos reales y simulados en una única cifra sin etiqueta, rompiendo T10-CA4 y el invariante del panel. Además, `PiiTile` suma recuentos agregados de negocio en el navegador en lugar de limitarse a contar filas o separar por origen.
   - **Comprobado:** lectura directa de `web/src/components/KpiStrip.tsx:117-209`, `web/src/components/CostsSection.tsx:59-88` (que sí separa `totals` por `origin`) y `dist/release/panel-export.json` (4 filas `budgets` y 3 filas `pii`, todas `origin: "real"`).
   - **Arreglo mínimo:** en `BudgetsTile` y `PiiTile`, separar los recuentos por `row.origin` (o mostrar únicamente `origin === "real"` en la cifra principal con un subtítulo separado para `simulated` si existe, en coherencia con `CostsSection`).

### P2
1. **`aplicable-directo` — `docker/panel/nginx.conf:13-15` y `tests/infra/test_panel_compose.py:78-91`: asimetría de `X-Frame-Options: DENY` entre Vercel y el panel local**
   - **Fallo concreto:** `deploy/vercel.json:11` envía `X-Frame-Options: DENY`, pero `docker/panel/nginx.conf` omite esa cabecera (solo envía CSP con `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff` y `Referrer-Policy: no-referrer`), y `test_vercel_headers_match_the_local_panel` no la exige. El riesgo es bajo porque `frame-ancestors 'none'` protege en navegadores modernos, pero rompe la paridad declarada entre panel local y demo pública.
   - **Comprobado:** lectura de `docker/panel/nginx.conf:13-15`, `deploy/vercel.json:7-12`, `tests/infra/test_panel_compose.py:78-91` y `curl -sS -I https://llmgate-panel.vercel.app/`.
   - **Arreglo mínimo:** añadir `add_header X-Frame-Options "DENY" always;` en `docker/panel/nginx.conf` y comprobarlo en `test_vercel_headers_match_the_local_panel` y `scripts/smoke_panel.py`.

2. **`aplicable-directo` — `src/llmgate/api/app.py:100-107` y `src/llmgate/api/main.py:14-28`: `/openapi.json` activo en local y `Engine` sin `dispose()` al cierre**
   - **Fallo concreto:** `create_app` desactiva `docs_url=None` y `redoc_url=None` pero deja `openapi_url="/openapi.json"` activo por defecto (ya señalado en la primera pasada de la auditoría de seguridad); y `build_app()` crea el `Engine` sin `lifespan` que haga `engine.dispose()` al parar `uvicorn`. Riesgo bajo porque la API escucha solo en `127.0.0.1` y `nginx` solo reenvía `/api/v1/`.
   - **Comprobado:** lectura de `src/llmgate/api/app.py:98-108` y `src/llmgate/api/main.py:14-28`.
   - **Arreglo mínimo:** fijar `openapi_url=None` en `create_app` (verificando con `pytest` que `scripts/contract.py` sigue generando `app.openapi()`) y registrar un `lifespan` en `build_app` que llame a `engine.dispose()`.

3. **`aplicable-directo` — `docs/guia-conexion-proyectos.md:11-26`: comando de override omitido en el paso 2 y paso 5 redundante**
   - **Fallo concreto:** el paso 1 manda `docker compose up -d --wait` (que ya levanta `api` y `panel`, porque no tienen `profiles` en `docker-compose.yml`), el paso 2 menciona `docker-compose.experiment.yml` sin mostrar el comando `-f docker-compose.yml -f docker-compose.experiment.yml up -d --wait` ni `OPENROUTER_API_KEY`, y el paso 5 vuelve a pedir `docker compose up -d --wait api panel`. No afecta a la seguridad, pero puede confundir al seguir la guía literalmente.
   - **Comprobado:** lectura de `docs/guia-conexion-proyectos.md:10-27`, `docker-compose.yml:50-90` y `docker-compose.experiment.yml:1-8`.
   - **Arreglo mínimo:** indicar el comando explícito con `-f docker-compose.yml -f docker-compose.experiment.yml` en el paso 2 y simplificar el paso 5 a abrir `http://127.0.0.1:8088`.

### Evaluación de limitaciones ya conocidas
Todas las limitaciones documentadas en `entregable-bloque-b.md` son aceptables en el estado actual (repo privado, demo estática, previo a Fase 4): foto estática en Vercel, fallback/bloqueo PII simulados (una vez resuelto el P1 de `KpiStrip.tsx`), límite con `docker pause`, P2 abiertos de la auditoría de seguridad (ZDR obligatorio antes de tráfico real; limpieza y `gitleaks` obligatorios antes de abrir el repo).

---

## 3. Tabla de CA y cobertura de pruebas

| Ticket / CA | Prueba (fichero / test o smoke) | ¿Caería al romperlo? / Huecos |
|---|---|---|
| **T7-CA1** (`readmodels/` DTO y casos de uso compartidos, sin MCP) | `tests/test_architecture.py::test_readmodels_layers_only_import_what_is_allowed`, `tests/readmodels/test_sections.py` | Sí. |
| **T7-CA2** (`schemas.py`, OpenAPI, JSON Schema congelados) | `tests/readmodels/test_views.py::test_frozen_contract_files_match_the_code`, `tests/api/test_routes.py::test_openapi_only_has_get_routes` | Sí. |
| **T7-CA3** (TS generado en `tmp` sin red, falla si diverge) | `scripts/check_types.sh` (ejecutado en `make check`), `tests/infra/test_web_check.py::test_web_check_runs_everything_and_never_downloads` | Sí (`diff -u` sale con 1). |
| **T7-CA4** (deps `web/` fijadas, `make check` sin red) | `tests/infra/test_web_check.py::test_web_dependencies_are_exact_and_locked`, `test_web_check_runs_everything_and_never_downloads` | Sí. |
| **T7-CA5** (experimento solo desde `llm_events`, no doble cuenta) | `tests/readmodels/test_sections.py::test_experiment_cost_comes_only_from_events`, `tests/readmodels/test_export.py::test_export_counts_experiment_cost_only_once`, `scripts/smoke_export.py` | Sí. |
| **T7-CA6** (lista blanca pública sin hashes, `key_alias`, IP, errores) | `tests/readmodels/test_views.py::test_public_contract_has_no_sensitive_field`, `test_every_object_rejects_unknown_fields` | Sí. |
| **T8a-CA1** (40 casos nuevos, modelos, precios, criterios en Git) | `tests/infra/test_experiment_setup.py::test_forty_cases_split_between_both_prompts`, `test_cases_are_new`, `test_registered_criteria_are_the_approved_ones` | Sí. |
| **T8a-CA2** (`config.experiment.yaml` + override aislado) | `tests/infra/test_experiment_setup.py::test_real_models_stay_out_of_the_default_paths` | Sí. |
| **T8a-CA3** (`default_on`, `turn_off_message_logging`, `num_retries: 0`, precios, sin fallback ni clave) | `tests/infra/test_experiment_setup.py::test_experiment_config_is_valid`, `test_unsafe_experiment_config_is_rejected` (9 mutaciones parametrizadas) | Sí. |
| **T8b-CA1..CA5** (3 reps, ≥2/3, 36/35, gap 2/3, 102/101, 50% ahorro, ref <36 → `INCONCLUSIVE`) | `tests/experiment/test_verdict.py` (todas las fronteras exactas), `tests/experiment/test_runner.py::test_case_passed_with_two_of_three_and_failed_with_one_of_three` | Sí. |
| **T8b-CA6** (cuadre de eventos y costes conocidos con LiteLLM) | `tests/experiment/test_runner.py::test_reconcile_*` (9 tests), `scripts/smoke_experiment.py` | Sí. |
| **T8b-CA7..CA8** (relanzar hasta 2 veces solo provider/network, sin relanzar puntuada/PII/budget, timeout resuelto pasa) | `tests/experiment/test_runner.py::test_three_consecutive_network_errors_treated_like_provider`, `test_wrong_answer_content_filter_and_guardrail_never_relaunch`, `test_unknown_cost_on_resolved_503_still_passes_and_records_reason`, `test_fatal_errors_abort_immediately` | Sí. |
| **T8b-CA9** (timeout proxy < cliente) | `tests/infra/test_experiment_setup.py::test_registered_criteria_are_the_approved_ones` (`45 < 60`) | Sí. |
| **T8b-CA10** (tope 1,80 $, reserva peor caso, coste desconocido = peor caso en breaker y `None` en BD) | `tests/experiment/test_breaker.py` (todos), `tests/experiment/test_runner.py::test_reservation_that_does_not_fit_mid_run_stops_with_run_aborted`, `test_503_unknown_cost_charges_worst_case_and_guardrail_charges_zero` | Sí. |
| **T8b-CA11** (todo probado con `mock-llm`) | `scripts/smoke_experiment.py` + `scripts/smoke.sh:104-110` | Sí (verificado en smoke sobre `f3b5784`, no re-ejecutado aquí). |
| **T8c-CA1..CA4** (ejecución real única con autorización, proxy + guardrail, publicación `FAIL` con IC 95 %) | `docs/phases/fase-3/resultado-experimento.md`, `docs/phases/fase-3/informes/experimento-ahorro.json`, `tests/experiment/test_cli.py::test_abbreviated_confirmation_is_rejected` | Comprobado documentalmente y en artefacto (240 intentos, 0 relanzados, 0,5095636 $, cuadre exacto). |
| **T8d-CA1..CA4** (sesión real con FinRAG/CampaignPilot, DNI enmascarado, corte 0,002 $, tope 0,05 $, `test_session`) | `tests/experiment/test_session.py`, `test_session_policy.py`, `test_session_cli.py`, `scripts/smoke_session.py`, `docs/phases/fase-3/resultado-sesion-prueba.md` | Sí. |
| **T9-CA1** (importación idempotente de 8 gate + 1 experimento, 3 idénticos como 3 ejecuciones, rollback en conflicto SHA) | `tests/readmodels/test_import_runs.py` (17 tests), `tests/finops/test_tables.py::test_missing_experiment_is_stored_as_sql_null_not_json_null`, `scripts/smoke_export.py` (import 1/2 + rollback SHA + `CHECK` + permisos) | Sí. |
| **T9-CA2..CA3** (export con lista blanca; columna nueva o valor sembrado no sale) | `tests/readmodels/test_postgres_read.py::test_reads_exactly_the_allowed_columns_in_one_read_only_snapshot`, `test_seeded_private_values_never_reach_the_export`, `scripts/smoke_export.py` | Sí (motor falso proyecta columnas reales del `SELECT`). |
| **T9-CA4..CA5** (JSON determinista, origen/fecha, reutiliza T7) | `tests/readmodels/test_export.py::test_export_serialization_is_deterministic_sorted_and_indented`, `test_populated_and_empty_exports_validate_against_json_schema`, `scripts/smoke_export.py` | Sí. |
| **T10-CA1** (solo GET, rol lector, 405 en escritura) | `tests/api/test_api.py::test_http_405_preserves_allow_header_on_all_routes`, `tests/readmodels/test_postgres_read.py::test_build_reader_engine_uses_reader_role_and_limits`, `scripts/smoke_api.py::_check_reader_role` | Sí. |
| **T10-CA2** (mismos tests en fake y en smoke con PostgreSQL) | `tests/api/http_checks.py` compartido por `tests/api/test_api.py` y `scripts/smoke_api.py` | Sí. |
| **T10-CA3** (vacío `[]`, desconocido `null`, paginación 50/100, errores cerrados sin fuga) | `tests/api/test_routes.py::test_page_bounds`, `test_default_page_has_fifty_rows_and_the_clock_is_used`, `tests/api/test_api.py` (422/404/503/500), `scripts/smoke_api.py` (stop/start PG <5s + logs sin IP) | Sí. |
| **T10-CA4** (nunca suma real + simulado) | `tests/api/http_checks.py::check_real_and_simulated_not_summed` | Sí en API y export; **hueco en UI (`KpiStrip.tsx`, ver P1)**. |
| **T11-CA1..CA5** (5 secciones, origen/procedencia/fecha, estados, API o estático, `web-check` + `smoke_panel.py`) | `make web-check`, `tests/infra/test_panel_compose.py`, `scripts/smoke_panel.py` (CSP, 404, paridad API, `check_api_down` 502/504 + logs sin IP) | Carril UI sin tests de componentes según plan; hueco de P1 en `KpiStrip.tsx` y P2 `X-Frame-Options` en `nginx.conf`. |
| **T12-CA1..CA3** (auditoría de seguridad sin P0/P1, despliegue estático Vercel) | `docs/phases/fase-3/auditoria-seguridad-panel*.md`, `despliegue-panel.md`, `tests/infra/test_panel_compose.py::test_vercel_headers_match_the_local_panel`, verificación `curl` contra `dist/release.sha256` | Sí. |
| **T12-CA4** (guía conexión `LLM_BASE_URL` y vuelta atrás) | `docs/guia-conexion-proyectos.md` | Revisada; ver P2 #3 (comando `-f` y paso 5). |
| **T13–T14** (Telemetry Glass, contrastes WCAG, pestañas accesibles, filtro por proyecto, tablas sin recortes, `jsx-a11y-x`) | `docs/phases/fase-3/t13-contrastes.md`, `web/eslint.config.js` (`no-noninteractive-tabindex` con `region` y `tabpanel`), `web/src/components/TableFrame.tsx`, `App.tsx`, `web-check` | Verificado en código y lint; **hueco P1 en `KpiStrip.tsx`**. |

### Revisión TDD (T7, T8b, T8d, T9, T10)
Comprobado con `git diff <test_commit> <feat_commit> -- tests/` y `git log <feat_commit>..HEAD -- <tests_dir>`: todos tienen su commit `test(...)` previo a `feat(...)`, y los únicos cambios posteriores en tests fueron ampliaciones más estrictas (ej. `test_abbreviated_confirmation_is_rejected`, `test_missing_experiment_is_stored_as_sql_null_not_json_null`, `assert engine.pool._pre_ping is True`, limpieza de `.tmp.*`), ajuste de `smoke_ports` de 4 a 5 al entrar `api` o firma `finish_reason="stop"`. Ningún test fue relajado.

---

## 4. Comprobaciones ejecutadas y no ejecutadas

### Ejecutadas (todas en verde salvo el P1 detectado en revisión estática)
- `make check` completo (`structure`, `ruff check`, `ruff format --check`, `pytest` 100 % verde, `scripts/check_types.sh`, `npm run lint`, `tsc --noEmit`, `vite build`): **OK** (2m13s).
- Validación de `dist/release/panel-export.json` contra `contracts/panel-export.schema.json` (`Draft202012Validator` + `FormatChecker`) y `diff -u deploy/vercel.json dist/release/vercel.json`: **OK** (idéntico).
- Verificación en vivo contra `https://llmgate-panel.vercel.app` con `curl`:
  - `/`, `/assets/index-6qNa27tE.css`, `/assets/index-vN3py5sk.js`, `/panel-export.json`: **SHA-256 100 % idéntico** a `dist/release.sha256` (`/index.html` devuelve `308` a `/` por `cleanUrls: true`).
  - Cabeceras activas: `content-security-policy` (idéntica a `deploy/vercel.json`), `x-content-type-options: nosniff`, `referrer-policy: no-referrer`, `x-frame-options: DENY`.
  - `/no-existe.json`, `/api/v1/costs`, `/vercel.json`: todos `404`.
- Revisión de `git diff --stat main...HEAD`, diffs TDD entre rojo y verde, capas de ADR-003 (`tests/test_architecture.py` cubre `gate`, `finops`, `readmodels` y `experiment`), uso de módulos en `web/src/` (sin ficheros huérfanos), e invariantes en `litellm/config*.yaml` (`default_on: true`, `turn_off_message_logging: true`, `num_retries: 0`, `fail_closed_budget_enforcement: true`).
- `git status -sb`: árbol de trabajo limpio, sin modificaciones.

### No ejecutadas (por restricciones del encargo)
- `make smoke`, Docker y despliegues (se asume el resultado en verde sobre `f3b5784` declarado en el encargo).
- Revisión visual en navegador real (verificada por lectura de código, `t13-contrastes.md` y `web-check`).
- `gitleaks` y lectura de `.env`.

---

## 5. Preguntas de desafío
1. **Separación de origen en `KpiStrip.tsx` (y contrato de resúmenes para Fase 4):** ahora que el panel tiene una franja de resumen y en Fase 4 el servidor MCP expondrá resúmenes de presupuestos y PII, ¿conviene que `BudgetsSection` y `PiiSection` expongan sus totales ya agregados por `origin` desde `readmodels/` (igual que `CostsSection.totals`), en vez de que `KpiStrip.tsx` agregue filas en TypeScript?
2. **`eval_runs.run_number` en experimentos (`import_runs.py:210`):** hoy el `run_number` de un experimento se deriva de `int(result.occurred_at.timestamp())`. Si en el futuro dos experimentos o pruebas se registraran con el mismo segundo UTC (o se reimportara con distinta precisión), colisionarían en `(kind, run_number)`: ¿es suficiente la resolución al segundo para el alcance del proyecto o conviene documentar explícitamente esa unicidad antes de Fase 4?
3. **Objetivo único de verificación pre-despliegue (`make release-check`):** la auditoría de seguridad ya lo apuntó en sus dos pasadas y el flujo de `dist/release/` sigue siendo manual (`panel-static` + copia + `shasum`). Si hay que regenerar la demo tras corregir el P1 de `KpiStrip.tsx`, ¿añadimos un objetivo ligero que verifique el esquema de `dist/release/panel-export.json`, `vercel.json` y `dist/release.sha256` antes de publicar?


---

## Resolución (coordinación)
- **P1 · franja de cifras:** corregido en `fix(panel)`. Presupuestos y datos personales se cuentan por separado para cada origen, cada bloque con su etiqueta «Real» o «Simulado». Comprobado en el navegador con un export mezclado, preparado solo para la prueba. Contar eventos y entidades por acción es el recuento que el usuario autorizó; los importes no se suman.
- **P2.1 · `X-Frame-Options`:** añadido en nginx y exigido en `test_panel_compose.py` y en `smoke_panel.py`.
- **P2.2 · `/openapi.json` y cierre del pool:** `openapi_url=None`, y el contrato sigue generándose sin cambios. Un `lifespan` llama a `engine.dispose()`. Hay tests de regresión en `tests/api/test_app_lifecycle.py`, que fallaban antes del arreglo.
- **P2.3 · guía:** ahora incluye el comando explícito con `docker-compose.experiment.yml`, la vuelta a la configuración normal y el paso 5 simplificado.
- **Comprobaciones:** `make check` y `make smoke` en verde (329 s, 0 contenedores).
- **Publicación:** el sitio de Vercel sigue sirviendo el artefacto anterior. Ahí el P1 no se ve, porque todos los datos publicados son reales. Republicarlo exige repetir la auditoría de seguridad sobre lo que ha cambiado y la confirmación del usuario.
- **Preguntas de desafío:** pasan a la Fase 4 para decidirlas (totales por origen desde `readmodels/` para el MCP, unicidad de `run_number` en experimentos y `make release-check`).
