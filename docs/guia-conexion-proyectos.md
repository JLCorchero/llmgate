# Conectar FinRAG y CampaignPilot a LLMGate (y volver atrás)

LLMGate es **opcional**: FinRAG y CampaignPilot funcionan igual sin él, y sus demos públicas no dependen de LLMGate. El proxy solo escucha en `127.0.0.1`, así que esta conexión es **local**. No hay proxy público.

## Qué se gana
- **Datos personales:** se enmascaran o bloquean antes de salir hacia el proveedor (guardrail con `default_on: true`).
- **Presupuesto:** cada proyecto tiene una clave con tope propio, y el proxy rechaza la petición antes de superarlo.
- **Panel:** el coste, los presupuestos y la PII de cada proyecto aparecen ahí.

## Conectar (en local)
1. **Arranca LLMGate:** `docker compose up -d --wait`. El proxy queda en `http://127.0.0.1:4000` y el panel en `http://127.0.0.1:8088`.
2. **Configura modelos reales.** La configuración normal solo trae modelos simulados (`mock-*`). Para usar modelos de pago, y solo con el gasto confirmado por el usuario, hace falta un proveedor de prepago con tope y su clave en `.env` (`OPENROUTER_API_KEY`). Con eso, arranca el proxy con la configuración de modelos reales:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.experiment.yml up -d --wait litellm
   ```
   Al terminar, vuelve a la configuración normal con `docker compose up -d --wait --force-recreate litellm`.
3. **Crea la clave del proyecto**, con su tope:
   ```bash
   make project-key PROJECT=finrag BUDGET=1.00 PERIOD=30d MODELS="ministral-14b-2512"
   ```
   - `PROJECT` es uno de `finrag`, `campaignpilot` o `llmgate`.
   - `PERIOD` es uno de `total`, `1d`, `7d` o `30d`.
   - La clave se guarda en `.keys/finrag.key`, que está ignorado por Git. No la copies en otro repositorio ni en notas.
4. **En el proyecto cliente**, apunta su cliente compatible con OpenAI al proxy. Hoy FinRAG y CampaignPilot tienen fija en el código la dirección del proveedor, así que antes hay que hacerla configurable. Los nombres de abajo son un ejemplo:
   ```bash
   LLM_BASE_URL=http://127.0.0.1:4000/v1
   LLM_API_KEY=<contenido de .keys/finrag.key>
   LLM_MODEL=ministral-14b-2512
   ```
   Si el proyecto usa otros nombres para estas variables, usa los suyos. Basta con la URL base, la clave y un nombre de modelo que exista en el proxy.
5. **Comprueba** que una petición responde y que aparece en el panel, en `http://127.0.0.1:8088`.

## Volver atrás
1. En el proyecto cliente, **quita la dirección del proxy** (`LLM_BASE_URL` en el ejemplo) y vuelve a su clave y modelo de siempre. A partir de ahí llama directamente al proveedor, como antes.
2. **Borra la clave virtual** en LiteLLM (`/key/delete` con la clave maestra) y su fichero en `.keys/`. Si el proxy está apagado, la clave no sirve de nada fuera de esta máquina.
3. Si no lo vas a usar más, ejecuta `docker compose down`. La base conserva el historial. Para borrarlo, además, `docker compose down -v` (irreversible).

## Qué ocurre si LLMGate falla
- **Proxy caído:** el proyecto cliente recibe un error de conexión. Vuelve atrás como se indica arriba; no hay reintentos automáticos hacia el proveedor (`num_retries: 0`).
- **Base caída:** el proxy rechaza con 503 en lugar de gastar sin control (ver `docs/guia-caidas-base.md`).
- **Presupuesto agotado:** el proxy rechaza la petición sin llamar al proveedor. Para seguir, sube el tope de la clave con conocimiento del gasto, o vuelve atrás.
