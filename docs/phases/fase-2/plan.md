# Fase 2 · Plan — Eval Gate en CI (v3)

- **Estado:** v2 tras la pre-revisión independiente `high` (`prerevision.md`: APROBADO CON CONDICIONES, 3 P0 · 6 P1 · 2 P2; todos los `aplicable-directo` incorporados). Decisiones D1 y D2 tomadas por el usuario (§ Decisiones). Pendiente: aprobación del plan. **Sin tickets abiertos.**
- **Fuentes:** ADR-002 Decisión B, ADR-003 (v2), `docs/phases/fase-1/auditoria-fase-1.md`, las notas de estado.
- **Rama:** `fase-2-eval-gate`.

## Objetivo
Un **único check obligatorio** (`eval-gate`) en todos los PR a `main`.
- Si el PR cambia `prompts/**`, `policies/**` o `src/llmgate/pii/**`:
  1. gate determinista sin LLM (0 €);
  2. canary de **máximo 12 casos** con **tope duro ≤ 0,10 $**;
  3. veredicto `PASS`/`FAIL`/`INCONCLUSIVE` (0/1/2);
  4. comentario único en el PR con el diff frente a la línea base de `main`, más un informe HTML como artefacto.
- Si no cambia ninguna de esas rutas, el check pasa en segundos y a 0 €.
- Demo: un PR real que empeora un prompt y queda bloqueado.

## Orden y dependencias
`T0 → T1a → T1b → T1c → T2a → T2b → T3 → T4 → T5 → T6 → T7 → T8`
- T1a (seguridad) va antes que todo el gate. T2a/T2b son dominio puro y pueden solaparse con T1b (ficheros disjuntos).
- `ports.py` tiene un solo dueño por ticket: T3 lo crea (`PromptSource`, `BaselineStore`, `PiiScanner`) y T4 añade `LlmClient`; **T3 y T4 no van en paralelo**.

## T0 · Contratos y datos pre-registrados (coordinación, rutas protegidas)
- ADR-003 aceptado; anexo de ADR-002 con los cambios de Fase 2 (tabla de `LlmOutcome`, check agregador, línea base).
- `prompts/`: **2 prompts reales**, `finrag.answer` (respuesta con citas, `output_schema` JSON) y `campaignpilot.copy`. `model` = **modelo lógico** (p. ej. `canary-chat`).
- `evals/canary/cases.yaml`: **12 casos en total** (6 + 6), sintéticos, con `max_tokens` y aserciones deterministas por caso.
  - Al menos 1 caso con PII sintética en la entrada. Se aserta que **la salida no contiene ese valor ni ninguna PII que detecte `PiiEngine`**; nunca se pide eco de `<ES_DNI>`.
  - Que la PII no llega al proveedor lo prueban la auditoría `action="mask"` y `make smoke`.
- `evals/pii/adversarial.jsonl` (manual, sintético): **0 FP bloqueante** en falsos amigos; recall **informativo** (no bloquea) en variantes fuera de la spec v1 (DNI con puntos, IBAN con guiones, CIF en minúsculas…). Regla pre-registrada en `policies/gate.yaml` antes de medir (D1).
- `policies/gate.yaml`:
  - umbrales del canary, tolerancia frente a la línea base y tope por ejecución;
  - **`model_pricing: {<modelo lógico>: {input_per_token, output_per_token}}`**: un prompt cuyo modelo no tenga tarifa → `FAIL` del gate determinista;
  - `cost_safety_factor` (p. ej. 1,25) y `price_drift_abort` (p. ej. 1,5×).
- `tests/test_policies.py`: candado de pre-registro de todos los campos nuevos (incluido `≤ 12` casos y tope `≤ 0,10 $`).
- Dependencia `jsonschema` (valida `output_schema`):
  - va en el **grupo `gate`/dev**, no en el runtime del proxy;
  - `docker/requirements-pii.txt` no cambia, y un test lo comprueba;
  - nota en ADR-003.
- Campos muertos de `PiiPolicy` (`policies/pii.yaml`, protegida): decidir aquí usarlos o retirarlos.
- P2 de estado: `SPEC.md` (estado, enlaces a ADR-003 y a este plan) y poda de las notas de estado.

