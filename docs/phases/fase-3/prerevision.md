> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

> Informe recibido el 2026-12-20 sobre el plan v3.2, sin editar. La respuesta a cada hallazgo se decide con el usuario.

# Informe de pre-revisión — Plan Fase 3 (borrador v3.2)

- **Veredicto:** `APROBADO CON CONDICIONES`
- **Rama revisada:** `fase-3-plan` (árbol limpio, modo estrictamente solo lectura, sin tocar `.env` ni ejecutar llamadas de red/modelos)
- **Documentos y código contrastados:** `AGENTS.md`, `SPEC.md`, las notas de estado, `docs/adr/ADR-001-stack-coste-litellm.md` (y enmienda), `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md`, `docs/phases/fase-3/plan.md`, `litellm/config.yaml`, `litellm/config.ci.yaml`, `docker-compose.yml`, `docker-compose.ci.yml`, `docker/litellm.Dockerfile`, `docker/requirements-pii.txt`, `docker/postgres-init/01-dbs.sql`, `docker/mock-llm/server.py`, `.github/workflows/eval-gate.yml`, `Makefile`, `pyproject.toml`, `policies/gate.yaml`, `scripts/smoke.sh`, `scripts/smoke.py`, `scripts/canary_key.py`, `scripts/check_skeleton.sh`, `src/llmgate/pii/guardrail.py`, `src/llmgate/pii/audit.py`, `src/llmgate/gate/domain/cost.py`, `src/llmgate/gate/domain/outcome.py`, `src/llmgate/gate/adapters/litellm_client.py`, `tests/test_architecture.py`, `tests/infra/test_infra_config.py`, `tests/infra/test_workflows.py`, `docs/phases/fase-2/informes/manifest.json` y el código instalado de **LiteLLM 1.114.0** en `.venv/lib/python3.12/site-packages/litellm/`.

## Distinción entre lo comprobado en código y lo supuesto

- **Comprobado en el código del repositorio y en LiteLLM 1.114.0 (`.venv`):**
  - `redacted_standard_logging_payload` (`litellm/litellm_core_utils/redact_messages.py:914-959`) redacta `messages`, `guardrail_information`, `model_parameters` y `response`, pero **no** redacta `error_str`, `error_information` (`error_message`, `traceback`) ni `metadata`.
  - `ArizePhoenixLogger._handle_phoenix_trace` (`litellm/integrations/arize/arize_phoenix.py:375-391`) hereda `OpenTelemetry._record_exception_on_span` (`litellm/integrations/opentelemetry.py:2403-2496`), que llama a `span.record_exception(exception)` y graba `error_message` y `traceback` sin consultar `turn_off_message_logging`; además `litellm/integrations/arize/_utils.py:582,629,645` serializa `metadata` completo y vuelca `user`.
  - `PiiBlockedError` (`src/llmgate/pii/guardrail.py:233`) hereda de `Exception`, fuera de `_PROXY_ONLY_LLM_API_ERRORS = (HTTPException, ProxyException, GuardrailRaisedException)` (`litellm/proxy/utils.py:2048,4968-4975`), por lo que **no** activa `_handle_logging_proxy_only_error` / `async_log_failure_event` (solo activa `async_post_call_failure_hook`).
  - `BudgetExceededError` (422) en `user_api_key_auth` pasa por `auth_exception_handler.py:310` → `post_call_failure_hook(..., error_type=ProxyErrorTypes.auth_error)`, lo que activa **tanto** `_handle_logging_proxy_only_error` (`async_log_failure_event`) **como** `async_post_call_failure_hook`.
  - `LLMGatePiiGuardrail.async_pre_call_hook` (`src/llmgate/pii/guardrail.py:774-784`) ya recibe `user_api_key_dict` (instancia de `UserAPIKeyAuth`, que tiene `key_alias`, comprobado en `litellm/proxy/_types.py`) y `data` (que incluye `litellm_call_id`), y hoy los descarta.
  - `user_api_key_cache` tiene TTL por defecto de **60 s** (`litellm/proxy/proxy_server.py:2621`); `_authoritative_floor_spend` cachea el suelo de gasto de BD en memoria durante **5 s** (`SPEND_DB_FLOOR_CACHE_TTL_SECONDS = 5`, `proxy_server.py:3652,3882`); si `max_budget is None`, `get_current_spend` retorna sin consultar la BD (`proxy_server.py:3737`).
  - `PROXY_BATCH_WRITE_AT` tiene valor por defecto **10 s** (`litellm/constants.py:2101`, `proxy_server.py:3810`): `LiteLLM_VerificationToken.spend` se vuelca por lotes, no síncronamente al cerrar cada petición.
  - `tests/infra/test_infra_config.py:213-224` prohíbe `openrouter/` en `litellm/config.yaml` y restringe `litellm/config.ci.yaml` a un único modelo (`canary-chat`).
  - `tests/test_architecture.py:25` tiene `base = ["llmgate", "gate", "domain"]` cableado en `check_imports`.
  - `docs/phases/fase-2/informes/manifest.json` tiene `model` como lista JSON y 3 ejecuciones con `sha256` idéntico (`50258021748`, `50264172003`, `50264875113`).
