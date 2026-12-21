# Guía del servidor MCP de LLMGate

Servidor **de solo lectura** sobre el transporte `stdio` (sin HTTP, sin SSE y sin puertos publicados). Expone resúmenes ya agregados para que un asistente local consulte el estado de LLMGate sin escribir en la base de datos ni exponer secretos ni datos personales.

## Qué no es
- No ofrece transporte HTTP ni despliegue remoto.
- No permite crear claves, cambiar presupuestos, lanzar evaluaciones ni ejecutar consultas libres o SQL.
- No devuelve texto libre, direcciones IP, contraseñas, hashes ni valores de datos personales.

## Tools disponibles
Todas tienen anotaciones `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true` y `openWorldHint=false`, y rechazan cualquier argumento extra (`additionalProperties: false`):

| Tool | Parámetros | Devuelve |
|---|---|---|
| `spend_and_budgets` | `project?` ∈ `finrag`, `campaignpilot`, `llmgate`, `unassigned` | Totales de coste conocido y desconocido separados por origen (`real` / `simulated`) y estado de presupuestos. Sin filtro incluye `unassigned`. |
| `recent_eval_runs` | `kind?` ∈ `eval_gate`, `experiment`; `limit` `1–20` (por defecto `5`) | Últimas ejecuciones de evaluación: veredicto, casos, modelos, commit y coste. |
| `failed_eval_runs` | `kind?` ∈ `eval_gate`, `experiment`; `limit` `1–20` (por defecto `5`) | Solo ejecuciones con veredicto `FAIL` del backend (`INCONCLUSIVE` no es una regresión), indicando su `kind`. |
| `pii_summary` | `project?` ∈ `finrag`, `campaignpilot`, `llmgate`, `unassigned` | Eventos y entidades detectadas por origen y acción (`mask`, `block`, `reject`). |

## Cómo registrarlo en un cliente MCP local

Los clientes MCP no suelen lanzar el comando desde la carpeta del repo. Indícala siempre: `--project-directory /ruta/al/repo` en Docker (usa el `.env` local y necesita la base `postgres` del proyecto en marcha) o `--directory /ruta/al/repo` en `uv run`.

### (a) Con Docker (lee PostgreSQL con el rol `llmgate_reader`)
Comando: `docker compose --profile mcp run --rm -i -T --no-deps mcp`

Ejemplo de entrada genérica `mcpServers`:
```json
{
  "mcpServers": {
    "llmgate": {
      "command": "docker",
      "args": ["compose", "--project-directory", "/ruta/al/repo", "--profile", "mcp",
               "run", "--rm", "-i", "-T", "--no-deps", "mcp"]
    }
  }
}
```
El servicio usa la imagen de `llmgate`, no publica puertos, no arranca como root y solo recibe `LLMGATE_READER_PASSWORD`.

### (b) Sin Docker (lee un export JSON ya generado)
Comando: `uv run python -m llmgate.mcp --export RUTA`

```json
{
  "mcpServers": {
    "llmgate-export": {
      "command": "uv",
      "args": ["run", "--directory", "/ruta/al/repo", "python", "-m", "llmgate.mcp",
               "--export", "/ruta/al/panel-export.json"]
    }
  }
}
```

## Límites conocidos
- **Ventanas móviles con `--export`:** los presupuestos de `1d`, `7d` y `30d` reflejan la fecha en la que se generó el export, no el instante actual.
- **Tamaño máximo de export:** `5 MiB`. Si supera el límite o no valida contra el esquema, se rechaza sin reflejar la ruta.
- **Errores cerrados:** cualquier fallo se traduce a `invalid_parameter`, `unavailable` o `internal`, sin el texto original ni la traza.
- **`run_number` de experimentos:** se deriva del segundo UTC; dos experimentos ejecutados en el mismo segundo colisionarían.

## Qué contiene el log
`stdout` lleva únicamente JSON-RPC. Los loggers del SDK están silenciados. En `stderr` solo se emite una línea por llamada con el formato:

`tool=<nombre> result=<categoría> ms=<duración>`

Nunca se registran argumentos, resultados, rutas, IP ni credenciales.

## Cómo quitarlo
Borra la entrada del servidor en la configuración de tu cliente MCP. No hay servicios en segundo plano ni componentes que desinstalar.
