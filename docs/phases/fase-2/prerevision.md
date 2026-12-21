> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

Pre-revisión completada sobre `docs/phases/fase-2/plan.md` (borrador v1) y `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md`, contrastando supuestos contra `AGENTS.md`, `SPEC.md`, las notas de estado, `ADR-001/002`, el código de Fase 1 y LiteLLM 1.114.0 instalado en `.venv`. Se han identificado 3 hallazgos P0 bloqueantes en diseño (tope duro/CI con `services:` y `litellm/config.yaml`, clasificación tri-estado frente al HTTP 422 de `BudgetExceededError` y casos frontera, y bloqueo de PRs + línea base en GitHub Actions), 6 P1 (incluidas 2 decisiones que escalar al usuario) y 2 P2. No se han modificado archivos ni ejecutado commits; corregir los 3 P0 y cerrar las 2 escalaciones antes de abrir T0–T8.

# Veredicto: APROBADO CON CONDICIONES

La dirección general (ADR-003 hexagonal ligera sin refactorizar Fase 1, `CostBreaker` secuencial peor caso, veredicto tri-estado, T1 antes del gate y canary sintético ≤ 12 casos) encaja con `AGENTS.md` y `ADR-001/002`, pero **no se debe abrir ningún ticket** hasta incorporar los 3 `P0` en `plan.md`/`ADR-003` y resolver los 2 puntos `escalar` con el usuario.

---

## Hallazgos P0 (bloqueantes antes de abrir tickets)

### 1. `P0` · `aplicable-directo` · Tope duro ≤ 0,10 $ y arquitectura de CI rotos en `litellm/config.yaml` y GitHub Actions `services:`
- **Evidencia:**
  1. `plan.md` § T7 (l. 51) y § Riesgos (l. 63) plantean *"Postgres + imagen derivada de LiteLLM como servicios"* en GitHub Actions. En GitHub Actions, `services:` **solo acepta imágenes de registro (`image:`) y no soporta `build:`** sobre `docker/litellm.Dockerfile`.
  2. `litellm/config.yaml` (l. 1–30) solo define `mock-chat` y `mock-embed`, **no incluye** `general_settings.fail_closed_budget_enforcement: true`, ni ningún modelo OpenRouter, ni precios por token; además `tests/infra/test_infra_config.py:60` exige que todos los modelos de `litellm/config.yaml` apunten a `http://mock-llm:8080`.
  3. Verificado en LiteLLM 1.114.0 (`budget_reservation.py:335-339`): si el modelo no está en el mapa de costes ni declara `model_info.input_cost_per_token` / `output_cost_per_token`, `estimate_request_max_cost` devuelve `None` y **se omite la reserva previa de presupuesto** (solo queda verificación reactiva post-llamada). Con `fail_closed_budget_enforcement: true` + Postgres (sin Redis), `proxy_server.py:3743-3771` sí re-valida contra el suelo autoritativo de BD y devuelve `503` si BD falla.
  4. Ningún ticket de `plan.md` declara `litellm/config.yaml` ni `docker-compose.yml` como rutas de infraestructura a modificar (regla de `AGENTS.md`).
- **Cambio mínimo propuesto:**
  - En **T7**, sustituir `services:` por `docker compose` dentro del job (mismo mecanismo que `scripts/smoke.sh`, con caché Buildx para `docker/litellm.Dockerfile`). Al terminar el job, Postgres y LiteLLM mueren con el runner; reforzar el ciclo de vida de la clave virtual efímera pasando `duration: "15m"`, `max_budget: 0.10`, `models: ["<modelo-canary>"]` a `POST /key/generate` (con `LITELLM_MASTER_KEY` efímera generada en el job) y `POST /key/delete` en paso `if: always()`.
  - Añadir `general_settings.fail_closed_budget_enforcement: true` en `litellm/config.yaml` (con verificación en `test_infra_config.py`) y crear una config explícita de CI (`litellm/config.ci.yaml` validada por test con las mismas invariantes de `default_on: true`, `turn_off_message_logging: true`, `num_retries: 0`, `fail_closed_budget_enforcement: true`) con el modelo OpenRouter del canary y `model_info.input_cost_per_token` / `output_cost_per_token` fijados. Declarar explícitamente las rutas de infraestructura en T7 y probar en `smoke` (a 0 €, contra `mock-llm` con precios ficticios y clave virtual de `max_budget: 0.000001`) que el corte real de presupuesto salta.

