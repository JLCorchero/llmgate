<p align="center"><img src="docs/assets/llmgate-lockup.svg" alt="LLMGate" width="300"></p>

# LLMGate: capa de LLMOps para PII española, Eval Gate en CI, costes y MCP

[![Check](https://github.com/JLCorchero/llmgate/actions/workflows/check.yml/badge.svg)](https://github.com/JLCorchero/llmgate/actions/workflows/check.yml)

Capa fina de LLMOps sobre **LiteLLM Proxy** para llevar a producción proyectos con LLM (FinRAG y CampaignPilot) sin reimplementar el enrutado. Filtra los datos personales españoles antes de que el texto salga hacia un proveedor, frena en CI los cambios de prompt que empeoran la calidad y controla coste, presupuesto y fallback con trazas. Un servidor MCP de solo lectura deja consultar todo ello desde un asistente local. Todo se reproduce en local a **0 €**.

- **Demo:** <https://llmgate-panel.vercel.app> (foto estática del panel con datos reales, sin texto de usuarios)
- **PR bloqueado de ejemplo:** <https://github.com/JLCorchero/llmgate/pull/2> (un prompt empeorado a propósito deja el Eval Gate en rojo)
- **Especificación:** [`SPEC.md`](SPEC.md)

![LLMGate: panel de costes, presupuestos y Eval Gate](docs/assets/llmgate-panel.png)

## El problema

FinRAG y CampaignPilot llaman a modelos externos con tres riesgos que nadie vigilaba: el texto puede llevar un DNI o un IBAN hacia el proveedor, un cambio de prompt puede empeorar la calidad sin que se note y el gasto no tiene tope por proyecto. LLMGate se coloca delante como gateway compartido y resuelve cada riesgo con una pieza medible:

| Pieza | Qué hace |
|---|---|
| **Filtrado de PII española** | Guardrail de LiteLLM con Presidio y validación matemática: DNI y NIE (módulo 23), IBAN ES (módulo 97), CIF (AEAT), teléfonos `+34` y emails. Enmascara o bloquea según `policies/pii.yaml` y nunca registra el texto original |
| **Eval Gate en CI** | Prompts versionados en YAML, gate determinista y *canary* de ≤ 12 casos con tope duro por ejecución; comenta el diff en el PR y sale con `PASS` 0, `FAIL` 1 o `INCONCLUSIVE` 2 |
| **Coste, presupuesto y fallback** | Un evento por petición en PostgreSQL, presupuestos con corte por claves virtuales, fallback sin reintentos ocultos (`num_retries: 0`) y trazas en Phoenix |
| **API y panel** | API FastAPI de solo lectura y panel React; la demo pública es un export estático |
| **Servidor MCP** | 4 tools tipadas de solo lectura sobre gasto, evaluaciones, regresiones y bloqueos PII |

## Arquitectura

```mermaid
flowchart LR
    P[FinRAG / CampaignPilot<br/>conexión local opcional] --> L[LiteLLM Proxy]
    L --> G[Guardrail PII<br/>default_on]
    G --> M[Proveedores<br/>OpenRouter]
    L --> C[Callback de coste]
    C --> DB[(PostgreSQL<br/>Alembic)]
    L --> T[OpenTelemetry] --> PH[Phoenix]
    DB --> A[API de solo lectura]
    A --> W[Panel React]
    DB --> X[Servidor MCP<br/>stdio]
    CI[eval-gate.yml] --> D[Gate determinista] --> K[Canary con tope] --> PR[Comentario y check<br/>obligatorio en el PR]
```

- **Gateway y PII:** LiteLLM fijado por digest con una imagen derivada que incluye Presidio y el guardrail en proceso (`pre_call`, `default_on: true`). Cubre `content`, argumentos de `tool_calls`, mensajes de herramienta, entradas de embeddings, `tools`, `tool_choice`, `response_format` y los metadatos del cliente. Rechaza un dato repartido entre partes consecutivas de un mensaje. La auditoría solo guarda tipo de entidad, recuento, acción y hash salado.
- **Eval Gate en CI:** `eval-gate.yml` corre en cada PR y en cada push a `main` que toque prompts, evaluación, políticas o el propio gate. Primero el gate sin LLM y después el *canary* por OpenRouter prepago, con tope aplicado por LiteLLM y por un cortacircuitos propio.
- **Persistencia, presupuesto, fallback y trazas:** PostgreSQL con dos bases (`litellm` y `llmgate`), presupuestos con `max_budget` que corta, fallback verificado ante caída del proveedor y OpenTelemetry hacia Arize Phoenix local.
- **API y panel:** FastAPI de solo lectura con un contrato congelado (`contracts/openapi.json` y `contracts/panel-export.schema.json`) y panel en React, Vite, TypeScript y Tailwind. Cada cifra indica si es real o simulada y de dónde procede.
- **Servidor MCP:** SDK oficial `mcp` por `stdio`, sin puertos. Lee PostgreSQL con un rol de solo lectura o el export del panel, con entradas estrictas y errores cerrados.

## Resultados

### PII española (split `test`, 58 textos sintéticos, medición única)

| Entidad | Soporte | Precisión | Recall | Umbral de recall |
|---|---|---|---|---|
| DNI | 23 | 1,00 | 1,00 | 0,95 |
| NIE | 24 | 1,00 | 1,00 | 0,95 |
| IBAN ES | 27 | 1,00 | 1,00 | 0,95 |
| CIF | 10 | 1,00 | 1,00 | 0,90 |
| Teléfono | 20 | 1,00 | 1,00 | 0,90 |
| Email | 20 | 1,00 | 1,00 | 0,90 |
| **Global** | **124** | **1,00** | **1,00** | F1 ≥ 0,93 |

0 falsos positivos en *hard negatives*. El dataset es sintético y se generó con las mismas reglas que implementa el detector: la cifra mide la conformidad con [ADR-002](docs/adr/ADR-002-pii-espana-eval-gate.md), no el rendimiento en texto real.

### Eval Gate en CI

| Prompt de CampaignPilot | Resultado del *canary* |
|---|---|
| 1.0.1 (el bueno) | `PASS` 11/12 y 12/12 |
| 1.1.0, empeorado a propósito ([PR #2](https://github.com/JLCorchero/llmgate/pull/2)) | `FAIL` 7/12, check en rojo |

Estos resultados son de la versión 1 de los casos. La versión 2 comprueba las cifras completas y suspende siempre si falla una comprobación crítica: datos personales (3 casos), instrucción colada (1), cifra equivocada (4) o un prompt que el proveedor rechaza ([ADR-006](docs/adr/ADR-006-fallos-criticos-y-huecos-del-filtro.md)), así que no son comparables uno a uno.

En una batería de 12 respuestas malas elegidas a propósito, el gate aprobaba las 12 y ahora ninguna; los controles correctos siguen pasando. Son casos elegidos, no una tasa general de detección ([tabla completa](docs/phases/freno/resultado.md)).

Cada ejecución del *canary* cuesta unos 0,0025 $. En `main`, `check` y `eval-gate` son checks obligatorios.

### Coste, presupuesto y fallback (sesión real de prueba)

| Medida | Resultado |
|---|---|
| Llamadas reales | 40 (FinRAG, CampaignPilot y LLMGate) |
| Coste total | 0,0021 $ (máximo fijado: 0,05 $) |
| Corte de presupuesto | La clave de 0,002 $ se rechazó en la llamada 36, sin superar su tope |
| Cuadre | 40 llamadas y 40 eventos; el gasto en LiteLLM coincide con `llm_events` |
| Fallback (smoke) | Responde el secundario ante un 503, una respuesta colgada y un puerto cerrado |

### Experimento de ahorro: un `FAIL` honesto

| | `ministral-14b-2512` | `claude-opus-4.6` |
|---|---|---|
| Casos superados | 34 de 40 | 40 de 40 |
| Coste por caso resuelto | 0,00021 $ | 0,01256 $ |
| Ahorro | **−98,3 %** | — |

El modelo pequeño ahorra mucho más de lo exigido, pero no alcanza la calidad registrada antes de medir, así que el veredicto es `FAIL`. Detalle en [`docs/phases/fase-3/resultado-experimento.md`](docs/phases/fase-3/resultado-experimento.md).

### Servidor MCP (smoke real)

- Las 4 tools devuelven las mismas cifras que la API, con datos reales, simulados y sin proyecto asignado.
- Con PostgreSQL parado responden `unavailable` en 0,03 s, y la misma sesión se recupera en 1,7 s.
- Una contraseña incorrecta da `unavailable` sin imprimirse.

## Decisiones clave

| Referencia | Decisión |
|---|---|
| [ADR-001](docs/adr/ADR-001-stack-coste-litellm.md) | Stack, coste y LiteLLM Proxy como base |
| [ADR-002](docs/adr/ADR-002-pii-espana-eval-gate.md) | PII española y Eval Gate: reconocedores, umbrales y veredicto en tres estados |
| [ADR-003](docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md) | Arquitectura hexagonal ligera para el gate, FinOps, API, export y MCP |
| [ADR-004](docs/adr/ADR-004-persistencia-telemetria.md) | Persistencia en PostgreSQL y telemetría con OpenTelemetry y Phoenix |
| [ADR-005](docs/adr/ADR-005-servidor-mcp.md) | Servidor MCP de solo lectura |
| [ADR-006](docs/adr/ADR-006-fallos-criticos-y-huecos-del-filtro.md) | Fallos críticos del Eval Gate y huecos del filtro |

## Coste y despliegue

| Concepto | Coste |
|---|---|
| Ejecución local, tests y smoke (proveedor falso local) | 0 € |
| Demo del panel: Vercel (Hobby) | 0 €/mes |
| *Canary* del Eval Gate en CI (OpenRouter prepago) | ~0,0025 $ por ejecución, con tope duro de 0,10 $ |
| Experimento de ahorro, gasto único | 0,51 $ |

No hay proxy público: el gateway, la API, PostgreSQL y Phoenix corren solo en local y la demo es un export estático. Se publica tras `make release-check`, que comprueba que el artefacto coincide con sus huellas, con el contrato y con una compilación limpia del código. El panel sirve CSP sin `unsafe-inline`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` y `Permissions-Policy`.

En CI, un PR desde un fork no recibe la clave de OpenRouter: el gate termina en `INCONCLUSIVE` sin gastar y los workflows de colaboradores externos necesitan aprobación. Las llamadas reales van por OpenRouter con *Zero Data Retention*, y LiteLLM no registra el contenido de los mensajes (`turn_off_message_logging: true`).

## Ejecución local

Requisitos: Docker con Compose, Python 3.12 con [`uv`](https://docs.astral.sh/uv/) y Node 24 para el panel.

```bash
cp .env.example .env     # solo nombres de variables; nada es obligatorio para los tests
make web-install         # dependencias fijadas del panel
make check               # lint, formato, unos 2.400 tests, estructura y panel; sin red, 0 €
make smoke               # compose real con proveedor falso local, entorno temporal y limpieza
```

`make check` incluye un comprobador de higiene de publicación (sin red) que falla ante rutas locales o enlaces rotos. `make smoke` levanta PostgreSQL, LiteLLM, la API, el panel, Phoenix y el servidor MCP en un proyecto de Compose propio, verifica PII, presupuesto, fallback, caídas de la base y MCP, y lo borra todo al terminar.

Para el entorno local, con el `.env` completo y las migraciones aplicadas (`make migrate`), `docker compose up -d --wait` levanta PostgreSQL, el proxy (`http://127.0.0.1:4000`), la API y el panel (`http://127.0.0.1:8088`); Phoenix y el servidor MCP van en perfiles opcionales. Guías:

- Conectar FinRAG o CampaignPilot: [`docs/guia-conexion-proyectos.md`](docs/guia-conexion-proyectos.md)
- Trazas en Phoenix: [`docs/guia-phoenix.md`](docs/guia-phoenix.md)
- Caídas de la base de datos: [`docs/guia-caidas-base.md`](docs/guia-caidas-base.md)
- Servidor MCP en un cliente local: [`docs/guia-mcp.md`](docs/guia-mcp.md)

## Limitaciones

- **Datasets sintéticos:** las métricas de PII validan las reglas, no el rendimiento en texto real. No se detectan nombres propios ni direcciones.
- **Plantillas repetidas:** 25 de los 42 textos de `test` con datos personales comparten plantilla con `calibration`, así que `test` no es del todo independiente.
- **Datos repartidos entre partes de un mensaje:** si una mitad de un email ya es un email válido (`juan.garcia.` + `a@example.com`), se enmascara esa mitad y el resto queda visible. Hay otros casos raros, y algún rechazo de más, en [ADR-006](docs/adr/ADR-006-fallos-criticos-y-huecos-del-filtro.md).
- **Formatos no detectados:** DNI con puntos, NIE e IBAN con guiones y teléfonos con `0034` y guiones ([ADR-002](docs/adr/ADR-002-pii-espana-eval-gate.md)).
- **Conexión con los proyectos:** FinRAG y CampaignPilot todavía llaman directamente a su proveedor. Conectarlos exige un cambio en su código ([guía](docs/guia-conexion-proyectos.md)).
- **Panel publicado:** es una foto estática; la API y el panel en vivo solo corren en local.
- **Experimento de ahorro:** se ejecutó una vez, con 40 casos; indica una tendencia, no una garantía.
- **Canary:** tolera un solo caso fallido, y ninguno si el fallo es crítico; el modelo varía entre ejecuciones incluso con `temperature: 0`.
- **Siguientes pasos:** medir PII con texto real anonimizado, avisar cuando una entidad tenga soporte 0 en el dataset, tratar el NIE `X0000000`, separar los falsos positivos de *hard negatives* y automatizar el dataset completo del gate antes de cada versión.

## Estructura

```text
.github/workflows/    check.yml (make check) y eval-gate.yml (gate determinista y canary con tope)
src/llmgate/
  pii/                Validadores, reconocedores Presidio, motor de política y guardrail de LiteLLM
  gate/               Eval Gate: dominio, cortacircuitos de coste, informe y comentario del PR
  finops/             Callback de coste, eventos, presupuestos y trazas OpenTelemetry
  experiment/         Experimento de ahorro y sesión real de prueba
  readmodels/         Casos de uso de lectura compartidos por API, export y MCP
  api/                FastAPI de solo lectura
  mcp/                Servidor MCP de solo lectura (stdio)
web/                  Panel en React, Vite, TypeScript y Tailwind
litellm/              Configuraciones del proxy (local, CI y experimento)
docker/               Imagen derivada de LiteLLM con Presidio, panel, proveedor falso y PostgreSQL
migrations/           Migraciones Alembic
prompts/ policies/    Prompts versionados y umbrales pre-registrados
evals/                Datasets sintéticos y casos del canary
contracts/            OpenAPI, esquema del export y tools MCP congelados
deploy/               Configuración de Vercel
docs/                 ADR, guías, historial por fase (docs/phases/) y recursos visuales (docs/assets/)
```

## Licencia

[MIT](LICENSE).
