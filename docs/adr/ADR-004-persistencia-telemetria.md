# ADR-004 · Persistencia y telemetría

- **Estado:** **Propuesto** (2026-12-20). Necesita la aprobación del usuario antes de T1.
- **Origen:** plan v4 de la Fase 3 y lo observado en T0 (`docs/phases/fase-3/observaciones-t0.md`).
- **Relación:** concreta ADR-001 (dos bases, presupuesto en LiteLLM) y ADR-003 (dominio puro y puertos).

## Contexto
La Fase 3 necesita saber qué ha gastado cada proyecto, qué peticiones fallaron y cuándo actuó el fallback, sin guardar texto. LiteLLM ya corta por presupuesto, pero su registro guarda IP y errores en bruto, pierde filas si el proveedor repite identificadores y deja que el cliente elija el de la petición.

## Decisión

### 1. LiteLLM corta, LLMGate informa
- El tope lo aplica LiteLLM. Las tablas de `llmgate` nunca deciden si una petición pasa.
- Persistencia con SQLAlchemy 2, Alembic y psycopg 3, en las versiones que ya trae la imagen. Alembic solo actúa sobre `llmgate`.

### 2. Una fila por petición, creada por el aviso final
- `success` crea la fila de una petición servida; `post_call_failure`, la de una fallida.
- `failure` y los avisos de fallback no crean filas: aportan la categoría del fallo del primario y el coste de un stream cortado. Se unen por identificador y no se supone un orden de llegada.

### 3. Identificador propio
- Un UUID generado en `pre_call`, que sobrescribe cualquier valor del cliente. Es la clave única.
- Si la petición se rechaza antes de `pre_call` (422), el UUID se genera al recibir el aviso final.
- Los identificadores de LiteLLM no se guardan.
- El modelo pedido se anota también en `pre_call`, porque tras un fallback el aviso solo nombra el servido.

### 4. Qué no se registra
- Los 401 no crean fila: no tienen proyecto, y cualquiera podría llenar la tabla con claves falsas.
- Nunca se guardan mensajes, respuestas, errores en bruto, cabeceras, IP, `user`, metadatos ni claves.

### 5. Coste de los streams cortados
- Se guarda el coste que estima LiteLLM, con un estado propio según corte el cliente o el proveedor. Un coste desconocido es nulo, nunca 0.

### 6. LiteLLM deja de guardar detalle por petición
- `disable_spend_logs: true` y `disable_end_user_cost_tracking: true`, en local y en CI. El gasto por clave y el corte siguen funcionando.
- Un filtro sustituye el texto de los errores de LiteLLM en los logs por un mensaje fijo con la clase del error.
- Se aplican en T3a, con el smoke buscando el texto sembrado en las dos bases y en los logs.

### 7. Escritura fuera del camino de la petición
- Cola acotada en memoria y un único consumidor. Si se llena, el evento se descarta, se cuenta y se avisa sin contenido.
- Rol de escritura con límite de conexiones y de tiempo por consulta; otro rol de solo lectura para la API y el futuro MCP.

### 8. Caídas
- **Falla solo `llmgate`:** la petición se sirve y se puede perder su registro.
- **Cae PostgreSQL entero:** LiteLLM responde 503 pasados unos segundos, también a claves sin presupuesto. Se acepta: es el precio de no gastar sin poder verificarlo.

### 9. Phoenix local y opcional
- Emisor propio con OpenTelemetry y el mismo evento normalizado. No se usa la integración `arize_phoenix`.
- Perfil aparte en Compose: `docker compose up` no lo arranca y `make smoke` sí.
- Imagen por digest, accesible solo desde `127.0.0.1`, con autenticación, sin telemetría ni recursos externos y con un límite de 768 MiB.

## Alternativas descartadas
- **Leer `LiteLLM_SpendLogs`:** IP, errores en bruto y filas perdidas.
- **Usar el identificador de LiteLLM:** repetirlo ocultaría gasto.
- **Escribir en la base durante la petición:** añade latencia y hace que una caída de `llmgate` afecte al servicio.
- **Relajar `fail_closed_budget_enforcement`:** daría disponibilidad a cambio de gastar sin control.

## Consecuencias
- El detalle por petición existe solo en `llmgate`: un evento perdido no se puede reconstruir, aunque el gasto total por clave sigue en LiteLLM. T4 compara ambos importes.
- Diagnosticar un error del proveedor será más difícil: quedan la clase y la categoría, no el texto.
- El smoke tardará más por el arranque de Phoenix (unos 37 s, en paralelo con el resto).
- Cambiar la versión de LiteLLM obliga a repetir las observaciones de T0.
