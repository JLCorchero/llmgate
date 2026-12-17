# Fase 1 · Auditoría de cierre (resumen de rondas)

| Ronda | Auditor | Veredicto | Hallazgos clave | Resolución |
|---|---|---|---|---|
| 1 | Neon `medium` | **BLOQUEADO** | P0 guardrail (6 caminos de fuga: `function_call`, `name`, claves JSON, `user`, `messages` no lista, `content` raro); P1 CIF en minúsculas; P1 smoke sin `pii_blocked`; P1 split sin estratificar por entidad; P2 deps de imagen, campos muertos, soporte 0, NIE `X0000000` | Lista blanca (`b41d957`), CIF (`163ce67`), smoke block + deps (`9fcf036`); split → desvío documentado (usuario); extra: `make check` en limpio (`4497fd6`) |
| 2 | Neon `medium` | **BLOQUEADO** | P0 residual: campos permitidos sin escanear (`cache_control`, `detail`, `data:`, `tool_calls[].type`, nombres de función) y nivel superior abierto (`stop`, `prediction`, `extra_body`, `metadata`, `functions`, `system`, `prompt`; embeddings sin `input`) | Revisión de diseño con Neon `high` (P0 nuevo: `deepcopy` incompatible con objetos de LiteLLM); usuario aprueba opción C, rechazo de `image_url` y enmascarado de identificadores → `contrato-guardrail-r3.md` |
| 3 | Neon `medium` | **APROBADO** | 0 fugas en 46 casos; 2 P2 (`RecursionError` con anidación extrema, sin fuga) | Corregidos (`d70fbf0`) |

- Cambio de implementador tras dos rondas fallidas (protocolo «cortafuegos»): Hydrogen → Haiku, ticket troceado en 2 entregas (`bfc29c8`, `2b9b5d1`).
- Informe completo de la ronda 3: `auditoria-fase-1-r3.md`.
- Aplazado a Fase 2: aviso de entidades sin soporte en `pii_eval`, campos muertos de `PiiPolicy`, NIE `X0000000`, auditar rechazos `unsupported`, streaming en el smoke, `api_base`/`api_key`/`api_version`/`provider_specific_header` en el cuerpo, claves `litellm_*` del cliente en `metadata`, semántica de `requester_metadata` divergente, conjunto adversarial manual.
