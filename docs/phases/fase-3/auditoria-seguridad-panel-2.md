# Fase 3 · T12 · Auditoría de seguridad, segunda pasada (panel congelado tras T13 y T14)

> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

Auditor: revisor independiente `medium`, sesión nueva y de solo lectura (2026-12-21), sobre el artefacto `dist/release/` del commit `0aa0571`. Informe original; las rutas locales se han sustituido por `<repo>`.


Ámbito evaluado: segunda pasada de la auditoría de seguridad en modo estrictamente solo lectura sobre rama fase-3b-panel, commit 0aa0571b9062bc750e6ebbace0d7b248ee5832fd (delta 8035011..HEAD tras T13, T14, fix no-root de mock-llm y eslint-plugin-jsx-a11y-x). Publicación acotada a dist/release/ en Vercel Hobby; repo sigue privado.

## Verificaciones específicas de esta pasada
- Artefacto y huellas (dist/release.sha256): los 5 ficheros de dist/release/ (assets/index-6qNa27tE.css, assets/index-vN3py5sk.js, index.html, panel-export.json, vercel.json) coinciden (OK con shasum -a 256 -c; la línea 6 referencia exactamente commit 0aa0571b9062bc750e6ebbace0d7b248ee5832fd). dist/release/vercel.json es idéntico byte a byte a deploy/vercel.json.
- Contrato y datos del export (dist/release/panel-export.json): valida sin errores contra contracts/panel-export.schema.json (Draft 2020-12 + FormatChecker) y contra llmgate.readmodels.domain.views.PanelExport.model_validate. Revisión completa (444 líneas): cero PII (solo recuentos por tipo EMAIL_ADDRESS, ES_DNI, ES_PHONE), sin key_alias, sin value_hashes, sin report_sha256, sin rutas locales, sin IPs ni localhost, sin claves ni endpoints que permitan invocar servicios.
- Código nuevo del cliente (T13 y T14):
  - Hash de URL (web/src/App.tsx:26-46, 102-125): parseSectionHash() valida por igualdad exacta contra la lista blanca cerrada SECTION_TABS (5 IDs). Cualquier hash arbitrario devuelve null y cae a "coste" o se ignora; no pasa nunca a selectores DOM ni HTML. selectTab() usa history.replaceState con SectionId tipado, sin contaminar historial ni provocar saltos de navegación.
  - Filtro por proyecto (web/src/App.tsx:154-168, 211-237 y secciones): filtrado puro en memoria por selectedProject con etiquetas estáticas PROJECT_LABELS, sin peticiones extra ni mutación de URL.
  - title y sr-only con nombres de modelo (web/src/components/ModelName.tsx:11-31): interpolación estándar de React en atributo title y nodos de texto; escapado automático sin riesgo de inyección HTML.
  - setProperty y CSP (web/src/components/KpiStrip.tsx:222-236 vs deploy/vercel.json:8): card.style.setProperty("--x"/"--y", ...) muta CSSOM directamente con números finitos + "px", lo que está permitido bajo CSP Level 3 con style-src 'self' (sin 'unsafe-inline'). No hay atributos style="", props style={{}}, etiquetas <style> ni setAttribute("style", ...) en web/src/ ni en index.html.
  - Sinks peligrosos y orígenes externos: cero usos de dangerouslySetInnerHTML, innerHTML, outerHTML, eval o new Function en web/src/ (las cadenas innerHTML/dangerouslySetInnerHTML en dist/release/assets/index-vN3py5sk.js pertenecen únicamente al runtime interno de React 19). Único fetch en web/src/lib/dataSource.ts:87 hacia ./panel-export.json (mismo origen). Las URLs en el bundle JS son solo literales de React (https://react.dev/errors/) y namespaces W3C XML/SVG/MathML.
- Barrido de secretos, PII e historial Git: .env ignorado en .gitignore:2 y ausente de git ls-files y git log --all -- .env (no leído). Cero claves sk- / sk-or-v1-, contraseñas, DNI, NIE o IBAN en dist/release/ y en el delta 8035011..HEAD. En todo git log -p --all solo existen fixtures sintéticos (sk-or-v1-literal..., sk-fake-*, sk-virt-*, sk-master-*). Cero nombres internos de agentes/modelos en mensajes de commit.
- Dependencias: npm audit --prefix web (incluyendo eslint-plugin-jsx-a11y-x 0.2.1): 0 vulnerabilidades; npm audit --prefix web --omit=dev: 0 vulnerabilidades; uvx pip-audit sobre export congelado: 0 vulnerabilidades; uv run ruff check --select S .: 0 alertas.

## P0 (Bloquean despliegue o repo público)
Ninguno para la publicación estática de dist/release/.

## P1 (Corregir antes de producción / uso real)
Ninguno.

## P2 (Endurecimiento opcional, máx. 3 puntos YAGNI)
1. [escalar — sigue abierto de la pasada 1] litellm/config.ci.yaml:4-6 y litellm/config.experiment.yaml:6-17: política ZDR / no-entrenamiento en OpenRouter (data_collection: "deny") no forzada explícitamente en la petición. Riesgo nulo hoy (datos sintéticos y enmascarados por Presidio); confirmar en cuenta o añadir por modelo antes de enrutar tráfico real de FinRAG o CampaignPilot.
2. [escalar — sigue abierto de la pasada 1] Bloque 1 previo a hacer público el repositorio (no bloquea Vercel): siguen versionados notas de estado, AGENTS.md operativo y rutas locales en docs/phases/fase-1/encargo-auditoria.md y docs/phases/fase-2/encargo-*.md, y .claude/ existe en disco sin entrada en .gitignore. Resolver en el cierre híbrido antes de abrir el repo.
3. [aplicable-directo — nuevo, opcional] deploy/vercel.json:7-12 (y dist/release/vercel.json:7-12): añadir cabecera Permissions-Policy: camera=(), microphone=(), geolocation=() junto a las cabeceras existentes para restringir APIs de navegador innecesarias en un panel estático de solo lectura.

Estado de P2 de la primera pasada:
- P2 #1 (docker/mock-llm/Dockerfile sin usuario no-root): CERRADO en 0046cd9 (USER 65534:65534 + test de regresión en tests/infra/test_containers_non_root.py).
- P2 #2 (ZDR en OpenRouter): SIGUE ABIERTO (escalar).
- P2 #3 (Higiene previa a repo público): SIGUE ABIERTO (escalar).

## Preguntas de desafío
1. En web/src/components/KpiStrip.tsx:222-236, pointermove ejecuta getBoundingClientRect() y style.setProperty() en cada movimiento incluso con prefers-reduced-motion: reduce o en pantallas táctiles (hover: none), donde el CSS oculta el spotlight: ¿conviene condicionar el listener con matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)")?
2. En web/src/App.tsx:41-46 y 102-112, si alguien abre un enlace con hash inválido (p. ej. /#costes), la vista muestra "coste" pero la URL mantiene el hash inválido hasta cambiar de pestaña, y limpiar el hash a vacío en hashchange no vuelve a "coste": ¿es intencionado o conviene normalizarlo con replaceState?
3. Tras regenerar dist/release/ en T13/T14, sigue sin existir un objetivo make release-check que automatice la verificación de dist/release.sha256, diff con deploy/vercel.json y validación del esquema antes de cada vercel --prod: ¿se añadirá antes de futuros despliegues?

## Comandos ejecutados
- git rev-parse --abbrev-ref HEAD && git rev-parse HEAD && git status --short && git check-ignore -v .env && git ls-files .env
- git diff 8035011..HEAD --stat && git log --oneline 8035011..HEAD
- (cd dist/release && shasum -a 256 -c ../release.sha256) && diff -u deploy/vercel.json dist/release/vercel.json
- Validación de dist/release/panel-export.json con jsonschema.Draft202012Validator (FormatChecker) y PanelExport.model_validate
- grep sobre web/src/ (sinks peligrosos, fetch, usos de style/setProperty) y barrido regex en Python sobre dist/release/, git log -p 8035011..HEAD y git log -p --all (sk-, sk-or-v1-, contraseñas, DNI/NIE/IBAN, rutas locales, IPs, URLs en bundle JS, mensajes de commit)
- uv run ruff check --select S .
- npm audit --prefix web && npm audit --prefix web --omit=dev
- uvx pip-audit -r <(uv export --no-hashes --no-dev --frozen)
- Herramienta no disponible en el entorno: gitleaks (suplida con barrido regex completo sobre git log -p --all; recomendable correr gitleaks detect antes de abrir el repositorio).
