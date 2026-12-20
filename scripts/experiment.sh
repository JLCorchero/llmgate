#!/usr/bin/env bash
set -euo pipefail

# Ejecuta el experimento de ahorro dentro del servicio `litellm` o estima en el host sin red.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=scripts/lib_runner.sh
source "${SCRIPT_DIR}/lib_runner.sh"

parse_runner_args 1 "policy.yaml" "$@"

if [[ "$ESTIMATE" -eq 1 ]]; then
  exec uv run python "${REPO_ROOT}/scripts/experiment.py" --estimate "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}"
fi

run_in_litellm_container "$REPO_ROOT" "experiment.py"
