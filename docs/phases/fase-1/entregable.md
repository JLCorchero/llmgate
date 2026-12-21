# Fase 1 · Entregable — Filtrado de PII española

- **Rama:** `fase-1-pii` (41 commits sobre `main`) · **Fecha:** 2026-12-17
- **Estado:** T0–T6 hechos + 2 carriles rápidos + correcciones de 3 rondas de auditoría (**APROBADO** en ronda 3, ver `auditoria-fase-1.md`). `make check` verde (467 tests, sin red ni gasto) y `make smoke` real verde (~75 s, 0 €) sobre el último commit de código (`d70fbf0`).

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
| auditoría | Guardrail en lista blanca tipada (contrato r3), CIF en minúsculas, `make check` en limpio, smoke con `pii_blocked`, deps de imagen fijadas, anidación extrema | `guardrail.py`, `validators.py`, `pyproject.toml`, `docker/`, `scripts/smoke.*` |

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
- **TDD:** cada ticket con commit `test(TN)` en rojo antes de `feat(TN)`; refuerzos de coordinación en commits separados.
- **Mutaciones manuales** (todas atrapadas): T1 (4), T3 (8), T4 (7), T5 (7), smoke (`default_on: false` → falla el paso 1).
- **Smoke real (0 €):** DNI enmascarado sin parámetro `guardrails`; `response_format`/`tools`/`tool_choice` intactos; rechazo 4xx sin llegar al proveedor; embeddings enmascarados; logs sin el DNI y con evento de auditoría.

## Decisiones durante la fase (usuario)
- Email: reconocedor propio sin red (frente a la lista offline de Presidio + cambiar el dataset).
- Partes de `content` no analizables: rechazo.
- Auditoría: guardrail en lista blanca → opción C híbrida (tras revisión de diseño con un revisor independiente `high`); `image_url` rechazado; PII en identificadores enmascarada; desvío del split documentado (conjunto adversarial en Fase 2).

## Riesgos y pendientes conocidos
- `requires-python` ampliado a `<3.14` porque la imagen de LiteLLM trae Python 3.13; los tests locales corren en 3.12.
- CIF con soporte justo (10 en `test`, 4 en `calibration`).
- Tipos de llamada fuera de chat/embeddings (`responses`, `anthropic_messages`, `text_completion`…), partes `image_url` y cualquier clave fuera del contrato se rechazan: si FinRAG o CampaignPilot las usan, habrá que ampliar el contrato con ADR.
- Pendientes aplazados a Fase 2: ver `auditoria-fase-1.md`.
