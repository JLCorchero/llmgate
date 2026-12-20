# Fase 3 · Bloque A · Auditoría de cierre

## Resolución
| # | Hallazgo | Resolución |
|---|---|---|
| P1 | `EventRecorder.close()` espera sin límite a un guardado en marcha | Corregido en `86e0ccf`. Reproducido en un test: 15 s con un límite de 0,2 s. En la revisión se vio que el último guardado del propio cierre tenía el mismo problema; también corregido. Lo no confirmado al vencer el plazo cuenta como perdido, aunque llegue después |
| P2-1 | El test de cola llena de Phoenix no distinguía la causa | Corregido: el servidor responde y se exige `entregadas + perdidas = 50`, con 10 entregadas como máximo |
| P2-2 | Un error sin código previo a `pre_call` quedaba como `invalid_request` a coste 0 | Corregido: solo se registran los 4xx |
| P2-3 | Catálogo: el último despliegue ganaba | Corregido: basta uno real para que el modelo cuente como real |
| P2-4a | El error del primario con PII en un fallback con éxito no se probaba | Añadido al smoke (caso 5). No hay fuga: los logs siguen limpios |
| P2-4b | `protobuf` 7.37 en local y 5.29 en la imagen | No se aplica: el smoke prueba la versión de la imagen. Se revisará al actualizar dependencias |

Los tests nuevos de P1, P2-2 y P2-3 fallaban antes del arreglo. `make check` y `make smoke` en verde después. Sin P0, no hace falta segunda ronda.

**Preguntas de desafío**
1. *Atributo interno del exportador de OpenTelemetry:* se mantiene, con la versión fijada y un test que falla si una variable `OTEL_*` cambia el envío.
2. *El panel no sabrá si se perdieron eventos:* pasa al Bloque B; como mínimo, el panel debe decir que las pérdidas solo constan en los logs.
3. *Presupuesto registrado sin clave emitida:* pasa al Bloque B; el panel debe tolerar presupuestos sin actividad.

---

# Informe del auditor


## 1. Veredicto
**APROBADO CON CONDICIONES**

No se han encontrado hallazgos `P0` en privacidad, control de gasto, invariantes de LiteLLM ni disciplina TDD. Queda 1 hallazgo `P1` (`aplicable-directo`) en el cierre concurrente de `EventRecorder` y 4 hallazgos `P2` (3 `aplicable-directo`, 1 `escalar`). Condición de fusión: resolver el `P1` (cierre acotado de `recorder.py` con `drain()` activo).

---

## 2. Hallazgos

### [P1 · aplicable-directo] `EventRecorder.close()` puede quedar bloqueado esperando a `drain()` y exceder los 5 s de cierre de LiteLLM
- **Ficheros y líneas:** `src/llmgate/finops/application/recorder.py` (L35–L81) y `src/llmgate/finops/adapters/litellm_logger.py` (L463–L479).
- **Fallo concreto:** en `async_close_proxy()`, cancelar `self._task` cancela la espera en asyncio pero **no detiene el hilo** que ejecuta `self._recorder.drain()`. `drain()` procesa hasta 100 eventos secuenciales sin comprobar `self._closed` y mantiene `self._drain_lock`. `close()` adquiere `with self._drain_lock:` de forma bloqueante **antes** de fijar `start = clock()`. Con la base lenta (hasta 2 s por operación por `connect_timeout`/`statement_timeout`), `drain()` + la última iteración de `close()` pueden superar los 4,5 s de `TOTAL_CLOSE_DEADLINE_S` y los 5 s de LiteLLM, dejando sin ejecutar `self._tracer.close()` y el aviso final `llmgate_finops_lost`.
- **Comprobación:** verificado por lectura estática de `recorder.py` y `litellm_logger.py` (escenario de BD lenta bajo apagado concurrente deducido del código; no reproducido en Docker).
- **Arreglo mínimo:** en `drain()`, comprobar `self._closed` bajo `self._lock` en cada iteración del bucle para salir tras la escritura en curso; en `close()`, registrar `start = clock()` antes de adquirir `_drain_lock` y usar `acquire(timeout=max(0.0, deadline_s))` (si no se adquiere a tiempo, contabilizar los pendientes o cerrar sin bloquear indefinidamente), con un test unitario que verifique que `close()` respeta `deadline_s` con un `drain()` lento en curso.

