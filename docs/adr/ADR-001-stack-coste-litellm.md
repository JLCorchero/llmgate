# ADR-001 · Stack, coste marginal 0 € y límites de LiteLLM

- **Estado:** Propuesto (pendiente de pre-revisión del Auditor en `high` y aprobación del usuario)
- **Fecha:** 2026-12-17
- **Contexto de coste:** `~/Documents/Obsidian/Stacks Proyectos/Pagos infraestructuras.md` (lectura 2026-12-16)

## Contexto
LLMGate es una capa de LLMOps para FinRAG y CampaignPilot. Debe ser reproducible en local a 0 €, cubrir el estándar relacional de producción del portfolio (PostgreSQL + migraciones) y no sumar coste recurrente al tope global compartido (`≤ 20 €/mes`, hoy `~9,5–13 €/mes` activos).

## Decisión

### Stack
| Capa | Elección | Motivo |
|---|---|---|
| Lenguaje / tooling | Python 3.12+, `uv`, `ruff`, `pytest` | Estándar del portfolio |
| Gateway LLM | **LiteLLM Proxy** (imagen fijada por versión/digest) | Enrutado, fallbacks, claves virtuales y presupuestos ya resueltos; no se reimplementan |
| Extensión del proxy | Guardrail propio (`CustomGuardrail`, `mode: pre_call`) + callbacks de logging propios, cargados en el proceso del proxy | Puntos de extensión documentados; lógica testeable sin red |
| PII | Microsoft Presidio (`presidio-analyzer`/`anonymizer`) con reconocedores españoles propios | Ver ADR-002 |
| API propia | FastAPI + Pydantic v2 (solo lectura: métricas, presupuestos, ejecuciones) | Alimenta el panel y el servidor MCP |
| Persistencia | **PostgreSQL 16 + SQLAlchemy 2 + Alembic** | Estándar relacional de producción del portfolio |
| Observabilidad | OpenTelemetry → **Arize Phoenix** local | Coherente con FinRAG |
| Panel | React + Vite + TypeScript + Tailwind | Streamlit prohibido |
| MCP (Fase 4) | SDK oficial `mcp` (Python), tools de solo lectura | Acotado, 0 € |
| Orquestación local | `docker compose`: `litellm`, `postgres`, `phoenix`, `api`, (`web` en dev) | Reproducibilidad 0 € |

### Base de datos: dos bases en la misma instancia
- LiteLLM gestiona su propio esquema (Prisma) en la base `litellm`. **Alembic solo gestiona la base `llmgate`.** Nunca se migran ni se leen con escritura las tablas de LiteLLM desde Alembic.
- Nuestras tablas (borrador): `budgets` (proyecto, tope, periodo, clave virtual asociada), `eval_runs` (prompt, versión, dataset, métricas, veredicto, coste), `llm_events` (resumen por petición: proyecto, modelo, tokens, coste, latencia, estado, fallback), `pii_events` (tipo, recuento, hash, acción; nunca texto).

### Límites de LiteLLM asumidos (verificados en docs, a re-verificar con Context7 en cada ticket)
1. **Los presupuestos y las claves virtuales exigen base de datos.** Sin BD, `max_budget` no corta y las claves virtuales fallan. → LiteLLM siempre arranca con su base en el compose.
2. **Corte duro:** presupuesto por proyecto = clave virtual (o equipo) con `max_budget` + `budget_duration`; activar `fail_closed_budget_enforcement` para rechazar si el gasto no se puede verificar. Nuestras tablas declaran el presupuesto y lo registran; **la aplicación efectiva es de LiteLLM** (no duplicamos el contador).
3. **Reintentos ocultos:** `num_retries` por defecto puede reintentar y duplicar coste o latencia y enmascarar la caída de un proveedor. → `num_retries: 0` explícito en `litellm_settings` y `router_settings`; el fallback va solo por `fallbacks`.
4. **Comportamiento estricto de los SDK:** el guardrail y los fallbacks no deben alterar `response_format` (*Structured Outputs*) ni `tools`/`tool_choice`. → Tests de contrato que comparan petición/respuesta con y sin proxy, y fallback solo hacia modelos que soporten el mismo contrato.
5. **Precios de modelos:** el coste se toma del cálculo de LiteLLM; para modelos sin precio en su mapa se declara `input_cost_per_token`/`output_cost_per_token` en `config.yaml`.

### Coste (cálculo sobre el inventario global)
| Concepto | Recurso | Coste marginal | Tope duro |
|---|---|---|---|
| Desarrollo local y `make check` | compose local; LLM falsos/grabados en tests | 0 € | n/a (sin red) |
| Pruebas manuales en local | Groq / Google AI Studio / OpenRouter `:free` | 0 € | cuotas gratuitas |
| **Canary en CI (por PR)** | **Modelo pequeño estable de pago vía la bolsa OpenRouter ya activa** (no `:free`, para evitar 429 y cambios silenciosos de modelo) | ~0,005–0,02 $/PR | `max_budget ≤ 0,10 $` por ejecución (clave virtual efímera) + saldo prepago |
| Dataset completo (manual / pre-release) | Misma bolsa OpenRouter | puntual, ≤ 0,50 $/ejecución | tope por ejecución |
| Experimento de ahorro pequeño vs *frontier* | Bolsa OpenRouter | **puntual ≤ 2 $** (fuera del recurrente) | tope por ejecución |
| Demo pública del panel | Vercel Hobby (estático, datos reales exportados) | 0 € | n/a |
| CI | GitHub Actions (repo privado, minutos Free) | 0 € | límite del plan Free |

- **Coste mensual marginal recurrente: 0 €** (el canary consume céntimos de una bolsa prepago ya activa y compartida). **Total del portfolio sin cambios: `~9,5–13 €/mes` ≤ 20 €.**
- **No se usa HF PRO:** disco efímero y sin PostgreSQL gestionado; un 4.º backend no aporta a la demo. **No se despliega el proxy en público** (riesgo de abuso de cuota y DoS económico).
- Los fallos de red/cuota en CI se marcan `INCONCLUSIVE`, nunca como regresión ni como aprobado (ADR-002).

## Alternativas descartadas
- **Gateway propio:** reimplementar enrutado, presupuestos y fallbacks; fuera de alcance.
- **SQLite:** más simple, pero no cubre el estándar relacional de producción ni la concurrencia del proxy.
- **Langfuse / Grafana:** fuera de alcance; Phoenix basta y es coherente con FinRAG.
- **`:free` como primario en CI:** gratis pero *flaky* (429, deriva de modelo); se reserva para local y para tests de fallback.
- **Contenedor Presidio por HTTP (integración nativa de LiteLLM):** ver ADR-002.

## Consecuencias
- (+) 0 € recurrentes, presupuesto aplicado por un componente probado, demo pública sin backend.
- (−) Acoplamiento a la versión de LiteLLM (hooks y esquema de callbacks) → versión fijada y verificación de contrato de claves/tipos en `make smoke`.
- (−) Dos bases de datos en una instancia: hay que documentar bien quién es dueño de qué.
- Requiere un secreto de CI (`OPENROUTER_API_KEY`) restringido al workflow del gate; nunca en el repo.
