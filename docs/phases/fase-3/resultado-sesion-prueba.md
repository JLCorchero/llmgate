# Fase 3 · Resultado de la sesión real de prueba (T8d)

- **Fecha:** 2026-12-20 · **Commit:** `df967e9` · **Origen:** `real` · **Procedencia:** `test_session` (no es tráfico de usuarios).
- **Modelo:** `ministral-14b-2512` por OpenRouter · **Duración:** 67 s · **Ejecuciones:** una.
- **Límites:** `policies/session.yaml` · **Informe:** `informes/sesion-prueba.json`.

## Resultado: todas las comprobaciones superadas

| Proyecto | Llamadas | Respuestas | Rechazos por presupuesto | Coste | Enmascarado |
|---|---|---|---|---|---|
| `finrag` | 2 | 2 | 0 | 0,0001032 $ | 1 DNI |
| `campaignpilot` | 2 | 2 | 0 | 0,0001390 $ | 1 DNI |
| `llmgate` (corte) | 36 | 35 | 1 | 0,0019040 $ | — |

- **Coste total:** 0,0021462 $, sobre un máximo de 0,05 $.
- **Corte de presupuesto:** la clave de 0,002 $ se rechazó en la llamada 36, sin superar su tope.
- **Datos personales:** los dos DNI sintéticos constan como enmascarados y no aparecen en las respuestas, los logs ni el informe.
- **Cuadre:** 40 llamadas y 40 eventos; el gasto de cada clave en LiteLLM coincide con `llm_events`.
- **Limpieza:** las tres claves temporales se borraron.

## Límites
- Con el proveedor real no se puede ver qué texto recibió. Que el DNI sale enmascarado se comprueba en el smoke con `mock-llm`; aquí consta el registro del guardrail.
- La sesión no mide calidad: eso es el experimento (`resultado-experimento.md`).
