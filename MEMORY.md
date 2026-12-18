# MEMORY — LLMGate (estado vivo; se sobrescribe, no se acumula · ≤ 150 líneas)

## Foto actual (2026-12-17)
- **Fase 0 · diseño y preparación** en la rama `fase-0-arquitectura`. Sin código de producción.
- Hecho: esqueleto (AGENTS, SPEC, MEMORY, ADR-001/002, Makefile, `.gitignore`, `.env.example`), notas de Obsidian y **puerta del Auditor superada**: Prompt A + pre-revisión (`APROBADO CON CONDICIONES`, 4 P0 resueltos en diseño). Resumen en `docs/phases/fase-0/auditoria-fase-0.md`.
- ADR-001 y ADR-002 **Aceptados** (2026-12-17). Plan de Fase 1 v2 (T0–T6) aprobado por el usuario.
- Fase 0 cerrada con merge en `main`; remoto privado `github.com/JLCorchero/llmgate`.
- **Fase 1 terminada y fusionada en `main`** (merge `8b0eca3`, 2026-12-17): T0–T6 + carriles rápidos + 3 rondas de auditoría (**APROBADO** en ronda 3; resumen en `docs/phases/fase-1/auditoria-fase-1.md`). Medición única en `test`: PASS con 1,0 (optimista, dataset sintético). Guardrail según `docs/phases/fase-1/contrato-guardrail-r3.md`. Siguiente: **preguntar al usuario antes de abrir la Fase 2**.
- **Fase 2 abierta** (rama `fase-2-eval-gate`, 2026-12-17, con OK del usuario): borrador de plan `docs/phases/fase-2/plan.md` (T0–T8) + ADR-003 propuesto. Pre-revisión Neon `high`: APROBADO CON CONDICIONES (3 P0 · 6 P1 · 2 P2), `aplicable-directo` incorporados en plan v2 y ADR-003 v2. Plan v3 con decisiones del usuario: D1 adversarial 0 FP bloqueante + recall informativo; D2-a canary también en push a main (3 rutas) para línea base; D2-b `eval-full.yml` pospuesto a pre-release. Plan v3 y ADR-003 **aprobados** por el usuario. T0 (contratos pre-registrados: 2 prompts, 12 casos del canary, adversarial 16+10, `gate.yaml`, `jsonschema` en dev) hecho. T1a hecho (`c623bc4`: conjuntos fijos de claves del proxy verificados contra LiteLLM 1.114.0 incluidas constantes, credenciales y `num_retries` rechazados, rechazos auditados; regresión de streaming cazada en ronda 2 con `_litellm_stream_usage_injected`). Fronteras de reconocedores: usuario elige **B1** (`_` como separador Unicode, letras pegadas siguen fuera) → **T1c hecho** (calibration sin cambios, 1,00; 6 mutaciones atrapadas). T1b hecho (SSE en mock-llm, pasos 6–7 de streaming en el smoke; logs pasan a paso 8). T2a hecho (Verdict, CostBreaker con garantías (a)–(d): nunca recorta el gasto real, test AST por lista blanca; 10 mutaciones atrapadas). T2b hecho (score_case con 8 aserciones, compare_with_baseline fail-closed, canary_verdict, GateReport sin texto libre; 10 mutaciones atrapadas; el dominio parsea JSON con pydantic porque `json` no está en la lista blanca). T3 hecho (check_versioning, check_pricing, puertos + fakes, adaptadores ficheros/git, baseline JSON, EnginePiiScanner; 9 mutaciones atrapadas tras corregir un test que pasaba por la razón equivocada). T4 hecho (classify con tabla cerrada, regex anclada para el código del guardrail tras ronda 2, ProxyLlmClient urllib, FakeLlmClient, smoke paso 8; 8 mutaciones atrapadas). T5 hecho (run_gate + CLI; ronda 2: línea base antes del canary y resumen adversarial en el informe; test añadido en revisión para deriva en el último caso). **Medición única hecha** (anexo ADR-002): gate determinista PASS, `test` 1,00, adversarial 0 FP, recall informativo de variantes DNI 0,67 · NIE 0 · IBAN 0,5 · CIF 1 · tel 0,5 · email 1. T6 hecho (render Markdown/HTML con marcador fijo `<!-- llmgate-eval-gate -->`, escape completo, `pii_metrics` en el informe; 7 mutaciones atrapadas). T7a hecho (barrera 422 de LiteLLM probada en smoke paso 9, `config.ci.yaml`, `scripts/canary_key.py`, gate de punta a punta en smoke paso 10). T7b hecho (`eval-gate.yml` + agregador `eval-gate` + `docker-compose.ci.yml`; disparadores ampliados, decisión D3 del usuario). T7c hecho (`content_filter` = caso fallido `content_filtered`, enmienda ADR-003). T7d hecho (canary en `openrouter/mistralai/ministral-14b-2512`; `gpt-4.1-nano` solo lo sirve Azure y su filtro bloqueaba `finrag-06`; anexo ADR-002). Prompt `campaignpilot.copy` 1.0.1 (D5). **Gate en `PASS` en el PR #1 (borrador): 11/12 y 12/12.** Cada push al PR lanza un canary de pago (~0,0025 $). Secreto `OPENROUTER_API_KEY` puesto. Check obligatorio imposible en repo privado con el plan actual de GitHub: propuesta, activarlo al hacerlo público (pendiente de que el usuario lo confirme). Sin probar aún: línea base (necesita un push a `main`). **Siguiente:** T8 (demo + auditoría de cierre). Pendientes de carril rápido: aviso de soporte 0 en `pii_eval`, NIE `X0000000`.
- Bloqueado sin visto bueno: merges a `main`, recarga de OpenRouter.

