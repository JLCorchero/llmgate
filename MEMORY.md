# MEMORY — LLMGate (estado vivo; se sobrescribe, no se acumula · ≤ 150 líneas)

## Foto actual (2026-12-17)
- **Fase 0 · diseño y preparación** en la rama `fase-0-arquitectura`. Sin código de producción.
- Hecho: esqueleto (AGENTS, SPEC, MEMORY, ADR-001/002, Makefile, `.gitignore`, `.env.example`), notas de Obsidian y **puerta del Auditor superada**: Prompt A + pre-revisión (`APROBADO CON CONDICIONES`, 4 P0 resueltos en diseño). Resumen en `docs/phases/fase-0/auditoria-fase-0.md`.
- ADR-001 y ADR-002 **Aceptados** (2026-12-17). Plan de Fase 1 v2 (T0–T6) aprobado por el usuario.
- Fase 0 cerrada con merge en `main`; remoto privado `github.com/JLCorchero/llmgate`.
- **Fase 1 en curso** (rama `fase-1-pii`): **T0–T6 hechos** + carril rápido `fix(pii)` (email por regex propia: el EmailRecognizer de Presidio usaba tldextract → red y descartaba `.test`). **Medición única en `test` (2026-12-17, 58 textos): PASS**, P = R = F1 = 1,0 en las 6 entidades, 0 FP en hard negatives; cifra optimista (dataset sintético generado con las mismas reglas que el detector), ya no se recalibra contra `test`. `make smoke` real en verde (~70 s; mutación `default_on: false` atrapada). Siguiente: **cierre de Fase 1** (entregable + auditoría Neon `medium` en worker distinto, incluye los 2 carriles rápidos).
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
- Guardrail propio en proceso con `spacy.blank("es")` e imagen derivada `docker/litellm.Dockerfile`.
- Dos bases en una instancia PostgreSQL: `litellm` (Prisma) y `llmgate` (Alembic); `budgets` guarda `key_alias`, nunca la clave.
- Presupuesto aplicado por LiteLLM (`max_budget` + `fail_closed_budget_enforcement`); en CI, además, cortacircuitos propio.
- Umbrales: recall DNI/NIE/IBAN ≥ 0,95; CIF/PHONE/EMAIL ≥ 0,90; precision ≥ 0,95; F1 ≥ 0,93; 0 FP en hard negatives.
- Gate: códigos 0/1/2 (PASS/FAIL/INCONCLUSIVE). NER de nombres fuera de v1.

## Fases
- Fase 0 · diseño y esqueleto — **en curso**
- Fase 1 · PII España (T0–T6) — tickets hechos, falta cierre
- Fase 2 · Eval Gate en CI
- Fase 3 · FinOps, fallback, Postgres, Phoenix y panel (re-evaluar módulo UI con Prompt A)
- Fase 4 · Mini servidor MCP + cierre público

## Hallazgos abiertos
- Auditoría Fase 1: **BLOQUEADO** (1 P0 guardrail con 6 caminos de fuga confirmados, P1 CIF minúsculas, P1 smoke sin `pii_blocked`, P1 split sin estratificar por entidad). Usuario: guardrail en **lista blanca** fail-closed; split → desvío documentado en ADR-002 + conjunto adversarial manual en Fase 2. Ronda 2 hecha: guardrail en lista blanca (`b41d957`), CIF minúsculas, `litellm` al grupo dev (make check fallaba en limpio), smoke con `pii_blocked` y deps de la imagen fijadas. P2 aplazados a Fase 2: aviso de entidades sin soporte en `pii_eval`, campos muertos de `PiiPolicy`, NIE `X0000000`, auditoría de rechazos `unsupported`. Pendiente: re-auditoría ronda 2.
- T5 → partes de `content` distintas de `text`/`image_url` se **rechazan** (decisión del usuario, `fix(pii)`). Política en la imagen vía `LLMGATE_PII_POLICY`; el proxy devuelve 4xx ante `PiiBlockedError` (smoke). Deps de la imagen fijadas en `docker/requirements-pii.txt` (regenerar desde `uv.lock`).
- Carriles rápidos desde la última auditoría: 2 (`fix(pii)` email, `fix(pii)` partes de content). Auditoría por lotes a los ~5 o al cierre de Fase 1.
- Entorno local macOS Intel: sin `presidio-anonymizer` ni `litellm[proxy]` (cryptography ≥ 49 sin wheels); el proxy completo solo en la imagen Linux.
- Contexto de Presidio: requiere el componente spaCy `lower_lemma` (anexo de ADR-002).
- Skills de `.agents/skills/`: ninguna usada en Fase 1.
- Check obligatorio de `main` y secreto `OPENROUTER_API_KEY` de CI: los configura el usuario en GitHub (Fase 2).

## Comandos
- `make check` · `make smoke` · `make help`
