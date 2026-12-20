# ADR-001 · Stack, coste marginal 0 € y límites de LiteLLM

- **Estado:** **Aceptado** (2026-12-17) tras la pre-revisión del Auditor (`APROBADO CON CONDICIONES`, condiciones incorporadas)
- **Fecha:** 2026-12-17
- **Contexto de coste:** `~/Documents/Obsidian/Stacks Proyectos/Pagos infraestructuras.md` (lectura 2026-12-17)

## Contexto
LLMGate es una capa de LLMOps para FinRAG y CampaignPilot. Debe ser reproducible en local a 0 €, cubrir el estándar relacional de producción del portfolio (PostgreSQL + migraciones) y no sumar coste recurrente al tope global compartido (`≤ 20 €/mes`; hoy **`~9–10 €/mes`** activos, solo HF PRO).

## Decisión

### Stack
| Capa | Elección | Motivo |
|---|---|---|
| Lenguaje / tooling | Python 3.12+, `uv`, `ruff`, `pytest`, `hypothesis` | Estándar del portfolio |
| Gateway LLM | **LiteLLM Proxy**, imagen fijada por digest (versión mínima con `fail_closed_budget_enforcement`, a confirmar en T0; referencia del Auditor: `≥ v1.90.0`) | Enrutado, fallbacks, claves virtuales y presupuestos ya resueltos; no se reimplementan |
| Empaquetado del proxy | **`docker/litellm.Dockerfile`** fino sobre la imagen fijada, que añade `presidio-analyzer`, `presidio-anonymizer`, `spacy` (sin modelos grandes) y el paquete `llmgate` | La imagen oficial no incluye Presidio ni nuestro código; T0 verifica que no hay conflictos de dependencias ni de versión de Python |
| Extensión del proxy | Guardrail propio (`CustomGuardrail`, `mode: pre_call`, **`default_on: true`**) + callbacks de logging propios | Sin `default_on`, las llamadas vía `LLM_BASE_URL` se saltarían el filtro |
| PII | Microsoft Presidio con reconocedores españoles propios | Ver ADR-002 |
| API propia | FastAPI + Pydantic v2 (solo lectura) | Alimenta el panel y el servidor MCP |
| Persistencia | **PostgreSQL 16 + SQLAlchemy 2 + Alembic** | Estándar relacional del portfolio |
| Observabilidad | OpenTelemetry → **Arize Phoenix** local, sin contenido de mensajes | Coherente con FinRAG |
| Panel | React + Vite + TypeScript + Tailwind | Streamlit prohibido |
| MCP (Fase 4) | SDK oficial `mcp` (Python), tools de solo lectura | Acotado, 0 € |
| Orquestación local | `docker compose`: `litellm`, `postgres`, `phoenix`, `api`, `mock-llm` (proveedor falso OpenAI-compatible para smoke y tests), `web` en dev | Reproducibilidad 0 € |

### Base de datos: dos bases en la misma instancia
- LiteLLM gestiona su propio esquema (Prisma) en la **base** `litellm`. **Alembic solo gestiona la base `llmgate`.** Ambas se crean con un script en `/docker-entrypoint-initdb.d/` del contenedor Postgres.
- Tablas propias (borrador, Fase 3): `budgets` (proyecto, tope, periodo, **`key_alias`** — nunca la clave virtual en claro), `eval_runs` (prompt, versión, dataset, métricas, veredicto, coste), `llm_events` (proyecto, modelo, tokens, coste, latencia, estado, fallback), `pii_events` (tipo, recuento, acción, hash salado; nunca texto).

### Límites de LiteLLM asumidos (verificados en docs; se re-verifican con Context7 en cada ticket)
1. **Presupuestos y claves virtuales exigen base de datos.** Sin BD, `max_budget` no corta y las claves virtuales fallan. → LiteLLM siempre arranca con su base, también en CI (ver ADR-002).
2. **Corte duro:** presupuesto por proyecto = clave virtual con `max_budget` + `budget_duration`; `general_settings.fail_closed_budget_enforcement: true` (rechaza con `503` si el gasto no se puede verificar). `max_budget` solo compara con el gasto **ya asentado** antes de cada petición: no cubre concurrencia ni tokens en vuelo → en CI se añade un cortacircuitos propio (ADR-002). La aplicación efectiva es de LiteLLM; nuestras tablas declaran y registran.
3. **Reintentos ocultos:** `num_retries: 0` explícito en `litellm_settings` y `router_settings`; `fallbacks`, `allowed_fails` y `cooldown_time` en un único bloque canónico. Como la cabecera `x-litellm-num-retries` o el cuerpo de la petición prevalecen sobre la config, los clientes de LLMGate no los envían y un test lo comprueba.
4. **Comportamiento estricto de los SDK:** el guardrail y los fallbacks no alteran `response_format`, `tools` ni `tool_choice`; fallback solo hacia modelos con el mismo contrato. → Tests de contrato con y sin proxy.
5. **Privacidad en logs:** `litellm_settings.turn_off_message_logging: true` (los callbacks reciben metadatos, no contenido); nuestros callbacks y spans OTel tampoco registran contenido. El smoke comprueba que ni un `block` ni un error escriben el texto original.
6. **Precios de modelos:** el coste lo calcula LiteLLM; para modelos sin precio en su mapa se declara `input_cost_per_token`/`output_cost_per_token`.

