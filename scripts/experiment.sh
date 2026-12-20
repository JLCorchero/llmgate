#!/usr/bin/env bash
set -euo pipefail

# Ejecuta el experimento de ahorro dentro del servicio `litellm` o estima en el host sin red.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

ESTIMATE=0
CONFIRM_REAL_SPEND=0
OUT_FILE=""
EXTRA_ARGS=()
EXTRA_MOUNTS=()

map_input_path() {
  local flag="$1"
  local value="$2"
  local target_name="$3"
  local abs_path="$value"
  if [[ "$abs_path" != /* ]]; then
    abs_path="${PWD}/${abs_path}"
  fi
  if [[ -e "$abs_path" ]]; then
    local container_path="/app/inputs/${target_name}"
    EXTRA_MOUNTS+=(-v "${abs_path}:${container_path}:ro")
    EXTRA_ARGS+=("$flag" "$container_path")
  else
    EXTRA_ARGS+=("$flag" "$value")
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --estimate)
      ESTIMATE=1
      shift
      ;;
    --confirm-real-spend)
      CONFIRM_REAL_SPEND=1
      shift
      ;;
    --out)
      if [[ $# -lt 2 ]]; then
        echo "Error: falta la ruta para --out" >&2
        exit 2
      fi
      OUT_FILE="$2"
      shift 2
      ;;
    --policy)
      if [[ $# -lt 2 ]]; then
        echo "Error: falta la ruta para --policy" >&2
        exit 2
      fi
      if [[ "$ESTIMATE" -eq 1 ]]; then
        EXTRA_ARGS+=("$1" "$2")
      else
        map_input_path "$1" "$2" "policy.yaml"
      fi
      shift 2
      ;;
    --cases)
      if [[ $# -lt 2 ]]; then
        echo "Error: falta la ruta para --cases" >&2
        exit 2
      fi
      if [[ "$ESTIMATE" -eq 1 ]]; then
        EXTRA_ARGS+=("$1" "$2")
      else
        map_input_path "$1" "$2" "cases.yaml"
      fi
      shift 2
      ;;
    --prompts-dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: falta la ruta para --prompts-dir" >&2
        exit 2
      fi
      if [[ "$ESTIMATE" -eq 1 ]]; then
        EXTRA_ARGS+=("$1" "$2")
      else
        map_input_path "$1" "$2" "prompts"
      fi
      shift 2
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

if [[ "$ESTIMATE" -eq 1 ]]; then
  exec uv run python "${REPO_ROOT}/scripts/experiment.py" --estimate "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"
fi

if [[ "$CONFIRM_REAL_SPEND" -eq 1 ]]; then
  if [[ -n "$(cd "$REPO_ROOT" && git status --porcelain)" ]]; then
    echo "Error: repositorio con cambios; no se permite gasto real" >&2
    exit 2
  fi
fi

COMMIT_SHA="$(cd "$REPO_ROOT" && git rev-parse HEAD)"

CMD=(
  docker compose run --rm --no-deps -T
  -v "${REPO_ROOT}/scripts/experiment.py:/app/scripts/experiment.py:ro"
  -v "${REPO_ROOT}/policies:/app/policies:ro"
  -v "${REPO_ROOT}/evals:/app/evals:ro"
  -v "${REPO_ROOT}/prompts:/app/prompts:ro"
  "${EXTRA_MOUNTS[@]+"${EXTRA_MOUNTS[@]}"}"
  --entrypoint /app/.venv/bin/python3
  litellm
  /app/scripts/experiment.py
  --commit "$COMMIT_SHA"
  --proxy-url http://litellm:4000
  --proxy-config /app/config.yaml
  --db-host postgres
)
if [[ "$CONFIRM_REAL_SPEND" -eq 1 ]]; then
  CMD+=(--confirm-real-spend)
fi
CMD+=("${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}")

if [[ -n "$OUT_FILE" ]]; then
  OUT_DIR="$(dirname "$OUT_FILE")"
  mkdir -p "$OUT_DIR"
  TMP_FILE="$(mktemp "${OUT_DIR}/.tmp.XXXXXX")"
  cleanup() {
    rm -f "$TMP_FILE"
  }
  trap cleanup EXIT

  rc=0
  "${CMD[@]}" >"$TMP_FILE" || rc=$?
  if [[ -s "$TMP_FILE" ]] && grep -q '[^[:space:]]' "$TMP_FILE"; then
    mv "$TMP_FILE" "$OUT_FILE"
  fi
  exit "$rc"
fi

exec "${CMD[@]}"
