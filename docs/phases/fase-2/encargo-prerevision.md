# Fase 2 · Encargo de pre-revisión — `gemini-4-neon-high`

> Worker nuevo de Orca, sesión limpia, **solo lectura** sobre la rama `fase-2-eval-gate`. Devuelve el informe con `worker_done`.

```markdown
Actúa como auditor de arquitectura y de flujos SDD + TDD multi-agente. Pre-revisa el plan de la Fase 2 de LLMGate y su nuevo ADR antes de abrir ningún ticket.

Repo: /Users/wesk/orca/projects/LLMOps liger, rama `fase-2-eval-gate`. Lee: `AGENTS.md` (invariantes 1–8, rutas protegidas, carriles), `SPEC.md`, `MEMORY.md`, `docs/adr/ADR-001-stack-coste-litellm.md`, `docs/adr/ADR-002-pii-espana-eval-gate.md` (Decisión B y anexos), **`docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md`** (nuevo, propuesto) y **`docs/phases/fase-2/plan.md`** (borrador v1). Como contexto: `docs/phases/fase-1/auditoria-fase-1.md`, `docs/phases/fase-1/contrato-guardrail-r3.md` y el código de `src/llmgate/`, `scripts/`, `docker/`, `litellm/config.yaml`.

Reglas: no modifiques archivos, no hagas commits, no leas `.env`. Puedes leer el código instalado de LiteLLM 1.114.0 en `.venv/lib/python3.12/site-packages/litellm/` para verificar supuestos.

Revisa en especial:
1. **Tope duro ≤ 0,10 $ por ejecución:** ¿las 3 barreras (clave virtual efímera con `max_budget`, cortacircuitos peor caso secuencial, límite de crédito de la clave OpenRouter de CI) son realmente duras? ¿Cómo se emite la clave virtual efímera en CI (requiere Postgres y la master key) y cómo se garantiza que no queda viva? ¿El precio por token del modelo de CI está pre-registrado y qué pasa si OpenRouter cambia el precio?
2. **Veredicto tri-estado:** ¿la clasificación respuesta / rechazo del guardrail / fallo de infraestructura es completa y determinista? ¿Qué casos frontera (timeouts, respuestas truncadas por `max_tokens`, JSON inválido, 200 con error en el cuerpo) caen en el sitio equivocado?
3. **ADR-003:** ¿la arquitectura hexagonal ligera es proporcionada (YAGNI) para este alcance? ¿Los puertos propuestos son los mínimos? ¿El test de arquitectura por AST es suficiente? ¿Algo debería quedarse fuera hasta la Fase 3?
4. **Orden y troceado de tickets:** dependencias invertidas, tickets demasiado grandes (> 150 líneas de producción o > 2 ficheros de producción) o asignación A/B inadecuada.
5. **Seguridad y privacidad en CI:** secreto `OPENROUTER_API_KEY` solo en el workflow del gate (¿y en PR de forks?), comentario del PR e informe HTML sin PII ni secretos, línea base desde artefactos (¿manipulable por un PR?).
6. **Pre-registro:** conjunto adversarial y umbrales del canary fijados antes de medir; casos del canary sin PII real; nada ajustado contra `test`.
7. **Deuda de Fase 1 (T1):** ¿está bien priorizada y acotada?

Formato (español): **Veredicto** `APROBADO` / `APROBADO CON CONDICIONES` / `BLOQUEADO`; hallazgos `P0/P1/P2` × `aplicable-directo` (el Orquestador lo corrige en el plan/ADR) / `escalar` (decisión del usuario), cada uno con evidencia y cambio mínimo propuesto; 2–3 preguntas de desafío. Nunca un «todo bien» sin mejoras concretas.
```
