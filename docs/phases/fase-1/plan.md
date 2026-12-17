# Fase 1 · Filtrado PII España — Plan (BORRADOR)

> **Estado:** borrador para pre-revisión del Auditor (`gemini-4-neon-high`). **No se abren tickets** hasta la aprobación del usuario.
> Rama: `fase-1-pii` · Base: ADR-001, ADR-002 · Duración objetivo: 1 semana.

## Objetivo y entregable
Guardrail PII español funcionando dentro de LiteLLM en local, con métricas P/R/F1/FP medidas sobre un dataset sintético de 80–100 textos y umbrales pre-registrados de ADR-002.

## Prerrequisito (T0, carril de infraestructura, sin TDD estricto)
- `pyproject.toml` + `uv.lock` (Python 3.12, ruff, pytest, hypothesis, presidio-analyzer, presidio-anonymizer), estructura `src/llmgate/`, `tests/`, `make check` ejecutando lint + formato + tests. Lo hace el Orquestador (rutas protegidas). Sin modelos spaCy grandes: `NlpEngine` mínimo o reconocedores sin NLP (a verificar con Context7).

## Tickets

### T1 · Validadores puros (Implementador A) · ~250 líneas
Ficheros: `src/llmgate/pii/validators.py`, `tests/pii/test_validators.py`. Skills: ninguna.
- CA1.1 `is_valid_dni`: acepta DNI con letra correcta (mayúscula/minúscula, con o sin guion); rechaza letra errónea, longitud ≠ 9, no numéricos.
- CA1.2 `is_valid_nie`: prefijos X/Y/Z → 0/1/2 + módulo 23; rechaza otros prefijos.
- CA1.3 `is_valid_es_iban`: `ES` + 22 dígitos, admite espacios; `mod 97 == 1`; rechaza país ≠ ES, longitud errónea y control inválido.
- CA1.4 `is_valid_cif`: control dígito/letra según tipo de entidad; rechaza letra de organización inválida.
- CA1.5 `is_valid_es_phone`: 9 dígitos que empiezan por 6/7/8/9 con prefijo `+34`/`0034` opcional.
- CA1.6 Tests de propiedades con semilla fija (`hypothesis`): un generador de identificadores válidos siempre valida; alterar un dígito o la letra de control siempre invalida.

### T2 · Reconocedores Presidio + motor (Implementador A) · ~350 líneas
Ficheros: `src/llmgate/pii/recognizers.py`, `src/llmgate/pii/engine.py`, tests.
- CA2.1 Un reconocedor por entidad (`ES_DNI`, `ES_NIE`, `ES_IBAN`, `ES_CIF`, `ES_PHONE`) + `EMAIL`; un candidato sin validación se **descarta**.
- CA2.2 Contexto en español solo sube la puntuación; nunca crea una detección por sí solo.
- CA2.3 `analyze(text) -> list[Span]` con orden determinista `(start, end, entity)` y resolución de solapes documentada.
- CA2.4 `apply_policy(text, spans, policy) -> Result` con `mask`/`block`; la salida nunca contiene el valor original (test de no fuga con entrada inyectada).
- CA2.5 Frontera: *hard negatives* de ejemplo (`UE 2024/1689`, `CMP-2024-000123`, `1.234,56 €`) → 0 detecciones.

### T3 · Dataset + harness de métricas (Implementador B) · ~400 líneas (dataset aparte)
Ficheros: `evals/pii/dataset.jsonl`, `evals/pii/split.json`, `src/llmgate/pii/metrics.py`, `scripts/pii_eval.py`, tests. El dataset es ruta protegida: lo redacta el worker y lo revisa/commitea el Orquestador.
- CA3.1 80–100 textos, ≥ 25 % *hard negatives*, 50/50 dominios, identificadores sintéticos con checksum válido (verificados por T1 en un test).
- CA3.2 Split fijo con semilla `calibration` 40 % / `test` 60 %; test que comprueba que no hay solape.
- CA3.3 Métricas por *span* exacto y por entidad (P, R, F1, FP en *hard negatives*); denominadores 0 cubiertos.
- CA3.4 `scripts/pii_eval.py --split test` escribe JSON con métricas y veredicto contra `policies/pii.yaml`; test offline.

### T4 · Guardrail LiteLLM + compose mínimo + smoke (Implementador B) · ~300 líneas
Ficheros: `src/llmgate/pii/guardrail.py`, `litellm/config.yaml`, `docker-compose.yml` (litellm + postgres), `policies/pii.yaml`, tests.
- CA4.1 `async_pre_call_hook` enmascara PII en `messages[].content` (str y partes de texto) y deja intactos `response_format`, `tools` y `tool_choice`.
- CA4.2 Con política `block`, la petición se rechaza con motivo y sin eco del texto.
- CA4.3 Registro solo de tipo, recuento, acción y hash.
- CA4.4 `make smoke`: levanta compose con un modelo falso local (sin red), envía 1 texto con DNI y verifica que el proveedor falso recibe `<ES_DNI>`; 0 €.

## Riesgos
- API de `CustomGuardrail` cambia entre versiones de LiteLLM → versión fijada + verificación con Context7.
- Presidio arrastra spaCy pesado → configurar motor sin modelo grande o modelo `es_core_news_sm`.
- Dataset sesgado hacia los propios reconocedores → redactar *hard negatives* antes de implementar T2.

## Cierre de fase
`make check` + `make smoke` → entregable con métricas reales del split `test` → auditoría de Neon (`medium`, worker distinto) → YAGNI → MEMORY + Obsidian → merge con visto bueno.