- **Supuesto / pendiente de comprobar en T0 (no ejecutable sin Docker/red):**
  - Paquetes `opentelemetry-*` exactos preinstalados en `ghcr.io/berriai/litellm:v1.114.0` (Python 3.13) frente a `.venv` (Python 3.12) y compatibilidad de `psycopg`/`sqlalchemy`/`alembic` con la imagen.
  - Comportamiento exacto en runtime de `Router` con `fallbacks` + `num_retries: 0` + streaming sin `stream_options.include_usage` respecto a cuántos eventos de callback y con qué `litellm_call_id` emite.
  - Consumo real de memoria y tiempo de arranque de `postgres + mock-llm + litellm + litellm-block + phoenix + api` en macOS Intel durante `make smoke`.

---

## Hallazgos (`P0` / `P1` / `P2`)

### P0 · Bloqueantes antes de abrir tickets

1. **[P0 · aplicable-directo] Fuga de errores en bruto, metadatos y `user` en la integración nativa `arize_phoenix` de LiteLLM**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0-CA4, §T3-CA4, §T6-CA2/CA3, §Reglas comunes.
   - **Evidencia:** En `.venv/.../litellm/litellm_core_utils/redact_messages.py:923-959`, `turn_off_message_logging: true` no redacta `error_str`, `error_information` ni `metadata`. En `litellm/integrations/arize/arize_phoenix.py:376,386` y `litellm/integrations/opentelemetry.py:2419-2496`, `ArizePhoenixLogger` ejecuta `span.record_exception(exception)` y graba `error_message` y `traceback` sin filtro. En `litellm/integrations/arize/_utils.py:582,629,645`, vuelca `safe_dumps(metadata)` y `user`. Además, `litellm/config.yaml` no desactiva `LiteLLM_SpendLogs` ni activa `redact_messages_in_exceptions`.
   - **Impacto:** Incumplimiento directo de la invariante 5 y de las reglas comunes del plan si un proveedor devuelve un error que cita texto del prompt/PII o si llegan cabeceras/IP/`metadata`.
   - **Arreglo mínimo:** Descartar desde el diseño (T0/ADR-004/T6) el callback nativo `arize_phoenix` de LiteLLM y construir un emisor OTLP propio con lista blanca estricta alimentado por el mismo evento normalizado de T2/T3. Ampliar T3-CA4 y T6-CA3 para comprobar ausencia de PII/texto/IP también en `LiteLLM_SpendLogs` (o desactivar `disable_spend_logs: true` verificando en T0 que `VerificationToken.spend` no depende de ello) y en los atributos `metadata`/`exception` de Phoenix.

2. **[P0 · escalar] Contradicción entre T8 (modelos reales OpenRouter) y los contratos actuales de `litellm/config.yaml` y `litellm/config.ci.yaml`**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T8-CA1/CA6/CA9, §T2-CA5, §T4-CA4, §Gasto previsto.
   - **Evidencia:** `tests/infra/test_infra_config.py:213-224` prohíbe `openrouter/` en `litellm/config.yaml` (y exige `api_base: http://mock-llm:8080...`) y exige `len(models) == 1` (`canary-chat`) en `litellm/config.ci.yaml`. El plan no especifica dónde viven los dos modelos reales sin fallback de T8 ni cómo se arrancan con el proxy + `llmgate`.
   - **Impacto:** En T8 no es posible configurar los dos modelos reales sin romper `test_infra_config.py` ni alterar el modelo de pruebas local/CI. Además, T2-CA5 («`origin` se deduce del modelo configurado») queda ambiguo si no existe ese fichero de configuración y su test de invariantes (precios en `model_info`, sin fallbacks, `default_on: true`, `num_retries: 0`).
   - **Arreglo mínimo:** Declarar en el plan (ADR-004 y T8) un fichero separado `litellm/config.experiment.yaml` + override `docker-compose.experiment.yml` (usado solo en la ejecución de T8), validado en `test_infra_config.py` con las mismas invariantes de seguridad y precios. Confirmar con el usuario que se acepta añadirlo bajo `litellm/` (con el PR abierto al final del bloque para no multiplicar ejecuciones del canary).

