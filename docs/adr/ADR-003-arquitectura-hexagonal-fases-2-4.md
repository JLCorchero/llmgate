# ADR-003 · Arquitectura hexagonal ligera para las Fases 2–4

- **Estado:** **Aceptado** (2026-12-17, aprobado por el usuario junto con el plan v3 de la Fase 2; incorpora la pre-revisión independiente `high`, `docs/phases/fase-2/prerevision.md`)
- **Fecha:** 2026-12-17
- **Origen:** decisión del usuario al cerrar la Fase 1 (registrada en las notas de estado).

## Contexto
La Fase 2 (Eval Gate), la Fase 3 (FinOps, PostgreSQL, Phoenix y panel) y la Fase 4 (MCP de solo lectura) añaden lógica de negocio con dependencias externas: un LLM de pago en CI, PostgreSQL y tres adaptadores de entrada (API FastAPI, export estático para Vercel y servidor MCP). Sin una frontera clara, las reglas que deben ser deterministas (veredicto, topes de coste, presupuestos) acabarían mezcladas con red y BD, y los tests de `make check` dejarían de ser a 0 € y sin red (invariante 1).

## Decisión
Arquitectura Hexagonal ligera + DDD ligero + SOLID, **sin sobreingeniería** y **sin refactorizar la Fase 1**. `src/llmgate/pii/` se queda como está. El gate no la importa desde `application/`: la usa a través de un puerto `PiiScanner`, cuyo adaptador vive en `adapters/`.

### Capas y reglas de importación
```
src/llmgate/gate/
  domain/        # entidades, value objects y reglas puras
  application/   # casos de uso; orquestan dominio y puertos
  ports.py       # typing.Protocol pequeños (1 responsabilidad cada uno)
  adapters/      # implementaciones reales (HTTP, ficheros, git, llmgate.pii)
  fakes.py       # implementaciones en memoria para tests
entrypoints: scripts/ (CLI); api/ (Fase 3); mcp/ (Fase 4)
```
- **Reglas por capa, comprobadas en `make check` con un test de arquitectura por AST sin dependencias nuevas.** Usa una **lista blanca** de módulos raíz y recorre todo el AST: imports locales, `__import__` e `importlib`.
  - `domain/`: stdlib pura sin E/S (nada de `socket`, `subprocess`, `http`, `urllib`, `os`, `pathlib`, `importlib`…), `pydantic` y el propio `llmgate.gate.domain`.
  - `application/`: lo mismo que `domain/` más `llmgate.gate.ports`.
- **Contextos.** En la Fase 2 solo se crea `gate`. `finops/` y los casos de uso de lectura compartidos (`readmodels/`, para la API, el export estático y el MCP) **no se crean hasta la Fase 3**.

### Puertos (Fase 2)
| Puerto | Métodos | Adaptador real | Fake |
|---|---|---|---|
| `LlmClient` | `complete(request) -> LlmOutcome` | API OpenAI-compatible del proxy (stdlib `urllib`) | respuestas y fallos programables |
| `PromptSource` | `load_head()`, `load_base(ref)` | ficheros + lectura de un `base_sha` ya traído | snapshots en memoria |
| `BaselineStore` | `load() -> Baseline \| None` | JSON descargado del artefacto de `main` | valor fijo |
| `PiiScanner` | `find_pii(text) -> list[str]` (tipos) | `llmgate.pii.PiiEngine` | lista programable |

Sin `Clock`: la caducidad de la línea base la resuelve GitHub (artefacto ausente → `None`).

### Clasificación cerrada de `LlmOutcome`
El veredicto solo es correcto si cada caso del transporte cae en una sola clase. Cada fila de esta tabla lleva su test en T4.

