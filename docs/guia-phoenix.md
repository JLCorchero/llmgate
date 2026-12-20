# Guía operativa: trazas en Phoenix local

Phoenix es opcional, solo escucha en `127.0.0.1:6006` y no forma parte del arranque por defecto (`docker compose up`). Toda la telemetría es local.

> **Aviso:** el proxy usa `PHOENIX_ADMIN_SECRET` (secreto de administración) para autenticarse contra el colector OTLP local. No expongas Phoenix fuera de `127.0.0.1` ni reutilices estos secretos en otros entornos.

## 1. Activación

1. Añade estas variables a `.env` (sin subir valores a Git):
   - `PHOENIX_COLLECTOR_ENDPOINT` (en Compose: `http://phoenix:6006`)
   - `PHOENIX_SECRET`
   - `PHOENIX_ADMIN_SECRET`
2. Genera dos secretos distintos de al menos 32 caracteres (letras y números):
   ```sh
   python3 -c "import secrets; print(secrets.token_hex(24))"
   ```
3. Arranca Phoenix y reconstruye/recrea el proxy para que incluya el emisor y cargue las variables:
   ```sh
   docker compose --profile phoenix up -d --wait
   docker compose up -d --build --wait litellm
   ```
4. Abre `http://127.0.0.1:6006`. En Phoenix 23.2.0 el usuario inicial es `admin@localhost` (`admin`) con contraseña `admin`; cámbiala en el primer inicio de sesión.

## 2. Qué se envía y qué no

- **Se envía:** un span raíz `llm_request` por fila de `llm_events` con `openinference.span.kind`, `llm.model_name`, `llmgate.model_requested`, tokens (`prompt`, `completion`, `total`), `llm.cost.total`, `llmgate.latency_ms`, `llmgate.status` y `llmgate.fallback_used`. Los valores nulos se omiten.
- **No se envía:** mensajes, prompts, respuestas, PII, `user`, metadatos del cliente, errores del proveedor, IP, cabeceras ni eventos `pii_events`. La integración nativa de LiteLLM con Phoenix/OTel está prohibida.

## 3. Cómo cruzar una traza con `llm_events`

El `trace_id` del span es el entero del UUID `request_id` de `llm_events`. En la API y la UI de Phoenix aparece en hexadecimal de 32 caracteres en minúsculas, equivalente a `replace(request_id::text, '-', '')` en PostgreSQL.

## 4. Si Phoenix está apagado

LiteLLM no depende de Phoenix: las peticiones siguen devolviendo `200` sin bloquearse. El emisor usa cola acotada (1 000 spans), tiempo límite de 2 s y silencia los logs internos de OpenTelemetry. Los spans perdidos solo emiten `llmgate_traces_lost total=<N>` (como máximo cada 60 s y al cerrar).

## 5. Apagado y borrado de datos

- Solo detener: `docker compose --profile phoenix stop phoenix`
- Eliminar solo Phoenix y sus datos: `docker compose --profile phoenix rm -sf phoenix` y después `docker volume rm llmgate_phoenix_data`. No uses `down -v`, porque borraría también `postgres_data`.
