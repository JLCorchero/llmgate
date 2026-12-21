# Auditoría de cierre · Fase 1 (Ronda 3, scope lock)

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

**Veredicto:** `APROBADO`

- **Rama y rango auditado:** `fase-1-pii`, `9af2e94..90d311f` (`guardrail.py`, `test_guardrail.py`, `contrato-guardrail-r3.md`, anexo `ADR-002`, las notas de estado).
- **Verificación de regresiones:** `make check` en verde (higiene, `ruff check`, `ruff format --check`, 465 tests en `pytest`); `make smoke` en verde (`SMOKE OK`, 1m11s, 0 €, contenedores limpiados).
- **Verificación de fugas (motor real `PiiEngine(load_policy("policies/pii.yaml"))` + `redact_request`):** 0 fugas en 46 casos sobre `completion` y `embedding` con `12345678Z`. Confirmada la no mutación del `data` original, la preservación de identidad (`is`) en claves internas del proxy no copiables (`threading.Lock`, `MappingProxyType`) en nivel superior y `metadata`, y ausencia de doble conteo entre `metadata` y `requester_metadata` (`counts={'ES_DNI': 1}`, `hashes=1`).

---

## Estado de los hallazgos de la ronda 2

| Vector / hallazgo de ronda 2 | Estado | Evidencia |
|---|---|---|
| `cache_control` en partes `text` (claves extra, `type`/`ttl` con PII) | **Resuelto** | `src/llmgate/pii/guardrail.py:350-363` valida `{"type": "ephemeral"}` y `ttl ∈ {"5m", "1h"}`; probado con DNI en `extra`, `type` y `ttl` → `pii_unsupported_call_type`. |
| `image_url` (`detail`, `data:`, `url`) | **Resuelto** | `src/llmgate/pii/guardrail.py:378-385` solo admite partes `type == "text"`; `image_url` con `detail` y `data:` → `pii_unsupported_call_type`. |
| `tool_calls[].type` arbitrario | **Resuelto** | `src/llmgate/pii/guardrail.py:435` exige `type == "function"`; DNI en `type` → `pii_unsupported_call_type`. |
| Nombres de función (`tool_calls[].function.name`, `function_call.name`) | **Resuelto** | `src/llmgate/pii/guardrail.py:403-405` exige `str` y escanea `name`; DNI enmascarado a `<ES_DNI>`. |
| `stop` (`str` / `list[str]`) | **Resuelto** | `src/llmgate/pii/guardrail.py:275-281` y `:568-569`; DNI en `stop` (`str` y `list`) enmascarado a `<ES_DNI>`. |
| `prediction`, `extra_body`, `functions`, `function_call` (nivel superior), `system`, `prompt` | **Resuelto** | `src/llmgate/pii/guardrail.py:81-112` (`ALWAYS_REJECTED_TOP_LEVEL_KEYS`) y `:446-457` (lista blanca de nivel superior); todos rechazados con `pii_unsupported_call_type`. |
| `metadata` (claves/valores cliente, `tags`, `caller_tags`, `requester_metadata`) | **Resuelto** | `src/llmgate/pii/guardrail.py:288-338`; DNI en claves, valores, `tags`, `caller_tags` y `requester_metadata` (coincidentes, no coincidentes e incluso claves con nombre de proxy dentro de `requester_metadata`) enmascarado a `<ES_DNI>` sin doble conteo. |
| Embeddings sin `input` o con `input=None` | **Resuelto** | `src/llmgate/pii/guardrail.py:492-500`; ambos rechazados con `pii_unsupported_call_type`. |
| Copia profunda de objetos internos del proxy (`copy.deepcopy(data)`) | **Resuelto** | `src/llmgate/pii/guardrail.py:537-539`; copia superficial de `data`, identidad (`is`) preservada en claves del proxy tanto en nivel superior como en `metadata`. |

---

## Conformidad con el contrato (`contrato-guardrail-r3.md` §0–§3)