3. **[P0 · aplicable-directo] Huecos de registro y reconciliación de gasto en LiteLLM 1.114.0 (`PROXY_BATCH_WRITE_AT`, `PiiBlockedError` y timeouts cliente vs proveedor)**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0-CA2, §T3-CA1/CA2/CA5, §T4-CA3/CA5, §T8-CA6/CA8.
   - **Evidencia:**
     1. `constants.py:2101`: `PROXY_BATCH_WRITE_AT = 10` s. El gasto en `LiteLLM_VerificationToken.spend` va con hasta 10 s de retraso respecto al fin de la petición. Comparar de inmediato en T4-CA5 o T8-CA6 produce fallos de carrera (y en T8 un `INCONCLUSIVE` falso tras gastar cuota real).
     2. `guardrail.py:233` vs `proxy/utils.py:2048,4968`: `PiiBlockedError` no hereda de `(HTTPException, ProxyException, GuardrailRaisedException)`, así que no entra en `async_log_failure_event` (solo en `async_post_call_failure_hook`). En cambio, `BudgetExceededError` (422) entra en ambos (`auth_exception_handler.py:310`). Sin deduplicación por `litellm_call_id` se duplica el 422; sin `async_post_call_failure_hook` se pierde el bloqueo PII.
     3. En T8, si el cliente HTTP hace timeout antes que LiteLLM/OpenRouter, el proxy puede recibir la respuesta tardía y cargarla en la clave virtual mientras el cliente la clasificó como timeout sin coste conocido y la excluyó de la conciliación de T8-CA6 (o incluso la relanzó).
   - **Impacto:** Riesgo de perder eventos, duplicar filas o invalidar el experimento real T8 por condición de carrera.
   - **Arreglo mínimo:** (a) En T0-CA2 documentar la matriz de hooks (`async_log_success_event`, `async_log_failure_event`, `async_post_call_failure_hook`, `log_*_fallback_event`) y `litellm_call_id` para los 5 casos + streaming sin `include_usage` + embeddings. (b) En T4-CA5 y T8-CA6 esperar explícitamente al volcado de `PROXY_BATCH_WRITE_AT` (o configurar un valor bajo en smoke/experiment y sondear con timeout acotado + tolerancia de redondeo). (c) En T8 fijar el timeout de proveedor en LiteLLM estrictamente menor que el timeout HTTP del cliente, y conciliar `SUM(cost_usd)` de `llm_events` (lado proxy) contra `spend` de LiteLLM.

### P1 · Condiciones importantes antes de abrir tickets

4. **[P1 · aplicable-directo] Las cachés en memoria de LiteLLM (`60 s` de claves y `5 s` de suelo de gasto) vuelven no deterministas las pruebas de caída de PostgreSQL de T3**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0-CA6, §T3-CA3a/3b/3c.
   - **Evidencia:** `proxy_server.py:2621` (`user_api_key_cache` TTL 60 s), `proxy_server.py:3652,3882` (`SPEND_DB_FLOOR_CACHE_TTL_SECONDS = 5`), `proxy_server.py:3737` (`if max_budget is None: return current`). Sin Redis en `docker-compose.yml`, una clave virtual con `max_budget` ya usada en los últimos 5 s sigue recibiendo 200 OK con PostgreSQL parado; una clave sin `max_budget` o `master_key` sigue sirviendo hasta 60 s.
   - **Impacto:** Pruebas *flaky* o falsamente verdes/rojas en `make smoke` (T3-CA3c), y falta de mecanismo determinista para simular el fallo aislado de `llmgate` (T3-CA3a).
   - **Arreglo mínimo:** Concretar en T0-CA6 y T3-CA3c: (1) probar T3-CA3b con clave virtual **con `max_budget`** esperando >5 s (o usando clave sin suelo cacheado) para verificar el 503 de `fail_closed_budget_enforcement`, y documentar la ventana de 5 s; (2) inducir T3-CA3a de forma determinista con `ALTER DATABASE llmgate ALLOW_CONNECTIONS false` + `pg_terminate_backend` sobre `llmgate` (dejando `litellm` operativa) y restaurar `true` para probar la recuperación.

5. **[P1 · aplicable-directo] T0-CA3 renuncia prematuramente a guardar `project_alias` y `call_id` en `pii_events`**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0-CA3, §T1, §T11.
   - **Evidencia:** `src/llmgate/pii/guardrail.py:774-784` ya recibe `user_api_key_dict` (`UserAPIKeyAuth.key_alias`) y `data` (`litellm_call_id`). No hace falta tocar `engine.py`, `recognizers.py`, `validators.py` ni `redact_request`: basta añadir metadatos opcionales en el adaptador `LLMGatePiiGuardrail` (o un sink compuesto) con valor por defecto `None` para preservar 100 % de compatibilidad con los tests de Fase 1.
   - **Impacto:** Sin proyecto ni `call_id`, los bloqueos PII del panel (T11) y del futuro servidor MCP (Fase 4, SPEC §P4) pierden trazabilidad por aplicación (FinRAG vs CampaignPilot).
   - **Arreglo mínimo:** Ajustar T0-CA3 para capturar `key_alias` (con respaldo `unassigned`) y `litellm_call_id` desde `LLMGatePiiGuardrail.async_pre_call_hook` hacia `pii_events`, manteniendo intacto el núcleo puro de Fase 1.

