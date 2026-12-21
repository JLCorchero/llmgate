# Guía operativa: caídas de PostgreSQL

LLMGate comparte servidor PostgreSQL con dos bases distintas: `litellm` (claves y presupuestos del proxy) y `llmgate` (registro de eventos FinOps y PII). No se promete disponibilidad con PostgreSQL caído.

## 1. Cae solo la base `llmgate`

- **Qué ve el cliente:** las peticiones siguen respondiendo `200` sin interrupción, porque LiteLLM no depende de `llmgate`.
- **Qué ocurre dentro:** `FinopsLogger` retiene los eventos en una cola en memoria y reintenta volcarlos en cada ciclo de drenado (`flush_once`).
- **Qué se pierde:** nada mientras no se llene la cola ni se reinicie el proxy. Al recuperar `llmgate`, los eventos pendientes se escriben sin duplicar y sin reiniciar LiteLLM.
- **Límites de la cola:** 1 000 eventos en memoria (`DEFAULT_CAPACITY = 1_000` en `EventRecorder`). Si se llena, el evento se descarta y se incrementa `lost_count`.
- **Reinicio con la base caída:** los eventos en memoria se pierden; el cierre ordenado (`async_close_proxy`) espera hasta 3 s y descarta lo que no pueda guardar.

## 2. Cae PostgreSQL entero

- **Qué ve el cliente (ventana de caché):** con una clave ya usada recientemente, el proxy puede seguir respondiendo `200` durante unos **5 s** (caché de gasto; la de claves dura 60 s).
- **Qué ve el cliente después:** **503** porque `fail_closed_budget_enforcement` impide gastar sin poder verificar el presupuesto.
  - Una clave nunca usada devuelve `503` de inmediato.
  - El rechazo alcanza también a claves sin presupuesto y a la clave maestra.
- **Qué se registra:** los `503` por caída previa a `pre_call` no crean filas en `llm_events` (no son errores del cliente ni del proveedor). Los `BudgetExceededError` sí se registran.
- **Recuperación:** al arrancar PostgreSQL, el proxy vuelve a responder `200` sin reiniciarse. Las peticiones servidas con `200` durante la caída se vuelcan cuando vuelve la base.

## 3. Cómo reconocerlo

- **Logs del proxy:** aviso `llmgate_finops_lost total=<N>` (como máximo uno cada 60 s durante la ejecución, y uno forzado al cerrar). No contiene texto, claves ni datos personales.
- **Respuestas HTTP:** `503` persistente en peticiones a LiteLLM indica fallo de acceso a la base `litellm`.
- **Estado de la base:** `pg_stat_activity` y `ALLOW_CONNECTIONS` permiten distinguir si solo está bloqueada `llmgate` o caído el servidor entero.

## 4. Qué hacer

1. **Comprobar el servicio:** verificar si el contenedor `postgres` está en marcha y sano.
2. **Solo `llmgate` indisponible:** restaurar la base (por ejemplo, `ALLOW_CONNECTIONS true`) y revisar permisos o límites de conexión del rol de escritura. No hace falta reiniciar LiteLLM.
3. **PostgreSQL caído:** arrancar el servicio `postgres` y esperar a que vuelva a responder `200`. No relajar `fail_closed_budget_enforcement`.
4. **Si hubo pérdidas (`llmgate_finops_lost`):** asumir que los eventos descartados de `llmgate` no se pueden reconstruir por petición; el gasto total por clave sigue en `litellm`.

## API de lectura (T10)
- Con PostgreSQL parado, `/health` responde 200 y cada sección da 503 `unavailable` en menos de 5 s. Al volver la base, la API se recupera sin reiniciarse.
- **Límite conocido:** si el proceso de PostgreSQL queda congelado sin cerrar sus conexiones (por ejemplo, con `docker pause`), las peticiones en curso esperan hasta que se reanude. El `statement_timeout` lo aplica el propio servidor y en ese estado no actúa.
