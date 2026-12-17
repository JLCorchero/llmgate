# Fase 2 · Plan — Eval Gate en CI (borrador v1)

- **Estado:** borrador, pendiente de pre-revisión del Auditor (Neon `high`) y aprobación del usuario. **Sin tickets abiertos.**
- **Fuentes:** ADR-002 Decisión B (diseño del gate), ADR-003 (arquitectura hexagonal ligera), `docs/phases/fase-1/auditoria-fase-1.md` (pendientes aplazados), `MEMORY.md`.
- **Rama:** `fase-2-eval-gate`.

## Objetivo
Un check obligatorio en los PR que cambian `prompts/**`, `policies/**` o `src/llmgate/pii/**`: gate determinista sin LLM (0 €) → canary de **máximo 12 casos** con **tope duro ≤ 0,10 $** por ejecución → veredicto `PASS`/`FAIL`/`INCONCLUSIVE` (0/1/2) → comentario único en el PR con el diff frente a `main` + informe HTML como artefacto. Demo: un PR real que empeora un prompt y queda bloqueado.

## Orden
`T0 → T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8`. T1 (seguridad pendiente de Fase 1) va antes que el gate. T2–T3 son dominio puro y pueden ir en paralelo con T4 si los ficheros son disjuntos.

## T0 · Contratos y datos pre-registrados (Orquestador, rutas protegidas)
- ADR-003 aceptado; ADR-002 con anexo de Fase 2 si cambia algo.
- `prompts/` con **2 prompts reales**: `finrag.answer` (respuesta con citas, `output_schema` JSON) y `campaignpilot.copy` (copy de campaña con estructura fija). Esquema `prompts/<id>.yaml` de ADR-002 B.
- `evals/canary/cases.yaml`: **12 casos en total** (6 + 6), sintéticos, sin PII real; cada uno con entrada, `max_tokens`, aserciones deterministas (esquema, campos, contiene/no contiene, ausencia de PII en la salida) y al menos 1 caso con PII en la entrada para comprobar que el modelo nunca la recibe.
- `evals/pii/adversarial.jsonl`: conjunto adversarial **manual** pequeño (CIF en minúsculas, DNI con puntos, IBAN con guiones, teléfonos raros, falsos amigos), con su regla pre-registrada en `policies/gate.yaml` **antes de medir** (compromiso de ADR-002, anexo del split).
- `policies/gate.yaml`: umbrales del canary (aserciones mínimas por caso, tolerancia frente a la línea base), modelo y precio por token del canary en CI.
- Dependencia nueva solo si hace falta para validar `output_schema` (`jsonschema`), con nota en ADR.

## T1 · Deuda de seguridad de Fase 1 (Implementador A; carril completo, ficheros críticos)
- `api_base`, `api_key`, `api_version` y `provider_specific_header` en el cuerpo de la petición: verificar en LiteLLM 1.114.0 si el cliente puede fijarlos; si sí, rechazarlos en el guardrail cuando vienen del cliente.
- Claves `litellm_*` enviadas por el cliente en `metadata` y `requester_metadata` divergente de `metadata`: decidir y probar.
- Auditar también los rechazos `unsupported` (evento sin valores).
- Smoke con **streaming** (`mock-llm` con SSE mínimo).
- P2 menores: aviso de entidades sin soporte en `pii_eval`, campos muertos de `PiiPolicy` (usar o retirar con ADR), NIE `X0000000`.

## T2 · Dominio del gate (Implementador A) — `src/llmgate/gate/domain/`
- `Verdict` tri-estado con códigos de salida desde `policies/gate.yaml`.
- `CostBreaker`: acumulador peor caso (precio × `max_tokens` + tokens de entrada estimados); `allow(next_call)` falso **antes** de rebasar el tope; propiedades con `hypothesis` (nunca se supera el tope, secuencial).
- `score_case`: puntuación determinista de un caso a partir de la salida y sus aserciones.
- `compare_with_baseline`: diff por métrica y por caso con tolerancia; sin línea base → solo umbrales absolutos (marcado en el informe).
- Test de arquitectura (AST): `domain/` sin imports prohibidos.