### [P2 · aplicable-directo] El test de cola llena de Phoenix no distingue el descarte por cola llena de un cierre por timeout
- **Fichero y líneas:** `tests/finops/test_phoenix_tracer.py` (L532–L550).
- **Fallo concreto:** `test_full_queue_drops_are_counted_and_never_block_emit` usa `_local_otlp_server(block=True)`. Al no confirmarse ningún span (`_delivered == 0`), `lost_count == 50` pasa igual aunque `max_queue_size` fuera 1 000 y no hubiera habido ningún descarte por cola llena.
- **Comprobación:** verificado por lectura del test y de `PhoenixTracer._current_lost_locked` (`_emitted - _delivered` tras `close`).
- **Arreglo mínimo:** liberar `state.release_event` después de emitir los 50 spans (tras esperar `state.request_arrived`) y cerrar con tiempo suficiente para entregar el primer lote, comprobando `0 < len(state.all_spans()) < 50` y `tracer.lost_count == 50 - len(state.all_spans())`, manteniendo la aserción de que `emit` no bloquea.

### [P2 · aplicable-directo] Excepciones sin `status_code` previas a `pre_call` se registran como `invalid_request` (coste 0)
- **Fichero y líneas:** `src/llmgate/finops/adapters/litellm_logger.py` (L411–L416).
- **Fallo concreto:** en la rama no rastreada de `async_post_call_failure_hook`, la condición `(code is None or code < 500)` clasifica cualquier excepción sin atributo `status_code`/`code` (p. ej. un `OperationalError` o `RuntimeError` interno de LiteLLM si la clave estaba en caché) como `invalid_request` con `cost_usd = 0`.
- **Comprobación:** verificado por lectura de `litellm_logger.py` y comprobación con `grep` en `tests/finops/test_litellm_logger.py` de que ningún test depende de `code is None` en esa rama.
- **Arreglo mínimo:** restringir la rama a `code is not None and 400 <= code < 500 and code not in (401, 403)` y añadir un test unitario que verifique que una excepción sin `status_code` previa a `pre_call` no crea fila `invalid_request`.

### [P2 · aplicable-directo] `catalog_from_config` usa «último gana» si un `model_name` tiene varios despliegues
- **Fichero y líneas:** `src/llmgate/finops/adapters/proxy_catalog.py` (L31).
- **Fallo concreto:** si en un YAML futuro hubiera dos entradas con el mismo `model_name`, la primera apuntando a un proveedor real y la segunda a `mock-llm`, `origins[model_name] = origin_for_host(host)` sobrescribiría `"real"` con `"simulated"`. (Hoy no afecta a `config.yaml` ni `config.ci.yaml`, que solo tienen un despliegue por modelo.)
- **Comprobación:** verificado por lectura de `proxy_catalog.py`.
- **Arreglo mínimo:** conservar `"real"` si ya estaba registrado (`if origins.get(model_name) != "real": origins[model_name] = origin_for_host(host)`) y cubrirlo con un test unitario.

### [P2 · escalar] Cobertura de `503pii` en fallback exitoso y deriva de `protobuf` (7.37 local vs 5.29 imagen)
- **Ficheros y líneas:** `src/llmgate/finops/adapters/log_filter.py` (L13), `scripts/smoke.py` (L190–L234) y `pyproject.toml` / `uv.lock` (ruta protegida).
- **Fallo concreto:** (a) `RedactErrorsFilter` solo redacta registros `>= ERROR`; en `smoke.py`, el modo `503pii` solo se prueba cuando fallan primario y secundario (caso 6), no cuando el primario devuelve `503pii` y el secundario responde 200 (caso 5), donde un log `WARNING` del router podría filtrar el cuerpo de error del primario (suposición razonable a verificar en el siguiente smoke). (b) `protobuf` 7.37 en local frente a 5.29 en la imagen mantiene una deriva entre `make check` y el contenedor real.
- **Comprobación:** verificado en `log_filter.py` y `smoke.py`; la deriva de `protobuf` es limitación conocida confirmada.
- **Arreglo mínimo:** usar `503pii` en el primario en el caso 5 de `smoke.py` (sin coste extra) y valorar fijar `protobuf<6` en `pyproject.toml` en el próximo ajuste de dependencias.

