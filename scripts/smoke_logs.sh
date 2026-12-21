#!/usr/bin/env bash
# Paso 11 del smoke: cero PII original en los logs y eventos de auditoría presentes.
# Busca sobre ficheros, nunca con `echo | grep -q`: con `pipefail`, un log grande hace que
# `grep -q` cierre el pipe, `echo` reciba SIGPIPE y la comprobación falle en abierto.
# Uso: smoke_logs.sh <todos.log> <litellm.log> <litellm-block.log>
set -euo pipefail

fail() {
  echo "SMOKE FAIL: Paso 11: $1" >&2
  exit 1
}

[[ $# -eq 3 ]] || fail "se esperaban 3 ficheros de logs"
for file in "$@"; do
  [[ -s "$file" ]] || fail "falta un fichero de logs o está vacío"
done

# Devuelve 0 si hay coincidencia, 1 si no; cualquier error de lectura es un fallo, no un «no».
found() {
  local rc=0
  grep -qE -- "$1" "$2" || rc=$?
  [[ $rc -le 1 ]] || fail "no se pudo leer un fichero de logs"
  return "$rc"
}

# Datos sintéticos sembrados por el smoke: DNI y IBAN del guardrail y DNI de la sesión.
if found '12345678Z|ES9121000418450200051332|71460352L' "$1"; then
  fail "PII original encontrada en logs"
fi
found '"ES_DNI"' "$2" || fail "no se encontró evento JSON de auditoría en logs de litellm"
found '"action": "block"' "$3" || fail "no se encontró evento JSON con action=block en logs de litellm-block"

echo "SMOKE LOGS OK"
