# Fase 0 · Encargos para el Auditor (Gemini 4 Neon)

> Dos encargos independientes, cada uno en **su propio worker de Orca y sesión limpia**, en modo **solo lectura** sobre la rama `fase-0-arquitectura`. Ninguno modifica archivos; ambos devuelven solo el informe (`worker_done`).
> Lanzamiento orientativo: `--agent antigravity --surface terminal --worktree path:<RUTA_REPO>` con el modelo indicado en cada encargo.

---

## Encargo 1 · Prompt A (Calibración) — `gemini-4-neon-medium`

```markdown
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
```

**Contexto adicional para este proyecto (añadir al final del prompt):**
```markdown
Contexto de LLMGate: `AGENTS.md` lista al final 4 módulos opcionales §2b como *candidatos* (ML/LLM/Evaluación, UI/Frontend, API pública ↔ Frontend, Fuentes externas sin versionar). Para cada uno indica explícitamente **Activar** (y desde qué fase) o **Podar**, contando cada activación dentro del máximo de 3 ajustes. Ten en cuenta que el proyecto se apoya en LiteLLM Proxy (hooks y callbacks de terceros con versión fijada) y que el panel React llega en Fase 3.
```

---

## Encargo 2 · Pre-revisión de ADR y plan de Fase 1 — `gemini-4-neon-high`

```markdown
Actúa como Auditor estricto del protocolo SDD + TDD v2.3.6 de este repositorio, en modo ESTRICTAMENTE SOLO LECTURA.

Lee `AGENTS.md`, `SPEC.md`, `MEMORY.md`, `docs/adr/ADR-001-stack-coste-litellm.md`, `docs/adr/ADR-002-pii-espana-eval-gate.md` y `docs/phases/fase-1/plan.md`. Lee también, solo para contrastar costes, `~/Documents/Obsidian/Stacks Proyectos/Pagos infraestructuras.md`.

Pre-revisa el diseño antes de que se abra ningún ticket:
1. **ADR-001:** ¿el stack y la separación de bases (`litellm` vs `llmgate`) son coherentes? ¿Los límites de LiteLLM asumidos (presupuestos que exigen BD, `num_retries: 0`, `fail_closed_budget_enforcement`, contratos de Structured Outputs / tool calling) están bien planteados y son verificables? ¿El cálculo de coste respeta el tope global compartido (`≤ 20 €/mes`) y separa recurrente de puntual?
2. **ADR-002:** ¿la validación de cada identificador español es correcta (DNI/NIE módulo 23, IBAN ES módulo 97, CIF, teléfonos)? ¿El dataset (80–100 textos, ≥ 25 % hard negatives, split calibration/test) y los umbrales pre-registrados son defendibles? ¿El gate distingue de forma fiable `PASS`/`FAIL`/`INCONCLUSIVE` y el tope duro del canary es real (no una alerta)?
3. **Plan de Fase 1:** ¿los tickets caben en 200–400 líneas, tienen CA verificables con casos negativos y de frontera, y el orden T0→T4 evita dependencias circulares? ¿Hay algún CA que no se pueda probar sin red o sin gasto?
4. Busca contradicciones entre `SPEC.md`, los ADR, el plan y las invariantes de `AGENTS.md`.

Formato obligatorio:
- **Veredicto:** `APROBADO` | `APROBADO CON CONDICIONES` | `BLOQUEADO`
- Hallazgos `P0/P1/P2` × `aplicable-directo` / `escalar`, cada uno con fichero y sección.
- 2–3 preguntas de desafío al Orquestador.
- Nunca un "todo bien" sin mejoras.

No modifiques ningún archivo; entrega solo el informe.
```

---

## Tras los informes (Orquestador)
1. Filtro YAGNI sobre cada hallazgo (checklist de `Auditoría de workflow.md`).
2. Resumen al usuario en 2–5 líneas + propuesta de cambios en `AGENTS.md`, ADR y plan.
3. Con visto bueno: aplicar cambios, marcar ADR como **Aceptados** y abrir la rama `fase-1-pii`.
