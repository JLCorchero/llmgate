#!/usr/bin/env bash
set -euo pipefail

# Smoke real determinista con entorno efímero y limpieza garantizada.
START_SECONDS=$SECONDS
PROJECT="llmgate-smoke"
ENV_FILE="$(mktemp)"

cleanup() {
  docker compose -p "$PROJECT" --profile smoke --profile migrate --profile mcp --env-file "$ENV_FILE" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -f "$ENV_FILE"
}
trap cleanup EXIT

rand_hex() {
  python3 -c "import secrets; print(secrets.token_hex(16))"
}

rand_alnum_secret() {
  python3 -c "import secrets, string; alpha=string.ascii_letters; dig=string.digits; pool=alpha+dig; print(secrets.choice(alpha)+secrets.choice(dig)+''.join(secrets.choice(pool) for _ in range(46)))"
}

LITELLM_PORT="${LITELLM_PORT:-14000}"
LITELLM_BLOCK_PORT="${LITELLM_BLOCK_PORT:-14001}"
MOCK_LLM_PORT="${MOCK_LLM_PORT:-18081}"
PHOENIX_PORT="${PHOENIX_PORT:-16006}"
API_PORT="${API_PORT:-18000}"
PANEL_PORT="${PANEL_PORT:-18088}"
LITELLM_MASTER_KEY="sk-smoke-$(rand_hex)"
LITELLM_SALT_KEY="sk-salt-$(rand_hex)"
POSTGRES_USER="llmgate_smoke"
POSTGRES_PASSWORD="$(rand_hex)"
PII_HASH_SALT="$(rand_hex)"
LLMGATE_WRITER_PASSWORD="$(rand_hex)"
LLMGATE_READER_PASSWORD="$(rand_hex)"
PHOENIX_SECRET="$(rand_alnum_secret)"
PHOENIX_ADMIN_SECRET="$(rand_alnum_secret)"
while [ "$PHOENIX_ADMIN_SECRET" = "$PHOENIX_SECRET" ]; do
  PHOENIX_ADMIN_SECRET="$(rand_alnum_secret)"
done
PHOENIX_COLLECTOR_ENDPOINT="http://phoenix:6006"
LITELLM_DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/litellm"
LLMGATE_DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/llmgate"

cat >"$ENV_FILE" <<EOF
LITELLM_PORT=${LITELLM_PORT}
LITELLM_BLOCK_PORT=${LITELLM_BLOCK_PORT}
MOCK_LLM_PORT=${MOCK_LLM_PORT}
PHOENIX_PORT=${PHOENIX_PORT}
API_PORT=${API_PORT}
PANEL_PORT=${PANEL_PORT}
LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
LITELLM_SALT_KEY=${LITELLM_SALT_KEY}
POSTGRES_USER=${POSTGRES_USER}
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
PII_HASH_SALT=${PII_HASH_SALT}
LLMGATE_WRITER_PASSWORD=${LLMGATE_WRITER_PASSWORD}
LLMGATE_READER_PASSWORD=${LLMGATE_READER_PASSWORD}
PHOENIX_SECRET=${PHOENIX_SECRET}
PHOENIX_ADMIN_SECRET=${PHOENIX_ADMIN_SECRET}
PHOENIX_COLLECTOR_ENDPOINT=${PHOENIX_COLLECTOR_ENDPOINT}
LITELLM_DATABASE_URL=${LITELLM_DATABASE_URL}
LLMGATE_DATABASE_URL=${LLMGATE_DATABASE_URL}
EOF

# `run` no reconstruye: sin esto, `migrate` compararía la base con el código de una imagen vieja.
docker compose -p "$PROJECT" --profile migrate --env-file "$ENV_FILE" build --quiet migrate
docker compose -p "$PROJECT" --profile smoke --env-file "$ENV_FILE" up -d --build --wait

# Migraciones y verificación de esquema, restricciones, roles y límites de conexión.
docker compose -p "$PROJECT" --profile migrate --env-file "$ENV_FILE" run --rm migrate

LLMGATE_WRITER_PASSWORD="$LLMGATE_WRITER_PASSWORD" \
LLMGATE_READER_PASSWORD="$LLMGATE_READER_PASSWORD" \
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
docker compose -p "$PROJECT" --profile migrate --env-file "$ENV_FILE" run --rm \
  -e LLMGATE_WRITER_PASSWORD \
  -e LLMGATE_READER_PASSWORD \
  -e LITELLM_MASTER_KEY \
  -v "$(pwd)/scripts/smoke_db.py:/app/scripts/smoke_db.py:ro" \
  --entrypoint /app/.venv/bin/python3 \
  migrate /app/scripts/smoke_db.py

LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke.py \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --litellm-block-url "http://127.0.0.1:${LITELLM_BLOCK_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}"

# Verificación de filas FinOps y de su enlace con pii_events.
docker compose -p "$PROJECT" --profile migrate --env-file "$ENV_FILE" run --rm \
  -v "$(pwd)/scripts/smoke_events.py:/app/scripts/smoke_events.py:ro" \
  --entrypoint /app/.venv/bin/python3 \
  migrate /app/scripts/smoke_events.py

# Presupuesto por proyecto (T4) con claves campaignpilot--test_session y finrag--test_session.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke_budget.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}"

