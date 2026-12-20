#!/usr/bin/env bash
set -euo pipefail

# Ejecuta la sesión real de prueba dentro del servicio `litellm`.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
# shellcheck source=scripts/lib_runner.sh
source "${SCRIPT_DIR}/lib_runner.sh"

parse_runner_args 0 "session_policy.yaml" "$@"
run_in_litellm_container "$REPO_ROOT" "session.py"