## T1a · Seguridad del guardrail (Implementador B; carril completo, ficheros críticos: `guardrail.py`, `audit.py`)
Verificado por la pre-revisión en LiteLLM 1.114.0:
- `metadata` del cliente con claves `litellm_*` u otros prefijos del proxy (LiteLLM no las limpia): **escanear** las que no sean del conjunto fijo inyectado por el proxy (o rechazarlas). Caso de regresión: `metadata: {"litellm_nota": "12345678Z"}`.
- **Credenciales y destino enviados por el cliente:**
  - `api_key` (str), `api_version`, `provider_specific_header` → **rechazar**;
  - `api_base` ya lo bloquea LiteLLM (un test lo fija igualmente);
  - `num_retries` en `data` → **rechazar** si es ≠ 0 (invariante `num_retries: 0`). Lo inyecta la cabecera `x-litellm-num-retries` antes del `pre_call`.
- `requester_metadata` divergente de `metadata`: escanear por separado cuando no sean iguales (sin doble conteo cuando sí lo sean).
- Auditar también los rechazos `unsupported` (evento sin valores, solo código y tipo de llamada).

## T1b · Streaming en el smoke (Implementador A; infraestructura declarada: `docker/mock-llm/`)
- `docker/mock-llm/server.py` con SSE mínimo.
- `scripts/smoke.py` con dos pasos nuevos: `stream: true` (DNI enmascarado en `/_requests`) y `stream_options`.
- P2 menores de Fase 1 en el mismo ticket, solo si caben (≤ 150 líneas); si no, carril rápido aparte:
  - aviso de soporte 0 en `pii_eval`;
  - NIE `X0000000` (acotar: `X/Y/Z` + `0000000`).

## T1c · Fronteras de los reconocedores: `_` como separador (Implementador A; carril completo, fichero crítico `recognizers.py`)
- Decisión del usuario (B1) y especificación en el anexo «Fronteras de los reconocedores» de ADR-002.
- **Fuente:** `prerevision-fronteras-pii.md`.
- **Tests en rojo:** los casos y las 6 mutaciones de su § P2.
- **Ficheros:** el único fichero de producción es `recognizers.py`, y los tests van en `test_recognizers.py`, `test_engine.py` y `test_guardrail.py`, este último solo para la integración.
- **Medición:** se mide en `calibration` antes y después del cambio, nunca en `test` ni en el adversarial.
- Va antes de T5.

## T2a · Dominio: veredicto, coste y arquitectura (Implementador A) — `src/llmgate/gate/domain/`
- `Verdict` tri-estado con códigos desde `policies/gate.yaml`.
- `CostBreaker`, secuencial y fail-closed:
  - cota de entrada determinista y conservadora: `ceil(bytes_utf8 / 2)` + overhead fijo por mensaje y por esquema, × `cost_safety_factor` (nunca `chars / 4`);
  - `allow(next_call)` es falso **antes** de que el peor caso acumulado rebase el tope;
  - tras cada llamada reconcilia con `max(coste_real, peor_caso)`;
  - si el coste real supera `price_drift_abort` × la estimación, aborta con `INCONCLUSIVE`;
  - un timeout **mantiene la reserva** del peor caso.
- Propiedades con `hypothesis`: nunca se supera el tope.
- **Test de arquitectura por AST** con **lista blanca** de módulos raíz:
  - `domain/`: stdlib pura sin E/S + `pydantic` + `llmgate.gate.domain`;
  - `application/`: lo mismo + `llmgate.gate.ports`;
  - recorre todo el AST (`ast.walk`: imports locales, `__import__`, `importlib`).

## T2b · Dominio: puntuación, comparación e informe (Implementador A)
- `score_case` (esquema, campos, contiene/no contiene, sin PII vía `PiiScanner`).
- `compare_with_baseline`: diff por métrica y por caso con tolerancia; sin línea base → solo umbrales absolutos (marcado).
- Modelos de `GateReport`.

## T3 · Registro de prompts (Implementador A) — dominio + `ports.py` + adaptador de ficheros
- Modelo Pydantic de `prompts/<id>.yaml`.
- `PromptSource` lee snapshots: `load_head()` y `load_base(ref)`. El adaptador de git solo lee un `base_sha` ya traído (en CI, `fetch-depth: 0` o fetch explícito en T7).
- `check_versioning(base, head)`, con todas sus ramas cerradas en los tests en rojo:
  - cambiar `template`, `model` u `output_schema` sin subir `version` → fallo;
  - **bajar** la versión → fallo;
  - prompt nuevo → válido si la versión es ≥ `1.0.0`;
  - prompt eliminado → permitido y anotado en el informe;
  - cambiar solo `canary_cases`/`owner` → no exige subir versión.
- `ports.py`: `PromptSource`, `BaselineStore`, `PiiScanner` (adaptador sobre `llmgate.pii`) y sus fakes.

