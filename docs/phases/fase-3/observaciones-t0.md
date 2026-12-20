# Fase 3 · T0 · Observaciones sobre el proxy real

Fecha: 2026-12-20. LiteLLM 1.114.0 (misma imagen que el proyecto), PostgreSQL 16 y un `mock-llm` ampliado, en un entorno temporal ya borrado. Un callback sonda anotaba cada aviso. Coste: 0 €.

## CA1 · Dependencias
- La imagen (Python 3.13) ya trae SQLAlchemy 2.0.49, Alembic 1.18.4, psycopg 3.3.6 con binarios, Mako 1.4.2, greenlet 3.5.0 y OpenTelemetry 1.45.2 (API, SDK y exportador OTLP por HTTP).
- Esas versiones instalan en macOS Intel con Python 3.12 solo con binarios. Quedan fijadas en `pyproject.toml` y `uv.lock`, y la imagen no cambia.
- OpenTelemetry se añadirá en T6, que es quien lo usa.

## CA2 · Avisos por petición
| Caso | Avisos que llegan | HTTP |
|---|---|---|
| Éxito | `success` | 200 |
| Error del proveedor | `failure` + `post_call_failure` | 503 |
| Fallback (503, timeout, conexión rechazada) | `failure` del primario + `fallback_ok` + `success` del secundario | 200 |
| Caen los dos | `failure` del primario + `fallback_ko` + `post_call_failure`; el fallo del secundario no llega como `failure` | 503 |
| Presupuesto agotado | `failure` + `post_call_failure`, sin `pre_call` | 422 |
| Clave inválida | `failure` + `post_call_failure`, sin `pre_call` ni alias | 401 |
| PII rechazada | solo `post_call_failure` | 400 |
| Streaming completo, con o sin `include_usage` | un `success` con tokens y coste | 200 |
| Streaming cortado por el cliente | un `success` con clase `ClientDisconnected` (499) y coste estimado | 200 |
| Streaming cortado por el proveedor | `failure` con coste estimado + `post_call_failure` | 200, con el error dentro del stream |
| Embeddings | un `success` | 200 |

- **Cada petición tiene un solo aviso final:** `success` si se sirvió y `post_call_failure` si no.
- Todos los avisos de una petición comparten identificador, también en el fallback.
- En un fallback, el `success` nombra el modelo servido, no el pedido.

## CA3 · Identificador de petición
- El cliente elige `litellm_call_id` y `trace_id` con cabeceras. Dos peticiones con el mismo valor comparten identificador: no sirve como clave única.
- Un UUID generado en `pre_call` y guardado en los metadatos llega a todos los avisos posteriores, también tras un fallback. Si el cliente envía ese mismo campo, se sobrescribe.
- Los rechazos previos a `pre_call` (401 y 422) no tienen ese UUID. En el 422 LiteLLM generó su propio identificador e ignoró el del cliente.

## CA4 · Phoenix 23.2.0
- Arranque: unos 37 s, igual con los demás servicios en marcha que solo.
- Memoria: unos 520 MiB, también con un límite de 768 MiB y 200 trazas. El proxy usa unos 900 MiB; Docker tiene 7,75 GiB.
- La imagen respondió 401 sin configurar nada: hay que darle credenciales. Con autenticación activa y una clave de administración acepta trazas y las devuelve por su API.
- La telemetría y los recursos externos vienen activados. Con `PHOENIX_ALLOW_EXTERNAL_RESOURCES=false` la página de acceso no carga rastreadores.

## CA5 · Fallback mínimo
- `mock-primary` → `mock-secondary`, único y declarado en `router_settings`. El smoke lo comprueba y verifica que el primario vuelve a responder.
- Con `allowed_fails: 2` el primario entra en pausa al tercer fallo, aunque solo tenga un despliegue, y vuelve tras los 5 s de `cooldown_time`.

## CA6 · PostgreSQL parado
| Momento | Resultado |
|---|---|
| Inmediato, clave usada hace poco | 200 |
| Inmediato, clave nunca usada | 503 |
| A los 7 s, con tope, sin tope o clave maestra | 503 |
| A los 70 s | 503 |
| Al volver la base | 200 a los 11,5 s, incluido el arranque de PostgreSQL |

- El rechazo alcanza también a las claves sin presupuesto y a la clave maestra.
- Con solo la base `llmgate` cerrada, LiteLLM responde 200. Todavía no hay un registro propio que escriba en ella: T3b debe repetirlo.

## CA7 · Registro de peticiones de LiteLLM
- Con `disable_spend_logs: true`, el mismo tope y el mismo mensaje, el corte llega en la misma petición (4 aceptadas, 4 con 422) y el gasto por clave coincide (0,012). El gasto tarda unos 7 s en llegar a la base.
- Con el registro activo, `LiteLLM_SpendLogs` guarda la IP de todas las peticiones y el texto de error del proveedor.
- Esa tabla usa como clave el identificador que devuelve el proveedor: si se repite, se pierden filas. No sirve como libro de gasto.

## Fugas encontradas
- **Campo `user`:** LiteLLM lo guarda en `LiteLLM_EndUserTable` y `LiteLLM_DailyEndUserSpend`, aunque contenga un DNI. Con `disable_end_user_cost_tracking: true` no queda en ninguna tabla.
- **Error del proveedor:** LiteLLM escribe su texto y el traceback en los logs. Un filtro sobre sus tres *loggers* lo elimina.
- Con los dos ajustes y el filtro, el DNI sembrado en mensaje, metadatos, `user` y error no apareció en ninguna de las 124 tablas ni en los logs.
- El cliente sí recibe el texto de error del proveedor en su respuesta. No sale hacia terceros ni se guarda.

## Añadido en T3a (2026-12-20)
Medido con el mismo proxy y dos modos de corte de `mock-llm`. Coste: 0 €.
- **Stream cortado por el proveedor:** `post_call_failure` recibe un `APIConnectionError` con código 500. El `MidStreamFallbackError` de LiteLLM solo queda como causa (`__cause__`). Esa causa distingue el corte de un 503 anterior al primer fragmento, que no la tiene.
- **Fallback y corte del secundario:** llegan el `failure` del primario, `fallback_ok` y `post_call_failure`. El coste del secundario solo viene en `request_data["response_cost"]`; el detalle (`standard_logging_object`) sigue siendo el del primario.
- **Orden en `pre_call`:** el callback se ejecuta antes que el guardrail, también cuando la petición se rechaza.
- **Cierre:** LiteLLM llama a `async_close_proxy` al apagarse, con un máximo de 5 s.

## Observado en T4 (presupuesto por proyecto)

- La reserva previa usa el coste máximo posible: tokens de entrada contados más `max_tokens` al precio de salida. Sin `max_tokens`, LiteLLM supone una salida larga por defecto, así que una clave con un tope muy bajo puede recibir 422 en su primera petición aunque el coste real cupiese. Conviene fijar `max_tokens` en los clientes.
- `POST /key/delete` con un alias inexistente responde 404. `GET /key/list` solo devuelve el alias con `return_full_object=true`.
- Gasto comparado en el smoke con `finrag--test_session` (una petición del primario y otra del secundario): 0,000006 USD en `llm_events` y en LiteLLM.
