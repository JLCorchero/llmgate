# Fase 2 · Entregable — Eval Gate en CI

- **Rama:** `fase-2-eval-gate` (PR #1, fusionado en `main`: merge `fd61f61`) · **Fecha:** 2026-12-18
- **Estado:** T0–T7 hechos y demo de T8 hecha. `make check` y `make smoke` en verde (0 €). Auditoría de cierre: **APROBADO CON CONDICIONES** (0 P0), con los 3 P1 corregidos (`auditoria-fase-2.md`). Fusionada con el visto bueno del usuario; primera línea base publicada.

## Qué se entrega
| Ticket | Pieza | Ficheros principales |
|---|---|---|
| T0 | Contratos pre-registrados: 2 prompts, 12 casos de canary, conjunto adversarial y umbrales | `prompts/`, `evals/`, `policies/gate.yaml` |
| T1a–T1c | Guardrail con claves fijas del proxy y rechazos auditados; streaming en el smoke; `_` como separador | `src/llmgate/pii/`, `docker/mock-llm/` |
| T2a–T2b | Dominio: veredicto, cortacircuitos de coste, puntuación, comparación e informe | `src/llmgate/gate/domain/` |
| T3–T4 | Registro de prompts, puertos, adaptadores y clasificación cerrada de respuestas | `gate/ports.py`, `gate/adapters/`, `domain/outcome.py` |
| T5–T6 | Caso de uso, CLI, comentario del PR e informe HTML | `gate/application/run_gate.py`, `scripts/eval_gate.py`, `adapters/render.py` |
| T7a–T7b | Barrera de presupuesto de LiteLLM, clave virtual efímera y workflow | `litellm/`, `scripts/canary_key.py`, `.github/workflows/eval-gate.yml` |
| fix | Detalle normalizado en los errores de infraestructura | `domain/outcome.py` |
| T7c | `content_filter` como caso fallido; el canary continúa (enmienda de ADR-003) | `domain/outcome.py`, `domain/canary.py` |
| T7d | Canary sobre `ministral-14b-2512` (anexo de ADR-002) | `litellm/`, `policies/gate.yaml` |
| T8 | Demo: un prompt peor deja el check en rojo | PR #2 |

## Medición única a 0 € (T5)
`test`: P = R = F1 = 1,00 en 58 textos sintéticos. Adversarial: 0 FP en 16 falsos amigos. Recall informativo de variantes fuera de la spec: DNI 0,67 · NIE 0 · IBAN 0,5 · CIF 1 · teléfono 0,5 · email 1. Detalle y límites en ADR-002.

## Ejecuciones reales del canary
| # | Modelo | Prompt de CampaignPilot | Resultado |
|---|---|---|---|
| 1 | `gpt-4.1-nano` | 1.0.0 | `INCONCLUSIVE`: `infra:auth`, clave no válida |
| 2–4 | `gpt-4.1-nano` | 1.0.0 | `INCONCLUSIVE`: cortadas en `finrag-06`; la 4.ª identificó `content_filter` |
| 5 | `ministral-14b-2512` | 1.0.0 | `FAIL` 10/12 |
| 6 | `ministral-14b-2512` | 1.0.1 | `PASS` 11/12 |
| 7 | `ministral-14b-2512` | 1.0.1 (mismo commit) | `PASS` 12/12 |
| 8 (demo) | `ministral-14b-2512` | 1.1.0, empeorado a propósito | `FAIL` 7/12 |
| 9 | `ministral-14b-2512` | 1.0.1, tras corregir la auditoría | `PASS` 12/12 |
| 10 (demo) | `ministral-14b-2512` | 1.1.0, repetición tras limpiar el historial | `FAIL` 7/12 |
| 11 (`main`) | `ministral-14b-2512` | 1.0.1 | `PASS` 12/12, publica `eval-baseline` |

- Coste contabilizado de las ejecuciones 2–11: 0,0207 $. Es una cota (`max(real, peor caso)`), no la factura.
- **Cambios tras medir:** el tratamiento de `content_filter`, el modelo y el prompt cambiaron después de ver resultados. Los 12 casos, los límites, el mínimo de 11 y la tolerancia no. Cada cambio lo aprobó el usuario y está documentado (D4, D5, ADR-002 y ADR-003).

## Riesgos y pendientes conocidos
- **Margen de un caso:** el resultado varía entre ejecuciones con `temperature: 0`. Dos ejecuciones no bastan para estimar la tasa de falsos rojos.
- **El merge no se bloquea todavía:** GitHub no permite checks obligatorios en repos privados con el plan actual. Se activará al hacer público el repo.
- **Línea base publicada, comparación sin probar en GitHub:** ningún PR se ha ejecutado aún contra ella.
- **Un solo proveedor** para el modelo del canary: si se cae, el gate da `INCONCLUSIVE`.
- **Sin caché Buildx:** cada ejecución construye la imagen (unos 2,5 min en total en la primera).
- `eval-full.yml` y su dataset, pospuestos a pre-release (D2-b).