## Reglas clave (resumen; la fuente es AGENTS.md)
- SDD + TDD v2.3.6: rojo por aserción → revisión → verde; 2 commits por ticket; commits sin nombres de agentes ni modelos.
- Rutas protegidas (solo Orquestador): SPEC/AGENTS/MEMORY, `prompts/`, `policies/`, `evals/`, `src/llmgate/api/schemas.py`, `docs/adr/`, dependencias.
- Rutas de infraestructura (worker solo si el ticket lo declara): `litellm/config.yaml`, `docker/`, `docker-compose.yml`, `migrations/`, `.github/workflows/`.
- Solo el Orquestador escribe en Obsidian (2 notas de LLMGate). `Pagos infraestructuras.md` es de solo lectura.

## Invariantes
- 0 € en local · coste mensual marginal 0 € · tope global del portfolio ≤ 20 €/mes.
- Sin Streamlit, Langfuse, Grafana, K8s, Azure, Locust ni caché semántica.
- Nunca texto con PII hacia el proveedor ni en logs, trazas o BD.
- Canary: máximo 12 casos en total, ≤ 0,10 $/ejecución (LiteLLM + cortacircuitos propio); dataset completo solo en manual/pre-release.
- Guardrail con `default_on: true`; `turn_off_message_logging: true`; `num_retries: 0`.

## Decisiones tomadas (usuario, 2026-12-17)
- Nombre: **LLMGate** (repo `llmgate`, paquete `llmgate`). El directorio local sigue siendo `LLMOps liger`.
- Panel: React + API de solo lectura en local; versión estática con datos reales exportados en Vercel Hobby para la demo pública.
- Canary en CI: modelo pequeño estable de pago vía bolsa OpenRouter con tope duro por ejecución (≤ 0,10 $); `:free`/Groq solo en local y en tests de fallback. Fallo de red/cuota = `INCONCLUSIVE`, separado de regresión.
- Repo privado hasta el cierre (cierre público híbrido v2.3.6 + Prompt D).
- Rutas protegidas en modo mixto (ver Reglas clave).
- Bolsa OpenRouter (~3,32 $): experimento de ahorro ≤ 2 $; **recarga de 4–5 $ antes de la Fase 3** con confirmación previa.
- `ES_PHONE`: se exige `+34` o contexto (prioridad 0 FP).
- Canary: tope total de 12 casos por PR.

