# ADR-003 · Arquitectura hexagonal ligera para las Fases 2–4

- **Estado:** Propuesto (pendiente de pre-revisión del Auditor y aceptación del usuario)
- **Fecha:** 2026-12-17
- **Origen:** decisión del usuario al cerrar la Fase 1 (registrada en `MEMORY.md`).

## Contexto
La Fase 2 (Eval Gate), la Fase 3 (FinOps, PostgreSQL, Phoenix y panel) y la Fase 4 (MCP de solo lectura) añaden lógica de negocio con dependencias externas: un LLM de pago en CI, PostgreSQL y tres adaptadores de entrada (API FastAPI, export estático para Vercel y servidor MCP). Sin una frontera clara, las reglas que deben ser deterministas (veredicto, topes de coste, presupuestos) acabarían mezcladas con red y BD, y los tests de `make check` dejarían de ser a 0 € y sin red (invariante 1).

## Decisión
Arquitectura Hexagonal ligera + DDD ligero + SOLID, **sin sobreingeniería** y **sin refactorizar la Fase 1** (`src/llmgate/pii/` se queda como está; el gate la consume como una dependencia más).

### Capas y reglas de importación
```
src/llmgate/<contexto>/
  domain/        # entidades, value objects y reglas puras; solo stdlib + pydantic
  application/   # casos de uso; orquestan dominio y puertos; sin red ni BD
  ports.py       # typing.Protocol pequeños (1 responsabilidad cada uno)
  adapters/      # implementaciones reales (HTTP, LiteLLM, PostgreSQL, ficheros)
  fakes.py       # implementaciones en memoria para tests
entrypoints: scripts/ (CLI), api/ (Fase 3), mcp/ (Fase 4)
```
- `domain/` no importa nada de `application/`, `adapters/`, red (`urllib`, `httpx`, `litellm`), BD (`sqlalchemy`, `psycopg`) ni el sistema de ficheros. Un test de arquitectura (AST, sin dependencias nuevas) lo comprueba en `make check`.
- `application/` solo depende de `domain/` y de `ports.py`.
- Contextos previstos: `gate` (Fase 2), `finops` (Fase 3, reutiliza el patrón), y casos de uso de **lectura** compartidos (`readmodels`) que consumen por igual la API, el export estático y el MCP.

### Puertos iniciales (Fase 2)
- `LlmClient`: `complete(request) -> LlmOutcome`. `LlmOutcome` distingue **respuesta**, **rechazo del guardrail** (`pii_blocked` / `pii_unsupported_call_type`, que es resultado del caso) y **fallo de infraestructura** (red, 429, 5xx, 503 *fail-closed*, presupuesto agotado → `INCONCLUSIVE`). Adaptador real sobre la API OpenAI-compatible del proxy (stdlib `urllib`, sin dependencias nuevas) + `FakeLlmClient` con respuestas y fallos programables.
- `PromptSource`: prompts de la rama del PR y de la base (para comprobar el versionado). Adaptador de ficheros + git; fake en memoria.
- `BaselineStore`: métricas del último run verde de `main` (artefacto). Adaptador de ficheros; fake en memoria.
- `Clock` solo si algún caso de uso lo necesita (caducidad de la línea base).
- Fase 3 añadirá `ReadRepository` (PostgreSQL) con el mismo patrón.

### Dominio puro (Fase 2)
Veredicto tri-estado `PASS`/`FAIL`/`INCONCLUSIVE` con códigos 0/1/2, cortacircuitos de coste peor caso (precio × `max_tokens` por llamada, aborta **antes** de rebasar el tope), puntuación determinista de cada caso del canary, diff frente a la línea base con tolerancia y agregaciones del informe.

## Alternativas descartadas
- **Sin capas (scripts procedurales):** más rápido al principio, pero mezcla red y reglas y obliga a tests con proxy real o mocks frágiles.
- **Hexagonal completa con contenedor de inyección, buses o eventos:** sobreingeniería para 3 adaptadores de entrada y un único equipo.
- **Refactorizar la Fase 1 al mismo patrón:** fuera de alcance por decisión del usuario; el guardrail ya está auditado.

## Consecuencias
- (+) El veredicto y los topes de coste se prueban a 0 € con fakes; los adaptadores se prueban en el smoke y en CI.
- (+) La API, el export y el MCP comparten casos de uso de lectura: una sola implementación de cada consulta.
- (−) Más ficheros por contexto y una regla de importación que mantener (cubierta por el test de arquitectura).
