#!/usr/bin/env bash
# Genera los tipos TypeScript del contrato y los compara con los versionados. Sin red.
# Con --write los actualiza (lo usa `make contract`).
set -euo pipefail
cd "$(dirname "$0")/.."

GENERATOR="web/node_modules/.bin/json2ts"
TARGET="web/src/contract.ts"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

"$GENERATOR" --input contracts/panel-export.schema.json --additionalProperties false \
  --output "$TMP_DIR/contract.ts"

if [ "${1:-}" = "--write" ]; then
  cp "$TMP_DIR/contract.ts" "$TARGET"
elif ! diff -u "$TARGET" "$TMP_DIR/contract.ts"; then
  echo "Los tipos del panel no coinciden con el contrato: revisa el cambio y usa 'make contract'" >&2
  exit 1
fi
