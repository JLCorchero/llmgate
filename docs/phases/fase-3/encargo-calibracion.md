# Fase 3 · Encargo de calibración de módulos — revisor independiente (`medium`)

> Worker nuevo y sesión limpia, distinto del que pre-revisó el plan. Solo lectura sobre la rama `fase-3-plan`.

Actúa como auditor de arquitectura de software y flujos de trabajo multi-agente.

Revisa el árbol de directorios de este repositorio y lee `AGENTS.md`. Si existe `SPEC.md`, léelo también; si no existe, infiere la arquitectura y el alcance a partir de `README.md`, `docs/adr/` y el código fuente. Respetando estrictamente las invariantes y reglas de aislamiento del proyecto:

1. Evalúa si el protocolo actual (`AGENTS.md`) encaja con el dominio y la fase de madurez del producto:
   - Qué sobra o genera fricción innecesaria (poda: p. ej. eliminar `SPEC.md`, simplificar carriles, quitar reglas que no aplican).
   - Qué puntos ciegos propios de este dominio no atrapa el TDD unitario (p. ej. Contract Testing, Observability-Driven Development, Eval-Driven Development, Property-Based Testing, escenarios de UI, verificación de fuentes externas).
2. Propón un máximo de **3 ajustes en total** (priorizando **podar fricción** antes que añadir ceremonia). Si el protocolo ya encaja bien, indícalo y recomienda mantenerlo igual.
3. Para cada propuesta, especifica:
   - **Tipo:** `Podar` | `Simplificar` | `Añadir`
   - **Evidencia en el repo:** fichero, regla de `AGENTS.md` o decisión arquitectónica concreta.
   - **Problema real que resuelve** y **complejidad que añade (o elimina)**.
   - **Cambio mínimo** necesario en `AGENTS.md` o en la estructura de carpetas.

Mantén un enfoque pragmático y anti-sobreingeniería (YAGNI). No modifiques ningún archivo; entrega solo el informe de recomendaciones.

Contexto de esta calibración:
- Se abre la Fase 3, que añade persistencia, trazas, una API de solo lectura y un panel React de una página. Lee `docs/phases/fase-3/plan.md`, en especial «Calibración · Módulo UI/Frontend (evaluación provisional)», y cuestiónala: no es una decisión cerrada.
- Para los módulos **UI / Frontend** y **API pública ↔ Frontend**, indica **Activar** (y desde qué bloque) o **Podar**. Para los ya activos (ML/LLM/Evaluación y Fuentes externas), di si siguen encajando.
- Cada activación cuenta dentro del máximo de 3 ajustes. Propón el texto exacto, breve, que iría en `AGENTS.md`.
- No repitas la pre-revisión del plan. Si ves una contradicción grave con `AGENTS.md`, señálala aparte.
- No leas `.env`, no hagas commits y no ejecutes nada que llame a un modelo o gaste.

Entrega solo el informe, en español, con `worker_done`.
