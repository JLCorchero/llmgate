# Fase 2 · Encargo de auditoría de cierre — `gemini-4-neon-medium`

Eres el auditor de cierre de la Fase 2 de LLMGate. Sesión limpia, worker distinto del de las pre-revisiones. Repo `/Users/wesk/orca/projects/LLMOps liger`, rama `fase-2-eval-gate`; compárala con `main` (`git log --oneline main..HEAD`, `git diff main...HEAD`).

## Lee
`AGENTS.md`, `SPEC.md`, ADR-002 y ADR-003 (con anexos y enmienda), `docs/phases/fase-2/plan.md` y `docs/phases/fase-2/entregable.md`. Después, el código: `src/llmgate/gate/`, `src/llmgate/pii/`, `scripts/`, `litellm/`, `docker*`, `.github/workflows/eval-gate.yml`, `policies/`, `prompts/`, `evals/canary/` y `tests/`.

## Reglas
- **Solo lectura:** no edites, crees ni borres ficheros; sin commits, push ni comentarios en GitHub.
- No leas `.env` ni uses claves. **Ninguna llamada a modelos** y **no relances workflows**: cuestan dinero.
- No ejecutes `scripts/eval_gate.py` ni `pii_eval.py` sobre `test` o `adversarial.jsonl` reales.
- Puedes ejecutar `make check` y, si Docker está activo, `make smoke` (local, 0 €). Puedes leer con `gh` los PR #1 y #2, sus comentarios y logs.
- No des por bueno lo que diga el entregable: compruébalo.

## Verifica
1. **TDD:** `test(TN)` precede a `feat(TN)` y los tests no se relajaron después. Revisa en especial T7c, T7d y el `fix(gate)`.
2. **Coste (invariantes 2 y 6):** ¿hay algún camino que supere 0,10 $ por ejecución o gaste sin reserva? Mira `CostBreaker`, la clave virtual, la barrera `422`, los reintentos y los relanzamientos.
3. **Privacidad y secretos (5 y 8):** ¿puede aparecer texto del modelo, del prompt, PII o una clave en logs, artefactos, comentario, HTML o errores?
4. **Seguridad del workflow:** permisos, inyección de expresiones, forks, pinning de actions, uso del secreto con código del propio PR, y procedencia de la línea base.
5. **Validez del gate:** falsos verdes y falsos rojos; agregador *fail-closed*; línea base ausente o corrupta; rutas disparadoras que falten; margen de un caso con un modelo que varía.
6. **Integridad de la evaluación:** ¿son legítimos y están bien documentados los cambios hechos tras medir (`content_filter`, modelo, prompt 1.0.1)? ¿Se ajustó el prompt a los casos?
7. **Arquitectura y calidad:** ADR-003, código muerto, YAGNI, casos borde sin test, incoherencias entre documentos y código.

## Informe (`worker_done`, en español, completo en el cuerpo del mensaje)
- **Veredicto:** `APROBADO` / `APROBADO CON CONDICIONES` / `BLOQUEADO`.
- Hallazgos `P0/P1/P2` × `aplicable-directo` (código no protegido, nunca relaja tests) / `escalar` (rutas protegidas, SPEC, ADR o mejora opcional), con evidencia (fichero:línea o commit), impacto y arreglo propuesto.
- Qué has ejecutado y qué no has podido comprobar.
- 2–3 preguntas de desafío. Nunca un «todo bien» sin mejoras concretas.
