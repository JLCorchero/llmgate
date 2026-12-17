#!/usr/bin/env bash
# Comprobaciones de estructura y higiene (sin red, 0 €).
set -euo pipefail
cd "$(dirname "$0")/.."

fail=0
err() { echo "ERROR: $*" >&2; fail=1; }

for f in AGENTS.md MEMORY.md SPEC.md README.md .gitignore .env.example Makefile \
         docs/adr/ADR-001-stack-coste-litellm.md docs/adr/ADR-002-pii-espana-eval-gate.md; do
  [[ -f "$f" ]] || err "falta $f"
done

max_lines() { local n; n=$(wc -l < "$1" | tr -d ' '); (( n <= $2 )) || err "$1 tiene $n líneas (máx. $2)"; }
max_lines SPEC.md 120
max_lines MEMORY.md 150

grep -qxF '.env' .gitignore || err ".gitignore no ignora .env"

# .env.example solo puede declarar nombres de variables, sin valores
if grep -nE '^[A-Z0-9_]+=.+' .env.example; then err ".env.example contiene valores"; fi

# Ningún .env versionado
if git ls-files --error-unmatch .env >/dev/null 2>&1; then err ".env está versionado"; fi

# Patrones de secretos habituales en ficheros versionados o preparados
tracked=()
while IFS= read -r f; do [[ -f "$f" ]] && tracked+=("$f"); done < <(git ls-files -co --exclude-standard)
if (( ${#tracked[@]} > 0 )) && grep -nIE \
     '(sk-[A-Za-z0-9_-]{20,}|sk-or-v1-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,})' \
     "${tracked[@]}"; then
  err "posible secreto en el árbol"
fi

# Streamlit prohibido (invariante 4): solo se comprueban dependencias y código
deps_files=()
while IFS= read -r f; do deps_files+=("$f"); done \
  < <(git ls-files -co --exclude-standard -- 'pyproject.toml' 'uv.lock' 'src/**' 'web/package.json')
if (( ${#deps_files[@]} > 0 )) && grep -il 'streamlit' "${deps_files[@]}"; then
  err "Streamlit está prohibido"
fi

(( fail == 0 )) && echo "OK: esqueleto y higiene"
exit "$fail"
