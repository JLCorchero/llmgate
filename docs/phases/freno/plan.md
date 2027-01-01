# Plan · Que el freno frene

Rama `freno-que-frena` desde `a5c86f1`. Decisiones en `docs/adr/ADR-006-fallos-criticos-y-huecos-del-filtro.md`.

## Objetivo
Corregir los huecos reproducidos del Eval Gate, del filtro y de la guía de conexión, sin piezas nuevas, y publicar cuántas respuestas malas aprueba el gate antes y después.

## Punto de partida medido (`a5c86f1`, 0 €)
| Batería | Antes |
|---|---:|
| Respuestas malas aprobadas por el gate | 12 de 12 |
| Respuestas malas cuyo caso no suspende | 8 de 12 |
| Controles rechazados por el gate (4 correctos y 2 defectos tolerables) | 0 de 6 |
| Respuesta correcta con caracteres escapados: su caso suspende | 1 de 1 |

Otros: `ministral-14b-2512` da `invalid_models` con el catálogo por defecto y es válido con el de modelos reales; 25 de los 42 textos positivos de `test` comparten plantilla con `calibration`.

## Tickets (en orden, una sola rama)
| # | Qué | Ficheros principales | Hecho cuando |
|---|---|---|---|
| T0 | Commit de la batería y de las reproducciones, en rojo | `tests/gate/test_brake_battery.py`, `tests/pii/test_brake_pii.py` | Fallan por aserción; no se cambian después |
| T1 | Cantidades, JSON interpretado y veto | `gate/domain/canary.py`, `gate/domain/report.py`, `gate/application/run_gate.py`, `gate/adapters/render.py`; `evals/canary/cases.yaml` v2; `policies/gate.yaml` (solo `assertion_types`) | Batería en verde; tests de la gramática por rama; el informe muestra los fallos críticos; los informes guardados se siguen importando |
| T2 | Partes consecutivas, `block` y solapes, claves que colisionan | `pii/engine.py`, `pii/guardrail.py` | Reproducciones en verde también a través de `redact_request`; todas las divisiones de las seis entidades; tiempo medido con varias partes; métricas de `evals/pii/` idénticas; `make smoke` comprueba que un dato partido no llega al proveedor falso |
| T3 | Guía de conexión y `make project-key` | `scripts/project_key.sh`, `docs/guia-conexion-proyectos.md` | La guía (`.env` completo antes del primer arranque, migraciones, arranque, clave) funciona paso a paso en una instalación limpia |
| T4 | README, aviso en ADR-002 y panel | `README.md`, `ExperimentHero.tsx`, `CostsSection.tsx`, `readmodels/application/sections.py` y `mcp_summaries.py` | Totales sin cotas en API, export y MCP; el límite de los emails partidos consta en el README; textos revisados |
| T5 | Tabla de antes y después y entregable | `docs/phases/freno/` | Se publica con cualquier resultado |

Tests existentes que cambian porque cambia la decisión que fijan (no se relajan): versión de la suite y tipos de aserción (`tests/gate/test_canary.py`, `tests/test_gate_contracts.py`), argumentos de `project_key.sh` (`tests/scripts/test_project_key.py`), doble del motor (`tests/pii/test_guardrail.py`) y totales de coste (`tests/readmodels/`, `tests/api/http_checks.py`, que también usa el smoke). La petición nueva del smoke no debe alterar los eventos exactos que comprueba `scripts/smoke_events.py`.

T1 y T2 se auditan antes de construir sobre ellos si cambian después de su revisión.

## Cómo se prueba T3 sin riesgo
Proyecto de Compose con nombre, puertos, volúmenes y `.env` temporales, distintos de los del usuario. Clave de proveedor ficticia y ninguna petición a modelos: solo arranque, migraciones y emisión de la clave. Al acabar se borran únicamente los volúmenes de ese proyecto temporal.

## Coste
Local: 0 €. Canary: una ejecución al abrir el PR y otra al fusionar (unos 0,005 $), dentro del máximo de 4 ejecuciones y 0,02 $. Una sola subida, con todo terminado en local. Si el canary suspende, no se ajustan casos, prompts ni umbrales: se informa.

## Riesgos
- **Falso rojo por formato de cifra.** Se mitiga con controles; si ocurre en CI, se informa antes de tocar nada.
- **Rechazo de mensajes normales de varias partes.** Controles con datos completos pegados al texto vecino.
- **La línea base de `main` es de la versión 1.** Solo guarda si cada caso pasaba; la tolerancia de un caso no cambia y el veto no depende de ella.

## Paradas
P1: este plan y el ADR. P2: todo en local, auditoría externa y tabla, antes de subir la rama. P3: PR en verde, antes de fusionar y de volver a publicar el panel.

## Fuera de alcance
Conectar otros proyectos, pruebas de concurrencia, otro conjunto de datos personales, repetir el experimento, explorador de fallos, modelo juez y rediseño visual.
