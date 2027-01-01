# Conectar FinRAG y CampaignPilot a LLMGate (y volver atrás)

LLMGate es **opcional**: FinRAG y CampaignPilot funcionan igual sin él, y sus demos públicas no dependen de LLMGate. El proxy solo escucha en `127.0.0.1`, así que esta conexión es **local**. No hay proxy público.

## Qué se gana
- **Datos personales:** se enmascaran o bloquean antes de salir hacia el proveedor (guardrail con `default_on: true`).
- **Presupuesto:** cada proyecto tiene una clave con tope propio, y el proxy rechaza la petición antes de superarlo.
- **Panel:** el coste, los presupuestos y la PII de cada proyecto aparecen ahí.

## Conectar (en local)
Ejecuta los pasos en orden, desde la raíz del repositorio.

1. **Prepara el `.env` antes del primer arranque.** PostgreSQL crea sus usuarios con estas contraseñas solo la primera vez, cuando su volumen está vacío.
   ```bash
   [ -e .env ] || install -m 600 .env.example .env
   ```
   Así solo tu usuario puede leerlo y no se pisa uno que ya exista. Rellena estas variables. Para cada secreto, usa un valor distinto de `openssl rand -hex 16`:

   | Variable | Valor |
   |---|---|
   | `LITELLM_MASTER_KEY` | `sk-` seguido de un secreto |
   | `LITELLM_SALT_KEY`, `PII_HASH_SALT` | Un secreto cada una. No las cambies después |
   | `POSTGRES_USER` | Un nombre, por ejemplo `llmgate_admin` |
   | `POSTGRES_PASSWORD`, `LLMGATE_WRITER_PASSWORD`, `LLMGATE_READER_PASSWORD` | Un secreto cada una |
   | `LITELLM_DATABASE_URL` | `postgresql://<POSTGRES_USER>:<POSTGRES_PASSWORD>@postgres:5432/litellm` |
   | `LLMGATE_DATABASE_URL` | `postgresql://<POSTGRES_USER>:<POSTGRES_PASSWORD>@postgres:5432/llmgate` |

2. **Aplica las migraciones:** `make migrate`. Construye la imagen, arranca PostgreSQL y crea las tablas de LLMGate. Sin ellas no se pueden emitir claves ni registrar el gasto. Repítelo cada vez que actualices el repositorio.
3. **Arranca LLMGate:** `docker compose up -d --build --wait`. El proxy queda en `http://127.0.0.1:4000` y el panel en `http://127.0.0.1:8088`.
4. **Configura modelos reales.** La configuración normal solo trae modelos simulados (`mock-*`). Para usar modelos de pago, y solo con el gasto confirmado por el usuario, hace falta un proveedor de prepago con tope y su clave en `.env` (`OPENROUTER_API_KEY`). Con eso, arranca el proxy con la configuración de modelos reales:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.experiment.yml up -d --wait litellm
   ```
5. **Crea la clave del proyecto**, con su tope y con el proxy en marcha:
   ```bash
   make project-key PROJECT=finrag BUDGET=1.00 PERIOD=30d MODELS="ministral-14b-2512"
   ```
   - `MODELS` solo admite modelos de la configuración con la que está arrancado el proxy en ese momento: los reales, tras el paso 4; si no, los simulados, como `mock-chat`.
   - `PROJECT` es uno de `finrag`, `campaignpilot` o `llmgate`.
   - `PERIOD` es uno de `total`, `1d`, `7d` o `30d`.
   - La clave se guarda en `.keys/finrag.key`, que está ignorado por Git. No la copies en otro repositorio ni en notas.
6. **En el proyecto cliente**, apunta su cliente compatible con OpenAI al proxy. Hoy FinRAG y CampaignPilot tienen fija en el código la dirección del proveedor, así que antes hay que hacerla configurable. Los nombres de abajo son un ejemplo:
   ```bash
   LLM_BASE_URL=http://127.0.0.1:4000/v1
   LLM_API_KEY=<contenido de .keys/finrag.key>
   LLM_MODEL=ministral-14b-2512
   ```
   Si el proyecto usa otros nombres para estas variables, usa los suyos. Basta con la URL base, la clave y un nombre de modelo que exista en el proxy.
7. **Comprueba** que una petición responde y que aparece en el panel, en `http://127.0.0.1:8088`.
8. **Cuando dejes de usar modelos reales**, vuelve a la configuración normal: `docker compose up -d --wait --force-recreate litellm`.

## Volver atrás
1. En el proyecto cliente, **quita la dirección del proxy** (`LLM_BASE_URL` en el ejemplo) y vuelve a su clave y modelo de siempre. A partir de ahí llama directamente al proveedor, como antes.
2. **Borra la clave virtual** en LiteLLM (`/key/delete` con la clave maestra) y su fichero en `.keys/`. Si el proxy está apagado, la clave no sirve de nada fuera de esta máquina.
3. Si no lo vas a usar más, ejecuta `docker compose down`. La base conserva el historial. Para borrarlo, además, `docker compose down -v` (irreversible).

## Qué ocurre si LLMGate falla
- **Proxy caído:** el proyecto cliente recibe un error de conexión. Vuelve atrás como se indica arriba; no hay reintentos automáticos hacia el proveedor (`num_retries: 0`).
- **Base caída:** el proxy rechaza con 503 en lugar de gastar sin control (ver `docs/guia-caidas-base.md`).
- **Presupuesto agotado:** el proxy rechaza la petición sin llamar al proveedor. Para seguir, sube el tope de la clave con conocimiento del gasto, o vuelve atrás.