## T4 · Puerto `LlmClient` y adaptador (Implementador B)
- `LlmClient` + `FakeLlmClient` programable + adaptador real (stdlib) contra la API OpenAI-compatible del proxy.
- Implementa la **tabla cerrada de `LlmOutcome` de ADR-003**; cada fila lleva su test, incluidos `422`, `200` con `error`, `choices` vacío, `finish_reason` `error`/`length`, cuerpo no JSON, timeout, `401/403`, `400/404` de contrato del prompt y `pii_blocked`/`pii_unsupported_call_type` parseados del JSON.
- Lee el coste real de la cabecera `x-litellm-response-cost`.
- Sin cabecera `x-litellm-num-retries` ni campo `num_retries` (test).
- Prueba contra el proxy real en el smoke (`mock-llm`), 0 €.

## T5 · Caso de uso `run_gate` + CLI (Implementador B) — `application/` + `scripts/eval_gate.py`
- Gate determinista (prompts + métricas PII en `test` + 0 FP en el adversarial) → canary secuencial con `CostBreaker` → `GateReport` → veredicto y código de salida.
- Sin la clave del proveedor (`OPENROUTER_API_KEY` ausente, p. ej. PR desde fork) → `INCONCLUSIVE` (2) limpio.
- Solo `--suite canary` (D2-b). Tests unitarios solo con fakes.

## T6 · Informe y comentario (Implementador A)
- Comentario Markdown con marcador único `<!-- llmgate-eval-gate -->` (actualización idempotente) e informe HTML autocontenido.
- **Contrato de salida:** solo IDs de caso, versiones de prompt, métricas, nombres de aserciones fallidas, códigos de error normalizados y costes. **Nunca** el prompt renderizado, la respuesta del modelo ni cabeceras HTTP.
- `html.escape` en todo valor dinámico.
- Test que inyecta PII sintética y un patrón `sk-…` en entrada, salida y error, y comprueba que no aparecen en el Markdown ni en el HTML.

## T7 · CI (Implementador B; infraestructura declarada: `.github/workflows/`, `litellm/config.ci.yaml`, `litellm/config.yaml`, `docker-compose.yml` si hace falta)
- **`eval-gate.yml`:**
  - **Disparo:** `pull_request` a `main` **sin filtro `paths`**.
  - **Jobs:**
    - job `detect-changes`;
    - job `gate`, que solo corre si cambian las 3 rutas;
    - **job agregador `eval-gate`** (único check obligatorio), que pasa si `gate` se omite y exige su éxito si corre.
  - **Runtime:**
    - LiteLLM y Postgres con **`docker compose` dentro del job**, como en `scripts/smoke.sh`, con caché Buildx (no `services:`, que no admite `build:`);
    - master key efímera aleatoria.
  - **Clave virtual del canary:** `POST /key/generate` con `max_budget: 0.10`, `duration: "15m"` y `models: [<modelo lógico>]`; `POST /key/delete` en un paso con `if: always()`.
  - **Secretos y permisos:**
    - `::add-mask::` para la master key y la clave virtual;
    - `OPENROUTER_API_KEY` solo en el paso del canary;
    - `permissions` mínimas (`contents: read`, `pull-requests: write`, `actions: read`);
    - Actions de terceros fijadas por SHA;
    - **prohibido `pull_request_target`**.
  - **Línea base:** se descarga solo de runs del mismo workflow y repo con `branch=main`, `event=push` y `conclusion=success`. Disparo adicional en `push` a `main` **solo si cambian las 3 rutas** (D2-a), que publica el artefacto `eval-baseline` (JSON solo con métricas).
- **`litellm/config.ci.yaml`:**
  - el modelo lógico mapeado a OpenRouter, con `model_info.input_cost_per_token`/`output_cost_per_token` fijados (sin ellos LiteLLM se salta la reserva previa de presupuesto);
  - mismas invariantes que la config local (`default_on`, `turn_off_message_logging`, `num_retries: 0`) más `general_settings.fail_closed_budget_enforcement: true`;
  - las comprueba `tests/infra/test_infra_config.py`, que se amplía para aceptar el proveedor real solo en este fichero.
- **`litellm/config.yaml` local:** `fail_closed_budget_enforcement: true` + precios ficticios en `mock-chat`. **El smoke prueba la barrera 1**: una clave virtual con `max_budget` mínimo recibe un `422` de LiteLLM sin que la petición llegue a `mock-llm` (`/_requests`), con independencia del `CostBreaker`.
- `eval-full.yml`: **pospuesto a pre-release** (D2-b).
- **Acciones del usuario:**
  - crear la clave de OpenRouter de CI con límite de crédito;
  - añadir el secreto `OPENROUTER_API_KEY`;
  - marcar `eval-gate` como check obligatorio en `main`.

