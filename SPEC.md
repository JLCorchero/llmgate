# SPEC — LLMGate (índice vivo)

> Índice ≤ 120 líneas. Apunta a ADR, planes y contratos; no los duplica. Estado: **proyecto cerrado** (2026-12-21): fases 0–4 terminadas y fusionadas en `main`.

## 1. Objetivo
Capa fina de LLMOps **sobre LiteLLM Proxy** (sin reimplementar el enrutado) para operar en producción FinRAG y CampaignPilot con **3 piezas medibles** + un cierre MCP acotado.

## 2. Invariantes
1. **Reproducible en local a 0 €:** `docker compose` completo; ningún test de `make check` hace red ni gasta.
2. **Coste marginal 0 €/mes;** ningún proveedor de pago sin tope duro (prepago o `max_budget` que corte).
3. **Stack fijado:** Python 3.12+ (`uv`, `ruff`, `pytest`), FastAPI + Pydantic v2, PostgreSQL + Alembic, LiteLLM Proxy por digest, Presidio, OpenTelemetry + Phoenix, SDK `mcp`; panel en React + Vite + TypeScript + Tailwind.
4. **YAGNI:** fuera de alcance lo listado en §8; no se reimplementa el enrutado de LiteLLM.
5. **Privacidad:** ningún texto con PII sin filtrar sale hacia un proveedor (guardrail `default_on: true`); datasets solo sintéticos; el texto original nunca se registra (`turn_off_message_logging: true`; solo tipo, recuento, acción y hash salado).
6. **Gate acotado:** en cada PR, gate determinista + canary de ≤ 12 casos con tope duro de 0,10 $ por ejecución.
7. **Sin punto único de fallo:** la integración con FinRAG y CampaignPilot es opcional; no hay proxy público desplegado.
8. **Cero secretos** en Git; `.env` nunca se versiona.

## 3. Piezas y contrato público

### P1 · Filtrado PII España (Fase 1) — ADR-002
- Reconocedores Presidio con validación matemática: DNI/NIE (módulo 23), IBAN ES (módulo 97, ISO 13616), CIF (algoritmo AEAT), teléfonos (exigen `+34` o contexto), emails.
- Se ejecuta como **guardrail pre-call de LiteLLM** en proceso con `default_on: true`; acción por política (`policies/pii.yaml`): `mask` (defecto, placeholder `<ES_DNI>`…) o `block` (prevalece).
- Cubre `content`, argumentos de `tool_calls`, mensajes `role: "tool"` e `input` de embeddings; `response_format`/`tools`/`tool_choice` intactos.
- Salida auditada: solo tipo de entidad, recuento y hash; nunca el texto original.
- Dataset `evals/pii/`: 80–100 textos sintéticos multi-entidad de un generador determinista, con *hard negatives* y soporte mínimo por entidad; split `calibration`/`test` estratificado.
- Métricas: Precision, Recall, F1 por entidad y global; falsos positivos en *hard negatives*.

### P2 · Eval Gate en CI (Fase 2) — ADR-002
- Prompts versionados en `prompts/*.yaml` (id, versión, modelo lógico, plantilla, esquema de salida).
- Disparo en PR y en push a `main` si cambian los prompts, la evaluación, las políticas o el código que decide el veredicto (lista en la decisión D3 del plan).
- Orden: **gate determinista sin LLM** → **canary de máximo 12 casos en total** (tope duro `≤ 0,10 $`/ejecución: LiteLLM + cortacircuitos propio) → diff de métricas comentado en el PR → informe HTML como artefacto → check obligatorio que bloquea el merge bajo umbral.
- Códigos de salida: `PASS` = 0, `FAIL` = 1, `INCONCLUSIVE` = 2 (red, cuota, tope de gasto; no aprueba).
- Dataset completo: workflow manual / pre-release.
- Demo: PR real con el gate en rojo enlazado en el README (el bloqueo del merge se activa al hacer público el repo).