## T3 · Registro de prompts (Implementador A) — `domain/` + `ports.py` + adaptador de ficheros/git
- Modelo Pydantic de `prompts/<id>.yaml`; `check_versioning(base, head)`: cambiar `template`, `model` u `output_schema` sin subir `version` → fallo del gate determinista. Fake en memoria para los tests.

## T4 · Puerto `LlmClient` y adaptadores (Implementador B)
- `ports.py` con `LlmClient`; `FakeLlmClient` programable; adaptador real contra la API OpenAI-compatible del proxy (stdlib).
- Clasificación de resultados: respuesta · rechazo del guardrail (código en el cuerpo) · fallo de infraestructura (`INCONCLUSIVE`). Sin cabeceras ni cuerpo que alteren reintentos (`x-litellm-num-retries`, `num_retries`) — test que lo comprueba (ADR-001, límite 3).
- Prueba contra el proxy real en el smoke (`mock-llm`), 0 €.

## T5 · Caso de uso `run_gate` + CLI (Implementador B) — `application/` + `scripts/eval_gate.py`
- Orquesta: gate determinista (prompts + métricas PII en `test` + conjunto adversarial) → canary secuencial con `CostBreaker` → `GateReport` → veredicto y código de salida.
- Tests unitarios solo con fakes (0 €, sin red).

## T6 · Informe y comentario (Implementador A)
- Markdown del comentario (diff frente a la línea base, casos que cambian, coste real y peor caso) e informe HTML autocontenido (stdlib). Nunca incluye texto de entrada con PII ni secretos.

## T7 · Workflows de CI (Implementador B, rutas de infraestructura declaradas)
- `.github/workflows/eval-gate.yml`: disparo por rutas; job con Postgres + imagen derivada de LiteLLM como servicios; clave virtual efímera con `max_budget ≤ 0,10 $`; secreto `OPENROUTER_API_KEY` solo en este workflow; línea base desde el artefacto del último run verde de `main`; comentario único actualizado; artefacto HTML.
- `.github/workflows/eval-full.yml`: `workflow_dispatch`, dataset completo, tope ≤ 0,50 $.
- **Acciones del usuario:** crear la clave de OpenRouter de CI con límite de crédito, añadir el secreto y marcar el check como obligatorio en `main`.

## T8 · Demo y cierre (Orquestador + usuario)
- PR real que empeora un prompt → check en rojo y merge bloqueado; enlace en el README.
- Cierre de fase: entregable, auditoría Neon `medium` en worker distinto, YAGNI, MEMORY + Obsidian, merge con visto bueno.

## Coste
- `make check`: 0 € (fakes). Smoke: 0 € (`mock-llm`). CI: ≤ 0,10 $ por PR que active el canary, con 3 barreras (clave virtual, cortacircuitos propio y límite de crédito de la clave de CI). Saldo actual de OpenRouter ~3,32 $: suficiente para desarrollar el gate y la demo; la recarga de 4–5 $ sigue prevista antes de la Fase 3 y requiere confirmación.

## Riesgos
- CI con Postgres + LiteLLM como servicios: tiempo de arranque y `make smoke` distinto del job → reutilizar la misma imagen y el mismo `litellm/config.yaml` con overrides por entorno.
- Variabilidad del modelo de pago incluso con temperatura 0 → aserciones deterministas tolerantes al formato; `INCONCLUSIVE` nunca aprueba.
- Saldo de OpenRouter → el cortacircuitos aborta antes de gastar; el gate nunca recarga.
- Workflows en repo privado: minutos del plan Free.

## Fuera de alcance
LLM-juez, dataset completo en cada PR, caché semántica, panel (Fase 3), refactor de la Fase 1.
