# LLMGate · Cierre público · Pre-revisión del plan

Repo: directorio actual, rama `cierre-publico`. Revisa `docs/phases/cierre/plan.md` antes de tocar nada. Sesión limpia.

## Reglas
- **Solo lectura del repo.** No edites, no hagas commit, push ni merge, y no cambies de rama. No leas `.env` ni imprimas secretos.
- **Qué puedes ejecutar.** `make check`, `pytest`, `git log`, `git grep` y lecturas. Sin Docker ni `make smoke`: los contenedores son del usuario.
- **Red.** Solo para leer la documentación pública de `gitleaks`, de GitHub (visibilidad, protección de ramas y checks obligatorios, workflows en PR de forks) y de las cabeceras HTTP (`Permissions-Policy`). No ejecutes escáneres ni instales nada.
- **Coste y lengua.** Coste 0 €. Responde en español.

## Lee
- `AGENTS.md` (sobre todo el cierre público y las rutas protegidas), `SPEC.md`, las notas de estado y `README.md`;
- `docs/phases/cierre/plan.md`;
- `.github/workflows/`, `scripts/check_skeleton.sh`, `deploy/vercel.json`, `docker/panel/` y `scripts/smoke.sh` (paso 11);
- un muestreo de `docs/phases/` y `docs/adr/`.

## Qué comprobar
1. **Completitud:** lo que falte para que el repo se pueda publicar sin riesgo.
   - Secretos en el historial y en ramas o etiquetas remotas (también la rama del PR #2).
   - Datos personales.
   - Artefactos y ficheros ignorados que estén versionados.
   - Enlaces rotos tras renombrar ficheros.
   - Releases o artefactos de Actions que se hagan visibles al publicar.
2. **Orden y reversibilidad:** si el orden C0–C6 deja algún punto sin retorno antes de tiempo; cambiar la visibilidad es irreversible en la práctica. Si conviene publicar primero en una copia o comprobar algo antes.
3. **CI en público:**
   - el workflow `eval-gate` ante PR de forks: secretos, canary de pago y quién puede dispararlo;
   - el coste que puede provocar un tercero;
   - si `pull_request` basta o hace falta alguna restricción más (aprobación de workflows de colaboradores externos, `permissions`);
   - si el check obligatorio de D6 es viable y qué pasa con los PR de forks sin secreto (`INCONCLUSIVE`).
4. **D1 (neutralizar nombres):** que el cambio no rompa referencias (ficheros renombrados citados desde ADR, guías, tests o scripts). Riesgo de tocar documentos de auditoría ya cerrados: ¿se debe dejar constancia del cambio?
5. **C1 (smoke):** si la causa propuesta del paso 11 (rotación de logs del driver `local`) es plausible y si el arreglo propuesto es el mínimo correcto.
6. **C2 (`Permissions-Policy`):** valor recomendado para un panel estático sin cámara, micrófono ni geolocalización; paridad entre Vercel y nginx.
7. **YAGNI:** qué sobra o qué ceremonia se puede quitar sin perder garantías.

## Formato (en `worker_done`)
1. **Veredicto:** `APROBADO`, `APROBADO CON CONDICIONES` o `BLOQUEADO`.
2. **Hallazgos** `P0`/`P1`/`P2`, cada uno con `aplicable-directo` o `escalar`, la sección del plan, el problema concreto y el cambio mínimo propuesto. Separa lo comprobado de lo supuesto.
3. **Preguntas de desafío:** de 2 a 3. Nunca un «todo bien» sin mejoras.