### Valoración de limitaciones conocidas
- **«Fallback y corte del secundario» solo con tests unitarios:** aceptable para el Bloque A; cubierto en `test_litellm_logger.py` con la forma observada en LiteLLM 1.114.0 (`observaciones-t0.md`).
- **Descartes por cola llena de Phoenix contados al cerrar:** aceptable en local con tráfico acotado, sujeto a corregir el test (`P2` anterior).
- **`protobuf` 7.37 local vs 5.29 imagen:** aceptable ahora porque el smoke pasó en verde sobre la imagen real, recomendable alinear (`P2 · escalar`).
- **Proxy con `PHOENIX_ADMIN_SECRET`:** aceptable solo mientras Phoenix siga aislado en `127.0.0.1:6006` local y advertido en `docs/guia-phoenix.md`; sería inaceptable si se expusiera fuera de loopback.

---

## 3. Tabla de CA (T0b y T0–T6)

| Ticket | CA | Prueba (fichero y test o paso del smoke) | Estado / huecos |
|---|---|---|---|
| **T0b** | CA1 | `tests/infra/test_check_workflow.py::test_check_identity_and_triggers` (+ negativos) | Cubierto; falla si se añaden `paths` o falta `push`/`pull_request`. |
| **T0b** | CA2 | `test_check_workflow.py::test_check_permissions_read_only`, `test_check_no_secret_references`, `test_check_actions_pinned_to_sha`, `test_check_checkout_without_persisted_credentials` | Cubierto. |
| **T0b** | CA3 | `test_check_workflow.py::test_negative_no_secret_references`, `test_negative_permissions`, `test_negative_identity_and_triggers`, `test_negative_pinned_actions_rejects_non_sha` | Cubierto por separado. |
| **T0b** | CA4 | `test_check_workflow.py::test_check_run_commands_exact`, `test_check_no_continue_on_error_or_if` | Cubierto (`uv sync --frozen`, `make check`, sin `continue-on-error`/`if`). |
| **T0b** | CA5 | `test_check_workflow.py::test_check_independent_from_gate` (+ negativos) | Cubierto. |
| **T0b** | CA6 | Diferido al Bloque B (explícito en el plan). | N/A en Bloque A. |
| **T0** | CA1 | `pyproject.toml`, `uv.lock`, `observaciones-t0.md` §CA1, `make check` | Cubierto. |
| **T0** | CA2 | `docs/phases/fase-3/observaciones-t0.md` §CA2 y §Añadido en T3a | Documentado sobre proxy real. |
| **T0** | CA3 | `observaciones-t0.md` §CA3 + ADR-004 §3 + `test_litellm_logger.py` | Cubierto (UUID propio sobrescribe cliente). |
| **T0** | CA4 | `observaciones-t0.md` §CA4 + `docker-compose.yml` (`768m`, perfil `phoenix`/`smoke`) | Cubierto. |
| **T0** | CA5 | `tests/infra/test_infra_config.py::test_local_config_declares_single_fallback` (+ negativos), `tests/infra/test_mock_llm.py`, `scripts/smoke.py::_check_fallback` | Cubierto. |
| **T0** | CA6 | `observaciones-t0.md` §CA6 + confirmado en `scripts/smoke_outage.py` | Cubierto. |
| **T0** | CA7 | `observaciones-t0.md` §CA7 + `test_finops_proxy_config.py` + `smoke_events.py` | Cubierto. |
| **T1** | CA1 | `tests/finops/test_migrations.py::test_validate_database_url_*` + `scripts/smoke_db.py::_check_migrations` | Cubierto. |
| **T1** | CA2 | `tests/finops/test_migrations.py::test_offline_*` + `scripts/smoke_db.py::_check_migrations` | Cubierto (`downgrade`, `upgrade`, `alembic check`). |
| **T1** | CA3 | `tests/finops/test_tables.py` + `scripts/smoke_db.py::_check_constraints` | Cubierto. |
| **T1** | CA4 | `tests/finops/test_tables.py` (lista blanca exacta de columnas) | Cubierto. |
| **T1** | CA5 | `tests/finops/test_tables.py` + `scripts/smoke_db.py::_check_constraints` | Cubierto. |
| **T1** | CA6 | `tests/finops/test_tables.py` + `scripts/smoke_db.py::_check_constraints` (3 filas con mismo `report_sha256`) | Cubierto. |
| **T1** | CA7 | `tests/infra/test_persistence_infra.py::test_roles_script_*`, `test_migrations.py::test_offline_upgrade_grants_are_exactly_the_approved_ones`, `smoke_db.py::_check_permissions` | Cubierto. |
| **T1** | CA8 | `test_persistence_infra.py::test_compose_uses_named_volume_without_fixed_name_for_postgres`, `test_infra_config.py::test_smoke_script_uses_ephemeral_env_file_and_cleans_up` | Cubierto. |
| **T1** | CA9 | `test_persistence_infra.py::test_roles_script_enforces_limits_and_no_hardcoded_passwords`, `smoke_db.py::_check_timeouts_and_connection_limit` | Cubierto. |
| **T2** | CA1 | `tests/finops/test_event.py` | Cubierto. |
| **T2** | CA2 | `tests/finops/test_attribution.py`, `tests/finops/test_event.py` | Cubierto. |
| **T2** | CA3 | `tests/finops/test_event.py`, `tests/finops/test_budget.py` | Cubierto. |
| **T2** | CA4 | `tests/finops/test_budget.py` | Cubierto (fronteras antes/en/después). |
| **T2** | CA5 | `tests/finops/test_attribution.py`, `tests/finops/test_event.py` | Cubierto (matiz P2 en `proxy_catalog.py`). |
| **T2** | CA6 | `tests/test_architecture.py` | Cubierto (imports relativos por paquete y bloqueo de reloj/UUID). |
| **T3a** | CA1 | `test_tracker.py`, `test_litellm_logger.py`, `scripts/smoke_events.py` | Cubierto. |
| **T3a** | CA2 | `test_tracker.py`, `test_litellm_logger.py`, `test_postgres_store.py`, `scripts/smoke_events.py` | Cubierto. |
| **T3a** | CA3 | `test_litellm_logger.py`, `scripts/smoke_events.py` (caso 8) | Cubierto. |
| **T3a** | CA4 | `tests/pii/test_guardrail_request_sink.py`, `test_pii_event.py`, `test_litellm_logger.py`, `scripts/smoke_events.py` | Cubierto. |
| **T3a** | CA5 | `test_recorder.py`, `test_litellm_logger.py`, `scripts/smoke_events.py --check-shutdown` | Cubierto, con hueco P1 en `close()` con `drain()` activo. |
| **T3a** | CA6 | `test_log_filter.py`, `test_finops_proxy_config.py`, `smoke_events.py::_check_privacy_and_spend_logs`, `smoke.sh` paso 11 | Cubierto (matiz P2: `503pii` en fallback exitoso). |
| **T3b** | CA1 | `test_litellm_logger.py::test_events_wait_for_the_store_and_are_saved_once_on_recovery`, `scripts/smoke_outage.py` (CA1 + `_wait_for_refused_write`) | Cubierto. |
| **T3b** | CA2 | `test_litellm_logger.py::test_proxy_outage_before_pre_call_creates_no_row`, `scripts/smoke_outage.py` (CA2/CA3) | Cubierto. |
| **T3b** | CA3 | `scripts/smoke_outage.py` (caché caliente -> 503 + segunda sonda 503), `docs/guia-caidas-base.md` | Cubierto. |
| **T3b** | CA4 | `scripts/smoke_outage.py` (CA4 sin reiniciar proxy), `docs/guia-caidas-base.md` | Cubierto. |
| **T4** | CA1 | `test_project_budget.py`, `test_create_project_key.py`, `test_litellm_keys.py`, `test_postgres_budgets.py`, `test_project_key.py`, `smoke_budget.py` | Cubierto. |
| **T4** | CA2 | `scripts/smoke_budget.py` (CA2: 10× con `max_tokens: 1`, 422 con 0 llamadas a `mock-llm`, `finrag` 200) | Cubierto; el ajuste de 10× está justificado y prueba tanto aceptación como corte. |
| **T4** | CA3 | `scripts/smoke_budget.py` (CA3: `budget_exceeded` con `fallback_used=false`) | Cubierto. |
| **T4** | CA4 | `tests/infra/test_infra_config.py::test_litellm_pricing_invariants_reject_invalid_model_prices` | Cubierto (11 mutaciones en ambas configs). |
| **T4** | CA5 | `scripts/smoke_budget.py` (CA5: suma `Decimal` vs `spend` de LiteLLM, tolerancia `1e-9`) | Cubierto. |
| **T5** | CA1 | `scripts/smoke_fallback.py` (503, `hang`, puerto `closed`) | Cubierto. |
| **T5** | CA2 | `test_fallback_config.py`, `test_mock_llm_fallback.py`, `scripts/smoke_fallback.py` | Cubierto. |
| **T5** | CA3 | `scripts/smoke_fallback.py` (CA3: subcasos `json` y `tool`) | Cubierto. |
| **T5** | CA4 | `scripts/smoke_fallback.py` (CA4: DNI enmascarado en secundario; IBAN bloqueado con 0 llamadas) | Cubierto. |
| **T5** | CA5 | `scripts/smoke_fallback.py` (CA5: ambos en 503 -> 503 + 1 fila `provider_error`) | Cubierto. |
| **T5** | CA6 | `scripts/smoke_fallback.py` (CA6: pausa tras 3.er fallo, comprobación antes y recuperación después) | Cubierto; margen `COOLDOWN_BEFORE_MARGIN_S = 0.75` adecuado en local (puede ser justo solo bajo carga alta). |
| **T6** | CA1 | `test_phoenix_infra.py::test_compose_defines_phoenix_service_isolated_and_hardened`, `test_persistence_infra.py::test_smoke_ports_do_not_clash_with_local_stack` | Cubierto. |
| **T6** | CA2 | `test_phoenix_tracer.py`, `test_finops_logger_phoenix.py`, `test_phoenix_infra.py::test_litellm_configs_forbid_native_phoenix_and_otel_callbacks` | Cubierto (matiz P2 en test de cola llena). |
| **T6** | CA3 | `scripts/smoke_phoenix.py` (401 sin auth, cruce 1:1 con `llm_events`, API + `/data` sin textos ni secretos) | Cubierto. |
| **T6** | CA4 | `test_phoenix_tracer.py` (servidor caído y colgado), `scripts/smoke_phoenix.py::_check_phoenix_stopped_ca4` | Cubierto. |