## Decisiones de diseño (ADR-001/002 aceptados)
- **Fases 2–4 (usuario, 2026-12-17):** Arquitectura Hexagonal ligera + DDD ligero + SOLID sin sobreingeniería y **sin refactorizar Fase 1**: dominio puro sin red ni BD (cortacircuitos de coste, veredicto PASS/FAIL/INCONCLUSIVE, agregaciones, reglas de presupuesto); puertos pequeños con `typing.Protocol` (cliente LLM del Eval Gate, repositorio de lectura de PostgreSQL) con adaptador real + fake en memoria; casos de uso de lectura compartidos por API FastAPI, export estático (Vercel) y servidor MCP. Se incorpora al plan de Fase 2 (con pre-revisión de Neon `high`).
- Guardrail propio en proceso con `spacy.blank("es")` e imagen derivada `docker/litellm.Dockerfile`.
- Dos bases en una instancia PostgreSQL: `litellm` (Prisma) y `llmgate` (Alembic); `budgets` guarda `key_alias`, nunca la clave.
- Presupuesto aplicado por LiteLLM (`max_budget` + `fail_closed_budget_enforcement`); en CI, además, cortacircuitos propio.
- Umbrales: recall DNI/NIE/IBAN ≥ 0,95; CIF/PHONE/EMAIL ≥ 0,90; precision ≥ 0,95; F1 ≥ 0,93; 0 FP en hard negatives.
- Gate: códigos 0/1/2 (PASS/FAIL/INCONCLUSIVE). NER de nombres fuera de v1.

## Fases
- Fase 0 · diseño y esqueleto — cerrada
- Fase 1 · PII España — cerrada y fusionada
- Fase 2 · Eval Gate en CI — **plan v2 en revisión**
- Fase 3 · FinOps, fallback, Postgres, Phoenix y panel (re-evaluar módulo UI con Prompt A)
- Fase 4 · Mini servidor MCP + cierre público

## Hallazgos abiertos
- Aplazado a Fase 2 (de la auditoría): streaming en el smoke (mock sin SSE), `api_base`/`api_key`/`api_version`/`provider_specific_header` en el cuerpo, claves `litellm_*` del cliente en `metadata` (**confirmado por Neon: LiteLLM no las limpia → T1a**), `requester_metadata` divergente, aviso de soporte 0 en `pii_eval`, campos muertos de `PiiPolicy`, NIE `X0000000`, auditar rechazos `unsupported`, conjunto adversarial manual.
- T5 → partes de `content` distintas de `text`/`image_url` se **rechazan** (decisión del usuario, `fix(pii)`). Política en la imagen vía `LLMGATE_PII_POLICY`; el proxy devuelve 4xx ante `PiiBlockedError` (smoke). Deps de la imagen fijadas en `docker/requirements-pii.txt` (regenerar desde `uv.lock`).
- Carriles rápidos desde la última auditoría: 0 (la auditoría de cierre de Fase 1 cubrió todos).
- Entorno local macOS Intel: sin `presidio-anonymizer` ni `litellm[proxy]` (cryptography ≥ 49 sin wheels); el proxy completo solo en la imagen Linux.
- Contexto de Presidio: requiere el componente spaCy `lower_lemma` (anexo de ADR-002).
- Skills de `.agents/skills/`: ninguna usada en Fase 1.
- Check obligatorio de `main` y secreto `OPENROUTER_API_KEY` de CI: los configura el usuario en GitHub (Fase 2).

## Comandos
- `make check` · `make smoke` · `make help`