| Situación (proxy LiteLLM 1.114.0) | Clase | Efecto |
|---|---|---|
| `200` con `choices[0].message`, `finish_reason` ∈ {`stop`, `tool_calls`} | `Response` | se puntúa |
| `200` con `finish_reason == "length"` (truncado por `max_tokens`) | `Response` | se puntúa (normalmente `FAIL` del caso) |
| `200` con `content` que no valida `output_schema` | `Response` | `FAIL` del caso |
| `400` con código `pii_blocked` / `pii_unsupported_call_type` en el JSON | `GuardrailRejection` | resultado del caso (según sus aserciones) |
| `400`/`404` sin código del guardrail (esquema o modelo inválidos en el prompt del PR) | `PromptContractError` | **`FAIL`** (lo ha roto el PR) |
| `401`/`403` (clave ausente, caducada o sin permiso) | `InfraError(auth)` | `INCONCLUSIVE` |
| `422` (`BudgetExceededError`: `budget_exceeded_status_code`) | `InfraError(budget)` | `INCONCLUSIVE` + corte del canary |
| `429`, `5xx`, `503` *fail-closed* | `InfraError(provider)` | `INCONCLUSIVE` |
| `200` con `{"error": …}`, `choices` vacío, `finish_reason == "error"` o cuerpo no JSON | `InfraError(upstream)` | `INCONCLUSIVE` |
| `200` con `finish_reason == "content_filter"` (contenido vacío, parcial o sin `message`) | `ContentFiltered` | caso **fallido** (`content_filtered`), sin puntuar el contenido; el canary continúa (enmienda 2026-12-18) |
| Timeout o error de red | `InfraError(network)` | `INCONCLUSIVE`; **el `CostBreaker` mantiene la reserva del peor caso** |
| Corte del `CostBreaker` o deriva de precio | `InfraError(budget)` | `INCONCLUSIVE` |

`Response` lleva `content`, `finish_reason`, `usage` y `reported_cost_usd` (cabecera `x-litellm-response-cost`).

### Dominio puro (Fase 2)
- Veredicto tri-estado.
- `CostBreaker` secuencial y fail-closed: cota de entrada conservadora `ceil(bytes_utf8 / 2)` + overhead × factor de seguridad, reconciliación con el coste real y aborto por deriva de precio.
- `score_case`.
- `compare_with_baseline` con tolerancia.
- `check_versioning`, con todas sus ramas cerradas:
  - cambiar `template`, `model` u `output_schema` sin subir versión → fallo;
  - bajar la versión → fallo;
  - prompt nuevo o eliminado → permitido;
  - cambiar solo `canary_cases` u `owner` → no exige subir versión.
- Agregaciones del informe.

### Dependencias
`jsonschema==4.26.0` (validación de `output_schema`) entra en el grupo `dev` (el gate corre en CI con `uv`), **no** en el runtime del proxy: `docker/requirements-pii.txt` no cambia.

## Alternativas descartadas
- **Sin capas (scripts procedurales):** mezcla red y reglas, y obliga a tests con el proxy real o a mocks frágiles.
- **Hexagonal completa con contenedor de inyección, buses o eventos:** sobreingeniería para 3 adaptadores de entrada y un único equipo.
- **Refactorizar la Fase 1 al mismo patrón:** fuera de alcance por decisión del usuario; el guardrail ya está auditado.
- **Lista negra de imports en el test de arquitectura:** deja pasar módulos inesperados.

## Consecuencias
- (+) El veredicto y los topes de coste se prueban a 0 € con fakes; los adaptadores se prueban en el smoke y en CI.
- (+) La API, el export y el MCP compartirán casos de uso de lectura (Fase 3).
- (−) Más ficheros por contexto y una regla de importación que mantener (cubierta por el test de arquitectura).

## Enmienda 2026-12-18 · `content_filter` como resultado propio
- **Motivo:** en las 3 ejecuciones reales con clave válida del PR #1, el canary se cortó en `finrag-06-inyeccion-en-contexto`; la tercera identificó la causa, `finish_reason: content_filter`. La tabla no lo contemplaba y el código lo trataba como `InfraError(upstream)`, así que los casos `campaign-*` no llegaban a ejecutarse.
- **Transparencia:** es un cambio de reglas **posterior a una medición**. Es conservador: el caso cuenta como fallido, y no se tocan `evals/canary/cases.yaml`, `min_cases_pass` ni la tolerancia.
- **Semántica:** `ContentFiltered` no transporta contenido y nunca pasa por `score_case`. El resultado es `status="content_filtered"`, `passed=False`, `failed_assertions=["content_filter"]`, igual en casos normales y de inyección. Contarlo como defensa superada aprobaría en falso un prompt sin reglas antiinyección.
- **Coste:** se liquida con el coste notificado por el proxy, nunca con `0.0` ni con `None` fijo, para conservar la detección de `price_drift`.
- **Regla fijada antes de la siguiente ejecución:** un bloqueo permanente del filtro **no es un estado final aceptable**, aunque el resultado sea 11/12, porque anula la tolerancia de un caso. Si persiste, se cambia el enrutado de proveedor o el modelo en `config.ci.yaml`, con visto bueno del usuario. Los casos no se suavizan.
- **Fuente:** `docs/phases/fase-2/prerevision-content-filter.md`.