---

## 4. Comprobaciones ejecutadas y límites
- **Ejecutado:**
  - `make check` completo (esqueleto e higiene, `ruff check`, `ruff format --check`, `pytest -q`): **OK** (100 % en verde, 168 ficheros formateados).
  - Revisión TDD mediante `git log` y `git diff` entre cada commit `test(...)` y su `feat(...)` de T0b y T0 a T6: todos los tickets tienen `test(...)` previo a `feat(...)` y ningún test se relajó (los ajustes puntuales en T1, T2, T3a.2, T4 y T6 fueron correcciones de regex/precisión de entero, traslado de `catalog_from_config` y monkeypatch de `build_event` porque `prompt_tokens=-1` se normaliza a `None`).
  - Revisión completa de los documentos (`AGENTS.md`, `SPEC.md`, `plan.md`, `ADR-003`, `ADR-004`, `observaciones-t0.md`, `guia-caidas-base.md`, `guia-phoenix.md`), código de producción, migraciones, configuración Compose/LiteLLM, scripts de smoke y tests prioritarios.
- **No ejecutado (por reglas de la auditoría):** `make smoke`, Docker y llamadas de red; la verificación en vivo se basa en la lectura de los scripts de smoke y en la ejecución en verde reportada sobre `db505f5`.

---

