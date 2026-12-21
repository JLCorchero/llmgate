# Fase 3 · T12 · Auditoría de seguridad de la demo del panel

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

Auditor: revisor independiente `medium`, sesión nueva y de solo lectura (2026-12-20). Informe original sin cambios; las rutas locales se han sustituido por `<repo>`.


**Veredicto:** `APTO PARA PUBLICAR`
**Ámbito evaluado:** `dist/release/` (panel estático + `panel-export.json` + `vercel.json`) sobre rama `fase-3b-panel`, commit `8035011bfe27f6847f6a1ea1c7220d551daaf6ba`, en modo estrictamente solo lectura.

## Verificaciones específicas de T12
- **Huellas (`dist/release.sha256`):** los 5 ficheros de `dist/release/` (`assets/index-Cxu0ZuY6.css`, `assets/index-DyVRx48x.js`, `index.html`, `panel-export.json`, `vercel.json`) coinciden (`OK` con `shasum -a 256 -c`; la línea 6 `commit 8035011b...` solo produce el aviso informativo de formato de `shasum`). `dist/release/vercel.json` es idéntico byte a byte a `deploy/vercel.json`.
- **Contrato del export:** `dist/release/panel-export.json` valida sin errores contra `contracts/panel-export.schema.json` (JSON Schema Draft 2020-12 + `FormatChecker`) y contra `PanelExport.model_validate`.
- **Revisión de contenido de `dist/release/`:** sin PII, sin `key_alias`, sin `value_hashes`, sin `report_sha256`, sin rutas locales, sin IPs privadas ni `localhost`, sin claves (`sk-`, `sk-or-v1-`), y sin llamadas externas (CSP cerrada con `default-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`).
- **Secretos e historial Git:** `.env` está ignorado en `.gitignore:2` y fuera de Git (`git ls-files` y `git log --all -- .env` vacíos). El barrido de `git log -p --all` no encuentra ninguna clave `sk-or-v1-` ni secretos reales (todas las `sk-*` son fixtures sintéticos de tests/fakes; todos los DNI/NIE/IBAN son sintéticos en `evals/`, `tests/`, `scripts/smoke*.py`, `docker/mock-llm/server.py` y docs de fase). Los mensajes de commit no contienen nombres internos de agentes.
- **API local, LLM, privacidad, inyecciones y contenedores (bloques 2–6):** API ligada a `127.0.0.1` y fuera de publicación, rol `llmgate_reader` con `REPEATABLE READ` + `postgresql_readonly=True`, errores cerrados sin stacktraces ni CORS abierto; guardrail PII `default_on: true`, `turn_off_message_logging: true`, `num_retries: 0` y `fail_closed_budget_enforcement: true` en las 3 configs de LiteLLM; trazas de Phoenix y `PostgresReadStore` por lista blanca estricta; `nginx.conf` sin access log ni IP de cliente; SQL parametrizado con `hide_parameters=True`, `subprocess` sin `shell=True` y referencias git validadas, `run_id` validado como entero positivo; 0 vulnerabilidades en `npm audit` y `pip-audit`; 0 alertas en `ruff check --select S`.

## P0 (Bloquean despliegue o repo público)
Ninguno para el despliegue estático de `dist/release/`.

## P1 (Corregir antes de producción / uso real)
Ninguno.

## P2 (Endurecimiento opcional, máx. 3 puntos YAGNI)
1. **`aplicable-directo` — `docker/mock-llm/Dockerfile:1-7` (usuario no-root):** el contenedor `mock-llm` se ejecuta como `root` al carecer de directiva `USER` (a diferencia de `docker/litellm.Dockerfile` con `USER nonroot` y `docker/panel/Dockerfile` con `nginx-unprivileged`). Riesgo acotado porque solo es un mock local en `127.0.0.1:18080` y no se publica. Arreglo mínimo: añadir `USER 65534:65534` (o un usuario `UID 1000`) antes de `CMD`.
2. **`escalar` — `litellm/config.ci.yaml:4-6` y `litellm/config.experiment.yaml:6-17` (política ZDR / no-entrenamiento en OpenRouter):** las llamadas a OpenRouter no fuerzan explícitamente `data_collection: "deny"` / ZDR en la petición. Hoy los datos son 100 % sintéticos y enmascarados por Presidio, por lo que no hay fuga real; antes de enrutar tráfico real de FinRAG o CampaignPilot por OpenRouter, confirmar la política de privacidad en la cuenta o añadir la restricción por modelo.
3. **`escalar` — Bloque 1 previo a abrir el repositorio (no bloquea Vercel):** siguen versionados las notas de estado, `AGENTS.md` operativo y documentos en `docs/phases/` con la ruta local `<repo>` (`docs/phases/fase-1/encargo-auditoria.md:6`, `docs/phases/fase-2/encargo-auditoria.md:3`, `docs/phases/fase-2/encargo-prerevision.md:8`), además de `.claude/` presente en disco sin entrada en `.gitignore`. Antes de hacer público el repo, ejecutar el cierre híbrido de `AGENTS.md`, añadir `.claude/` a `.gitignore` y decidir si se limpian o archivan esas rutas del historial.

## Preguntas de desafío
1. En `src/llmgate/api/app.py:100-107` se desactivan `/docs` y `/redoc`, pero `openapi_url` mantiene el valor por defecto (`/openapi.json`): aunque `nginx` solo hace proxy de `/api/v1/` y la API no se publica, ¿es intencionado dejar `/openapi.json` activo en local o conviene fijar `openapi_url=None` por simetría?
2. Cuando se haga público el repositorio en la pasada posterior de auditoría de seguridad, ¿se conservarán `docs/phases/fase-*/encargo-*.md` (limpiando el usuario local `<ruta local>` y decidiendo sobre el historial Git) o se retirarán junto con las notas de estado y `.claude/`?
3. Si en el futuro alguien regenera `dist/release/` manualmente sin pasar por un objetivo único de `Makefile`, ¿conviene añadir un objetivo `make release-check` que valide `panel-export.json` contra el esquema y verifique `dist/release.sha256` antes de cada `vercel --prod`?

## Comandos ejecutados
- `git rev-parse --abbrev-ref HEAD && git rev-parse HEAD && git status --short`
- `cd dist/release && shasum -a 256 -c ../release.sha256`
- `git check-ignore -v .env .keys/ dist/` y `git ls-files` / `git log --all --stat -- .env .keys/`
- Validación de `dist/release/panel-export.json` con `PanelExport.model_validate` y `jsonschema.Draft202012Validator` (`contracts/panel-export.schema.json`)
- `diff -u deploy/vercel.json dist/release/vercel.json`
- Escaneo regex sobre `dist/release/` y `git log -p --all` (claves `sk-`/`sk-or-v1-`, DNI/NIE/IBAN, rutas locales, IPs privadas) y revisión de mensajes de commit
- `uv run ruff check --select S .` (OK)
- `npm audit --prefix web --omit=dev` y `npm audit --prefix web` (0 vulnerabilidades)
- `uvx pip-audit -r <(uv export --no-hashes --no-dev --frozen)` (0 vulnerabilidades)
- Herramienta no disponible en el entorno: `gitleaks` (suplida con barrido regex completo sobre `git log -p --all`; conviene correr `gitleaks detect` antes de hacer público el repositorio).
