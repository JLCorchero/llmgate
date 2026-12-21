# AGENTS.md — LLMGate

Capa fina de LLMOps sobre **LiteLLM Proxy** para operar en producción FinRAG y CampaignPilot: filtrado de PII española (Presidio), Eval Gate continuo en CI y control de coste/presupuesto/fallback con observabilidad. Cierre acotado con un mini servidor MCP de solo lectura.

- Repo: `llmgate` (privado hasta el cierre; cierre público híbrido de v2.3.7 + Prompt D).
- Paquete Python: `llmgate` (`src/llmgate/`).
- Índice vivo: `SPEC.md` · Estado: `MEMORY.md` · Decisiones: `docs/adr/` · Planes y auditorías: `docs/phases/`.

## Invariantes del proyecto (no negociables)
1. **Reproducibilidad local a 0 €:** `docker compose` completo en local (LiteLLM + PostgreSQL + Phoenix + API + panel); ningún test de `make check` hace red ni gasta.
2. **Presupuesto global del portfolio:** `≤ 40 €/mes` compartido. Coste mensual marginal de LLMGate: **0 €**. Ningún proveedor de pago sin tope duro (prepago o `max_budget` que corte). Fuente de verdad de solo lectura: `~/Documents/Obsidian/Stacks Proyectos/Pagos infraestructuras.md` (no se edita sin confirmación del usuario).
3. **Stack:** Python 3.12+ (`uv`, `ruff`, `pytest`), FastAPI + Pydantic v2, PostgreSQL + Alembic, LiteLLM Proxy (versión fijada), Microsoft Presidio, OpenTelemetry + Arize Phoenix local, SDK oficial `mcp`; UI en React (Vite) + TypeScript + Tailwind. `Makefile` con `make check` y `make smoke`.
4. **Fuera de alcance (YAGNI):** caché semántica, Locust, Grafana, Kubernetes, Langfuse, Azure, **Streamlit (prohibido)**. No reimplementar el enrutado de LiteLLM.
5. **Privacidad:** ningún texto con PII sin filtrar sale hacia un proveedor externo (guardrail con `default_on: true`); datasets solo sintéticos (checksums válidos, cero PII real); nunca se registra el texto original en logs, trazas, errores ni BD (`turn_off_message_logging: true`; solo tipo de entidad, recuento, acción y hash salado).
6. **Eval Gate acotado:** en cada PR solo gate determinista + canary de **máximo 12 casos en total** con tope duro por ejecución (`≤ 0,10 $`, aplicado por LiteLLM y por un cortacircuitos propio); el dataset completo solo en workflow manual / pre-release. Cualquier recarga de la bolsa OpenRouter requiere confirmación del usuario.
7. **Sin punto único de fallo:** la integración con FinRAG y CampaignPilot (`LLM_BASE_URL`) es opcional; sus demos públicas no dependen de LLMGate. Sin proxy público desplegado.
8. **Cero secretos** en Git y en Obsidian; nunca leer ni imprimir `.env` (solo comprobar que la variable existe).

## Protocolo SDD + TDD (v2.3.7)

### Parámetros
- Esfuerzo: todos en `medium` (`high` solo por orden explícita del usuario), **salvo Gemini 4 Neon al pre-revisar planes/ADR de Opus (`high`)**; las auditorías de cierre van en `medium` y en un **worker diferente**.
- Idioma: español en docs, comentarios, commits e informes; inglés en identificadores.
- Comando de tests: `make check` (lint + formato + tests + comprobaciones de estructura [+ build y lint del panel cuando exista `web/`]).
- Smoke real: `make smoke` (rápido, determinista, en entorno temporal; lo ejecuta el Orquestador).
- Invariantes: las 8 de la sección anterior.

### Rutas protegidas (solo Orquestador + usuario)
- `SPEC.md`, `AGENTS.md`, `MEMORY.md`
- contratos públicos y reglas pre-registradas: `prompts/` (prompts versionados), `policies/` (umbrales del gate y política PII), `src/llmgate/api/schemas.py`, `src/llmgate/readmodels/domain/views.py`, `contracts/`, `web/src/contract.ts` (generado)
- evaluación: `evals/` (datasets y splits; los genera un script determinista en `scripts/` que puede escribir un worker, pero el Orquestador revisa la salida y hace el commit)
- ADR: `docs/adr/`
- dependencias: `pyproject.toml`, `uv.lock`, `web/package.json`, `web/package-lock.json`

### Rutas de infraestructura (worker solo si el ticket lo declara; revisión estricta del Orquestador)
- `litellm/` (todas las configuraciones), `docker/` (Dockerfile de LiteLLM + Presidio), `docker-compose*.yml`, `migrations/`, `.github/workflows/`
- Todo cambio aquí exige en la revisión: `default_on: true` y `turn_off_message_logging: true` intactos, `num_retries: 0`, versiones fijadas y ningún secreto.