## 5. Preguntas de desafío sobre el diseño
1. **`PhoenixTracer` muta un atributo interno del SDK (`exporter._client._headers`):** dado que `opentelemetry-exporter-otlp-proto-http` está fijado a `1.45.2` (y con `protobuf` distinto en local y en la imagen), ¿merece la pena encapsular el envío OTLP o mantener un test de humo de contrato más explícito para evitar que una futura actualización menor de LiteLLM/OTel rompa silenciosamente la neutralización de `OTEL_EXPORTER_OTLP_*`?
2. **Doble vía de aviso de pérdidas (`llmgate_finops_lost` y `llmgate_traces_lost`) sin contador accesible desde BD ni API:** en el Bloque B el panel leerá solo de PostgreSQL; si `llmgate` cae y se llena la cola en memoria, las pérdidas solo quedan en logs del contenedor del proxy. ¿Es aceptable que el panel no tenga indicador de «posibles eventos perdidos» y dependa del contraste manual con `spend` de LiteLLM?
3. **Semántica de `budgets` tras un fallo `KeyNotIssued` (4xx) en `create_project_key`:** al registrar primero en `budgets` y emitir después en LiteLLM, un fallo 4xx deja una fila en `budgets` sin clave activa (se sobrescribe al reintentar). En el Bloque B, cuando la API/panel muestren `budgets` junto con `llm_events`, ¿debería el panel tolerar presupuestos registrados sin actividad o conviene borrar/marcar esa fila si `issue()` devuelve `KeyNotIssued`?