### P3 · Coste, presupuesto, fallback y observabilidad (Fase 3) — ADR-001
- Registro por petición: proyecto, modelo, tokens, coste, latencia, estado, fallback usado.
- Presupuestos duros por proyecto (corte efectivo con claves virtuales/`max_budget` de LiteLLM; declarados y registrados en PostgreSQL).
- Fallback verificado simulando caída de proveedor; `num_retries=0` explícito; tests de contrato de *Structured Outputs* y *tool calling*.
- Experimento de ahorro: modelo pequeño vs *frontier* sin degradar calidad (gasto puntual ≤ 2 $).
- Persistencia: PostgreSQL + Alembic (base `llmgate`; LiteLLM usa su propia base `litellm`): `budgets`, `eval_runs`, `llm_events`, `pii_events`.
- Observabilidad: OpenTelemetry → Arize Phoenix local.
- Panel: React + Vite + TS + Tailwind sobre API FastAPI de solo lectura (local); versión estática exportada desde datos reales en Vercel Hobby (demo pública).
- Integración opcional: FinRAG y CampaignPilot vía `LLM_BASE_URL`.

### P4 · Mini servidor MCP (Fase 4, acotado) — ADR-005
- SDK oficial `mcp` (`stdio`), 4 tools tipadas **de solo lectura**: `spend_and_budgets`, `recent_eval_runs`, `failed_eval_runs` y `pii_summary`; contrato congelado en `contracts/mcp-tools.json`.
- Fuentes: PostgreSQL con rol de solo lectura o el export estático del panel. Tests deterministas; coste 0 €.

## 4. Objetivos medibles (pre-registrados, borrador en ADR-002)
| Métrica | Objetivo |
|---|---|
| Recall DNI/NIE e IBAN (split `test`) | ≥ 0,95 |
| Recall CIF, teléfono y email (split `test`) | ≥ 0,90 |
| Precision global PII (split `test`) | ≥ 0,95 |
| F1 global PII (split `test`) | ≥ 0,93 |
| Falsos positivos en *hard negatives* legales | 0 |
| Coste canary por PR | ≤ 0,10 $ (tope duro) |
| Coste mensual marginal del proyecto | 0 € |
| Fallback ante caída simulada | 100 % de casos servidos por el secundario, sin reintentos ocultos |

## 5. Configuración servida
- `litellm/config.yaml`: modelos lógicos, fallbacks, guardrail PII (`default_on`), callbacks, `turn_off_message_logging`, `num_retries: 0`.
- `docker/litellm.Dockerfile`: imagen de LiteLLM fijada + Presidio + `llmgate`.
- `policies/`: umbrales del gate y política PII.
- Variables de entorno: ver `.env.example` (solo nombres).

## 6. Comandos
- `make check`: lint + formato + tests + comprobaciones de estructura (sin red, 0 €).
- `make smoke`: smoke real determinista a 0 € (compose con Postgres + `mock-llm` + LiteLLM, env temporal aleatorio, limpieza garantizada).

## 7. Documentos
- Decisiones: `docs/adr/` (ADR-001 stack y coste, ADR-002 PII y gate, ADR-003 arquitectura, ADR-004 persistencia y telemetría, ADR-005 servidor MCP).
- Guías: `docs/guia-conexion-proyectos.md`, `docs/guia-phoenix.md`, `docs/guia-caidas-base.md`, `docs/guia-mcp.md`.
- Historial por fase: `docs/phases/fase-0/` a `fase-4/` (planes, pre-revisiones, entregables y auditorías) y `docs/phases/cierre/` (publicación).
- Resultados reales: `docs/phases/fase-3/resultado-experimento.md` y `resultado-sesion-prueba.md`.

## 8. Fuera de alcance
Caché semántica, Locust, Grafana, Kubernetes, Langfuse, Azure, Streamlit, NER de nombres propios en v1, proxy público desplegado.
