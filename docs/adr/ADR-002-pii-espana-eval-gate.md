# ADR-002 · Filtrado PII para España y Eval Gate *canary* en CI

- **Estado:** Propuesto (pendiente de pre-revisión del Auditor en `high` y aprobación del usuario)
- **Fecha:** 2026-12-17
- **Relacionado:** ADR-001 (stack, coste y límites de LiteLLM)

## Contexto
FinRAG (banca/normativa) y CampaignPilot (marketing/e-commerce) envían texto a proveedores externos. Los reconocedores genéricos de Presidio no validan identificadores españoles y confunden referencias legales, IDs de campaña o importes con PII. Además, un cambio de prompt puede degradar la calidad sin que nadie lo note antes del merge.

## Decisión A · Filtrado PII

### Arquitectura
- **Guardrail propio de LiteLLM** (`CustomGuardrail`, `mode: pre_call`) que ejecuta Presidio **en proceso** con reconocedores españoles propios. Descartada la integración nativa de LiteLLM con Presidio por HTTP: añade 2 contenedores y red, y complica cargar reconocedores con validación matemática y hacer tests deterministas.
- Núcleo puro y testeable sin LiteLLM: `src/llmgate/pii/validators.py` (funciones puras) → `recognizers.py` (Presidio) → `engine.py` (analizar + aplicar política) → `guardrail.py` (adaptador fino a LiteLLM).
- Política en `policies/pii.yaml`: por entidad, `mask` (defecto: `<DNI>`, `<IBAN>`…) o `block` (rechazo 4xx con motivo, sin eco del texto). Umbral de puntuación por entidad.
- Auditoría: `pii_events` guarda tipo, recuento, acción y hash salado; **nunca el texto**.

### Reconocedores (validación real, no solo regex)
| Entidad | Detección | Validación |
|---|---|---|
| `ES_DNI` | 8 dígitos + letra | letra = `TRWAGMYFPDXBNJZSQVHLCKE[n mod 23]` |
| `ES_NIE` | `X/Y/Z` + 7 dígitos + letra | prefijo → `0/1/2` y módulo 23 |
| `ES_IBAN` | `ES` + 22 dígitos, con o sin espacios | ISO 13616: reordenar, letras→números, `mod 97 == 1` |
| `ES_CIF` | letra de organización + 7 dígitos + control | dígito o letra de control según tipo de entidad |
| `ES_PHONE` | `+34`/`0034` opcional + 9 dígitos que empiezan por 6/7/8/9 | prefijo válido; contexto sube la puntuación |
| `EMAIL` | reconocedor de Presidio | — |
- Sin la validación, el candidato se descarta (no se baja la puntuación: se descarta) → menos falsos positivos.
- Palabras de contexto en español (`DNI`, `titular`, `IBAN`, `cuenta`, `móvil`…) solo suben la puntuación, nunca crean una detección.
- **Fuera de v1:** nombres propios y direcciones (NER con spaCy `es`). Si da tiempo, solo como métrica informativa, nunca en el gate.

### Dataset y métricas
- `evals/pii/`: **80–100 textos sintéticos** (≈ 50 % banca/normativa, 50 % marketing/e-commerce), identificadores generados con checksum válido (cero PII real), anotados por *span* `(inicio, fin, tipo)`.
- ≥ 25 % ***hard negatives***: `UE 2024/1689`, `Reglamento (UE) 2016/679`, `BOE-A-2024-…`, IDs de campaña (`CMP-2024-000123`), SKUs, importes (`1.234,56 €`), fechas, DNIs con letra errónea, IBAN con dígitos de control inválidos.
- Split fijo `calibration` (40 %) / `test` (60 %) con semilla; los umbrales se ajustan **solo** en `calibration`.
- Métricas por *span* exacto y por entidad: Precision, Recall, F1, FP en *hard negatives*; desempate determinista `(score, start, end, entity)`.

### Umbrales pre-registrados (antes de ver números)
- Recall `ES_DNI`, `ES_NIE`, `ES_IBAN` ≥ **0,95** en `test`.
- Precision global ≥ **0,95** en `test`; F1 global ≥ **0,93**.
- **0 FP** en *hard negatives* legales y de campaña.
- Si un umbral falla en `test`, no se retoca contra `test`: se documenta, se corrige en `calibration` y se re-ejecuta `test` una sola vez.

## Decisión B · Eval Gate en CI

### Contrato de prompts
- `prompts/<id>.yaml`: `id`, `version` (semver), `owner` (`finrag`/`campaignpilot`), `model` (modelo lógico de LiteLLM), `template`, `output_schema` (JSON Schema opcional), `canary_cases` (ref.). Validado con Pydantic.

### Fases del gate (workflow `eval-gate.yml`)
1. **Disparo:** PR que cambia `prompts/**`, `policies/**` o `src/llmgate/pii/**`.
2. **Gate determinista sin LLM (siempre, 0 €):** validación de esquema de prompts, cambios de versión coherentes (cambiar `template` exige subir `version`), métricas PII sobre `evals/pii` split `test` contra umbrales, tests de contrato.
3. **Canary (solo si 2 pasa):** 8–12 casos críticos por proyecto afectado, llamados a través de LiteLLM con el guardrail activo.
   - Modelo: pequeño y estable de pago vía **OpenRouter prepago** (no `:free`, ver ADR-001), temperatura 0, semilla si el proveedor la admite.
   - **Tope duro doble:** clave de OpenRouter dedicada a CI con límite de crédito propio + clave virtual de LiteLLM con `max_budget ≤ 0,10 $` por ejecución. Si se alcanza el tope → `INCONCLUSIVE`.
   - Puntuación **determinista** (sin LLM-juez): validez contra `output_schema`, campos obligatorios, aserciones por caso (contiene/no contiene, rango numérico, etiqueta exacta), ausencia de PII en la salida.
4. **Veredicto:** `PASS` / `FAIL` (cae bajo umbral o regresa > tolerancia frente a `main`) / `INCONCLUSIVE` (red, 429, tope de gasto, proveedor caído; **no aprueba** y se reintenta manualmente).
5. **Publicación:** comentario único y actualizado en el PR con el diff de métricas frente a la línea base de `main` + **informe HTML como artefacto** del workflow (0 €) + check obligatorio en la protección de rama de `main` (lo configura el usuario).
- **Dataset completo:** `eval-full.yml` con `workflow_dispatch` / pre-release; nunca en cada PR.
- **Demo:** un PR real que empeora un prompt y queda bloqueado, enlazado en el README.

### Línea base
- Métricas de `main` guardadas como artefacto del último run verde de `main` (y en `eval_runs` en local). Tolerancia de regresión pre-registrada en `policies/gate.yaml` (borrador: −0 pp en métricas PII, −1 caso en canary).

## Alternativas descartadas
- **Dataset completo en cada PR:** coste y latencia sin valor marginal.
- **LLM-juez en el canary:** caro, no determinista y *flaky* para un check bloqueante.
- **Contenedor Presidio por HTTP:** ver arriba.
- **Solo regex:** recall alto pero FP altos en referencias legales e importes.

## Consecuencias
- (+) Gate barato, determinista y explicable; métrica PII medible y defendible en entrevista.
- (−) Mantener dataset y aserciones del canary a mano; los casos son ruta protegida.
- (−) El bloqueo efectivo depende de que el usuario active el check obligatorio en GitHub.
