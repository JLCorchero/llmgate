#!/usr/bin/env bash
set -euo pipefail

# Envoltorio para ejecutar import-runs y export-panel en el servicio aislado `tools`.

if [ "$#" -lt 1 ]; then
  echo "invalid_command" >&2
  exit 2
fi

COMMAND="$1"
shift

case "$COMMAND" in
  import-runs)
    exec docker compose --profile tools run --build --quiet-build --rm --no-deps -T tools \
      /app/scripts/import_runs.py "$@"
    ;;
  export-panel)
    OUT_FILE="dist/panel-export.json"
    EXTRA_ARGS=()
    while [ "$#" -gt 0 ]; do
      case "$1" in
        --out)
          if [ "$#" -lt 2 ]; then
            echo "invalid_arguments" >&2
            exit 2
          fi
          OUT_FILE="$2"
          shift 2
          ;;
        --out=*)
          OUT_FILE="${1#--out=}"
          shift
          ;;
        *)
          EXTRA_ARGS+=("$1")
          shift
          ;;
      esac
    done

    OUT_DIR="$(dirname "$OUT_FILE")"
    mkdir -p "$OUT_DIR"
    TMP_FILE="$(mktemp "${OUT_DIR}/.tmp.XXXXXX")"
    cleanup() {
      rm -f "$TMP_FILE"
    }
    trap cleanup EXIT

    if [ "${#EXTRA_ARGS[@]}" -gt 0 ]; then
      docker compose --profile tools run --build --quiet-build --rm --no-deps -T tools \
        /app/scripts/export_panel.py "${EXTRA_ARGS[@]}" >"$TMP_FILE"
    else
      docker compose --profile tools run --build --quiet-build --rm --no-deps -T tools \
        /app/scripts/export_panel.py >"$TMP_FILE"
    fi

    if [ ! -s "$TMP_FILE" ]; then
      echo "empty_export" >&2
      exit 1
    fi

    chmod 644 "$TMP_FILE"
    mv "$TMP_FILE" "$OUT_FILE"
    trap - EXIT
    ;;
  *)
    echo "invalid_command" >&2
    exit 2
    ;;
esac
