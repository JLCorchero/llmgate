#!/usr/bin/env bash
set -euo pipefail

# Emite una clave virtual de proyecto sin exponer secretos. Se ejecuta dentro del proxy que está en
# marcha, para validar los modelos contra su configuración; el script entra por la entrada estándar.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PROJECT="${PROJECT:-}"
PROVENANCE="${PROVENANCE:-}"
BUDGET="${BUDGET:-}"
PERIOD="${PERIOD:-}"
MODELS="${MODELS:-}"
KEYS_DIR="${KEYS_DIR:-.keys}"

for var_name in PROJECT BUDGET PERIOD MODELS; do
  if [[ -z "${!var_name}" ]]; then
    echo "Error: falta la variable obligatoria ${var_name}" >&2
    exit 1
  fi
done

if [[ -n "$PROVENANCE" ]]; then
  ALIAS="${PROJECT}--${PROVENANCE}"
else
  ALIAS="${PROJECT}"
fi

KEY_FILE="${KEYS_DIR}/${ALIAS}.key"
if [[ -e "$KEY_FILE" ]]; then
  echo "Error: el fichero de clave ya existe: ${KEY_FILE}" >&2
  exit 1
fi

read -r -a MODEL_ARGS <<< "$MODELS"
if [[ "${#MODEL_ARGS[@]}" -eq 0 ]]; then
  echo "Error: falta la variable obligatoria MODELS" >&2
  exit 1
fi

CMD=(
  docker compose exec -T litellm
  /app/.venv/bin/python3 -
  --project "$PROJECT"
)
if [[ -n "$PROVENANCE" ]]; then
  CMD+=(--provenance "$PROVENANCE")
fi
CMD+=(
  --max-budget "$BUDGET"
  --period "$PERIOD"
  --models "${MODEL_ARGS[@]}"
  --proxy-url http://litellm:4000
  --proxy-config /app/config.yaml
  --db-host postgres
)

umask 077
mkdir -p "$KEYS_DIR"
TMP_FILE="$(mktemp "${KEYS_DIR}/.tmp.XXXXXX")"
cleanup() {
  rm -f "$TMP_FILE"
}
trap cleanup EXIT

rc=0
"${CMD[@]}" <"${REPO_ROOT}/scripts/project_key.py" >"$TMP_FILE" || rc=$?
if [[ "$rc" -ne 0 ]]; then
  exit "$rc"
fi

if [[ ! -s "$TMP_FILE" ]] || ! grep -q '[^[:space:]]' "$TMP_FILE"; then
  echo "Error: el proxy no devolvió ninguna clave" >&2
  exit 1
fi

chmod 600 "$TMP_FILE"
mv "$TMP_FILE" "$KEY_FILE"