6. **[P1 · escalar] Debilidades metodológicas del experimento T8 (D4): sin suelo de calidad para el modelo grande, ahorro sobre solo puntuadas y «2 de 3» que enmascara inestabilidad**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T8-CA2/CA3/CA4/CA7/CA7c, §Decisiones del usuario (D4).
   - **Evidencia:** Con N=40, 36/40 tiene IC95 % Wilson `[76,9 %, 96,0 %]` (ruido mayor que la brecha permitida de 5 pp). Con `temperature: 0`, 3 repeticiones por caso (240 llamadas) suelen ser muy correlacionadas y triplican el gasto; al mismo tiempo, puntuar «2 de 3» permite aprobar el 100 % de casos con una fiabilidad por llamada de ~67 %. Además: (a) si el modelo grande baja de 36/40 (p. ej. por `content_filter`), la condición `pequeño >= grande - 2` pierde sentido; (b) calcular el ahorro ≥50 % solo sobre repeticiones puntuadas excluye costes y fallos de proveedor del modelo pequeño.
   - **Impacto:** Riesgo de declarar favorable un modelo inestable o con peor coste operativo real, o de gastar la cuota de 2 $ con menos poder estadístico del obtenible.
   - **Arreglo mínimo:** Exigir también ≥90 % al modelo grande (si no, `INCONCLUSIVE` / revisar referencia), medir el ahorro ≥50 % sobre el **coste efectivo por caso resuelto** (incluyendo intentos fallidos con coste conocido) y valorar la alternativa concreta de D4 (más casos × 1 + submuestra de estabilidad, o añadir tope de tasa global de repeticiones aprobadas ≥85 % si se mantiene 40×3).

7. **[P1 · aplicable-directo] Huecos de verificabilidad y casos negativos/frontera en CA de T0b, T1, T5, T7, T10 y `Makefile`**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0b, §T1, §T5, §T7, §T10, §T11; `Makefile:42-46`.
   - **Evidencia:**
     - **T5-CA1/CA2:** LiteLLM `Router` tiene `allowed_fails`/`cooldown_time` (`router.py:103-105`). Si `mock-llm` falla con 503, timeout y conexión rechazada en secuencia, el primario entra en *cooldown* y deja de recibir la llamada en los casos siguientes, rompiendo T5-CA2 («una llamada al primario y una al secundario») salvo que se fijen explícitamente `allowed_fails`/`cooldown_time` en T0 y se controle el estado entre escenarios.
     - **T0b:** faltan casos negativos de validación estática (rechazar secretos, `permissions: write`, `pull_request_target`, acciones sin SHA de 40 hex) y precisar que en Bloque B `web-check` en `Makefile` también valida tipos (`tsc --noEmit` / `npm run typecheck`), porque hoy `Makefile:44` solo ejecuta `npm run lint && npm run build`.
     - **T1:** faltan casos negativos para `origin` nulo/inválido y comprobar que el rol de solo lectura no puede ejecutar `INSERT`/`UPDATE`/`DELETE`/`DDL` en ninguna tabla (incluida `alembic_version`).
     - **T7-CA3:** precisar que la verificación de deriva de tipos TS en `make check` se hace sin red y sin mutar ficheros (generando en memoria/temporal y comparando con el fichero versionado).
     - **T10-CA3:** concretar qué campos vacíos devuelven `[]` frente a `null` (sin confundir `null` con `0`), el tamaño máximo de página exacto y casos negativos (`limit=0`, `limit=-1`, `limit=max+1`, métodos `POST`/`PUT`/`DELETE` → `405`).
   - **Impacto:** Criterios ambiguos para la revisión de Entrega 1 (rojo) y pruebas de fallback rotas por cooldown en T5.
   - **Arreglo mínimo:** Añadir explícitamente esos bordes y negativos en el plan antes de abrir los tickets, y fijar `allowed_fails`/`cooldown_time` en T0-CA5 (en un único bloque `router_settings`, según ADR-001 §3).

