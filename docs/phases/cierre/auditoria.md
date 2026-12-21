# Cierre público · C5 · Auditoría de seguridad de publicación

Auditor: revisor independiente `medium`, sesión nueva y de solo lectura (2026-12-21), sobre `643b007` y el artefacto `dist/release/` de `1af2585`. Informe original; al final, cómo se resolvió cada hallazgo.

## Veredicto
**APTO CON CONDICIONES**

El arbol versionado en `cierre-publico` (`643b007`), los workflows de CI, el paso 11 del smoke y el artefacto `dist/release/` (`1af2585`) no presentan hallazgos P0: **el artefacto del panel esta listo para republicarse en Vercel y la rama para fusionarse a `main`**. El cambio irreversible de visibilidad a publico (C6.4) queda condicionado a cerrar el unico hallazgo **P1 (`escalar`)** sobre la puerta remota de C6.3 antes de abrir el repositorio.

---

## Verificaciones ejecutadas (solo lectura, 0 EUR)
- `make check`: **OK** (2m24s; esqueleto e higiene, `check_public_docs.py`, `ruff check`, `ruff format --check` en 290 ficheros, `pytest` 100%, `check_types.sh`, `eslint`, `tsc --noEmit`, `vite build`).
- Secretos e ignorados: `git check-ignore -v .env .keys/ .claude/ <fichero de estado operativo>` confirma que estan ignorados; `git ls-files .env .keys` vacio (no leidos); `git log --all --format="%ae%n%ce" | sort -u` solo muestra correos `noreply` de GitHub; `docs/phases/cierre/escaneo.md` documenta `gitleaks` v8.30.1 por digest sobre historial completo y arbol `git archive HEAD` sin secretos reales (1 FP `BAD_PASSWORD_SENTINEL`).
- Artefacto del panel (`dist/release/`): `(cd dist/release && shasum -a 256 -c ../release.sha256)` da `OK` en los 5 ficheros (con 1 aviso de formato en la linea 6); `diff -u deploy/vercel.json dist/release/vercel.json` vacio; `dist/release/panel-export.json` valida sin errores contra `contracts/panel-export.schema.json` (Draft 2020-12 + FormatChecker) y `PanelExport.model_validate`, sin PII, claves, hashes, IPs ni rutas locales; bundle JS/CSS sin URLs externas invocables; delta sobre `0aa0571` acotado a `ecf02d1` (`KpiStrip.tsx`), `7f197ed` (`X-Frame-Options` en `nginx.conf`) y `1af2585` (`Permissions-Policy` en Vercel y nginx), sin cambios posteriores.
- CI ante forks (`.github/workflows/check.yml`, `eval-gate.yml`, `src/llmgate/gate/adapters/render.py`): sin `pull_request_target`, `OPENROUTER_API_KEY` ausente en forks (`has_key=false`, 0 EUR, `INCONCLUSIVE` fail-closed), permisos minimos (`contents: read` global; `pull-requests: write` solo en `gate` y paso de comentario restringido a `head.repo.full_name == github.repository`), todas las acciones fijadas por SHA de 40 hex, `persist-credentials: false` en los 3 `actions/checkout`; comentario y artefactos solo renderizan metricas escapadas sin texto libre.
- Smoke paso 11 (`scripts/smoke.sh`, `scripts/smoke_logs.sh`, `tests/infra/test_smoke_logs.py`): logs volcados a `LOGS_DIR` (`mktemp -d`) borrado en `cleanup()` con `trap EXIT`; busqueda directa en ficheros con `grep -qE` sin pipes ni SIGPIPE; `[[ -s ]]` y `rc <= 1` fail-closed; cubre los 3 valores PII sembrados (`12345678Z`, `ES9121000418450200051332`, `71460352L`) y eventos `ES_DNI` y `action: block`.
- Documentacion: cifras de `README.md` coinciden exactamente con `docs/phases/fase-1/entregable.md`, `fase-2/entregable.md`, `fase-3/resultado-experimento.md`, `fase-3/resultado-sesion-prueba.md` y `contracts/mcp-tools.json` (4 tools); 0 enlaces relativos rotos en todo el repo (incluyendo directorios y `LICENSE`).

---

## Hallazgos

### P0
Ninguno.

### P1
1. **`[escalar]` Puerta remota C6.3 incompleta antes del cambio irreversible de visibilidad**
   - **Evidencia:** `docs/phases/cierre/plan.md:102-112` y `git for-each-ref` (existen `refs/original/refs/heads/{demo/eval-gate-rojo,fase-2-eval-gate}` en local y la rama `cierre-publico` tras fusionar).
   - **Impacto:** C6.3 solo revisa «muestreo» de logs/artefactos de Actions y PR #1-#10, omitiendo: (a) listado exhaustivo de todos los runs/artefactos retenidos en Actions (un muestreo puede dejar visible un artefacto o log temprano con referencias internas), (b) Issues cerrados/abiertos y ajustes de repositorio (descripcion/URL), (c) borrado de la rama remota `cierre-publico` tras C6.2 antes de verificar `git ls-remote origin`, y (d) la ventana entre C6.4 (hacer publico) y C6.5 (activar proteccion de `main`).
   - **Cambio minimo:** Ampliar el checklist de C6.3 antes de C6.4 para: (1) borrar `origin/cierre-publico` tras C6.2 y verificar `git ls-remote origin` solo con `main` y `demo/eval-gate-rojo` sin tags ni Releases (y nunca usar `git push --all/--mirror` por `refs/original/`); (2) listar todos los runs y artefactos de Actions con `gh` y verificar/purgar todo lo ajeno a `eval-baseline` vigente y PR #2; (3) comprobar que no hay Issues visibles con notas internas; (4) dejar D6 activo antes de C6.4 y aplicar C6.5 (`check` y `eval-gate` obligatorios en `main`) de inmediato tras abrir el repo.

