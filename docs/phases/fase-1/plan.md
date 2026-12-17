# Fase 1 · Filtrado PII España — Plan (BORRADOR v2)

> **Estado:** revisado tras la pre-revisión del Auditor (`APROBADO CON CONDICIONES`, 2026-12-17) y las decisiones del usuario. **No se abren tickets** hasta la aprobación explícita del usuario.
> Rama: `fase-1-pii` · Base: ADR-001, ADR-002 · Duración objetivo: 1 semana · Módulos activos: ML/LLM/Evaluación y Fuentes externas.

## Objetivo y entregable
Guardrail PII español funcionando dentro de LiteLLM en local, con métricas P/R/F1/FP medidas en el split `test` de un dataset sintético de 80–100 textos frente a los umbrales pre-registrados de ADR-002.

## Orden y dependencias
`T0 → T1 → T2 (dataset) → T3 (reconocedores) → T4 (métricas) → T5 (guardrail) → T6 (imagen + compose + smoke)`. El dataset va **antes** de los reconocedores para que los *hard negatives* no se sesguen hacia la implementación.

## T0 · Base del proyecto (Orquestador, rutas protegidas; carril de infraestructura)
- `pyproject.toml` + `uv.lock` (Python 3.12, ruff, pytest, hypothesis, presidio-analyzer, presidio-anonymizer, spacy), estructura `src/llmgate/`, `tests/`; `make check` con lint + formato + tests.
- `policies/pii.yaml` (acciones, umbrales de score, placeholders) y `policies/gate.yaml` (umbrales de ADR-002) **antes de medir nada**.
- Verificaciones con Context7 y una prueba local mínima: (a) `NlpEngine` sobre `spacy.blank("es")` con el realce por contexto de Presidio; (b) versión de LiteLLM con `fail_closed_budget_enforcement`, `default_on` y `CustomGuardrail`, y que Presidio se instala sobre ella sin conflictos. Resultado anotado en ADR-001.

## T1 · Validadores puros (Implementador A) · ~250 líneas
Ficheros: `src/llmgate/pii/validators.py`, `tests/pii/test_validators.py`.
- CA1.1 `is_valid_dni`: letra correcta en mayúscula o minúscula, separador opcional; rechaza letra errónea, longitud ≠ 9, no numéricos y número `00000000`.
- CA1.2 `is_valid_nie`: X/Y/Z → 0/1/2 + módulo 23, con la misma normalización; rechaza otros prefijos.
- CA1.3 `is_valid_es_iban`: `ES` + 22 dígitos, con o sin espacios, mayúsculas o minúsculas; `mod 97 == 1`; rechaza país ≠ ES, longitud errónea y control inválido.
- CA1.4 `is_valid_cif`: algoritmo AEAT con las tres reglas de control (solo letra, solo dígito o cualquiera); rechaza letras fuera de `ABCDEFGHJNPQRSUVW` y control incoherente con el tipo.
- CA1.5 `is_valid_es_phone`: 9 dígitos que empiezan por 6–9, separadores `3-3-3`/`3-2-2-2`, prefijos `+34`/`0034`/`(+34)`; rechaza `800/900/901/902/905`, longitudes ≠ 9 y separadores mezclados.
- CA1.6 Propiedades con semilla fija (`hypothesis`), **solo para entidades con checksum** (DNI, NIE, IBAN, CIF): lo generado como válido siempre valida, y alterar un dígito o el control siempre invalida.
- CA1.7 Propiedades de `ES_PHONE`: cualquier formato aceptado del mismo número se normaliza al mismo valor, y cualquier longitud ≠ 9 se rechaza.

## T2 · Generador determinista del dataset (Implementador B escribe el script; el Orquestador revisa la salida y hace el commit de `evals/`) · ~350 líneas
Ficheros: `scripts/gen_pii_dataset.py`, `tests/scripts/test_gen_pii_dataset.py`; salida en `evals/pii/dataset.jsonl` y `evals/pii/split.json`.
- CA2.1 80–100 textos multi-entidad, 50/50 por dominio y ≥ 25 % *hard negatives* (lista de ADR-002); identificadores sintéticos validados con T1.
- CA2.2 Soporte mínimo en `test`: ≥ 20 de DNI/NIE/IBAN y ≥ 10 de CIF/PHONE/EMAIL (un test lo comprueba).
- CA2.3 Integridad de offsets: para cada *span*, `text[start:end]` coincide y valida con T1 (excepto PHONE y EMAIL, que se validan por formato).
- CA2.4 Split 40/60 estratificado por dominio y tipo, sin solape, reproducible con la misma semilla (2 ejecuciones dan el mismo hash).