8. **[P1 · aplicable-directo] T3 y T8 exceden el tamaño manejable de un ticket SDD+TDD y mezclan responsabilidades coordinación/implementación**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T3 y §T8; `AGENTS.md` §Rutas protegidas y §Flujo.
   - **Evidencia:** T3 agrupa callback + cola acotada + persistencia idempotente + streaming + embeddings + 2 pruebas de caída de BD en smoke + guía. T8 agrupa rutas protegidas (`evals/`, `policies/`, `litellm/config.experiment.yaml`, responsabilidad de coordinación), desarrollo TDD del dominio/runner a 0 € (Worker) y ejecución real de pago ≤2 $ tras permiso del usuario (coordinación).
   - **Impacto:** Alto riesgo de exceder las 2 rondas del cortafuegos o de que una sesión de implementación toque rutas protegidas.
   - **Arreglo mínimo:** Dividir **T3** en **T3a** (callback + cola acotada + persistencia idempotente + chat/stream/embeddings) y **T3b** (pruebas de caída aislada de `llmgate` y de PostgreSQL completo en smoke + guía). Dividir **T8** en **T8a** (coordinación: 40/60 casos en `evals/`, política y `litellm/config.experiment.yaml`), **T8b** (Worker: dominio + runner + relanzamientos + pruebas a 0 € con `mock-llm`) y **T8c** (coordinación tras confirmar saldo/permiso: ejecución real ≤2 $ y publicación).

### P2 · Mejoras de calidad, orden y mantenimiento

9. **[P2 · aplicable-directo] `tests/test_architecture.py` tiene el paquete base cableado a `llmgate.gate.domain`**
   - **Fichero y sección:** `docs/phases/fase-3/plan.md` §Reglas comunes, §T2, §T7; `tests/test_architecture.py:25`.
   - **Evidencia:** `check_imports` resuelve los imports relativos siempre contra `["llmgate", "gate", "domain"]`. Al ampliar el test a `finops` y `readmodels`, los imports relativos se resolverán contra el paquete equivocado.
   - **Arreglo mínimo:** Parametrizar `base_package` en `check_imports` en T2 y decidir explícitamente si `datetime`/`uuid` entran en `STDLIB_PURE` (sin llamadas a reloj `now()`/`utcnow()` en dominio puro).

10. **[P2 · aplicable-directo] Creación de roles de PostgreSQL (T1-CA7) con volumen persistente local (T1-CA8) y cero secretos en Git**
    - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T1-CA7/CA8; `docker/postgres-init/01-dbs.sql`; `docker-compose.yml:12-13`.
    - **Evidencia:** `/docker-entrypoint-initdb.d/` solo corre con volumen vacío, y en `01-dbs.sql` no puede haber contraseñas literales (invariante 8). Si se añade volumen persistente en `docker-compose.yml`, hay que asegurar que `smoke.sh` (`-p llmgate-smoke`) nunca comparta volumen con local (`-p llmgate`) y que los roles reciban credenciales por variables de entorno en un script `.sh` de `postgres-init`, más los `GRANT` en la migración Alembic.
    - **Arreglo mínimo:** Documentar en T1 el uso de `docker/postgres-init/02-roles.sh` parametrizado por env vars (validado por `test_infra_config.py`) y `GRANT` en Alembic, con comprobación de limpieza efímera en `smoke.sh`.

11. **[P2 · aplicable-directo] Idempotencia de importación de `docs/phases/fase-2/informes/` en T9-CA1**
    - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T9-CA1; `docs/phases/fase-2/informes/manifest.json:78,126,144`.
    - **Evidencia:** En `manifest.json`, `model` es un array JSON y 3 runs distintos (`50258021748`, `50264172003`, `50264875113`) comparten exactamente el mismo `sha256` (`90f00e0a...`). Deduplicar por hash del JSON perdería 2 runs reales.
    - **Arreglo mínimo:** Fijar en T1/T9 la clave natural única `(run_kind, external_run_id)` (p. ej. `run_id` de GitHub Actions para Eval Gate y un identificador único para cada experimento).

12. **[P2 · escalar] Dependencias OTel y peso de Phoenix en macOS Intel**
    - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0-CA1/CA4, §T6-CA1; `docker/requirements-pii.txt`; las notas de estado.
    - **Evidencia:** En macOS Intel ya hubo restricciones de wheels; aún es **supuesto** qué versión de `opentelemetry-*` incluye `ghcr.io/berriai/litellm:v1.114.0` y cuánta RAM consume Phoenix junto al resto del stack en `make smoke`.
    - **Arreglo mínimo:** Verificar en T0-CA1/CA4 si la imagen ya incluye `opentelemetry-sdk`/OTLP o usar un emisor OTLP/HTTP JSON ligero sin añadir nuevas deps a `requirements-pii.txt`; limitar memoria/perfil de Phoenix en Compose si ralentiza el smoke local.

