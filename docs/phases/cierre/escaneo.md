# Cierre público · C0 · Escaneo de secretos y datos personales

- **Fecha:** 2026-12-21. **Rama:** `cierre-publico` (sobre `48b0bfd`). **Coste:** 0 €.
- **Resultado:** **sin secretos ni datos personales reales.** Un único hallazgo de `gitleaks`, que es un falso positivo documentado abajo. El cierre puede continuar.

## Herramienta
- `gitleaks` **v8.30.1**, imagen oficial `ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f`, en Docker.
- Siempre con `--redact`: un posible secreto nunca se imprime en claro.
- **Nunca se lee `.env`.** El historial se escanea montando solo `.git` en solo lectura, y el árbol, sobre un `git archive HEAD` en un directorio temporal.

## Órdenes
```bash
IMG=ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f

# Historial completo: todas las ramas locales y remotas, y refs/original.
docker run --rm -v "$PWD/.git:/repo.git:ro" -v "$OUT:/out" \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
  "$IMG" git /repo.git --log-opts="--all" --redact --no-banner \
  --report-format json --report-path /out/historial.json

# Árbol versionado, sin ficheros ignorados.
git archive HEAD | tar -x -C "$TREE"
docker run --rm -v "$TREE:/tree:ro" -v "$OUT:/out" \
  "$IMG" dir /tree --redact --no-banner --report-format json --report-path /out/arbol.json
```

## Alcance
- **Historial:** 238 commits alcanzables (226 analizados por `gitleaks`), unos 3,4 MB.
  - Refs: `main`, `cierre-publico`, `demo/eval-gate-rojo` (local y remota), `origin/main` y los dos `refs/original/` locales.
- **Árbol:** unos 2,9 MB.

## Hallazgos
| Regla | Fichero | Veredicto |
|---|---|---|
| `generic-api-key` | `scripts/smoke_mcp.py:31` (desde `656af6e`) | **Falso positivo.** Es `BAD_PASSWORD_SENTINEL`, una contraseña incorrecta a propósito, con la que el smoke comprueba que el servidor MCP responde `unavailable` y nunca la imprime. Ningún sistema la acepta. |

## Comprobaciones complementarias
- **Ficheros ignorados pero versionados:** ninguno (`git ls-files -ci --exclude-standard` vacío).
- **`.env.example`:** todas las variables sin valor.
- **Correos en el árbol:**
  - dominios de ejemplo (`example.com`, `example.es`, `ejemplo.test` y similares);
  - direcciones ficticias de los tests de PII (`ops@empresa.es`, `a@b.es`, `soporte@intranet.empresa.local`);
  - el correo `noreply` público de GitHub de los autores, que también se neutraliza en la documentación.
- **Autores del historial:** solo direcciones `noreply` de GitHub.
- **Datos personales de los datasets:** sintéticos, con dígitos de control válidos (invariante 5, auditado en la Fase 1).
  - Los valores sembrados por el smoke (`12345678Z`, `ES9121000418450200051332` y `71460352L`) son ficticios. El paso 11 del smoke comprueba que no aparecen en los logs de ningún servicio (C1).
- **Rutas locales:** quedan en 5 documentos de `docs/phases/`; se retiran en C3.