### 2. `P0` · `aplicable-directo` · `BudgetExceededError` devuelve HTTP `422` en LiteLLM 1.114.0 y faltan reglas cerradas de casos frontera en `LlmOutcome`
- **Evidencia:**
  1. Verificado en `.venv/.../litellm/__init__.py:411` y `litellm/exceptions.py:1212`: `budget_exceeded_status_code: int = 422` (no `429` ni `400`). Ni `ADR-002` (l. 65), ni `ADR-003` (l. 28), ni `plan.md` § T4 (l. 40) contemplan HTTP `422`: un cliente que solo clasifique `429/5xx/503` como infraestructura fallará el mapeo de presupuesto agotado.
  2. `ADR-003` (l. 28) y `plan.md` § T4 no especifican los casos frontera deterministas:
     - **HTTP `200` con `{"error": ...}` en el cuerpo** (habitual en OpenRouter ante error upstream), cuerpo no-JSON, `choices` vacío o `finish_reason == "error"`: sin regla explícita caen como `Response` vacía → falso `FAIL` del prompt en lugar de `INCONCLUSIVE`.
     - **Timeout de lectura (`TimeoutError` / `URLError`):** es `InfraError` → `INCONCLUSIVE`, pero el proveedor pudo ejecutar la llamada; si `CostBreaker` no mantiene el peor caso reservado tras un timeout, puede exceder 0,10 $.
     - **Truncado por `max_tokens` (`finish_reason == "length"`):** NO es fallo de infraestructura; es `Response` válida a nivel de transporte que pasa a `score_case` (normalmente `FAIL` si trunca el JSON o una aserción).
     - **JSON inválido en `content`** cuando el prompt define `output_schema`: es `Response` → **`FAIL` del caso** (nunca `INCONCLUSIVE`).
     - **`400` con código del guardrail vs `400` ajeno / `401`/`403`/`404`:** hay que parsear el JSON del error (no un simple `in raw`) y separar `pii_blocked` (resultado evaluable por el caso), `pii_unsupported_call_type` (fallo de contrato *harness* ↔ guardrail), `401/403/408/422/429/5xx` (`InfraError` → `INCONCLUSIVE`), y otros `400/404` (p. ej. `output_schema` o `model` roto por el PR → `FAIL` de contrato de prompt, no `INCONCLUSIVE`).
- **Cambio mínimo propuesto:**
  - Añadir a `ADR-003` y T4 una tabla cerrada y exhaustiva de clasificación de `LlmOutcome` (`Response(content, finish_reason, usage, reported_cost_usd)` | `GuardrailRejection(code)` | `PromptContractError(status, detail)` | `InfraError(kind)`), cubriendo explícitamente HTTP `422`, `200` con `error`/`choices` vacío/`finish_reason="error"`, `finish_reason="length"`, timeouts (manteniendo la reserva en `CostBreaker`) y parseo JSON estricto de `pii_blocked`/`pii_unsupported_call_type`.

### 3. `P0` · `aplicable-directo` · `on.pull_request.paths` + check obligatorio bloquea PRs ajenos; línea base sin productor en `main` y riesgo de forks/envenenamiento
- **Evidencia:**
  1. `plan.md` § T7 (l. 51, 53) y `ADR-002` (l. 58, 66) combinan disparo por `paths` (`prompts/**`, `policies/**`, `src/llmgate/pii/**`) con **check obligatorio en `main`**. En GitHub, un workflow filtrado con `on.pull_request.paths` **no se ejecuta ni reporta estado** en PRs que no tocan esas rutas (p. ej. Fase 3, Fase 4, docs), dejando esos PRs bloqueados indefinidamente en *"Expected — Waiting for status to be reported"*.
  2. `eval-gate.yml` solo declara disparo en PR (`plan.md` l. 51), sin ejecución en `push` a `main` → nunca existe un artefacto verde de `main`, por lo que la línea base siempre estará ausente. Además, si la búsqueda del artefacto no filtra simultáneamente `workflow`, `branch=main`, `event=push`, `conclusion=success` y `head_repository == repo`, un PR o `workflow_dispatch` en otra rama podría sustituir la línea base.
  3. De cara a la apertura pública en Fase 4: en `pull_request` desde un fork, `secrets.OPENROUTER_API_KEY` llega vacío (el gate debe terminar en `INCONCLUSIVE` código 2 limpiamente, y **prohibir `pull_request_target`** con checkout de código del PR para evitar exfiltración del secreto).
