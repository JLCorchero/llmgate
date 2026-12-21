# Fase 1 · Contrato del guardrail (ronda 3 de auditoría)

> Diseño propuesto por la revisión independiente `high` (opción C, híbrido) y **aprobado por el usuario el 2026-12-17**, con dos decisiones suyas: **`image_url` se rechaza** en v1 y la **PII en identificadores se enmascara** igual que en el resto. Sustituye al contrato de cobertura de T5 en lo que lo contradiga.

## 0 · Principios
- Fail-closed: lo que no está en el contrato se rechaza con `PiiBlockedError(UNSUPPORTED_ERROR_CODE)`.
- LiteLLM 1.114.0 empaqueta cualquier clave desconocida del nivel superior en `extra_body` y la envía al proveedor (`litellm/utils.py` ~7052-7079 y ~5811-5817): por eso el nivel superior también va en lista blanca.
- **Sin `copy.deepcopy(data)`**: LiteLLM mete en `data` objetos no copiables (`litellm_logging_obj`, spans OTel con locks, `MappingProxyType`). Se hace `cloned = dict(data)` y solo se copian en profundidad las claves del cliente que se escanean. Las claves del proxy conservan su identidad (`is`).

## 1 · Prefiltro léxico en `_scan_text`
Si `len(text) < 6` o (`"@" not in text` y hay menos de 7 dígitos) → se devuelve sin llamar a Presidio. Es exacto para las 6 entidades v1 (DNI 8 dígitos, NIE/CIF 7, IBAN 22, teléfono 9, email con `@`). Un test lo bloquea contra los ejemplos positivos de cada entidad.

## 2 · Nivel superior de `data`
**A · Claves internas del proxy** (pasan intactas, sin escanear ni copiar):
`proxy_server_request`, `secret_fields`, `litellm_logging_obj`, `litellm_call_id`, `litellm_trace_id`, `litellm_session_id`, `router_settings_override`, `guardrail_to_apply`, `litellm_disabled_callbacks`, `allowed_model_region`, `disable_fallbacks`, `enable_prompt_caching`, `client_side_timeout`, `client_side_stream_ttft_timeout`, `drop_params`, `num_retries`, `timeout`, `stream_timeout`, `request_timeout`, `keepalive_seconds`, `priority`, `cache`, `api_version`, `api_base`, `api_key`, `provider_specific_header`, y cualquier clave con prefijo `_litellm_` o `_router_`.

**Siempre rechazadas** (inyectan texto al proveedor o a `messages` después del hook): `litellm_system_prompt`, `user_continue_message`, `assistant_continue_message`, `initial_prompt_value`, `final_prompt_value`, `bos_token`, `eos_token`, `roles`, `prompt_variables`, `custom_prompt_dict`, `extra_body`, `extra_headers`, `extra_query`, `headers`, `organization`, `litellm_metadata`, `system`, `prompt`, `functions`, `function_call` (nivel superior), `prediction`, `audio`, `modalities`, `web_search_options`, `safety_identifier`, `prompt_cache_key`, `prompt_cache_retention`, `tags`.

**B · `metadata`** (`dict` o `None`):
- Claves del proxy (se preservan sin escanear ni copiar): prefijos `user_api_key_`, `litellm_`, `_`, y el conjunto `{headers, endpoint, requester_ip_address, user_agent, global_max_parallel_requests, queue_time_seconds, used_client_oauth_token, llm_api_timing_windows, guardrails, applied_policies, inherited_tags, agent_id, actor_agent_id, target_agent_id, billing_agent_id, agent_execution_mode, verified_human_user_id, user_api_end_user_max_budget, requester_metadata}`.
- `tags` y `caller_tags`: `list[str]` o `tuple[str, ...]`, se escanea cada elemento.
- Cualquier otra clave (del cliente): JSON puro, profundidad ≤ 32, se escanean claves y valores. Si existe `metadata["requester_metadata"]` (dict), sus claves que coinciden con las del cliente se sustituyen por la versión ya enmascarada **sin volver a escanear** (sin doble conteo); las que no coinciden se escanean.

**C · Chat (`completion`, `acompletion`)**:
- Obligatorio `messages` (lista de mensajes, ver §3).
- Escalares sin texto libre (tipo estricto; `bool` no vale donde se espera número): `temperature`, `top_p`, `presence_penalty`, `frequency_penalty` (`int|float|None`); `max_tokens`, `max_completion_tokens`, `n`, `seed`, `top_logprobs` (`int|None`); `stream`, `logprobs`, `parallel_tool_calls`, `store` (`bool|None`); `stream_options` (`None` o `{"include_usage": bool}`); `logit_bias` (`None` o dict de claves numéricas en cadena y valores numéricos); `reasoning_effort` ∈ `{none, minimal, low, medium, high, xhigh, max, default}`; `service_tier` ∈ `{auto, default, flex, scale, priority}`; `verbosity` ∈ `{low, medium, high}` (o `None`).
- Texto/estructura escaneados: `model` (`str`, obligatorio), `user` (`str|None`), `stop` (`None|str|list[str]`), `tools`, `tool_choice`, `response_format` (JSON puro, profundidad ≤ 32, claves y valores).

**D · Embeddings (`embedding`, `aembedding`)**: `input` obligatorio y no `None` (`str` o `list[str]`); `model` (`str`, escaneado), `user` (`str|None`, escaneado), `dimensions` (`int|None`, no `bool`), `encoding_format` ∈ `{None, "float", "base64"}`.

**E · Cualquier otra clave del nivel superior → rechazo.**

## 3 · Dentro de `messages`
- Claves, roles, `tool_calls` y `function`/`function_call` en lista blanca como hasta ahora.
- Partes de `content`: **solo `text`**, con claves `{type, text, cache_control}`; `cache_control` es `None` o `{"type": "ephemeral"}` con `ttl` opcional ∈ `{"5m", "1h"}`. **`image_url` y cualquier otra parte → rechazo** (decisión del usuario).
- `tool_calls[].type` debe ser `"function"`.
- Se escanean también `tool_calls[].function.name` y `function_call.name` (`str` obligatorio si existe `function`).
- Profundidad JSON máxima 32 en argumentos (rechazo limpio, sin `RecursionError`).

## 4 · Fuera de alcance de Fase 1 (documentado)
PII en respuestas del modelo (`post_call`), OCR, límites de palabra con `_` (`call_12345678Z`) y URL percent-encoded, NER de nombres, endpoints sin `pre_call_hook` (pass-through, files, batches) y la redacción en callbacks propios de Fase 3 cuando el guardrail bloquea.