13. **[P2 · escalar] Adelantar T0b (`make check` en GitHub) a un mini-PR propio a 0 € antes del Bloque A**
    - **Fichero y sección:** `docs/phases/fase-3/plan.md` §T0b, §Gasto previsto; `.github/workflows/eval-gate.yml:41-54`.
    - **Evidencia:** `.github/workflows/check.yml` y `tests/infra/test_workflows.py` **no** están en `GATE_TRIGGERS` de `eval-gate.yml`, por lo que abrir y fusionar T0b como PR previo cuesta **0 $** y ya protege todo el Bloque A desde el primer PR.
    - **Arreglo mínimo:** Proponer al usuario fusionar T0b antes de abrir la rama `fase-3a-finops`.

---

## Respuestas a «Preguntas para la pre-revisión independiente»

1. **¿Hay un camino por el que una petición gaste sin quedar registrada o se cuente dos veces?**
   - **Sí, gasto sin registro:** (a) cola acotada llena o BD `llmgate` caída mientras la petición real sale al proveedor (T3-CA3a); (b) timeout del cliente HTTP menor que el del proveedor en LiteLLM (OpenRouter cobra la respuesta tardía en el proxy); (c) streaming abortado por el cliente o sin `stream_options.include_usage` (verificar en T0-CA2); (d) `PiiBlockedError` no dispara `async_log_failure_event` (no gasta, pero se pierde el evento si no se captura `async_post_call_failure_hook`); (e) parada abrupta del contenedor `litellm` con cola en memoria sin vaciar.
   - **Sí, doble conteo:** (a) fallback en `Router` si se registran tanto el fallo del primario como el éxito del secundario sin consolidar por `litellm_call_id` + `UNIQUE`; (b) implementar ambos `async_log_failure_event` y `async_post_call_failure_hook` sin deduplicación (un 422 `BudgetExceededError` entra en ambos); (c) doble suma `eval_runs` + `llm_events` si T9-CA5 no se aplica en `readmodels/` (T7) para cubrir también API (T10) y MCP (Fase 4).

2. **¿Puede salir contenido o PII por los callbacks, las trazas, los errores o el export?**
   - **Sí, por 5 vectores comprobados:** (1) `ArizePhoenixLogger` graba `span.record_exception(exception)`, `error_message` y `traceback` sin filtro de `turn_off_message_logging`; (2) `arize/_utils.py:582,629,645` vuelca `metadata` completo y `user`; (3) errores previos al guardrail (422, 400 cuerpo inválido) llevan `request_data["messages"]` sin enmascarar hacia `async_post_call_failure_hook`; (4) `auth_exception_handler.py:267` loguea `requester_ip` y `LiteLLM_SpendLogs` en la BD `litellm` puede almacenar metadatos/errores; (5) en export/API, la lista blanca de T9-CA2 es sólida pero debe aplicarse en `readmodels/` (T7) cubriendo también `value_hashes`, `key_alias`, IP y `eval_runs.metrics`.

3. **¿Qué tickets sobran, son demasiado grandes o dependen de algo posterior?**
   - **No sobra ningún ticket** (todos cubren SPEC §P3 / ADR-001 / ADR-003 / deuda de las notas de estado).
   - **Demasiado grandes:** T3 (partir en T3a y T3b) y T8 (partir en T8a, T8b y T8c).
   - **Orden/dependencias:** (a) T0b aporta más valor si se fusiona antes del Bloque A en un mini-PR a 0 €; (b) la regla de no doble conteo `eval_runs`/`llm_events` de T9-CA5 pertenece a `readmodels/` en **T7**; (c) T8 necesita `litellm/config.experiment.yaml` definido antes de implementar el runner para no chocar con `test_infra_config.py`.

4. **¿Es correcto guardar `pii_events` sin proyecto si el guardrail no lo ofrece?**
   - **No como decisión por defecto.** Comprobado en `src/llmgate/pii/guardrail.py:774` y `litellm/proxy/_types.py`: `async_pre_call_hook` ya recibe `user_api_key_dict` (con `key_alias`) y `data` (con `litellm_call_id`). Se pueden propagar desde el adaptador fino sin refactorizar la lógica pura de la Fase 1 ni romper sus tests. Solo debería quedar `unassigned` cuando se invoque con `master_key` o una clave sin alias.

5. **¿Son fiables las dos pruebas de caída de base de T3, con la caché de claves de LiteLLM de por medio?**
   - **No en su redacción actual.** Por `user_api_key_cache` (60 s) y `SPEND_DB_FLOOR_CACHE_TTL_SECONDS = 5` s (`proxy_server.py:2621,3652,3882`), una clave con `max_budget` calentada hace <5 s seguirá dando 200 OK con PostgreSQL parado, y una clave sin `max_budget` hasta 60 s. Para hacerlas fiables: en T3-CA3b usar clave con `max_budget` y esperar >5 s (o clave fría) para verificar el 503 *fail-closed*; en T3-CA3a cortar únicamente `llmgate` con `ALTER DATABASE llmgate ALLOW_CONNECTIONS false` + `pg_terminate_backend` y restaurar para validar la recuperación.