- **Cambio mínimo propuesto:**
  - En **T7**: quitar `paths:` del nivel `on.pull_request` y usar un job ligero inicial (`detect-changes`) + un job agregador final (`eval-gate`) como **único check obligatorio** en `main`. Si no cambian las 3 rutas, el job del gate se omite (0 €, ~5 s) y el agregador concluye en `PASS`; si cambian, exige éxito del gate (cualquier `FAIL`/`INCONCLUSIVE` falla el agregador).
  - Para la línea base: ejecutar `eval-gate.yml` también en `push: branches: [main]` filtrado a las mismas rutas (ver escalación P1 #9 sobre el coste por merge), publicando `eval-baseline` (JSON solo métricas) y descargándolo en PR exclusivamente desde runs con `branch=main`, `event=push`, `conclusion=success` del mismo workflow y repo.
  - Fijar `permissions` mínimas (`contents: read`, `pull-requests: write`, `actions: read`), fijar todas las Actions de terceros por SHA de commit, pasar `OPENROUTER_API_KEY` solo al paso del canary y devolver `INCONCLUSIVE` (código 2) si el secreto está ausente.

---

## Hallazgos P1 (necesarios para calidad, costes y fluidez del ciclo SDD/TDD)

### 4. `P1` · `aplicable-directo` · Deriva de precios de OpenRouter y cota de tokens de entrada en `CostBreaker`
- **Evidencia:** `plan.md` § T0 (l. 18) y § T2 (l. 30) dependen únicamente de un precio estático en `policies/gate.yaml` y de "tokens de entrada estimados" sin fórmula definida. Si OpenRouter sube la tarifa del modelo o cobra *reasoning tokens*, el estimador estático subestima el gasto real. Verificado en LiteLLM 1.114.0 (`openrouter/chat/transformation.py:193-268` y `common_request_processing.py:2768`): LiteLLM pide automáticamente `usage.include=true` a OpenRouter y devuelve el coste real facturado en la cabecera HTTP `x-litellm-response-cost`.
- **Cambio mínimo propuesto:**
  - Definir en T2 una cota superior determinista y conservadora en `domain/` sin dependencias pesadas (p. ej. `ceil(len(utf8_bytes) / 2)` + *overhead* fijo por mensaje/esquema, nunca `chars / 4`, que subestima español/JSON) con factor de seguridad explícito en `policies/gate.yaml` (p. ej. `1.25×`).
  - Reconciliar `CostBreaker` tras cada respuesta con `max(reported_cost_usd, worst_case_estimate_floor)` (o el coste real si supera la estimación) y **abortar con `INCONCLUSIVE`** si el coste real de una llamada supera la estimación peor caso pre-registrada por un margen de deriva (p. ej. `> 1.5×`), detectando subidas de precio en la primera llamada.

### 5. `P1` · `aplicable-directo` · ADR-003: contradicción con `llmgate.pii`, `Clock` YAGNI, `PromptSource` acoplado a `git` y test AST incompleto
- **Evidencia:**
  1. `ADR-003` l. 11 dice que el gate consume `src/llmgate/pii/` como una dependencia más, pero l. 24 establece que `application/` **solo** depende de `domain/` y `ports.py`. Si `application/` importa directamente `PiiEngine` (Presidio/spaCy), rompe su propia regla y ralentiza todos los tests de `application/`.
  2. `ADR-003` l. 31 introduce un puerto `Clock` para caducidad de línea base: YAGNI en Fase 2 (la caducidad de artefactos la devuelve GitHub Actions / `BaselineStore -> None`).
  3. `ADR-003` l. 29 mezcla ficheros + subprocesos `git` en `PromptSource` (frágil ante `shallow clone` `fetch-depth: 1` en CI, prompts nuevos/borrados).
  4. `plan.md` § T2 (l. 33) solo exige comprobar imports prohibidos en `domain/` (lista negra), cuando `ADR-003` l. 23–24 define reglas para **`domain/` y `application/`**; además una lista negra deja pasar módulos inesperados (`socket`, `subprocess`, `http`, `importlib`, imports diferidos dentro de funciones).
- **Cambio mínimo propuesto:**
  - Añadir a `ADR-003` un puerto pequeño de 1–2 métodos (`PiiGatePort` / `PiiScanner`, con adaptador sobre `llmgate.pii` y fake trivial en memoria) para que `application/` cumpla estrictamente la regla sin cargar Presidio en tests unitarios.
  - Retirar `Clock` de Fase 2, dejar explícito que `finops/` y `readmodels/` **no** se crean hasta Fase 3, y definir `PromptSource` como lectura de snapshots (`load_head()` / `load_base(ref)` con `fetch-depth: 0` o fetch explícito del `base_sha` en T7).
  - En el test AST (T2): usar **lista blanca de módulos raíz** para `domain/` (stdlib pura + `pydantic` + `jsonschema` si se adopta + `llmgate.<ctx>.domain`) y comprobar también `application/` (solo stdlib pura + `domain/` + `ports.py`), recorriendo todo el AST (`ast.walk`, incluidos imports locales y llamadas a `__import__`/`importlib`).

### 6. `P1` · `aplicable-directo` · Troceado y rutas de infraestructura en T1, T2, T3/T4 y sincronización de `jsonschema`
- **Evidencia:**
  1. **T1 (`plan.md` l. 21–26)** asignado a Implementador A agrupa 5 frentes y ≥ 6 ficheros en 4 zonas: seguridad de `guardrail.py` + `audit.py`, streaming en `docker/mock-llm/server.py` (**ruta de infraestructura `docker/` no declarada**) + `scripts/smoke.py`, `pii_eval.py`/`metrics.py`, `validators.py` (`X0000000`), y campos muertos de `PiiPolicy` en `engine.py` + **`policies/pii.yaml` (ruta protegida)**.
     - *Hallazgo verificado en LiteLLM 1.114.0 para T1:* `litellm_pre_call_utils.py:708-709, 3418-3426` **no limpia claves `litellm_*` arbitrarias del cliente en `metadata`** → hoy un cliente puede enviar `metadata: {"litellm_nota": "12345678Z"}` y saltarse `guardrail.py:149` (`PROXY_METADATA_PREFIXES`). Además `auth_utils.py:570, 906` bloquea `api_base` y `api_key` objeto, pero **no** `api_key` string, `api_version` (query param en `litellm_pre_call_utils.py:3379`) ni `provider_specific_header` (`caller_credential_fields` en `litellm_pre_call_utils.py:3384-3385`), y `x-litellm-num-retries` inyecta `data["num_retries"]` antes del `pre_call_hook` (`litellm_pre_call_utils.py:2312-2314`) mientras los `litellm_params` del deployment aún **no** están en `data` en el `pre_call_hook` (`common_request_processing.py:3823`).
  2. **T2 (`plan.md` l. 28–33)** concentra 5 componentes en un solo ticket de Implementador A (`Verdict`, `CostBreaker` + `hypothesis`, `score_case`, `compare_with_baseline`, test AST), superando fácilmente el umbral de 150 líneas / 2–3 ficheros.
  3. **Paralelismo T3 vs T4 (`plan.md` l. 11, 35, 39):** ambos tickets editan `src/llmgate/gate/ports.py` (no son disjuntos) y T3 ya incluye adaptador de ficheros/git (no es solo dominio puro).
  4. **T0 (`plan.md` l. 19):** si se añade `jsonschema` a `[project.dependencies]`, `docker/requirements-pii.txt` queda desincronizado respecto a `uv.lock` y la imagen derivada.
- **Cambio mínimo propuesto:**
  - Trocear **T1** en **T1a** (seguridad del guardrail: `metadata.litellm_*`, `api_base`/`api_key`/`api_version`/`provider_specific_header`/`num_retries` desde cliente, `requester_metadata` divergente comparando igualdad antes de reusar, auditoría de `unsupported`; asignar a **Implementador B** o A con alcance estricto en `guardrail.py` + `audit.py`), **T1b** (streaming SSE en `docker/mock-llm/server.py` + `scripts/smoke.py`, declarando ruta de infraestructura `docker/mock-llm/`), y dejar los 3 P2 menores aparte (decidiendo campos muertos de `PiiPolicy` en T0 al ser `policies/pii.yaml` ruta protegida, y acotando si `validators.py` rechaza solo `X0000000*` o también `Y0000000*`/`Z0000000*`).
  - Trocear **T2** en **T2a** (`Verdict`, `CostBreaker` + `hypothesis`, test AST) y **T2b** (`score_case`, `compare_with_baseline`, modelos de `GateReport`).
  - Secuenciar `T3 → T4` (o separar `ports/` / asignar un único dueño a `ports.py`) antes de paralelizar.
  - En T0, adoptar explícitamente `jsonschema` (con nota en ADR-003) y regenerar `docker/requirements-pii.txt` si entra en dependencias de runtime (o ponerlo en grupo aparte si solo lo usa el gate en CI, no el contenedor proxy).

### 7. `P1` · `aplicable-directo` · Contrato estricto de privacidad y saneado en comentario PR, informe HTML y logs de CI
- **Evidencia:** `plan.md` § T6 (l. 48) indica *"Nunca incluye texto de entrada con PII ni secretos"*, pero no prohíbe volcar la respuesta cruda del modelo (que podría repetir PII si falla el filtro o alucinar contenido con HTML/JS peligroso) ni trazas de error HTTP con cabeceras/claves. Tampoco se prevé `html.escape` en el HTML autocontenido ni `::add-mask::` en CI para las claves efímeras (`LITELLM_MASTER_KEY`, clave virtual).
- **Cambio mínimo propuesto:**
  - Fijar en T6 que el comentario Markdown (con marcador único `<!-- llmgate-eval-gate -->` para actualización idempotente) y el HTML solo renderizan IDs de caso, versiones de prompt, métricas, nombres de aserciones fallidas, códigos normalizados de error y costes — **nunca** el prompt renderizado, ni el texto de respuesta del modelo, ni cabeceras HTTP.
  - Exigir `html.escape` en todo valor dinámico del HTML, `::add-mask::` en T7 para secretos/claves efímeras y un test en T6 que inyecte PII sintética y un patrón `sk-...` en la entrada/salida/error y verifique que ninguno aparece en el Markdown ni en el HTML.

### 8. `P1` · `escalar` · Pre-registro de `evals/pii/adversarial.jsonl` frente a validadores v1 y diseño del caso canary con PII
- **Evidencia:**
  1. `plan.md` § T0 (l. 17) propone incluir en `evals/pii/adversarial.jsonl` *"CIF en minúsculas, DNI con puntos, IBAN con guiones, teléfonos raros, falsos amigos"* con regla pre-registrada antes de medir. Sin embargo, en el código actual de Fase 1 (`src/llmgate/pii/validators.py:26, 32`), `DNI_PATTERN` **no acepta puntos** (`12.345.678-Z`) e `IBAN_PATTERN` **no acepta guiones** (`ES91-2100-...`). Si T0 pone un umbral bloqueante alto en `adversarial.jsonl` sin ampliar antes la spec, el gate nacerá en rojo; y retocar reconocedores tras medir violaría la regla de no ajustar contra `test`/adversarial.
  2. `plan.md` § T0 (l. 16) pide *"al menos 1 caso con PII en la entrada para comprobar que el modelo nunca la recibe"*. Contra OpenRouter real en CI no existe `/_requests`: depender de que el LLM repita literalmente `<ES_DNI>` es frágil.
- **Cambio mínimo propuesto (decisión del usuario antes de T0):**
  - Elegir explícitamente entre: **(A)** mantener `adversarial.jsonl` en Fase 2 como **0 FP bloqueante en falsos amigos + recall informativo** (sin bloquear por variantes fuera de spec v1 como puntos/guiones), o **(B)** ampliar `ADR-002` + validadores para DNI con puntos / IBAN con guiones y calibrar en `calibration` **antes** de crear y medir `adversarial.jsonl`.
  - Para el caso canary con PII sintética en la entrada, validar que la salida del modelo no contiene el valor en claro ni ninguna PII detectada por `PiiEngine`, y verificar la no-salida hacia el proveedor mediante la auditoría JSON de LiteLLM (`action="mask"`) + `make smoke` (`mock-llm`), no pidiendo eco literal de placeholders. Ampliar `tests/test_policies.py` en T0 como candado de pre-registro de todos los nuevos campos de `policies/gate.yaml` (incluido `≤ 12` casos).

### 9. `P1` · `escalar` · `eval-full.yml` sin dataset completo en el plan y coste en `push` a `main` para la línea base
- **Evidencia:** `plan.md` § T7 (l. 52) crea `.github/workflows/eval-full.yml` (*"`workflow_dispatch`, dataset completo, tope ≤ 0,50 $"*), pero **T0 solo crea `evals/canary/cases.yaml` (12 casos)** y ningún ticket crea un dataset completo (`evals/full/`) ni añade soporte `--suite canary|full` en T5. Por otro lado, generar la línea base de forma segura exige ejecutar el gate en `push` a `main` cuando cambian `prompts/**`/`policies/**`/`src/llmgate/pii/**` (~0,01–0,02 $ por merge de esas rutas).
- **Cambio mínimo propuesto (decisión del usuario antes de T0):**
  - Confirmar **(a)** que el `push` a `main` (solo cuando cambian esas 3 rutas) puede ejecutar el canary para publicar el artefacto `eval-baseline` (coste acotado ≤ 0,10 $, estimado ~0,01–0,02 $/merge), y **(b)** si en T0 se crea un `evals/full/cases.yaml` sintético (p. ej. 24–30 casos, con `--suite canary|full` en T5) para que `eval-full.yml` sea real, o si `eval-full.yml` se pospone hasta crear ese dataset.

---

## Hallazgos P2 (mejoras de coherencia y deuda menor)

### 10. `P2` · `aplicable-directo` · Fuente única de verdad del modelo lógico entre `prompts/*.yaml`, `policies/gate.yaml` y `litellm/config.ci.yaml`
- **Evidencia:** `plan.md` § T0 (l. 15, 18) declara `model` en `prompts/<id>.yaml` y también *"modelo y precio por token del canary en CI"* en `policies/gate.yaml`, sin especificar cómo se enlazan ni qué ocurre si un prompt cambia `model` a un alias no presente en la tabla de tarifas.
- **Cambio mínimo propuesto:** Usar `prompts/<id>.yaml` como fuente del **modelo lógico** (p. ej. `canary-chat`), `policies/gate.yaml` como tabla `model_pricing: {<modelo-logico>: {input_per_token, output_per_token, max_cost_usd}}` (fallo fail-closed del gate determinista si el modelo de un prompt no tiene tarifa declarada) y `litellm/config.ci.yaml` como mapeo de ese modelo lógico al backend OpenRouter.

### 11. `P2` · `aplicable-directo` · Estado desactualizado en `SPEC.md` y las notas de estado
- **Evidencia:** `SPEC.md` l. 3 todavía marca `Estado: Fase 0 (diseño)` y l. 67 apunta solo al borrador de Fase 1; las notas de estado l. 44–45 siguen marcando `Fase 0 — en curso` y `Fase 1 — tickets hechos, falta cierre` en contradicción con l. 7–9.
- **Cambio mínimo propuesto:** Actualizar `SPEC.md` (estado Fase 2 y enlace a `ADR-003` + `docs/phases/fase-2/plan.md`) y podar las notas de estado § Fases en T0.

---

## 3 preguntas de desafío

1. **Barrera real de presupuesto en LiteLLM vs cortacircuitos propio:** En un run secuencial de ≤ 12 casos que tarda ~15–30 s en CI, LiteLLM 1.114.0 vacía `spend` a Postgres en lotes (`PROXY_BATCH_WRITE_AT`), pero reserva y acumula en el contador en memoria dentro del mismo proceso del proxy **solo si** el modelo tiene precios declarados (`budget_reservation.py:335-339`). ¿Cómo vais a demostrar en `make smoke` (a 0 €, sin OpenRouter) que la barrera 1 (clave virtual con `max_budget` + `fail_closed_budget_enforcement: true`) realmente devuelve `422` y bloquea una llamada antes de llegar a `mock-llm`, y no que solo está actuando el `CostBreaker` en Python?
2. **Contratos de fallo cuando un PR rompe el propio prompt:** Si alguien modifica `prompts/finrag.answer.yaml` e introduce un `output_schema` inválido para OpenRouter o un nombre de `model` inexistente, el proxy devolverá HTTP `400` o `404` sin código `pii_blocked`. Si el adaptador clasifica todo error HTTP no-guardrail como `INCONCLUSIVE`, un bug real del prompt quedará camuflado como fallo de infraestructura; si clasifica todo `4xx` como `FAIL`, una clave caducada (`401`/`403`) o presupuesto agotado (`422`) parecerá regresión del prompt. ¿Qué frontera exacta queréis fijar en la tabla de `LlmOutcome` entre `FAIL` de contrato de prompt e `INCONCLUSIVE`?
3. **Cambio de `template`/`model`/`output_schema` vs `canary_cases` y `prompts/` nuevos:** `ADR-002` l. 55 exige subir `version` al cambiar `template`, `model` u `output_schema`, pero ¿qué debe pasar en `check_versioning(base, head)` si un PR (a) añade un prompt nuevo que no existe en `base`, (b) elimina un prompt, (c) modifica solo `canary_cases` o `owner`, o (d) **baja** la versión semver (`1.1.0 -> 1.0.0`) en lugar de subirla? Conviene dejar estas 4 ramas cerradas en T3 antes de escribir los tests en rojo.