# Fallback completo (T5) con clave dedicada llmgate--test_session.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke_fallback.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --litellm-block-url "http://127.0.0.1:${LITELLM_BLOCK_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}"

# Experimento de ahorro (T8b) con clave efímera llmgate--experiment y 503_once.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke_experiment.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}"

# Sesión real de prueba (T8d) con claves efímeras *--test_session y modelos simulados.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke_session.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}"

# Trazas en Phoenix local (T6): CA3 con Phoenix activo y CA4 tras pararlo.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
LITELLM_SALT_KEY="$LITELLM_SALT_KEY" \
POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
PII_HASH_SALT="$PII_HASH_SALT" \
LLMGATE_WRITER_PASSWORD="$LLMGATE_WRITER_PASSWORD" \
LLMGATE_READER_PASSWORD="$LLMGATE_READER_PASSWORD" \
PHOENIX_ADMIN_SECRET="$PHOENIX_ADMIN_SECRET" \
PHOENIX_SECRET="$PHOENIX_SECRET" \
uv run python scripts/smoke_phoenix.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --phoenix-url "http://127.0.0.1:${PHOENIX_PORT}" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}"

# Caídas y recuperación de la base (T3b) con clave dedicada llmgate--smoke.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke_outage.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}"

# Cierre ordenado: lanza una petición y para los proxies al instante; la fila debe persistirse.
# Con ellos parados se buscan PII, IP y cabeceras en todas las tablas de las dos bases.
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
uv run python scripts/smoke.py \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --litellm-block-url "http://127.0.0.1:${LITELLM_BLOCK_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}" \
  --shutdown-only

docker compose -p "$PROJECT" --profile smoke --env-file "$ENV_FILE" stop litellm litellm-block

docker compose -p "$PROJECT" --profile migrate --env-file "$ENV_FILE" run --rm \
  -v "$(pwd)/scripts/smoke_events.py:/app/scripts/smoke_events.py:ro" \
  --entrypoint /app/.venv/bin/python3 \
  migrate /app/scripts/smoke_events.py --check-shutdown

# Export estático del panel e importación transaccional de ejecuciones (T9).
uv run python scripts/smoke_export.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE"

# API de solo lectura sobre PostgreSQL con rol llmgate_reader (T10).
PYTHONPATH=. \
LLMGATE_READER_PASSWORD="$LLMGATE_READER_PASSWORD" \
LLMGATE_WRITER_PASSWORD="$LLMGATE_WRITER_PASSWORD" \
POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
uv run python scripts/smoke_api.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --api-url "http://127.0.0.1:${API_PORT}"

# Servidor MCP de solo lectura por stdio (Fase 4 · T3).
docker compose -p "$PROJECT" --profile mcp --env-file "$ENV_FILE" build --quiet mcp
PYTHONPATH=. \
LLMGATE_READER_PASSWORD="$LLMGATE_READER_PASSWORD" \
LLMGATE_WRITER_PASSWORD="$LLMGATE_WRITER_PASSWORD" \
POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
uv run python scripts/smoke_mcp.py \
  --project "$PROJECT" \
  --env-file "$ENV_FILE" \
  --api-url "http://127.0.0.1:${API_PORT}"

# Panel mínimo detrás de nginx unprivileged (T11).
LITELLM_MASTER_KEY="$LITELLM_MASTER_KEY" \
LITELLM_SALT_KEY="$LITELLM_SALT_KEY" \
POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
PII_HASH_SALT="$PII_HASH_SALT" \
LLMGATE_WRITER_PASSWORD="$LLMGATE_WRITER_PASSWORD" \
LLMGATE_READER_PASSWORD="$LLMGATE_READER_PASSWORD" \
PHOENIX_SECRET="$PHOENIX_SECRET" \
PHOENIX_ADMIN_SECRET="$PHOENIX_ADMIN_SECRET" \
uv run python scripts/smoke_panel.py \
  --panel-url "http://127.0.0.1:${PANEL_PORT}" \
  --api-url "http://127.0.0.1:${API_PORT}" \
  --project "$PROJECT" \
  --env-file "$ENV_FILE"

# 11. Verificación de logs: cero PII original y presencia de eventos JSON mask y block.
LOGS_ALL="$(docker compose -p "$PROJECT" --profile smoke --env-file "$ENV_FILE" logs --no-color litellm litellm-block mock-llm postgres api)"
if echo "$LOGS_ALL" | grep -qE "12345678Z|ES9121000418450200051332"; then
  echo "SMOKE FAIL: Paso 11: PII original encontrada en logs" >&2
  exit 1
fi

LOGS_LITELLM="$(docker compose -p "$PROJECT" --profile smoke --env-file "$ENV_FILE" logs --no-color litellm)"
if ! echo "$LOGS_LITELLM" | grep -q '"ES_DNI"'; then
  echo "SMOKE FAIL: Paso 11: no se encontró evento JSON de auditoría en logs de litellm" >&2
  exit 1
fi

LOGS_BLOCK="$(docker compose -p "$PROJECT" --profile smoke --env-file "$ENV_FILE" logs --no-color litellm-block)"
if ! echo "$LOGS_BLOCK" | grep -q '"action": "block"'; then
  echo "SMOKE FAIL: Paso 11: no se encontró evento JSON con action=block en logs de litellm-block" >&2
  exit 1
fi

echo "SMOKE OK ($((SECONDS - START_SECONDS))s)"
