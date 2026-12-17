# Fase 1 · Entregable — Filtrado de PII española

- **Rama:** `fase-1-pii` (26 commits sobre `main`) · **Fecha:** 2026-12-17
- **Estado:** T0–T6 hechos + 2 carriles rápidos. `make check` verde (344 tests, sin red ni gasto). `make smoke` real verde (~70 s, 0 €) sobre `1a456e9`; los commits posteriores solo tocan documentación.

## Qué se entrega
| Ticket | Pieza | Ficheros principales |
|---|---|---|
| T0 | Base del proyecto, políticas pre-registradas (`policies/pii.yaml`, `policies/gate.yaml`) y test de bloqueo de umbrales | `pyproject.toml`, `policies/`, `tests/test_policies.py` |
| T1 | Validadores puros: DNI, NIE, IBAN ES, CIF (AEAT), teléfono +34 | `src/llmgate/pii/validators.py` |
| T2 | Generador determinista del dataset sintético (96 textos, 27 % *hard negatives*, split 40/60 estratificado) | `scripts/gen_pii_dataset.py`, `evals/pii/` |
| T3 | Reconocedores Presidio propios + motor de política (mask/block, solapes deterministas) | `recognizers.py`, `engine.py` |
| T4 | Métricas por span exacto y `pii_eval.py` (salida 0/1, informe solo con métricas) | `metrics.py`, `scripts/pii_eval.py` |
| T5 | Guardrail de LiteLLM (`pre_call`, `default_on`) + auditoría con HMAC salado | `guardrail.py`, `audit.py` |
| T6 | Imagen derivada de LiteLLM 1.114.0 por digest, compose, `mock-llm` y smoke real | `docker/`, `docker-compose.yml`, `litellm/config.yaml`, `scripts/smoke.*` |
| fix | Email por regex propia (el reconocedor de Presidio descargaba la Public Suffix List y descartaba `.test`) | `recognizers.py` |
| fix | Partes de `content` no analizables (`file`, `input_audio`, desconocidas) rechazadas (fail-closed) | `guardrail.py` |

## Métricas (medición única en `test`, 58 textos)
| Entidad | Soporte | Precisión | Recall | Umbral recall |
|---|---|---|---|---|
| ES_DNI | 23 | 1,00 | 1,00 | 0,95 |
| ES_NIE | 24 | 1,00 | 1,00 | 0,95 |
| ES_IBAN | 27 | 1,00 | 1,00 | 0,95 |
| ES_CIF | 10 | 1,00 | 1,00 | 0,90 |
| ES_PHONE | 20 | 1,00 | 1,00 | 0,90 |
| EMAIL_ADDRESS | 20 | 1,00 | 1,00 | 0,90 |
| **Global** | 124 | **1,00** | **1,00** | F1 1,00 (≥ 0,93) |

- 0 falsos positivos en *hard negatives* (máximo 0). Veredicto **PASS**.
- **Límite honesto:** el dataset es sintético y se generó con las mismas reglas que implementa el detector, así que la cifra mide sobre todo **conformidad con ADR-002**, no rendimiento en texto real. No se recalibra contra `test`.
- `calibration` reveló un fallo real (recall de email 0,667) que se corrigió con un carril rápido antes de medir `test`.

## Verificación
- **TDD:** cada ticket con commit `test(TN)` en rojo antes de `feat(TN)`; refuerzos del Orquestador en commits separados.
- **Mutaciones manuales** (todas atrapadas): T1 (4), T3 (8), T4 (7), T5 (7), smoke (`default_on: false` → falla el paso 1).
- **Smoke real (0 €):** DNI enmascarado sin parámetro `guardrails`; `response_format`/`tools`/`tool_choice` intactos; rechazo 4xx sin llegar al proveedor; embeddings enmascarados; logs sin el DNI y con evento de auditoría.

## Decisiones durante la fase (usuario)
- Email: reconocedor propio sin red (frente a la lista offline de Presidio + cambiar el dataset).
- Partes de `content` no analizables: rechazo.

## Riesgos y pendientes conocidos
- Dependencias transitivas de Presidio/spaCy en la imagen sin fijar por lock.
- `requires-python` ampliado a `<3.14` porque la imagen de LiteLLM trae Python 3.13; los tests locales corren en 3.12.
- CIF con soporte justo (10 en `test`, 4 en `calibration`).
- Tipos de llamada fuera de chat/embeddings (`responses`, `anthropic_messages`, `text_completion`…) se rechazan: si FinRAG o CampaignPilot los usan, habrá que ampliar la cobertura.
