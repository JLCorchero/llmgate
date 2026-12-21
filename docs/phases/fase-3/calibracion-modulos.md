> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

> Informe recibido el 2026-12-20 sobre el plan v4, sin editar. Los ajustes se deciden con el usuario.

# Informe de calibración de módulos (Fase 3)

## 1. Evaluación general del protocolo (`AGENTS.md`)
El protocolo actual (`AGENTS.md`, `SPEC.md` de 70 líneas y las notas de estado de 68 líneas) encaja bien con el dominio y la madurez de LLMGate al entrar en la Fase 3: mantiene la separación entre `make check` (offline, 0 €) y `make smoke` (entorno real efímero con `mock-llm`), protege contratos y reglas pre-registradas, y ya prevé dos carriles (`Completo` y `Rápido`). No conviene podar `SPEC.md` ni los carriles.

### Módulos ya activos (§2b)
- **ML / LLM / Evaluación (desde Fase 1): sigue encajando.** Cubre de forma directa el experimento pequeño vs *frontier* del Bloque B (`T8a`–`T8c`): criterios y dataset pre-registrados en Git antes de medir, separación respecto a `canary`/`test`, veredicto con `INCONCLUSIVE`, tope duro de gasto y ejecución con cuota fuera del ciclo del ticket. No requiere cambios.
- **Fuentes externas sin versionar (desde Fase 1, T4): sigue encajando.** En Fase 3 Bloque A absorbe tanto el acoplamiento a LiteLLM 1.114.0 (callbacks, `disable_spend_logs`, `fail_closed_budget_enforcement`, fallbacks con `num_retries: 0`) como la incorporación de Arize Phoenix fijado por digest (`T6`), verificados en `make smoke` con `mock-llm` a 0 €. No hace falta crear un módulo aparte de observabilidad: los checks de no-fuga en logs, trazas y BD (`litellm` y `llmgate`) encajan en el smoke ya previsto.

### Cuestionamiento de «Calibración · Módulo UI/Frontend (evaluación provisional)» (`docs/phases/fase-3/plan.md`)
- **API pública ↔ Frontend:** **Activar desde el Bloque B (T7).** En Fase 0 se podó con razón porque no había `web/`. En el Bloque B convergen tres consumidores/productores del mismo contrato (`src/llmgate/api/schemas.py` + `readmodels/`, el export estático JSON de `T9` y los tipos TypeScript de `T11`, que deben funcionar igual contra API local y JSON estático), además del futuro MCP en Fase 4. El TDD de Python no atrapa derivas de contrato entre backend, export y TypeScript.
- **UI / Frontend:** **Podar (no activar como módulo en `AGENTS.md`).** Se rechaza la activación provisional del plan:
  1. `web/` es una única página de solo lectura que nace y termina en un solo ticket (`T11`); en Fase 4 no crece la UI.
  2. La parte automática propuesta por el plan (`lint` y `build` en `make check`) ya existe en `AGENTS.md` (línea 22) y en `Makefile` (líneas 40–45, target `web-check`). Añadir un módulo permanente solo duplica esa regla.
  3. La revisión visual en navegador (estados carga/vacío/error, etiquetas `simulated` y «sesión de prueba», teclado/móvil y 0 llamadas externas en modo estático) es un criterio de cierre puntual de `T11`/Bloque B, no una disciplina recurrente del repo. Mantenerlo podado evita la tentación de meter Vitest/RTL, Playwright o Storybook para una página estática.

---

## 2. Propuestas de ajuste (3 en total: 2 Podar, 1 Añadir)

### Ajuste 1 · Activar módulo `API pública ↔ Frontend` (desde Bloque B / T7)
- **Tipo:** `Añadir`
- **Evidencia en el repo:** `AGENTS.md` § Módulos activos (línea 90) y § Rutas protegidas (línea 29, solo cita `src/llmgate/api/schemas.py`); `docs/phases/fase-3/plan.md` (§ T7, T9, T10, T11); `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md` (`readmodels/` compartido por API, export y MCP).
- **Problema real que resuelve:** Detecta de forma automática y offline cualquier deriva entre `schemas.py`, el OpenAPI/JSON Schema del export estático y los tipos TypeScript de `web/`.
- **Complejidad que añade:** Muy baja y 0 €: congelar OpenAPI y JSON Schema en T7 y comprobar diff de tipos TS en directorio temporal + validación del export en `make check`.
- **Cambio mínimo en `AGENTS.md` (al abrir el Bloque B):**
  - En `### Rutas protegidas`, junto a `src/llmgate/api/schemas.py`, incluir los ficheros congelados de OpenAPI y JSON Schema del export definidos en T7.
  - En `## Módulos activos (§2b)`, añadir:
    `- **API pública ↔ Frontend (desde Fase 3, Bloque B / T7):** \`schemas.py\`, OpenAPI y el JSON Schema del export son el contrato congelado; \`make check\` falla sin red si los tipos TypeScript de \`web/\` divergen del contrato o si el export estático no valida contra el esquema.`

