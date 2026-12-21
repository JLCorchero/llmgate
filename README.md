# LLMGate

Capa fina de LLMOps sobre **LiteLLM Proxy** para llevar a producción proyectos con LLM (FinRAG y CampaignPilot) sin reimplementar el enrutado: filtra datos personales españoles antes de que salgan hacia un proveedor, frena en CI los cambios de prompt que empeoran la calidad y controla coste, presupuesto y fallback con trazas. Todo se reproduce en local a 0 €.

**Demo del panel:** https://llmgate-panel.vercel.app (foto estática con datos reales, sin texto de usuarios).

## Qué resuelve
| Pieza | Qué hace | Resultado medido |
|---|---|---|
| **Filtrado de PII española** | Guardrail `pre_call` de LiteLLM con Presidio y validación matemática: DNI y NIE (módulo 23), IBAN ES (módulo 97), CIF (AEAT), teléfonos `+34` y emails. Enmascara o bloquea según `policies/pii.yaml`; nunca registra el texto original. | Split `test` de 58 textos sintéticos: precisión y recall 1,00 en las 6 entidades y 0 falsos positivos en *hard negatives*. Mide conformidad con las reglas de ADR-002, no rendimiento en texto real. |
| **Eval Gate en CI** | Prompts versionados en YAML; gate determinista y *canary* de ≤ 12 casos con tope duro de 0,10 $ por ejecución; comentario con el diff en el PR. Sale con `PASS` 0, `FAIL` 1 o `INCONCLUSIVE` 2. | [PR #2](https://github.com/JLCorchero/llmgate/pull/2): un prompt empeorado a propósito deja el check en rojo (7/12). Cada canary cuesta unos 0,0025 $. |
| **Coste, presupuesto y fallback** | Evento por petición en PostgreSQL (proyecto, modelo, tokens, coste, latencia, fallback), presupuestos con corte por claves virtuales, `num_retries: 0`, trazas OpenTelemetry en Phoenix y panel React. | Sesión real: 40 llamadas, 0,0021 $ y corte del presupuesto en la llamada 36. Fallback verificado ante 503, respuesta colgada y puerto cerrado. |
| **Experimento de ahorro** | Modelo pequeño frente a uno *frontier* con criterios registrados antes de medir. | `FAIL` honesto: ahorra el 98,3 % por caso resuelto, pero supera 34 de 40 casos frente a 40 de 40 ([resultado](docs/phases/fase-3/resultado-experimento.md)). |
| **Servidor MCP de solo lectura** | 4 tools tipadas sobre gasto, evaluaciones, regresiones y bloqueos PII, desde PostgreSQL o el export del panel. | Contrato congelado en `contracts/mcp-tools.json` y comprobado en el smoke. |

## Arquitectura
```
FinRAG / CampaignPilot ──LLM_BASE_URL (opcional)──► LiteLLM Proxy ──► proveedores (OpenRouter; proveedor falso local en el smoke)
                                                     │  guardrail PII (default_on)
                                                     │  callback de coste ──► PostgreSQL ──► API de solo lectura ──► panel React
                                                     └─ trazas OpenTelemetry ──► Phoenix          └──► servidor MCP (stdio)
CI: eval-gate.yml ──► gate determinista ──► canary con tope ──► comentario en el PR y check obligatorio
```
Python 3.12 (`uv`), FastAPI + Pydantic v2, PostgreSQL + Alembic, LiteLLM fijado por digest, Presidio, OpenTelemetry + Phoenix, SDK `mcp`, React + Vite + TypeScript + Tailwind. Las decisiones están en [`docs/adr/`](docs/adr/) y el índice del proyecto en [`SPEC.md`](SPEC.md).

## Cómo ejecutarlo a 0 €
```bash
cp .env.example .env    # rellena solo lo que necesites; nada es obligatorio para los tests
make check              # lint + formato + tests + estructura + panel (sin red, 0 €)
make smoke              # compose real con proveedor falso local, entorno temporal y limpieza
```
- Conectar FinRAG o CampaignPilot: [`docs/guia-conexion-proyectos.md`](docs/guia-conexion-proyectos.md).
- Trazas en Phoenix: [`docs/guia-phoenix.md`](docs/guia-phoenix.md). Caídas de la base: [`docs/guia-caidas-base.md`](docs/guia-caidas-base.md).
- Servidor MCP: [`docs/guia-mcp.md`](docs/guia-mcp.md).

## Cómo se construyó
Cada fase siguió especificación y TDD: tests en rojo, implementación mínima, revisión independiente del plan antes de empezar y auditoría al cerrar. Los planes, entregables y auditorías están en [`docs/phases/`](docs/phases/), con sus hallazgos y cómo se resolvieron.

## Limitaciones y siguientes pasos
- Los datasets son sintéticos: las métricas de PII validan las reglas, no el rendimiento en texto real. No se detectan nombres propios.
- El panel publicado es una foto estática; la API y el panel en vivo solo corren en local.
- El experimento de ahorro se ejecutó una vez, con 40 casos: indica una tendencia, no una garantía.
- Pendientes de PII: avisar cuando una entidad tenga soporte 0 en el dataset, tratar el NIE `X0000000` y medir los falsos positivos de *hard negatives* por separado.
- El dataset completo del gate (workflow manual previo a una versión) no está automatizado.

## Licencia
[MIT](LICENSE).