### Agentes
| Rol | Modelo | Herramienta / lanzamiento | Responsabilidad |
|---|---|---|---|
| Orquestador | Claude Opus 5.5 (`claude-opus-5-5`, medium) | Claude Code | SPEC, CA, revisión de tests, enrutamiento, YAGNI, smoke, commits, merges, MEMORY.md y notas de Obsidian |
| Implementador A | Claude Haiku 5.5 (`claude-haiku-5-5`) | Subagente de Opus; worker de Orca (`--agent claude --model claude-haiku-5-5`) si es largo o visible | 1–3 ficheros de un módulo, lógica pura, fixtures, docs acotadas |
| Implementador B | Gemini Helium (`gemini-helium-medium`) | Antigravity CLI (`agy`), worker de Orca (`--agent antigravity --model gemini-helium-medium --surface terminal --worktree path:<RUTA_REPO>`) | Multi-módulo, integraciones, esquemas complejos, contexto >200 KB. Pasar siempre `medium` explícito (Helium trae `high` por defecto). Comparte cuota de Antigravity con Neon: si se agota, el respaldo es Haiku 5.5 troceando el ticket y **nunca se pospone la auditoría de Neon** |
| Documentador | Gemini Helium (`medium`, o Haiku 5.5 si es corto) | Igual que el implementador | Docstrings y guías si cambia la API o el CLI; el README principal lo redacta Opus |
| Auditor | Gemini 4 Neon (`gemini-4-neon-high` en planes/ADR; `gemini-4-neon-medium` en auditorías) | Antigravity CLI (`agy`), **worker distinto** para auditoría frente al de pre-revisión | Pre-revisión de planes/ADR de Opus (`high`) + auditoría de cierre en sesión limpia (`medium`). **Nunca usa el mismo modelo que el Implementador del ticket auditado** (riesgo conocido aceptado: Neon y Helium comparten familia Gemini, mitigado por modelo distinto y sesión limpia; si se agota la cuota de Antigravity, la auditoría de Neon nunca se pospone). Formato: Veredicto (`APROBADO` / `APROBADO CON CONDICIONES` / `BLOQUEADO`) + `P0/P1/P2` × `aplicable-directo`/`escalar` + 2–3 preguntas de desafío. Nunca un "todo bien" sin mejoras |

- Los workers no hacen commit ni merge, no tocan rutas protegidas y no escriben fuera del repo. Informan con `worker_done` (incluida la salida de tests) o `ask`.
- **Aislamiento sin `opencode.json`:** al ejecutar B en Antigravity, la protección descansa en `--worktree path:<RUTA_REPO>`, la regla de aislamiento del repo y la revisión de `git status`/`git diff` del Orquestador antes de cada commit.
- No se envían follow-ups a un worker ocupado.
- **Cortafuegos:** 2 rondas fallidas seguidas → cambiar Implementador A↔B y trocear el ticket → si vuelve a fallar, consultar al usuario.

### Consulta obligatoria al usuario
Cambio de spec no previsto · decisión crítica o irreversible (seguridad, borrados, pago, infraestructura, escritura fuera del repo salvo las 2 notas del proyecto en Obsidian) · ambigüedad con distinto impacto.

### Carriles
- **Completo** (flujo de abajo): cambio de SPEC o de contrato, fuentes o endpoints nuevos, rutas protegidas, ficheros críticos (`src/llmgate/pii/`, guardrail y callbacks de LiteLLM, presupuestos/fallback, cortacircuitos de coste, rutas de infraestructura), o > 150 líneas de producción / > 2 ficheros de producción.
- **Rápido** (mantenimiento, bugfix, pulido acotado; ≤ 150 líneas, ≤ 2 ficheros, sin contrato ni rutas protegidas): una sola entrega con test de regresión + arreglo. El Orquestador comprueba que el test falla sin el arreglo (`git stash push -- <ficheros_produccion>`), corre suite + smoke + `git diff --stat` y hace un único commit `fix(...)` en rama corta; el merge sigue requiriendo visto bueno. **1 carril = 1 commit.** Sin plan ni pre-revisión; tras ~5 carriles rápidos desde la última auditoría (comprobados en `git log`) o al abrir la siguiente fase completa, lanzar auditoría por lotes.

