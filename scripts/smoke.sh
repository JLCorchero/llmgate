#!/usr/bin/env bash
set -euo pipefail

# Smoke real determinista con entorno efímero y limpieza garantizada.
PROJECT="llmgate-smoke"
ENV_FILE="$(mktemp)"

cleanup() {
  docker compose -p "$PROJECT" --env-file "$ENV_FILE" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -f "$ENV_FILE"
}
trap cleanup EXIT

rand_hex() {
  python3 -c "import secrets; print(secrets.token_hex(16))"
}

LITELLM_PORT="${LITELLM_PORT:-14000}"
MOCK_LLM_PORT="${MOCK_LLM_PORT:-18080}"
LITELLM_MASTER_KEY="sk-smoke-$(rand_hex)"
LITELLM_SALT_KEY="sk-salt-$(rand_hex)"
POSTGRES_USER="llmgate_smoke"
POSTGRES_PASSWORD="$(rand_hex)"
PII_HASH_SALT="$(rand_hex)"
LITELLM_DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/litellm"

cat >"$ENV_FILE" <<EOF
LITELLM_PORT=${LITELLM_PORT}
MOCK_LLM_PORT=${MOCK_LLM_PORT}
LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
LITELLM_SALT_KEY=${LITELLM_SALT_KEY}
POSTGRES_USER=${POSTGRES_USER}
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
PII_HASH_SALT=${PII_HASH_SALT}
LITELLM_DATABASE_URL=${LITELLM_DATABASE_URL}
EOF

docker compose -p "$PROJECT" --env-file "$ENV_FILE" up -d --build --wait

uv run python scripts/smoke.py \
  --litellm-url "http://127.0.0.1:${LITELLM_PORT}" \
  --mock-url "http://127.0.0.1:${MOCK_LLM_PORT}" \
  --master-key "${LITELLM_MASTER_KEY}"

# 5. Verificación de logs: cero DNI original y presencia de evento JSON de auditoría.
LOGS_ALL="$(docker compose -p "$PROJECT" --env-file "$ENV_FILE" logs --no-color litellm mock-llm)"
if echo "$LOGS_ALL" | grep -q "12345678Z"; then
  echo "SMOKE FAIL: Paso 5: DNI original encontrado en logs" >&2
  exit 1
fi

LOGS_LITELLM="$(docker compose -p "$PROJECT" --env-file "$ENV_FILE" logs --no-color litellm)"
if ! echo "$LOGS_LITELLM" | grep -q '"ES_DNI"'; then
  echo "SMOKE FAIL: Paso 5: no se encontró evento JSON de auditoría en logs de litellm" >&2
  exit 1
fi

echo "SMOKE OK"