- **§0 (Principios):** Conforme, salvo el matiz P2 en `copy.deepcopy(data["messages"])` (`src/llmgate/pii/guardrail.py:539`) detallado abajo.
- **§1 (Prefiltro léxico):** Conforme (`src/llmgate/pii/guardrail.py:41-42`, `:237-243`).
- **§2.A–§2.E (Nivel superior y `metadata`):** Conforme 1:1 en las 26 claves internas + 2 prefijos, 28 claves siempre rechazadas, 19 claves de `metadata` del proxy + 3 prefijos, escalares estrictos (sin `bool` como número), enums, `stream_options`, `logit_bias` y embeddings.
- **§3 (Dentro de `messages`):** Conforme salvo el desvío menor P2 en `_redact_arguments` (`src/llmgate/pii/guardrail.py:344-345`) detallado abajo.
- **Nota breve sobre riesgos residuales aceptados (§4 / memoria):** En §2.A, `provider_specific_header` y `api_version` comparten la misma superficie que `api_base`/`api_key` si un cliente las incluyera en el cuerpo; conviene revisarlas en el mismo paquete en Fase 2.

---

## Hallazgos nuevos (solo bugs o regresiones)

No hay hallazgos `P0` ni `P1`, ni fugas de PII.

1. **`P2` · `aplicable-directo` · `RecursionError` en `_redact_arguments` con JSON de profundidad extrema (`src/llmgate/pii/guardrail.py:344-345`)**
   - **Desviación con §3:** El contrato exige *"Profundidad JSON máxima 32 en argumentos (rechazo limpio, sin `RecursionError`)"*. Con 33–5 000 niveles se rechaza limpiamente con `PiiBlockedError(UNSUPPORTED_ERROR_CODE)`, pero con 20 000 niveles (`"[" * 20000 + '"12345678Z"' + "]" * 20000`) `json.loads(raw_args)` lanza `RecursionError` porque solo se captura `json.JSONDecodeError`. No filtra PII (falla cerrado), pero devuelve error no controlado en lugar de `PiiBlockedError(UNSUPPORTED_ERROR_CODE)`.
   - **Corrección mínima:** Capturar `RecursionError` en `except RecursionError as exc: raise PiiBlockedError(UNSUPPORTED_ERROR_CODE) from exc`.

2. **`P2` · `aplicable-directo` · `RecursionError` en `copy.deepcopy(data["messages"])` antes de validar (`src/llmgate/pii/guardrail.py:539`)**
   - **Bug:** Si un payload trae una estructura con ~1 500 niveles de anidación dentro de `messages[0]["content"]`, `copy.deepcopy(data["messages"])` lanza `RecursionError` antes de que `_redact_message` la rechace con `PiiBlockedError(UNSUPPORTED_ERROR_CODE)`. No filtra PII (falla cerrado), pero evita el rechazo limpio de contrato.
   - **Corrección mínima:** Capturar `RecursionError` alrededor de `copy.deepcopy(data["messages"])` y lanzar `PiiBlockedError(UNSUPPORTED_ERROR_CODE)` (o construir copias nuevas al recorrer `_redact_message`, como ya hace `_redact_metadata`).

---

## 2 preguntas de desafío

1. En Fase 2, cuando reviséis `api_base`/`api_key` en el cuerpo y las claves `litellm_*` del cliente en `metadata`, ¿cómo distinguiréis de forma determinista qué claves de §2.A (`provider_specific_header`, `api_version`, `api_base`, `api_key`) inyectó el proxy de LiteLLM frente a las que envió el cliente en el body HTTP antes de que LiteLLM las mezcle en `data`?
2. En `_redact_requester_metadata` (`src/llmgate/pii/guardrail.py:303-305`), si el cliente enviara explícitamente `metadata={"nota": "limpio", "requester_metadata": {"nota": "12345678Z"}}`, la implementación sobrescribe `requester_metadata["nota"]` con `"limpio"` (sin fuga, pero sin auditar el intento de PII en `requester_metadata`). ¿Es aceptable esa semántica porque `requester_metadata` en el proxy real siempre es copia fiel de `metadata` del cliente, o preferís comparar igualdad antes de reutilizar?
