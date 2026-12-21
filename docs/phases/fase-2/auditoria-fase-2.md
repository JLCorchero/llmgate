# Fase 2 · Auditoría de cierre

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

## Resolución
| # | Hallazgo | Resolución |
|---|---|---|
| P1-1 | La línea base desaparece tras un push ajeno al gate | Corregido: `push` usa las rutas de D3 |
| P1-2 | Diff de dos puntos en `detect-changes` | Corregido: base común. Hallazgo añadido en la revisión: los renombrados ocultaban ficheros movidos fuera del gate; corregido con `--no-renames` |
| P1-3 | Límites de la suite y plantillas sin comprobar a 0 € | Corregido: gate determinista, con informe |
| P2-4 | Proxy levantado sin clave | Corregido |
| P2-5 | Doble evaluación de `test`; `hard_negative_fp` como métrica en pp | Corregida la doble evaluación. El formato del conteo queda pendiente (inocuo: el umbral es 0) |
| P2-6 | Documentos desactualizados y trailers con nombre de modelo | Documentos corregidos. Trailers: eliminados antes de fusionar con el visto bueno del usuario. Los hashes desde `28e3111` citados en el informe son anteriores a esa limpieza |
| P2-7 | Secreto accesible al código de ramas del repo; `pyproject.toml`/`uv.lock` no disparan el gate | Supuesto documentado en el plan (repo unipersonal con tope de crédito). Disparadores: decisión del usuario |

Tests en rojo en `test(T8)` y arreglos en `fix(T8)`, con 9 mutaciones atrapadas. Sin P0, no hace falta segunda ronda.

---

# Informe del auditor

## Veredicto: APROBADO CON CONDICIONES

Auditoría de cierre de la Fase 2 (rama `fase-2-eval-gate` frente a `main`, 45 commits). No hay hallazgos P0: el flujo TDD se ha respetado, las tres barreras de coste (LiteLLM 422, CostBreaker secuencial fail-closed y clave virtual efímera ≤ 0,10 $) funcionan, no hay fugas de PII ni secretos en código, informes ni logs de CI, la arquitectura hexagonal de ADR-003 y su test AST por lista blanca son sólidos, y los cambios tras medir (T7c, T7d y `campaignpilot.copy` 1.0.1) son legítimos y están documentados. Existen 3 hallazgos P1 (`aplicable-directo`) en el workflow y en `run_gate` que conviene corregir antes de fusionar.

## Hallazgos

### P1 · aplicable-directo

1. **La línea base desaparece silenciosamente tras cualquier `push` a `main` que no toque el gate**
   - **Evidencia:** `.github/workflows/eval-gate.yml:7-9` (`on.push` sin `paths`) y `.github/workflows/eval-gate.yml:177-190` (`gh run list --workflow eval-gate.yml --branch main --event push --status success --limit 1`).
   - **Impacto:** Al fusionar a `main` cualquier cambio fuera de `GATE_TRIGGERS` (docs, README, Fase 3/4), el workflow corre, omite `gate`, y el job agregador `eval-gate` termina en `success` sin subir `eval-baseline`. El siguiente PR toma ese `run_id` con `--limit 1`, falla `gh run download ... || true` y degrada silenciosamente a `absolute_only` («sin línea base»), desactivando la detección de regresiones frente a `main`.
   - **Arreglo propuesto:** Añadir el filtro `paths:` (equivalente a `GATE_TRIGGERS`) en `on.push` (manteniendo `on.pull_request` sin `paths` para el check obligatorio), o bien buscar en `Download baseline artifact` el último artefacto `eval-baseline` no expirado de un run `push` en `main` con `conclusion=success`. Añadir `paths:` a `on.push` además ahorra minutos de Actions y alinea el workflow con D2-a.

2. **`detect-changes` usa diff de 2 puntos (`$PR_BASE $PR_HEAD`) en lugar de merge-base (`$PR_BASE...$PR_HEAD`)**
   - **Evidencia:** `.github/workflows/eval-gate.yml:55` (`git diff --name-only "$PR_BASE" "$PR_HEAD"`).
   - **Impacto:** Si `main` avanza tocando rutas del gate después de crear una rama de PR, un PR que solo toque documentación verá esos ficheros en el diff de 2 puntos, disparará el job `gate` innecesariamente, construirá Docker y gastará presupuesto OpenRouter. Además, `actions/checkout` en `pull_request` trabaja sobre el merge commit sintético `HEAD`, no sobre `$PR_HEAD`.
   - **Arreglo propuesto:** Cambiar a `git diff --name-only "$PR_BASE...$PR_HEAD"` (o `"$PR_BASE" HEAD`, coherente con el árbol que evalúa `run_gate`).

