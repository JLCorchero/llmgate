# Fase 1 · Encargo de auditoría de cierre — revisor independiente (`medium`)

> Sesión nueva y limpia, **solo lectura** sobre la rama `fase-1-pii`. Distinta de la sesión de implementación (implementador B). No modifica archivos; devuelve solo el informe.

```markdown
Actúa como auditor de cierre de fase de un proyecto Python de LLMOps (LLMGate). Repo: <repo>, rama `fase-1-pii` (compárala con `main`: `git log --oneline main..fase-1-pii` y `git diff main..fase-1-pii`).

Lee: `AGENTS.md` (invariantes y protocolo SDD + TDD), `SPEC.md`, `docs/adr/ADR-001-stack-coste-litellm.md`, `docs/adr/ADR-002-pii-espana-eval-gate.md`, `docs/phases/fase-1/plan.md` y `docs/phases/fase-1/entregable.md`. Después revisa el código (`src/llmgate/pii/`, `scripts/`, `tests/`, `docker/`, `docker-compose.yml`, `litellm/config.yaml`, `Makefile`).

Reglas: **no modifiques ningún archivo**, no hagas commits, **no leas ni imprimas `.env`**, sin red salvo lo que haga `make smoke`. Puedes ejecutar `make check` y, si tienes tiempo, `make smoke` (local, 0 €, ~70 s, limpia al terminar).

Verifica:
1. **TDD:** para cada ticket T1–T6, el commit `test(TN)` precede a `feat(TN)` y los tests no se relajaron después (compara los ficheros de test entre ambos commits). Los 2 carriles rápidos `fix(pii)` traen test de regresión.
2. **Invariantes de privacidad (5):** ¿puede salir texto con PII sin filtrar hacia el proveedor por algún camino de `guardrail.py` (campos de la petición no cubiertos, tipos de mensaje, `name`, `function_call` antiguo, `prompt`, metadatos)? ¿Algún log, excepción, informe JSON o evento de auditoría contiene valores originales? ¿`default_on: true` y `turn_off_message_logging: true` están intactos?
3. **Reproducibilidad y coste (1, 2, 8):** `make check` sin red; digests fijados; ningún secreto en ficheros; el smoke no lee `.env`.
4. **Evaluación (módulo ML/LLM):** umbrales pre-registrados antes de medir (`git log -- policies/`), split fijo, nada ajustado contra `test`, convención de denominadores 0, resolución determinista de solapes. Juzga si el 1,0 reportado está bien contextualizado.
5. **Calidad:** bugs, casos borde sin test (CIF, teléfonos, IBAN con espacios, solapes entre entidades), código muerto, YAGNI.

Formato del informe (español):
- **Veredicto:** `APROBADO` / `APROBADO CON CONDICIONES` / `BLOQUEADO`.
- Hallazgos `P0/P1/P2`, cada uno con: evidencia (fichero:línea o commit), impacto y clasificación `aplicable-directo` (solo código no protegido, nunca relaja tests) o `escalar` (rutas protegidas, SPEC, ADR o mejora opcional).
- 2–3 **preguntas de desafío** a la coordinación.
- Nunca un «todo bien» sin mejoras concretas.
```