### Ajuste 2 · Mantener podado el módulo `UI / Frontend`
- **Tipo:** `Podar`
- **Evidencia en el repo:** `docs/phases/fase-3/plan.md` («Calibración · Módulo UI/Frontend (evaluación provisional)» y `T11`); `AGENTS.md` § Parámetros (línea 22); `Makefile` (`web-check`, líneas 40–45); `SPEC.md` § P3–P4.
- **Problema real que resuelve:** Evita duplicar `web-check` en un módulo nuevo y frena la sobreingeniería de tooling de tests UI (E2E, Storybook, regresión visual o suites DOM) para una sola página de solo lectura que no evoluciona en Fase 4.
- **Complejidad que elimina:** Un módulo permanente innecesario en `AGENTS.md` y la fricción de forzar tests de componentes en `T11`. Basta asegurar comprobación de tipos (`tsc --noEmit`) dentro del `web-check` existente en `Makefile` y verificar en navegador al cerrar el Bloque B.
- **Cambio mínimo en `AGENTS.md` (en `## Módulos activos (§2b)`, sustituyendo la línea de `Podados` al abrir el Bloque B):**
  - `- **Podados:** **UI / Frontend** (panel de una sola página de solo lectura en T11; sin E2E, Storybook ni regresión visual: bastan \`web-check\` —lint, tipos y build offline— en \`make check\` y revisión manual en navegador al cierre del Bloque B).`

### Ajuste 3 · Eliminar la sección sin uso `### Skills` de `AGENTS.md`
- **Tipo:** `Podar`
- **Evidencia en el repo:** `AGENTS.md` líneas 80–83 (`### Skills`, que exige que cada spec nombre `.agents/skills/<x>/SKILL.md`); en la raíz del repositorio no existen `.agents/` ni `skills-lock.json`, y ni `SPEC.md` ni los planes de Fase 1, 2 y 3 referencian skills locales.
- **Problema real que resuelve:** Retira una regla muerta que no se cumple ni aporta valor en este repo y genera ruido en cada lectura del protocolo por los agentes.
- **Complejidad que elimina:** 4 líneas de ceremonia inoperante en `AGENTS.md` (sin impacto en código ni estructura).
- **Cambio mínimo en `AGENTS.md`:** Borrar el bloque `### Skills` (líneas 80–83).

---

## 3. Desajustes con `AGENTS.md` detectados aparte (sin repetir pre-revisión)
No hay contradicciones bloqueantes con las 8 invariantes, pero conviene alinear dos puntos menores en `AGENTS.md` antes de ejecutar la Fase 3:
1. **Rutas de infraestructura en singular (`AGENTS.md` línea 35):** lista `litellm/config.yaml` y `docker-compose.yml`, pero ya existen `litellm/config.ci.yaml` y `docker-compose.ci.yml` y la Fase 3 añade `litellm/config.experiment.yaml` más un override de Compose (`T8a`). Conviene generalizar a `litellm/` y `docker-compose*.yml` para que la revisión estricta (`default_on`, `turn_off_message_logging`, `num_retries: 0`, versiones fijadas) cubra todas las variantes sin ambigüedad.
2. **Paso «Rojo» en `T11` (`AGENTS.md` línea 58 vs poda de UI):** si se poda el tooling de tests UI en `web/`, `T11` no tendrá tests unitarios de componentes en rojo por aserción; conviene dejar explícito en el ticket `T11` que su verificación automatizada es el contrato congelado + `web-check` (`lint`, tipos, `build`) más la checklist manual en navegador, evitando que un worker instale Vitest/RTL para cumplir literalmente el paso 1 del flujo.