3. **`run_gate` no aplica en runtime `max_cases_total` ni `max_tokens_per_case`, y falla sin informe si un prompt rompe `.format()`**
   - **Evidencia:** `src/llmgate/gate/domain/policy.py:30-42` (`CanaryPolicy` ignora `max_cases_total` con `extra="ignore"`), `src/llmgate/gate/application/run_gate.py:68-71` (`_render_messages` solo se llama en `_run_canary_sequential`) y `run_gate.py:74-98`.
   - **Impacto:** Como `eval-gate.yml` no ejecuta `pytest`, un PR que añada más de 12 casos o `max_tokens > 400` en `cases.yaml` no fallaría en el gate determinista (solo quedaría acotado por el tope de 0,10 $ del `CostBreaker`). Por otro lado, si un PR introduce una llave `{` sin escapar o una variable inexistente en `prompts/*.yaml`, `_render_messages` lanza `KeyError`/`ValueError` dentro del canary (posiblemente tras gastar en casos previos) y aborta `scripts/eval_gate.py` sin escribir JSON, HTML ni comentario en el PR.
   - **Arreglo propuesto:** Añadir `max_cases_total` a `CanaryPolicy` y comprobar en `_run_deterministic_checks` (a 0 €, antes del canary): `len(suite.cases) <= max_cases_total`, `case.max_tokens <= max_tokens_per_case` y renderizado de plantilla de cada caso (`KeyError`/`ValueError` → fallo determinista normalizado).

### P2 · aplicable-directo

4. **`Start proxy stack` construye y levanta Docker en PRs desde forks sin clave**
   - **Evidencia:** `.github/workflows/eval-gate.yml:136-151`.
   - **Impacto:** Si `OPENROUTER_API_KEY` está ausente (p. ej. fork), igualmente construye y arranca Postgres + LiteLLM (~2,5 min) aunque luego `run_gate` devuelva `INCONCLUSIVE` (`no_provider_key`) sin usar el proxy.
   - **Arreglo propuesto:** Comprobar si hay clave antes y condicionar `Start proxy stack` a `has_key == "true"`.

5. **`hard_negative_fp` mezclado en `pii_metrics` (validado en `[0, 1]` y mostrado en `pp`) y doble evaluación de `test`**
   - **Evidencia:** `src/llmgate/gate/adapters/pii_evaluator.py:60`, `src/llmgate/gate/domain/report.py:44-50, 88-92`, `scripts/eval_gate.py:106-108`.
   - **Impacto:** `hard_negative_fp` es un conteo entero, pero se guarda en `pii_metrics` (que `Baseline` restringe a `[0, 1]`), `compare_with_baseline` le calcula delta en `pp` con signo invertido (hoy inocuo porque el umbral es 0) y se renderiza como `0,000` / `+0,000 pp`. Además, `scripts/eval_gate.py:107` vuelve a ejecutar `evaluate_split("test")` al escribir la línea base cuando `report.pii_metrics` ya tiene esas métricas.
   - **Arreglo propuesto:** Usar `report.pii_metrics` en `scripts/eval_gate.py:107` y, si se toca el esquema en una ronda de limpieza, separar `hard_negative_fp` de las métricas en `[0, 1]` o formatearlo como conteo.

### P2 · escalar

6. **Higiene de mensajes de commit y documentos desactualizados**
   - **Evidencia:** 14 commits desde `28e3111` hasta `4270ecf` contienen `Co-Authored-By: <asistente> <noreply@…>` (contraviene `AGENTS.md` § Flujo: «Mensajes de commit sin nombres internos de agentes ni modelos»); `README.md:10` sigue diciendo «Fase 0 (diseño)»; `SPEC.md:23,67` conserva las 3 rutas antiguas y «borrador v2» del plan; `notas de estado:3,46` pendiente de poda de Etapa 5.
   - **Impacto:** Desalineación documental y presencia de nombres de modelo interno en el historial si se fusiona sin squash/rebase.
   - **Arreglo propuesto:** Actualizar `README.md`, `SPEC.md` y podar las notas de estado en el cierre (Etapa 5), y decidir si se limpian los trailers `Co-Authored-By` antes del merge a `main`.