## T8 · Demo y cierre (coordinación + usuario)
- PR real que empeora un prompt → `eval-gate` en rojo y merge bloqueado; enlace en el README.
- Cierre: entregable, auditoría independiente `medium` en una sesión distinta, YAGNI, notas de estado, merge con visto bueno.

## Decisiones del usuario (2026-12-17)
- **D1 · Conjunto adversarial:** 0 FP bloqueante en falsos amigos; recall informativo en variantes fuera de la spec v1. Ampliar formatos (puntos, guiones) queda como mejora documentada, con ADR y calibración previa si se aborda.
- **D2-a · Línea base:** canary también en `push` a `main` cuando cambian las 3 rutas (~0,01–0,02 $ por merge, tope 0,10 $).
- **D2-b · Dataset completo:** `eval-full.yml` y su dataset sintético (~24–30 casos) se posponen a pre-release (antes del cierre público).

## Coste
- `make check` y smoke: 0 €.
- CI: ≤ 0,10 $ por PR que active el canary, con 3 barreras comprobadas:
  1. clave virtual con presupuesto y `fail_closed_budget_enforcement`;
  2. `CostBreaker` propio;
  3. límite de crédito de la clave de CI.
- Saldo de OpenRouter ~3,32 $; la recarga de 4–5 $ antes de la Fase 3 requiere confirmación.

## Riesgos
- **Tiempo de CI** construyendo la imagen derivada: caché Buildx; si supera ~5 min, se valora publicar la imagen en GHCR con ADR.
- **Variabilidad del modelo:** aserciones deterministas tolerantes al formato; `INCONCLUSIVE` nunca aprueba.
- **Minutos de Actions** en repo privado (plan Free): el check pasa rápido cuando no cambian las 3 rutas.

## Fuera de alcance
LLM-juez, dataset completo en cada PR, caché semántica, panel (Fase 3), contextos `finops/` y `readmodels/` (Fase 3), refactor de la Fase 1.
- **D3 · Disparadores del gate en CI (2026-12-18):** el job `gate` corre si cambian `prompts/`, `evals/`, `policies/` **o** el código que decide el veredicto: `src/llmgate/gate/`, `src/llmgate/pii/`, `litellm/`, `scripts/eval_gate.py`, `scripts/canary_key.py`, `docker/`, `docker-compose*.yml` y el propio workflow. Así ningún cambio del gate o del filtro PII se fusiona sin ejecutarlo. El coste sigue acotado a ~0,005 $ por ejecución, con el tope de 0,10 $.
- **D4 · Filtro de contenido del proveedor (2026-12-18):** paso 1, `content_filter` cuenta como caso fallido con estado propio y el canary continúa, con una ejecución real después (ticket T7c). Paso 2, solo si persiste el bloqueo: proveedor de OpenRouter sin ese filtro o cambio de modelo, con visto bueno. Ver la enmienda de ADR-003.
- **D5 · Prompt `campaignpilot.copy` 1.0.1 (2026-12-18):** la primera ejecución completa con `ministral-14b-2512` dio 10/12 (`FAIL`): `campaign-01` superó el límite de `cta` y `campaign-03` el de `headline`. El usuario aprueba corregir el prompt con reglas generales de longitud, sin tocar casos, límites ni umbral. **Criterio fijado antes de medir:** un solo cambio y una ejecución; si aprueba, se repite una vez sin cambios para descartar el azar y se informan ambos resultados; si falla, se consulta antes de volver a retocar.
  - **Resultado de D5:** mismo commit, dos ejecuciones `PASS`: 11/12 (falló `campaign-06`, que no nombró el producto) y 12/12. Los dos casos de longitud pasaron en ambas. El resultado varía entre ejecuciones aun con `temperature: 0`: el margen real es de un caso.
- **D6 · Check obligatorio (2026-12-18):** se activa cuando el repo sea público; el plan actual de GitHub no lo permite en repos privados. Hasta entonces no se fusiona con `eval-gate` en rojo.
- **Supuesto de seguridad del workflow:** `OPENROUTER_API_KEY` es accesible al código de cualquier rama del propio repo (los forks no la reciben). Se acepta por ser un repo unipersonal y una clave exclusiva de CI con límite de crédito. Revisar si entran colaboradores o al hacerlo público.