## T3 · Reconocedores Presidio + motor (Implementador A) · ~350 líneas
Ficheros: `src/llmgate/pii/recognizers.py`, `src/llmgate/pii/engine.py`, tests.
- CA3.1 Un reconocedor por entidad con el contrato de `validate_result` de ADR-002 (`False` descarta, `True` → 1,0, `None` para PHONE).
- CA3.2 El contexto solo sube el score de `ES_PHONE`: sin `+34` ni contexto, 0 detecciones; con contexto o prefijo, detección. Un DNI o IBAN inválido junto a palabra de contexto → 0 detecciones.
- CA3.3 `analyze(text)` determinista, con resolución de solapes `(-score, -(end-start), start, end, entity)`: un IBAN no queda partido por un PHONE.
- CA3.4 `apply_policy`: varias entidades en el mismo texto con offsets correctos tras enmascarar; `block` prevalece sobre `mask`; la salida nunca contiene el valor original (test con entrada inyectada).
- CA3.5 Límites de palabra (`REFX1234567L`) y *hard negatives* de ejemplo → 0 detecciones.

## T4 · Métricas + evaluación (Implementador A) · ~300 líneas
Ficheros: `src/llmgate/pii/metrics.py`, `scripts/pii_eval.py`, tests.
- CA4.1 P, R, F1 por entidad y global por *span* exacto; un solape parcial o un tipo erróneo cuentan como FP + FN; denominadores 0 cubiertos.
- CA4.2 FP en *hard negatives* contados aparte.
- CA4.3 `pii_eval.py --split {calibration|test}` (por defecto `calibration`) escribe un JSON con métricas y veredicto contra `policies/gate.yaml`; código de salida `0` = PASS, `1` = FAIL (con un test negativo que fuerza un FAIL).
- **Cierre de T4:** el Orquestador ejecuta `--split test` una vez y anota las cifras reales.

## T5 · Guardrail LiteLLM (Implementador B) · ~300 líneas
Ficheros: `src/llmgate/pii/guardrail.py`, `src/llmgate/pii/audit.py` (*sink* inyectable), tests (sin proxy real).
- CA5.1 Enmascara `content` (str y partes `text`), `tool_calls[].function.arguments`, mensajes `role: "tool"` e `input` de embeddings; deja intactos `image_url`, `response_format`, `tools` y `tool_choice`.
- CA5.2 Con `block`, rechazo con un código de error propio y sin eco del texto; tipos de llamada no soportados → rechazo.
- CA5.3 Auditoría solo de tipo, recuento, acción y hash; sin `PII_HASH_SALT` el guardrail no arranca.

## T6 · Imagen, compose y smoke real (Implementador B en rutas de infraestructura declaradas) · ~250 líneas
Ficheros: `docker/litellm.Dockerfile`, `docker/postgres-init/01-dbs.sql`, `docker-compose.yml`, `litellm/config.yaml`, servicio `mock-llm` (OpenAI-compatible, solo local), `scripts/smoke.sh`.
- CA6.1 `litellm/config.yaml` con `default_on: true`, `turn_off_message_logging: true` y `num_retries: 0`; digest de imagen fijado.
- CA6.2 `make smoke` (0 €, sin red externa): una petición **sin** parámetro `guardrails` y con un DNI → `mock-llm` recibe `<ES_DNI>`; con `block` → `mock-llm` recibe 0 peticiones; los logs del proxy y del *sink* no contienen el DNI original.
- CA6.3 Verificación del contrato de LiteLLM (claves y tipos de la respuesta, `response_format` y `tools` intactos de extremo a extremo).

## Riesgos
- API de `CustomGuardrail` o de config cambia entre versiones → digest fijado + T0 + CA6.3.
- Conflicto de dependencias entre la imagen de LiteLLM y Presidio/spaCy → se resuelve en T0 antes de abrir T1.
- Dataset sesgado → generador antes de los reconocedores + revisión manual del Orquestador.

## Cierre de fase
`make check` + `make smoke` → entregable con métricas reales del split `test` → auditoría de Neon (`medium`, worker distinto) → YAGNI → MEMORY + Obsidian → merge con visto bueno.
