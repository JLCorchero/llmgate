# MEMORY — LLMGate (estado vivo; se sobrescribe, no se acumula · ≤ 150 líneas)

## Foto actual (2026-12-17)
- **Fase 0 · diseño y preparación** en la rama `fase-0-arquitectura`. Sin código de producción.
- Hecho: `AGENTS.md` (Core v2.3.6 + invariantes), `SPEC.md`, ADR-001, ADR-002 (ambos **Propuestos**), borrador del plan de Fase 1, `Makefile` (`check`/`smoke`), `.gitignore`, `.env.example`, notas de Obsidian.
- **Siguiente puerta (obligatoria antes de Fase 1):** Prompt A (Calibración) en `gemini-4-neon-medium` + pre-revisión de ADR-001, ADR-002 y plan de Fase 1 en `gemini-4-neon-high`. Encargos en `docs/phases/fase-0/encargos-auditor.md`.
- Bloqueado sin visto bueno del usuario: abrir tickets de Fase 1, commits en `main`, merge.

## Reglas clave (resumen; la fuente es AGENTS.md)
- SDD + TDD v2.3.6: rojo por aserción → revisión → verde; 2 commits por ticket; commits sin nombres de agentes ni modelos.
- Rutas protegidas: SPEC/AGENTS/MEMORY, `prompts/`, `policies/`, `evals/`, `docs/adr/`, `litellm/config.yaml`, `migrations/`, `.github/workflows/`, `docker-compose.yml`, dependencias.
- Solo el Orquestador escribe en Obsidian (2 notas de LLMGate). `Pagos infraestructuras.md` es de solo lectura.

## Invariantes
- 0 € en local · coste mensual marginal 0 € · tope global del portfolio ≤ 20 €/mes.
- Sin Streamlit, Langfuse, Grafana, K8s, Azure, Locust ni caché semántica.
- Nunca texto con PII hacia el proveedor ni en logs, trazas o BD.
- Canary ≤ 0,10 $/ejecución con tope duro; dataset completo solo en manual/pre-release.

## Decisiones tomadas (usuario, 2026-12-17)
- Nombre: **LLMGate** (repo `llmgate`, paquete `llmgate`). El directorio local sigue siendo `LLMOps liger`.
- Panel: React + API de solo lectura en local; versión estática con datos reales exportados en Vercel Hobby para la demo pública.
- Canary en CI: modelo pequeño estable de pago vía bolsa OpenRouter con tope duro por ejecución (≤ 0,10 $); `:free`/Groq solo en local y en tests de fallback. Fallo de red/cuota = `INCONCLUSIVE`, separado de regresión.
- Repo privado hasta el cierre (cierre público híbrido v2.3.6 + Prompt D).

## Decisiones propuestas (pendientes de pre-revisión)
- Guardrail propio de LiteLLM en proceso (no Presidio por HTTP).
- Dos bases en una instancia PostgreSQL: `litellm` (Prisma, de LiteLLM) y `llmgate` (Alembic).
- Presupuesto aplicado por LiteLLM (claves virtuales + `max_budget` + `fail_closed_budget_enforcement`); nuestras tablas declaran y registran.
- `num_retries: 0` explícito; fallback solo por `fallbacks`.
- Umbrales PII pre-registrados: recall DNI/NIE/IBAN ≥ 0,95; precision ≥ 0,95; F1 ≥ 0,93; 0 FP en hard negatives.
- NER de nombres fuera de v1.

## Fases
- Fase 0 · diseño y esqueleto — **en curso**
- Fase 1 · PII España (T0–T4) — plan en borrador
- Fase 2 · Eval Gate en CI (T5–T8)
- Fase 3 · FinOps, fallback, Postgres, Phoenix y panel (T9–T14)
- Fase 4 · Mini servidor MCP (T15) + cierre público

## Hallazgos abiertos
- Módulos opcionales §2b: candidatos listados en AGENTS.md, pendientes de Prompt A.
- Skills de `.agents/skills/`: sin instalar; decidir tras Prompt A.
- Check obligatorio de `main` y secreto `OPENROUTER_API_KEY` de CI: los configura el usuario en GitHub (Fase 2).
- Crear el repo remoto `llmgate` (privado) cuando el usuario lo indique.

## Comandos
- `make check` · `make smoke` · `make help`