### Flujo
- **Regla de commits:** ningún commit sin lint + formato en verde (incluidos los `test` en rojo); todo otro commit (`feat`, `fix`, `chore`) pasa `make check` completo. **Mensajes de commit y descripciones de PR sin nombres internos de agentes ni modelos, sin jerga interna de proceso (p. ej., «auditoría de seguridad» en vez de «Prompt D») y nunca con pies `Generated with` ni `Co-Authored-By`** (solo descripción técnica).
1. **Rojo:** tests (≥1 por CA, con negativos y bordes) + stubs mínimos → fallo por aserción → Entrega 1.
2. **Revisión del Orquestador:**
   - Todo límite, tope o valor derivado lleva un caso negativo de frontera que caería si se quitara el límite.
   - Bordes parametrizados por rama lógica (sin producto cartesiano); fixtures positivos con señal real, no degenerada.
   - Si aprueba → commit `test(T<N>): tests en rojo (Entrega 1)`.
3. **Verde:** implementación mínima. Cambiar un test exige `ask`. Los cambios solo de formato del linter se declaran.
4. **Salida:** `make check` en verde + `make smoke` + `git diff --stat` sin rutas protegidas → commit `feat(T<N>): …`.
5. **Cierre de fase:**
   - Re-ejecutar `make check` + `make smoke` tras el último commit y redactar el entregable.
   - Auditoría (worker diferente en `medium`): verificación TDD, `P0/P1/P2` × `aplicable-directo` (solo código no protegido, nunca relaja tests) / `escalar` (rutas protegidas, SPEC o mejoras opcionales); 1 ronda (2 si hubo `P0`, **scope lock en ronda 2**: solo bugs o regresiones).
   - Filtro YAGNI → actualizar y podar `MEMORY.md` (solo estado vivo actual) + notas de Obsidian → merge con visto bueno.

### Documentación del proyecto en Obsidian (solo Orquestador)
Excepción autorizada de escritura fuera del repo (solo el Orquestador, nunca workers, y **nunca** editar la plantilla maestra de `Workflow/` sin permiso):
- `~/Documents/Obsidian/Diarios de Proyectos/LLMGate — Diario técnico.md` (seguir `Estructura Diarios.md`).
- `~/Documents/Obsidian/Stacks Proyectos/LLMGate — Stack y servicios.md` (seguir `Plantilla Stack y Servicios.md`).
Se crean en Fase 0 y se actualizan al cerrar cada fase (Etapa 5).
- **Solo lectura antes de proponer pagos/infraestructura:** `~/Documents/Obsidian/Stacks Proyectos/Pagos infraestructuras.md` (priorizar suscripciones `Activas` compartibles a coste marginal 0 €; solo se actualiza cuando el usuario confirme un alta, cambio o baja).
- **Al finalizar y hacer público el repo:** archivar `AGENTS.md` y `MEMORY.md` completos (con Prompt 1 de ajuste puntual y Prompt 2 de fase nueva, formato FinRAG/DemandCast) en `~/Documents/Obsidian/AGENTS proyectos terminados/LLMGate — Archivo operativo (AGENTS y MEMORY).md`; dejar en GitHub un `AGENTS.md` público minimalista (~20 líneas, agnóstico) y retirar `MEMORY.md`, `.agents/`, `.claude/`, `opencode.json` y `skills-lock.json` (`git rm` + `.gitignore`).

### Skills
- Una skill nunca justifica dependencias sin ADR, y se excluyen las que envían código o datos a servicios externos.

## Módulos activos (§2b, calibrados con Prompt A el 2026-12-17)
- **ML / LLM / Evaluación (desde Fase 1):** umbrales pre-registrados en `policies/` antes de medir; split fijo `calibration`/`test` estratificado, prohibido ajustar contra `test`; desempate determinista de *spans* `(-score, -(end-start), start, end, entity)`; en CI, veredicto `PASS`/`FAIL`/`INCONCLUSIVE` con códigos de salida `0`/`1`/`2` y tope duro por ejecución. Ejecuciones largas o con cuota, fuera del ciclo del ticket.
- **Fuentes externas sin versionar (desde Fase 1, T4):** imagen de LiteLLM fijada por digest; `make smoke` verifica contra el proxy real con proveedor falso local (0 €) las claves y tipos esperados, el paso intacto de `response_format`/`tools`/`tool_choice`, `default_on` del guardrail y la no-fuga de PII en logs y errores.
- **API pública ↔ Frontend (desde Fase 3, Bloque B / T7):** `schemas.py`, `readmodels/domain/views.py`, `contracts/openapi.json` y `contracts/panel-export.schema.json` son el contrato congelado; `make check` falla sin red si los ficheros generados, los tipos TypeScript de `web/` o el export divergen del contrato.
- **Podados:** **UI / Frontend** (una sola página de lectura en T11): bastan `web-check` (lint, tipos y build) y la revisión en navegador al cerrar el Bloque B. Sin tests de componentes, extremo a extremo, Storybook ni regresión visual.