### P2
1. **`[aplicable-directo]` Huecos de cobertura en `scripts/check_public_docs.py`**
   - **Evidencia:** `scripts/check_public_docs.py:16-41` (`TEXT_SUFFIXES` omite `.Dockerfile`, `.sql` y `.jsonl`, dejando fuera `docker/litellm.Dockerfile` y `evals/pii/*.jsonl`; `MD_LINK` solo valida enlaces terminados en `.md` e ignora directorios o `LICENSE`; `INTERNAL` no incluye otros nombres de herramientas ni rutas locales de Linux y Windows).
   - **Impacto:** Cambios futuros en `docker/litellm.Dockerfile` o enlaces relativos a ficheros no-`.md` pasarian sin deteccion en `make check`.
   - **Cambio minimo:** Añadir `.Dockerfile`, `.sql` y `.jsonl` a `TEXT_SUFFIXES`, generalizar `MD_LINK` para comprobar cualquier ruta relativa local con `.exists()`, y ampliar `INTERNAL` con esos terminos (manteniendo excluidos `.gitignore` y el propio comprobador).

2. **`[aplicable-directo]` Erratas residuales de sustitucion mecanica D1 en `docs/phases/cierre/`**
   - **Evidencia:** `docs/phases/cierre/plan.md:91` (`` `git rm notas de estado` ``), `docs/phases/cierre/plan.md:121-122` (`«coordinacion» en lugar de «coordinacion»` y `«auditoria de seguridad» en lugar de «auditoria de seguridad»`), y `docs/phases/cierre/prerevision.md:50` (doble parentesis `(una busqueda ... (ahora scripts/check_public_docs.py), ...)`).
   - **Impacto:** Solo estetico/legibilidad para un tercero que lea los documentos de cierre; sin impacto en seguridad ni privacidad.
   - **Cambio minimo:** Reescribir esas 4 lineas en español claro (p. ej. «retirar el archivo de notas de estado», «nombres neutros de rol y revision» y cerrar el parentesis) antes de fusionar C6.2.

3. **`[aplicable-directo]` Aviso de formato en `dist/release.sha256` y cobertura parcial de `check.yml` en `tests/infra/test_workflows.py`**
   - **Evidencia:** `(cd dist/release && shasum -a 256 -c ../release.sha256)` emite `shasum: WARNING: 1 line is improperly formatted` por `dist/release.sha256:6` (`commit 1af2585...` sin prefijo `#`); y `tests/infra/test_workflows.py` solo valida `persist-credentials: false` en `check.yml`, no los SHA de 40 hex ni permisos minimos de `check.yml`.
   - **Impacto:** Cualquier verificacion automatica con `shasum -c --strict` fallaria por la linea 6; un cambio futuro en `check.yml` que despinee una accion o amplie permisos no tendria test de regresion.
   - **Cambio minimo:** Prefijar la linea 6 de `dist/release.sha256` con `# commit ...` (o guardarla aparte) y parametrizar `validate_pinned_actions`, `validate_permissions` y `validate_triggers` para incluir `check.yml`.

---

## Preguntas de desafio
1. **Puerta remota C6.3:** Antes de pulsar el cambio de visibilidad en C6.4, ¿se listaran con `gh` todos los runs/artefactos de Actions y textos de PR #1-#10 (e Issues si los hubiera) de forma exhaustiva en lugar de un muestreo?
2. **Paridad de `tests/infra/test_workflows.py` y `check_public_docs.py`:** ¿Conviene cerrar los P2 #1 y #2 antes de abrir el PR de `cierre-publico` (0 EUR, no tocan rutas de `eval-gate`), o dejar `check_public_docs.py` y `test_workflows.py` como mejora posterior?
3. **Verificacion post-despliegue de Vercel (C6.1):** Dado que `dist/release.sha256:6` provoca un warning en `shasum -c`, ¿se verificaran tras `vercel --prod` tanto las 5 huellas SHA-256 servidas como las 5 cabeceras de seguridad (incluida `Permissions-Policy`) y el 404 de `/vercel.json`?

---

## Resolución (coordinación, 2026-12-21)
- **P1 (puerta remota):** aceptado. `plan.md` § C6.3 pasa a exigir el borrado de `origin/cierre-publico`, `git ls-remote` limpio, el listado exhaustivo de runs y artefactos de Actions (purga solo con visto bueno), la revisión de PR, Issues y datos del repositorio, y la aprobación de workflows de forks activa antes de C6.4; la protección de `main` va justo después de C6.4.
- **P2.1 (comprobador):** `scripts/check_public_docs.py` revisa también `.Dockerfile`, `.sql`, `.jsonl` y `.mako`, comprueba cualquier enlace relativo (ficheros y carpetas) y busca más rutas locales y nombres de herramientas, con tests nuevos. Los nombres de carpetas ignoradas (`.claude/` y similares) no se marcan: no son datos personales ni secretos y los documentos los citan para explicar el `.gitignore`.
- **P2.2 (erratas):** corregidas en `plan.md` y `prerevision.md`.
- **P2.3:** la línea del commit de `dist/release.sha256` pasa a comentario (`shasum -c --strict` sin avisos) y `check.yml` tiene test de disparadores, permisos y acciones fijadas.
- **Preguntas de desafío:** (1) sí, listado exhaustivo; (2) cerrados antes del PR; (3) sí, tras desplegar se comprueban las 5 huellas servidas, las cabeceras y el 404 de `/vercel.json`.