7. **Modelo de amenaza de `OPENROUTER_API_KEY` en ramas del mismo repo y ausencia de `pyproject.toml`/`uv.lock` en `GATE_TRIGGERS`**
   - **Evidencia:** `.github/workflows/eval-gate.yml:25-37, 136-151`.
   - **Impacto:** En forks GitHub aísla el secreto (seguro); en ramas del mismo repo el paso `Start proxy stack` construye código del PR con `OPENROUTER_API_KEY` en entorno (aceptable en repo unipersonal con tope de crédito en OpenRouter, pero conviene dejar el supuesto explícito si en el futuro hay colaboradores). `pyproject.toml` y `uv.lock` no disparan `eval-gate`, aunque son rutas protegidas.
   - **Arreglo propuesto:** Documentar el supuesto de repo unipersonal en `ADR-002` o en el workflow y valorar incluir `pyproject.toml`/`uv.lock` en `GATE_TRIGGERS` (D3).

## Verificación por eje (resumen)
- **TDD:** Verificado en los 45 commits: ningún `feat(...)` modificó `tests/`; `test(TN)` precede a `feat(TN)`. `d0d1d88` (`fix(gate)`) sigue carril rápido limpio (2 ficheros de producción + tests de regresión, sin relajar igualdad). `T7c` y `T7d` actualizan solo los tests correspondientes a la enmienda de ADR-003 y al cambio de tarifa/modelo.
- **Coste:** `CostBreaker` (con tests Hypothesis), `fail_closed_budget_enforcement: true`, barrera `422` verificada en `make smoke` paso 9, `num_retries: 0` en ambas configs y bloqueado en `guardrail.py`, `canary_key.py` con tope duro `0.10` y borrado `if: always()`.
- **Privacidad y secretos:** `default_on: true`, `turn_off_message_logging: true`, `::add-mask::` en todas las claves efímeras, `GateReport` sin campos de texto libre, `html.escape` en Markdown/HTML, y revisión directa del log de CI del PR #1 (`50258021748`) sin PII ni claves.
- **Integridad de evaluación:** `campaignpilot.copy` 1.0.1 solo aclara reglas generales de longitud (sin sobreajuste a los casos ni cambios en `cases.yaml`, límites o `min_cases_pass: 11`); `T7c` y `T7d` están documentados con transparencia en ADR-002/ADR-003 y D4/D5.

## Qué se ha ejecutado y qué no
- **Ejecutado:** `make check` (940 tests, ruff check/format, estructura: OK), `make smoke` (Docker local a 0 €, los 10 pasos incluida barrera 422 y gate extremo a extremo: `SMOKE OK`), inspección de `git log`/`git diff` de `main..HEAD`, inspección de PR #1 y PR #2 y logs de CI con `gh` (`50258021748` y `50259727998`).
- **No ejecutado (por reglas de auditoría):** ninguna llamada a modelos externos, ningún relanzamiento de workflows, sin leer `.env` ni ejecutar `eval_gate.py`/`pii_eval.py` sobre `test` o `adversarial.jsonl`. La descarga real del artefacto `eval-baseline` en GitHub sigue sin probarse hasta el primer `push` a `main` en verde.

## Preguntas de desafío
1. **Margen de 1 caso con `temperature: 0`:** En D5 el mismo commit dio 11/12 (falló `campaign-06`) y 12/12 con `min_cases_pass: 11`. Con un margen real de un caso y no determinismo observable, ¿qué tasa de falsos rojos en PRs válidos consideras aceptable antes de fijar `seed` (si el proveedor lo soporta) o contemplar un reintento acotado solo en frontera?
2. **Ausencia de workflow CI para `make check`:** `eval-gate.yml` solo ejecuta `scripts/eval_gate.py`, no `pytest`/`ruff` (incluidos `test_architecture.py`, `test_gate_contracts.py` y `test_workflows.py`). Al activar los checks obligatorios al hacer público el repo, ¿añadirás un workflow rápido a 0 € para `make check` de modo que los candados estáticos también bloqueen en GitHub?
3. **Limpieza de `Co-Authored-By` antes de `main`:** Hay 14 commits en la rama con el nombre del modelo en el cuerpo del commit, en contra de `AGENTS.md`. ¿Prefieres limpiar el historial antes de fusionar a `main` (rebase/squash) o aceptar el desvío en esta fase?