### Coste (sobre el inventario global)
| Concepto | Recurso | Coste | Tope duro |
|---|---|---|---|
| Desarrollo local y `make check` | compose local; LLM falso (`mock-llm`) en tests | 0 € | n/a (sin red) |
| Pruebas manuales en local | Groq / Google AI Studio / OpenRouter `:free` | 0 € | cuotas gratuitas |
| **Canary en CI (por PR)** | Modelo pequeño y estable de pago vía la **bolsa OpenRouter ya activa** (no `:free`: 429 y deriva de modelo) | ~0,005–0,02 $/PR | clave virtual efímera `max_budget ≤ 0,10 $` + cortacircuitos propio + clave OpenRouter de CI con límite de crédito |
| Dataset completo (manual / pre-release) | Bolsa OpenRouter | puntual, ≤ 0,50 $/ejecución | tope por ejecución |
| Experimento de ahorro pequeño vs *frontier* | Bolsa OpenRouter | **puntual ≤ 2 $** (fuera del recurrente) | tope por ejecución |
| Demo pública del panel | Vercel Hobby (estático, datos reales exportados) | 0 € | n/a |
| CI | GitHub Actions (repo privado, minutos Free; Postgres y LiteLLM como servicios del job) | 0 € | límite del plan Free |

- **Coste mensual marginal recurrente: 0 €.** Total del portfolio sin cambios: **`~9–10 €/mes` ≤ 20 €**.
- **Saldo de la bolsa OpenRouter: ~3,32 $ residuales** (0,68 $ gastados de 4 $). No basta para el experimento (≤ 2 $) + dataset completo + canary. **Decisión del usuario (2026-12-17):** se mantiene el experimento en ≤ 2 $ y se pedirá una **recarga de 4–5 $ antes de la Fase 3**; la recarga exige confirmación explícita y se refleja en `Pagos infraestructuras.md` solo entonces. Hasta la recarga: canary y como mucho 1 pasada del dataset completo.
- **No se usa HF PRO** (disco efímero, sin PostgreSQL) y **no se despliega el proxy en público** (abuso de cuota y DoS económico).

## Alternativas descartadas
- **Gateway propio:** reimplementar enrutado, presupuestos y fallbacks; fuera de alcance.
- **SQLite:** no cubre el estándar relacional ni la concurrencia del proxy.
- **Langfuse / Grafana:** fuera de alcance; Phoenix basta.
- **`:free` como primario en CI:** *flaky*; se reserva para local y tests de fallback.
- **Integración nativa de LiteLLM con Presidio por HTTP:** ver ADR-002.

## Consecuencias
- (+) 0 € recurrentes, presupuesto aplicado por un componente probado, demo pública sin backend.
- (−) Imagen derivada que mantener y acoplamiento a la versión de LiteLLM → digest fijado y verificación de contrato en `make smoke`.
- (−) Dos bases en una instancia: dueño de cada una documentado aquí.
- Requiere un secreto de CI (`OPENROUTER_API_KEY`, clave dedicada con límite de crédito) restringido al workflow del gate.

## Anexo T0 · Verificaciones (2026-12-17)
- **LiteLLM fijado en `1.114.0`** (última estable). Verificado en el código instalado: `general_settings.fail_closed_budget_enforcement`, `default_on` de guardrails, `turn_off_message_logging` y la cabecera `x-litellm-num-retries` existen. `CustomGuardrail`, `UserAPIKeyAuth` y `DualCache` se importan junto a Presidio y spaCy en Python 3.12 sin conflictos.
- **`presidio-anonymizer` eliminado:** exige `cryptography ≥ 50`, sin wheels para macOS Intel (entorno local del usuario). El enmascarado lo hace nuestro `engine.apply_policy` (ya previsto en T3), así que no hace falta: una dependencia menos.
- **`litellm` sin el extra `[proxy]` en local:** el extra arrastra `cryptography ≥ 49` (mismo problema). En local basta `litellm` para importar los hooks y testear el guardrail; el proxy completo corre en la imagen Linux de T6, que usa `litellm[proxy]==1.114.0`.
- **T6 (2026-12-17):** `ghcr.io/berriai/litellm:v1.114.0@sha256:083269b7619034e75be8fbbd04aa05abadcdd509cc48b786338bd81bf5754ab4`, con **Python 3.13** dentro de la imagen → `requires-python` ampliado a `>=3.12,<3.14` (sin `--ignore-requires-python`). LiteLLM carga el guardrail directamente desde el paquete instalado (`llmgate.pii.guardrail.LLMGatePiiGuardrail`, sin shim). LiteLLM deja el root logger en WARNING sin handlers: el logger `llmgate.pii.audit` lleva su propio handler a INFO. Las dependencias transitivas de Presidio/spaCy en la imagen no van fijadas por lock (riesgo aceptado; revisar en auditoría).

## Enmienda 2026-12-18 · Tope global del portfolio
- El tope global compartido pasa de `≤ 20 €/mes` a **`≤ 40 €/mes`**, por decisión del usuario y en línea con `Pagos infraestructuras.md`. Sustituye a las menciones de 20 € de este ADR, que se conservan como registro de la decisión original.
- No cambian el coste mensual marginal de LLMGate (**0 €**), el tope del canary (`≤ 0,10 $` por ejecución) ni el del experimento de ahorro (`≤ 2 $`, puntual).
