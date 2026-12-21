# LLMGate · Fase 4 · Pre-revisión del plan (servidor MCP de solo lectura)

Repo: directorio actual, rama `fase-4-plan`. Revisa `docs/phases/fase-4/plan.md` antes de que se escriba código. Sesión limpia.

## Reglas
- **Solo lectura del repo.** No edites, no hagas commit ni cambies de rama. No leas `.env`.
- **Qué puedes ejecutar.** `make check`, `pytest` y lecturas. Sin Docker ni `make smoke`: los contenedores son del usuario.
- **Red.** Solo para leer la documentación y el paquete de PyPI del SDK `mcp`. No instales nada en el repositorio. Si necesitas probar el SDK, hazlo en un directorio de `mktemp -d` que borras al terminar.
- **Coste y lengua.** Coste 0 €. Responde en español.

## Lee
`AGENTS.md`, `SPEC.md` (§P4), `docs/adr/` (sobre todo ADR-001 y ADR-003), `src/llmgate/readmodels/`, `src/llmgate/api/`, `contracts/`, `docker-compose.yml`, `docs/phases/fase-3/auditoria-bloque-b.md` y `docs/phases/fase-4/plan.md`.

## Qué comprobar
1. **Alcance:** si las 4 tools cubren SPEC §P4 sin sobrar ni faltar, y si «regresiones detectadas» como ejecuciones `FAIL`/`INCONCLUSIVE` es honesto o conviene otra definición sin inventar cifras.
2. **Seguridad del MCP:**
   - **Transporte:** que `stdio` por `docker compose run -i` no abra puertos ni exponga PostgreSQL.
   - **Inyección:** instrucciones en los datos que lee el asistente (*prompt injection*).
   - **Logs:** que no se escapen argumentos o valores, ni a `stdout`, ni a `stderr`, ni en los errores.
   - **Anotaciones:** que sean correctas.
   - **Abuso:** que no se pueda pedir más de lo debido (límites, proyectos, tipos).
3. **SDK `mcp`:**
   - si la API citada (`MCPServer`, `ToolAnnotations`, salida estructurada con pydantic, cliente en memoria para tests) es real en la versión propuesta;
   - qué dependencias arrastra y si chocan con las fijadas (FastAPI 0.168.3, Starlette, uvicorn 0.58.0, pydantic, `protobuf`/OpenTelemetry).
4. **Arquitectura:** el reparto entre `readmodels/` (vistas de resumen por origen, ruta protegida) y `mcp/` (adaptador fino), conforme a ADR-003. Di si cambiar `views.py` es necesario o si basta con componer vistas existentes.
5. **Pruebas:** si los CA y el smoke caerían al romper lo que protegen. Revisa la paridad con la API, el contrato `contracts/mcp-tools.json`, la caída de PostgreSQL y los logs.
6. **YAGNI:** qué sobra del plan o qué ceremonia se puede quitar sin perder garantías.

## Formato (en `worker_done`)
1. **Veredicto:** `APROBADO`, `APROBADO CON CONDICIONES` o `BLOQUEADO`.
2. **Hallazgos** `P0`/`P1`/`P2`, cada uno con `aplicable-directo` o `escalar`, la sección del plan, el problema concreto y el cambio mínimo propuesto. Separa lo comprobado de lo supuesto.
3. **Preguntas de desafío:** de 2 a 3. Nunca un «todo bien» sin mejoras.