6. **¿El criterio del experimento es defendible con 40 casos y 2 aciertos de 3?**
   - **Solo parcialmente, y necesita tres ajustes.** (a) Con N=40 el IC95 % de 36/40 es `[76,9 %, 96,0 %]`, mayor que los 5 pp de margen; debe mostrarse el intervalo junto al aviso de tamaño muestral. (b) A `temperature: 0`, 3 repeticiones por caso triplican el gasto con alta correlación y «2 de 3» permite pasar a un modelo que falle 1 de cada 3 peticiones (67 % por llamada); exige al menos una cota sobre el total de repeticiones (≥85 %) o reducir repeticiones para ampliar N. (c) Falta exigir umbral mínimo (≥90 %) también al modelo grande para validar la referencia.

7. **¿Es correcto el nuevo orden del fallback: configuración mínima en T0, registro en T3, presupuesto en T4 y pruebas completas en T5?**
   - **Sí, el orden es acertado.** Desbloquea T0-CA2, la deduplicación de T3 y la verificación de no-fallback ante 422 en T4-CA3. Solo falta añadir en T0-CA5 los parámetros explícitos `allowed_fails` y `cooldown_time` en `router_settings` (ADR-001 §3) para que el cooldown no rompa las pruebas secuenciales de T5-CA2.

8. **¿Deben mantenerse D2, D3 y D4? Da el mejor argumento en contra de cada una y una alternativa concreta.**
   - Desarrollado en la sección siguiente.

9. **¿Las reglas de relanzamiento de T8 pueden sesgar el resultado o superar los 2 $?**
   - **Sesgo:** En calidad puntuada no sesgan (nunca se relanza una respuesta 200, `content_filter`, PII ni presupuesto), pero sí pueden sesgar el ahorro de CA4 y ocultar mala fiabilidad operativa si el modelo pequeño acumula muchos 5xx/429 que se excluyen de las puntuadas. Solución: usar el coste efectivo por caso resuelto (incluidos fallos con coste conocido) y poner un límite máximo de tasa de fallos de proveedor (p. ej. >5 % → `INCONCLUSIVE` o aviso bloqueante).
   - **Superar 2 $:** **Sí puede ocurrir** si (a) un timeout del cliente deja viva una llamada en LiteLLM que luego OpenRouter factura y además se relanza, o (b) hay deriva entre los precios declarados en `model_info` y la factura real de OpenRouter. Solución: timeout del proveedor < timeout del cliente, `reserve()` obligatorio en `CostBreaker` antes de cada relanzamiento, verificación de precios el mismo día de T8c y tope operativo en `1,80 $` (clave virtual + `CostBreaker`) para absorber cualquier margen final dentro de los `2,00 $` reales.

---

## Cuestionamiento de D2, D3 y D4

### D2 · «La petición se sirve si falla la base `llmgate`; no se garantiza si cae PostgreSQL entero»
- **¿La mantendría?** **Sí, manteniéndola acotada y matizada con la caché de 5 s de LiteLLM.**
- **Mejor argumento en contra:** Compartir una única instancia PostgreSQL entre el plano crítico (`litellm`) y la telemetría (`llmgate`) acopla ambos destinos: una fuga de conexiones, consulta pesada de la API o disco lleno desde `llmgate` puede degradar la instancia y provocar 503 *fail-closed* en tráfico legítimo de producción, contradiciendo el espíritu de degradación elegante.
- **Alternativa concreta:** Mantener 1 contenedor PostgreSQL (0 €, ADR-001) pero imponer aislamiento duro de recursos en la BD `llmgate`: `CONNECTION LIMIT` pequeño en los roles `llmgate_writer` (p. ej. 5) y `llmgate_reader` (p. ej. 5), `statement_timeout` corto (p. ej. 2 s) y pool acotado en Python, asegurando que un fallo o pico en `llmgate` nunca agote conexiones de `litellm`.

### D3 · «Datos de demo simulados y etiquetados, sin tocar FinRAG ni CampaignPilot»
- **¿La mantendría?** **Sí.** Es coherente con la invariante 7 (sin acoplar ni poner en riesgo FinRAG y CampaignPilot) y con el coste marginal 0 €.
- **Mejor argumento en contra:** En el panel público (Vercel), 3 de las 5 secciones (presupuesto, fallback y PII) mostrarían datos simulados de `mock-llm`. Un evaluador técnico exigente podría percibirlo como tráfico de laboratorio y no como operación real de las dos aplicaciones que el README cita como clientes.
- **Alternativa concreta:** Sin tocar los repos de FinRAG ni CampaignPilot, ejecutar una **mini-sesión real acotada (≤ 0,05 $)** con un script reproducible del propio `llmgate` que envíe tráfico con los prompts reales de FinRAG y CampaignPilot contra OpenRouter vía proxy (incluyendo 1 PII sintética enmascarada antes de salir y 1 corte real de presupuesto con clave de `0,002 $`), dejando como `simulated` únicamente la caída de proveedor (fallback) y el bloqueo PII de `litellm-block`. Ofrecer al usuario esta opción frente a D3 puro.

