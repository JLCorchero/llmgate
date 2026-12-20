#!/usr/bin/env bash
set -euo pipefail

# Inicializa los roles de mínimo privilegio de la base `llmgate` (Fase 3 · T1).
# Comprueba las contraseñas ANTES de invocar psql y nunca las interpola ni las imprime.

writer_pw="${LLMGATE_WRITER_PASSWORD:-}"
reader_pw="${LLMGATE_READER_PASSWORD:-}"

create_roles=0
if [[ -z "$writer_pw" && -z "$reader_pw" ]]; then
  echo "AVISO: LLMGATE_WRITER_PASSWORD y LLMGATE_READER_PASSWORD no están definidas; se omite la creación de roles de llmgate." >&2
elif [[ -z "$writer_pw" ]]; then
  echo "ERROR: falta LLMGATE_WRITER_PASSWORD (LLMGATE_READER_PASSWORD sí está definida)." >&2
  exit 1
elif [[ -z "$reader_pw" ]]; then
  echo "ERROR: falta LLMGATE_READER_PASSWORD (LLMGATE_WRITER_PASSWORD sí está definida)." >&2
  exit 1
else
  create_roles=1
fi

# Siempre revocar CONNECT sobre litellm a PUBLIC.
psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" <<'SQL'
REVOKE CONNECT ON DATABASE litellm FROM PUBLIC;
SQL

if [[ "$create_roles" -eq 1 ]]; then
  psql -v ON_ERROR_STOP=1 \
    --username "${POSTGRES_USER}" \
    --dbname "${POSTGRES_DB}" \
    -v writer_pw="${writer_pw}" \
    -v reader_pw="${reader_pw}" <<'SQL'
CREATE ROLE llmgate_writer LOGIN CONNECTION LIMIT 5 PASSWORD :'writer_pw';
CREATE ROLE llmgate_reader LOGIN CONNECTION LIMIT 5 PASSWORD :'reader_pw';
ALTER ROLE llmgate_writer SET statement_timeout = '2s';
ALTER ROLE llmgate_reader SET statement_timeout = '5s';
SQL

  psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname llmgate <<'SQL'
REVOKE ALL ON DATABASE llmgate FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE llmgate TO llmgate_writer, llmgate_reader;
GRANT USAGE ON SCHEMA public TO llmgate_writer, llmgate_reader;
SQL
fi
