# LLMGate · Fase 4 · Auditoría de cierre (servidor MCP de solo lectura)

Repo: directorio actual, rama `fase-4-mcp`. Alcance: `git diff main...HEAD` (T0 a T3). Sesión limpia: no has participado en este código.

## Reglas
- **Solo lectura del repo.** No edites, no hagas commit, push ni merge, y no cambies de rama (tampoco `git stash` ni `git checkout`). Para ver un commit anterior, usa `git show`.
- **Secretos y escritura.** No leas `.env` ni imprimas secretos. No escribas fuera del repo, salvo copias temporales para probar mutaciones o lanzar el servidor, en un directorio creado con `mktemp -d` que borras al terminar.
- **Qué puedes ejecutar.**
  - `make check`, `pytest` y `uv run python -m llmgate.mcp --export <fichero temporal>` (por `stdio`, con el cliente del SDK), sin cambiar nada.
  - No ejecutes `make smoke`, Docker ni nada con red: los contenedores en marcha son del usuario. El smoke ya pasó en verde sobre `656af6e`.
- **Coste y lengua.** Coste 0 €. Responde en español.

## Lee
- `AGENTS.md` y `SPEC.md`;
- `docs/phases/fase-4/plan.md`, `prerevision-neon-high.md` y `entregable.md`;
- `docs/adr/ADR-005-servidor-mcp.md` y `ADR-003`;
- `docs/guia-mcp.md`;
- el diff completo.

## Qué comprobar
1. **Criterios:** para cada CA de T0 a T3, indica dónde está la prueba (fichero y test, o paso del smoke) y si caería al romper lo que protege. Señala los CA sin prueba real o con una prueba que no puede fallar.
2. **TDD:** T1 (`1093465`) precede a T2 (`3ad468f`) y T3 tiene `822d762` antes de `656af6e`. Compara los tests entre el rojo y el verde con `git diff`: no deben haberse relajado.
3. **Contrato:** `views.py` y `tools.py` → `contracts/mcp-tools.json` sin deriva, y `make check` falla si divergen. Las salidas reales validan contra su `outputSchema`, con los importes como texto.
4. **Superficie para el asistente:**
   - entradas cerradas: argumentos extra, tipos y límites;
   - errores cerrados, sin eco de argumentos, rutas, nombres de tool, texto de excepción ni trazas, ni en la respuesta ni en `stderr`;
   - `stdout` solo JSON-RPC;
   - texto libre que pueda llegar al asistente por los datos: nombres de modelo y cualquier otro campo de texto;
   - las `instructions` y descripciones como defensa frente a la inyección.
5. **Cifras:**
   - lo real y lo simulado nunca se suman;
   - el coste desconocido es `null`, no 0;
   - «regresión» = solo `FAIL`;
   - `total_matching` frente a `limit`;
   - los totales sin filtro incluyen `unassigned`.
   - Busca casos límite que los tests no cubran.
6. **Fuentes:**
   - export: límite de 5 MiB, validación y errores sin ruta;
   - PostgreSQL: rol lector, `NullPool`, instantánea `REPEATABLE READ` de solo lectura, tiempos de espera y comportamiento ante caídas.
7. **Infraestructura:**
   - servicio `mcp`: perfil, sin puertos ni `depends_on`, sin root, solo la contraseña del lector;
   - `smoke.sh` y `smoke_mcp.py`: limpieza, restauración de PostgreSQL y que no imprima secretos;
   - `default_on` y `turn_off_message_logging` intactos.
   - Valora también la paridad del smoke: ¿puede pasar aunque el servidor y la API divergieran?
8. **Arquitectura y YAGNI:** `mcp/` como adaptador fino (ADR-003 y ADR-005), código sin uso y lo que sobre.
9. **Documentación:** `guia-mcp.md` es correcta y segura, y sus órdenes funcionan como se describen.

## Revisión independiente prioritaria
Esto lo escribió o corrigió quien coordina, sin otra revisión:
- ADR-005 y las vistas nuevas de `views.py`;
- `src/llmgate/mcp/tools.py` y `scripts/contract.py`;
- todos los tests de T1 (`tests/mcp/`, `tests/readmodels/test_mcp_summaries.py` y los añadidos a `test_views.py` y `test_architecture.py`);
- en T3: `_check_not_root` y el test de la fixture válida en `test_mcp_compose.py`, la expresión de líneas de log en `smoke_mcp.py` y la nota sobre la carpeta del repo en la guía.

**Limitaciones ya conocidas** (di si alguna te parece inaceptable):
- ventanas móviles con `--export`;
- `run_number` por segundo;
- el fallo intermitente del paso 11 del smoke descrito en `entregable.md`;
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