### D4 · «40 casos, calidad ≥90 % y brecha ≤5 pp, ahorro ≥50 % en coste medio por caso, 2 aciertos de 3»
- **¿La mantendría?** **No tal cual — requiere ajustes antes de T8.**
- **Mejor argumento en contra:** (1) Con 40 casos, el margen de 5 pp (2 casos) es menor que el error muestral (±8–10 pp); (2) a `temperature: 0`, repetir 3 veces (240 llamadas) gasta presupuesto en repeticiones altamente correlacionadas y la regla «2 de 3» permite aprobar un modelo con 33 % de fallos aleatorios por llamada; (3) no exige umbral mínimo al modelo grande ni incluye costes de intentos fallidos en el cálculo del 50 % de ahorro.
- **Alternativa concreta:**
  - **Opción A (recomendada, más poder estadístico por menos dinero):** **60 casos sintéticos** (30 FinRAG + 30 CampaignPilot) × **1 pasada** (`temperature: 0`) + **submuestra de estabilidad de 10 casos × 3 pasadas** (180 llamadas totales frente a 240), exigiendo además: modelo grande ≥90 %, modelo pequeño ≥90 % y brecha ≤5 pp, estabilidad en submuestra publicada y ahorro ≥50 % sobre **coste efectivo por caso resuelto** (con fallos facturados incluidos).
  - **Opción B (si se prefieren los 40 casos × 3):** añadir 3 guardas obligatorias a D4: (i) modelo grande ≥36/40, (ii) ≥85 % de las 120 repeticiones del pequeño aprobadas, y (iii) ahorro ≥50 % sobre coste total efectivo por caso resuelto.

---

## Comprobación global de criterios de aceptación (`make check` sin red ni gasto)

- **Sin red ni gasto en `make check`:** cumplido en diseño (todo lo de PostgreSQL, proxy, Phoenix y `mock-llm` va a `make smoke`; T8 real es manual con permiso). **Atención:** confirmar en T7-CA4 y T0b-CA3 que `make check` en local nunca invoca `npm install` ni red (solo `npm run lint`, `npm run typecheck`, `npm run build` sobre `node_modules` ya instalados; en GitHub Actions T0b sí usa red únicamente en `uv sync --frozen` y `npm ci`).
- **Huecos de negativos/frontera detectados:** T0b (validación negativa del workflow), T1 (`origin` inválido y escritura prohibida para rol lector), T3 (caída con caché caliente vs fría), T5 (efecto de `cooldown_time`/`allowed_fails`), T7 (deriva TS sin mutar árbol), T8 (umbral mínimo del grande y coste de fallos), T10 (`limit` fuera de rango, métodos no-GET → 405, `null` vs `[]`), T11 (verificación mínima de estados vacío/error y modo estático sin llamadas externas).

---

## Preguntas de desafío

1. **Trazas a Phoenix (T0-CA4 / T6):** Comprobado en el código de LiteLLM 1.114.0 que `ArizePhoenixLogger` vuelca `span.record_exception(exception)` y `metadata` sin filtrar por `turn_off_message_logging`, ¿para qué invertir tiempo en probar la integración nativa de LiteLLM en T0-CA4 en lugar de adoptar directamente un exportador OTLP propio de lista blanca reutilizando el evento normalizado de T2/T3?
2. **Propósito real del experimento T8 (D4):** Con el mismo techo de 2 $, ¿prefieres maximizar rigor estadístico ampliando a 60 casos × 1 pasada + submuestra de estabilidad de 10 × 3 (Opción A), o mantener 40 × 3 asumiendo explícitamente un IC95 % de ~±9 pp y añadiendo las guardas de referencia del grande y ≥85 % de repeticiones?
3. **Auditoría de la BD `litellm` (T3-CA4):** T3-CA4 comprueba cero PII en `llmgate` y en logs, pero LiteLLM mantiene activa por defecto la tabla `LiteLLM_SpendLogs` en la base `litellm`. ¿Vamos a comprobar en T0 si podemos activar `disable_spend_logs: true` sin afectar a `VerificationToken.spend`, o vamos a incluir la BD `litellm` en la comprobación de privacidad de `make smoke`?

