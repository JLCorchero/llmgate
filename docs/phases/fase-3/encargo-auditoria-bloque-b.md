# LLMGate · Fase 3 · Auditoría de cierre del Bloque B

Repo: directorio actual, rama `fase-3b-panel`. Alcance: `git diff main...HEAD` (T7 a T14 y arreglos). Sesión limpia: no has participado en este código.

## Reglas
- **Solo lectura del repo.** No edites, no hagas commit, push ni merge, y no cambies de rama (tampoco `git stash` ni `git checkout`). Para ver un commit anterior, usa `git show`.
- **Secretos y escritura.** No leas `.env` ni imprimas secretos. No escribas fuera del repo, salvo copias temporales para probar mutaciones, en un directorio creado con `mktemp -d` que borras al terminar.
- **Qué puedes ejecutar.** `make check` y `pytest`, sin cambiar nada. No ejecutes `make smoke`, Docker ni despliegues: los contenedores en marcha son del usuario. El smoke ya pasó en verde sobre `f3b5784`. La red solo se permite para leer https://llmgate-panel.vercel.app con `curl`.
- **Coste y lengua.** Coste 0 €. Responde en español.

## Lee
- `AGENTS.md` y `SPEC.md`;
- `docs/phases/fase-3/plan.md`: reglas comunes y Bloque B;
- `docs/phases/fase-3/entregable-bloque-b.md`;
- `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md` y `docs/adr/ADR-004-persistencia-telemetria.md`;
- `resultado-experimento.md`, `resultado-sesion-prueba.md`, `auditoria-seguridad-panel.md`, `auditoria-seguridad-panel-2.md`, `despliegue-panel.md` y `t13-contrastes.md`;
- las guías de `docs/`, incluida la nueva `guia-conexion-proyectos.md`;
- el diff completo.

## Qué comprobar
1. **Criterios:** para cada CA de T7 a T12, y para lo pedido en T13 y T14, indica dónde está la prueba (fichero y test, o paso del smoke) y si caería al romper lo que protege. Señala los CA sin prueba real o con una prueba que no puede fallar.
2. **TDD:** T7, T8b, T8d, T9 y T10 tienen un commit `test(...)` anterior a su `feat(...)`, y sus tests no se relajaron después: compáralos con `git diff` entre el rojo y el verde. T11, T13 y T14 son el carril de UI, sin paso rojo, según el plan.
3. **Contrato:** `views.py` → `contracts/` → `web/src/contract.ts` sin deriva. `make check` falla si divergen, y lo publicado cumple el esquema.
4. **Privacidad y lista blanca:** ni el export ni la API ni el panel exponen alias, hashes, rutas, IP, textos ni valores de PII. Busca columnas que se cuelen por un camino que el smoke no recorre, como errores, logs de `uvicorn` y `nginx`, o valores `null` en JSON.
5. **Invariante del panel:** el navegador nunca calcula ni juzga cifras de negocio. Revisa `KpiStrip.tsx`, el filtro por proyecto y `format.ts`: contar filas está permitido; sumar importes, ratios o polaridad, no.
6. **Lectura y caídas:** `postgres_read.py` y `api/`: rol lector, `REPEATABLE READ` de solo lectura, pool, tiempos de espera, 503 cerrados y el límite conocido con `docker pause`.
7. **Importación:** idempotencia, conflictos de sha, `preserve_rowcount`, `none_as_null` y transacción única.
8. **Infraestructura:**
   - servicios `tools`, `api` y `panel` en Compose;
   - `docker/panel/`, migración 0003, `.dockerignore` y `deploy/vercel.json`;
   - imágenes por digest, usuarios sin root y puertos solo en `127.0.0.1`;
   - `default_on` y `turn_off_message_logging` intactos.
9. **Publicación:** lo servido en https://llmgate-panel.vercel.app coincide con `dist/release.sha256` y lleva las cabeceras de `deploy/vercel.json`.
10. **Arquitectura y YAGNI:** capas de ADR-003, código sin uso y lo que convenga podar antes de la Fase 4.
11. **Documentación:** las guías y sus órdenes son correctas y seguras, en especial `guia-conexion-proyectos.md`.

## Revisión independiente prioritaria
Esto lo escribió o corrigió quien coordina, sin otra revisión:
- **T7:** contrato completo y tests en rojo de T9 y T10.
- **T8a–T8d:** criterios, conciliación y scripts del experimento y de la sesión de prueba.
- **T9:** `_insert_row` con `preserve_rowcount`, `none_as_null`, `test_postgres_read.py` (motor falso que proyecta columnas) y el proyecto `unassigned` del smoke.
- **T10:** `tests/api/http_checks.py` (totales por origen, coste desconocido) y la prueba de stop/start de PostgreSQL.
- **T11:** `format.ts`, `TableFrame.tsx`, `error_log ... crit` de nginx y `check_api_down` en `smoke_panel.py`.
- **Commits sueltos:** `deploy/vercel.json` y su test, `tests/infra/test_containers_non_root.py`, la regla `no-noninteractive-tabindex` de `web/eslint.config.js` y la guía de conexión.

**Limitaciones ya conocidas** (di si alguna te parece inaceptable):
- el panel publicado es una foto estática;
- fallback y bloqueo de PII solo simulados;
- `docker pause`;
- los P2 abiertos de la auditoría de seguridad;
- no se ha ejecutado `gitleaks`.

## Formato de la respuesta (en `worker_done`)
1. **Veredicto:** `APROBADO`, `APROBADO CON CONDICIONES` o `BLOQUEADO`.
2. **Hallazgos** `P0`/`P1`/`P2`, cada uno con:
   - `aplicable-directo` (código no protegido, sin relajar tests) o `escalar`;
   - fichero y línea;
   - el fallo concreto que provoca;
   - cómo lo has comprobado;
   - el arreglo mínimo.

   Separa lo comprobado de lo que supones.
3. **Tabla de CA** con la prueba de cada uno y los huecos.
4. **Comprobaciones ejecutadas** con su resultado, y lo que no has podido comprobar.
5. **Preguntas de desafío:** de 2 a 3, sobre el diseño. Nunca un «todo bien» sin mejoras.
