# Fase 0 · Resultado de la puerta del Auditor (2026-12-17)

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

## Encargo 1 · Calibración de módulos — revisor independiente (`medium`)
Protocolo sobrio y proporcionado; 3 ajustes:
1. **Simplificar/Podar:** rutas protegidas en dos niveles; podar módulos UI y API↔Frontend → **aplicado en forma mixta** (decisión del usuario): `policies/`, `prompts/` y `evals/` siguen solo para la coordinación; las rutas de infraestructura las puede tocar un worker si el ticket lo declara. Módulo UI: se re-evalúa al abrir la Fase 3.
2. **Activar ML / LLM / Evaluación** desde Fase 1 → aplicado.
3. **Activar Fuentes externas sin versionar** desde T4 de Fase 1 (T6 en el plan v2) → aplicado.

## Encargo 2 · Pre-revisión ADR-001, ADR-002 y plan de Fase 1 — revisor independiente (`high`)
**Veredicto:** `APROBADO CON CONDICIONES` (4 P0, 5 P1, 3 P2, 7 contradicciones).

| Hallazgo | Resolución |
|---|---|
| P0-1 Imagen sin Presidio, `default_on`, fuga en logs | ADR-001: `docker/litellm.Dockerfile`, `default_on: true`, `turn_off_message_logging: true`; CA6.2 de no-fuga |
| P0-2 Tope de 0,10 $ no garantizado en CI | ADR-002: Postgres + LiteLLM en el job, cortacircuitos secuencial con coste peor caso, códigos 0/1/2 |
| P0-3 `NoOpNlpEngine` y `validate_result` | ADR-002: `spacy.blank("es")` + contrato `False`/`True`/`None`; verificación en T0 |
| P0-4 Dependencias invertidas, rutas protegidas, CA1.6 | Plan v2: políticas en T0, dataset antes de reconocedores, CA1.6 solo con checksum + CA1.7 para teléfonos |
| P1-1 Cifras de coste y saldo OpenRouter | ADR-001: `~9–10 €/mes`, saldo ~3,32 $; recarga de 4–5 $ antes de la Fase 3 (decisión del usuario) |
| P1-2 CIF, teléfono y normalización | ADR-002: tabla AEAT, separadores, exclusión 800/900, `+34` o contexto (decisión del usuario) |
| P1-3 Soporte estadístico, suelos, solapes y placeholders | ADR-002: soporte mínimo, suelos ≥ 0,90, desempate por longitud, placeholders `<ES_*>` |
| P1-4 Clave virtual en claro y cobertura del hook | `key_alias`; cobertura de `tool_calls`, `role: "tool"` y embeddings |
| P1-5 Orden y tamaño de T3/T4, *sink* y sal | Plan v2: T0–T6, *sink* inyectable, sal obligatoria |
| P2-1 Esquema vs base, canary, línea base, versionado | Bases explícitas; **canary máximo 12 en total** (decisión del usuario); línea base ausente → umbrales absolutos; `version` sube con `template`/`model`/`output_schema` |
| P2-2 `num_retries` por cabecera | ADR-001 límite 3 |
| P2-3 Casos negativos concretos | Incorporados a los CA del plan v2 |

**Filtro YAGNI:** se acepta todo; la versión mínima `≥ v1.90.0` de LiteLLM no se da por buena sin comprobarla en T0, y el módulo UI se aplaza en lugar de podarse.

## Preguntas de desafío, respondidas
1. Runtime y tope en Fase 2 → sí: servicios Postgres + LiteLLM en el job y cortacircuitos propio.
2. Compatibilidad de LiteLLM con Presidio → no verificada aún; es una salida obligatoria de T0 antes de abrir T1.
3. Saldo OpenRouter / teléfonos → recarga antes de la Fase 3; teléfonos con `+34` o contexto.
