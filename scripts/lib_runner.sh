#!/usr/bin/env bash
# Funciones compartidas por `scripts/experiment.sh` y `scripts/session.sh`.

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

parse_runner_args() {
  local allow_estimate="$1"
  local policy_target="$2"
  shift 2

  ESTIMATE=0
  CONFIRM_REAL_SPEND=0
  OUT_FILE=""
  EXTRA_ARGS=()
  EXTRA_MOUNTS=()

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --estimate)
        if [[ "$allow_estimate" -eq 1 ]]; then
          ESTIMATE=1
          shift
        else
          EXTRA_ARGS+=("$1")
          shift
        fi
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
          map_input_path "$1" "$2" "$policy_target"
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
}

run_in_litellm_container() {
  local repo_root="$1"
  local script_name="$2"

  if [[ "$CONFIRM_REAL_SPEND" -eq 1 ]]; then
    if [[ -n "$(cd "$repo_root" && git status --porcelain)" ]]; then
      echo "Error: repositorio con cambios; no se permite gasto real" >&2
      exit 2
    fi
  fi

  local commit_sha
  commit_sha="$(cd "$repo_root" && git rev-parse HEAD)"

  local cmd=(
    docker compose run --rm --no-deps -T
    -v "${repo_root}/scripts/${script_name}:/app/scripts/${script_name}:ro"
    -v "${repo_root}/policies:/app/policies:ro"
    -v "${repo_root}/evals:/app/evals:ro"
    -v "${repo_root}/prompts:/app/prompts:ro"
    "${EXTRA_MOUNTS[@]+"${EXTRA_MOUNTS[@]}"}"
    --entrypoint /app/.venv/bin/python3
    litellm
    "/app/scripts/${script_name}"
    --commit "$commit_sha"
    --proxy-url http://litellm:4000
    --proxy-config /app/config.yaml
    --db-host postgres
  )
  if [[ "$CONFIRM_REAL_SPEND" -eq 1 ]]; then
    cmd+=(--confirm-real-spend)
  fi
  cmd+=("${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}")

  if [[ -n "$OUT_FILE" ]]; then
    local out_dir rc
    out_dir="$(dirname "$OUT_FILE")"
    mkdir -p "$out_dir"
    # Global a propósito: el `trap` la necesita también si se interrumpe la función.
    TMP_FILE="$(mktemp "${out_dir}/.tmp.XXXXXX")"
    trap 'rm -f "$TMP_FILE"' EXIT

    rc=0
    "${cmd[@]}" >"$TMP_FILE" || rc=$?
    if [[ -s "$TMP_FILE" ]] && grep -q '[^[:space:]]' "$TMP_FILE"; then
      mv "$TMP_FILE" "$OUT_FILE"
    fi
    exit "$rc"
  fi

  exec "${cmd[@]}"
}
