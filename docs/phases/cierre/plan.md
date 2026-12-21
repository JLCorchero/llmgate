# Cierre público de LLMGate · Plan v2

- **Estado:** v2 (2026-12-21). Incorpora la pre-revisión (`prerevision.md`: APROBADO CON CONDICIONES, 2 P0, 3 P1 y 2 P2) y las decisiones D1–D4 del usuario. Decisiones D1–D8 tomadas; pendiente de aprobación.
- **Objetivo:**
  - publicar el repo en GitHub con una portada limpia y verificable, sin secretos ni datos personales;
  - sin romper nada de lo fusionado;
  - a 0 €, salvo el canary de ~0,0025 $ de los PR que tocan el gate.
- **Base:** la plantilla «Prompt de cierre público y limpieza» (cierre público híbrido) y los pendientes de las notas de estado.

## Inventario de partida (comprobado)
- **Repo:** privado, con 212 commits en `main`. Correos del historial: solo `noreply`. Sin tags. `origin/demo/eval-gate-rojo` solo añade 1 commit (`prompts/campaignpilot.copy.yaml`).
- **Ficheros internos:**
  - versionados: `AGENTS.md` (operativo, largo) y las notas de estado;
  - `.claude/` existe en local, sin versionar ni ignorar;
  - no existen `.agents/`, `opencode.json` ni `skills-lock.json`;
  - `scripts/check_skeleton.sh` exige `AGENTS.md` y las notas de estado.
- **Nombres internos:** la palabra «coordinación» y los nombres de modelos o agentes del flujo aparecen en:
  - 26 documentos de `docs/phases/`;
  - ADR-001, 002, 003 y 005;
  - `.env.example`, `SPEC.md` y unos 10 comentarios de `tests/`, `Makefile`, `policies/` y `docker/smoke/`.
  - `claude-opus-4.6` en el experimento es el modelo de referencia medido: se queda.
- **Rutas locales:** 3 encargos de `docs/phases/` y ADR-001 llevan rutas locales.
- **Mensajes de commit:** unos 7 en `main` con jerga interna. No se reescriben (D2).
- **Sin `LICENSE`:** publicado así, quedaría con todos los derechos reservados.
- **Smoke, paso 11, fail-open (comprobado):** `set -euo pipefail` con `echo "$LOGS" | grep -q` falla en cuanto el log supera unos 64 KB, porque `grep -q` cierra el pipe y `echo` recibe SIGPIPE.
  - La comprobación de «cero PII en logs» **nunca puede fallar**: oculta una fuga.
  - La búsqueda de `"ES_DNI"` da **falsos rojos intermitentes**.
  - Además, la lista de PII buscada no incluye el DNI sintético de la sesión (`71460352L`).
- **Pendiente de publicación:** README desactualizado, `SPEC.md` en «Fase 3 abierta», el panel sin `Permissions-Policy` ni la corrección de la franja de cifras, y nunca se ha hecho un escaneo de secretos del historial completo.

## Tickets
### C0 · Escaneo de secretos y datos personales (coordinación)
- **Herramienta:** imagen oficial `ghcr.io/gitleaks/gitleaks` fijada por digest, en Docker, a 0 €, con el repo montado `:ro` y `--redact`.
- **Historial:** `gitleaks git` con `--log-opts="--all"` (`main`, `demo/eval-gate-rojo` y los `refs/original/` locales).
- **Árbol versionado:** `gitleaks dir` sobre un `git archive HEAD` en un directorio temporal, para no leer nunca `.env` ni `.keys/`.
- **Además:**
  - `git ls-files -ci --exclude-standard` vacío;
  - `.env.example` sin valores reales;
  - datos de prueba sintéticos;
  - sin correos ni rutas locales.
- Cualquier hallazgo real bloquea el cierre y se consulta.
- **CA:** `docs/phases/cierre/escaneo.md` con las órdenes exactas, versiones y digest, y el resultado.

### C1 · Paso 11 del smoke sin SIGPIPE ni fail-open (primero; carril rápido, ruta de infraestructura)
- **Arreglo:**
  - volcar los logs a ficheros en un `mktemp -d` que se borra en `cleanup()`;
  - buscar con `grep` directamente sobre el fichero, sin pipe;
  - añadir `71460352L` a la lista de PII;
  - mantener la comprobación al final, sobre todos los servicios.
- **Test de regresión** en `tests/infra/`: la lógica del paso 11 con más de 100 KB de log y `set -euo pipefail`. Debe detectar PII al principio y `"ES_DNI"` al principio, y fallar con el código actual.
- Captura temprana solo si se demuestra rotación real de logs.
- **CA:** test rojo sin el arreglo y verde con él, y 3 ejecuciones seguidas de `make smoke` en verde.

### C1b · `persist-credentials: false` en `eval-gate.yml` (D8; ruta de infraestructura)
- En los dos `actions/checkout`, igual que en `check.yml`.
- Test en `tests/infra/test_workflows.py` que lo exija en todos los checkout de los dos workflows.
- **CA:** test rojo sin el cambio. Coste aceptado: un canary de ~0,0025 $ en el PR y otro al fusionar.

### C2 · Panel: `Permissions-Policy` y artefacto nuevo (sin desplegar todavía)
- **Valor de la cabecera**, idéntico en `deploy/vercel.json` y en nginx (con `always`): `camera=(), microphone=(), geolocation=(), payment=(), usb=(), display-capture=()`.
- **Comprobaciones:**
  - igualdad exacta en `tests/infra/test_panel_compose.py`;
  - presencia en `scripts/smoke_panel.py::_check_security_headers`.
- Se regenera `dist/release/` con la corrección de la franja.
- **CA:** `make check` y `make smoke` en verde, y `dist/release.sha256` nuevo. La revisión de seguridad del artefacto se hace dentro de C5.

### C3 · Documentación pública (coordinación)
- **README final:**
  - problema, solución y resultados con cifras reales (gate en rojo 7/12, experimento de ahorro, sesión real, smoke);
  - arquitectura y cómo ejecutarlo a 0 €;
  - enlaces a la demo, al PR #2, a las guías y a los ADR;
  - limitaciones y siguientes pasos.
- **`SPEC.md` autosuficiente:** cabecera de estado al día, §2 con las invariantes propias (sin remitir a `AGENTS.md`) y §7 al día.
- **D1 en todo el repo:**
  - `docs/phases/`, ADR-001, 002, 003 y 005, `.env.example`, `tests/infra/test_containers_non_root.py` y el resto de comentarios;
  - incluidos los ficheros de `docs/phases/cierre/`.
- **Renombrar los ficheros con jerga en el nombre**, actualizando todas sus referencias:
  - las pre-revisiones de las fases 2, 3 y 4 pasan a `prerevision.md`;
  - las dos auditorías de seguridad del panel, a `auditoria-seguridad-panel.md` y `auditoria-seguridad-panel-2.md`;
  - la calibración de la Fase 3 y su encargo, a `calibracion-modulos.md` y `encargo-calibracion.md`.
- **Nota de publicación** de una línea en la cabecera de cada auditoría o pre-revisión editada: «se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones».
- `docs/phases/fase-3/despliegue-panel.md` al día con el artefacto nuevo.
- `LICENSE` MIT (D5), con el titular y el año.
- **CA:**
  - `make check` en verde;
  - `scripts/check_public_docs.py`, sin red y dentro de `make structure`: ningún término interno (nombres de herramientas y agentes, rutas locales, notas privadas) ni enlace `.md` relativo roto en los ficheros versionados.

### C4 · Contexto operativo fuera del repo (coordinación)
- Archivo privado `LLMGate — Archivo operativo (AGENTS y MEMORY).md`, con el formato de los otros proyectos: Prompt 1, Prompt 2 y copias íntegras.
- `AGENTS.md` público de 20 a 25 líneas, agnóstico.
- El fichero de estado operativo sale del repo (`git rm`) y se ignora, junto con `.claude/`, `.agents/`, `opencode.json` y `skills-lock.json` en `.gitignore`.
- `check_skeleton.sh` deja de exigir las notas de estado.
- **CA:** `make check` en verde.

### C5 · Auditoría de seguridad de publicación (revisor independiente `medium`, worker nuevo; una sola)
- **Qué revisa:**
  - el repo completo como lo verá un tercero;
  - el artefacto `dist/release/` de C2 frente al último auditado (`0aa0571`);
  - los workflows ante PR de forks;
  - las guías;
  - que no quede nada interno.
- **CA:** `APTO PARA PUBLICAR`, o hallazgos resueltos.

### C6 · Publicación (cada paso con visto bueno expreso)
1. **Demo:** despliegue en Vercel del artefacto auditado y comprobación de que lo servido coincide con `dist/release.sha256` y lleva las cabeceras.
2. **Fusión:** PR de `cierre-publico` y fusión en `main`.
3. **Puerta remota, bloqueante (ampliada por la auditoría de publicación, P1):**
   - borrar `origin/cierre-publico` tras la fusión; `git ls-remote origin` solo con `main` y `demo/eval-gate-rojo`, sin tags ni Releases. Nunca `git push --all` ni `--mirror` (hay `refs/original/` locales);
   - listado **exhaustivo** con `gh` de todos los runs y artefactos de Actions; lo ajeno a la línea base vigente y al PR #2 se purga solo con visto bueno (D7);
   - textos de los PR #1–#10, Issues y descripción y URL del repositorio, sin notas internas;
   - *Settings → Actions*: aprobación obligatoria de los workflows de todos los colaboradores externos (D6), activa **antes** de C6.4.
4. **Visibilidad pública.** Irreversible en la práctica: forks, clones e índices.
5. **Protección de `main`, inmediatamente después de C6.4:** `check` y `eval-gate` como checks obligatorios. Un PR de fork que toque el gate termina en `INCONCLUSIVE` por falta de secreto: 0 € de gasto externo y fusión bloqueada hasta validarlo en una rama interna.
6. **Comprobación final:** el PR #2 enlazado en el README se ve en rojo.
7. **Cierre de las notas:** las notas privadas del proyecto (diario y stack) se cierran, con la frase final.

## Decisiones del usuario (2026-12-21)
- **D1 · `docs/phases/` se queda, con nombres neutros:**
  - «revisor» en lugar de los nombres de modelos;
  - el rol de coordinación en lugar del nombre interno del agente que coordina;
  - «auditoría de seguridad» en lugar del nombre interno de esa revisión;
  - sin rutas locales.
- **D2 · El historial no se reescribe.**
- **D3 · La demo se republica** con `Permissions-Policy` y la corrección de la franja.
- **D4 · Solo el escaneo único** de C0, sin job nuevo en CI.

- **D5 · Licencia MIT.**
- **D6 · Workflows de forks:** aprobación obligatoria para todos los colaboradores externos. Se configura en la puerta de C6.3, con OK.
- **D7 · Historial de Actions:** muestrear artefactos, logs y textos de los PR. Solo se purga lo que aparezca interno, consultándolo antes de borrar.
- **D8 · `persist-credentials: false`** en `eval-gate.yml` (C1b).

## Fuera de alcance
- Los pendientes de carril rápido de PII (aviso de soporte 0, NIE `X0000000`, `hard_negative_fp`): van al README como siguientes pasos.
- `eval-full.yml`.
- La no retención de datos en OpenRouter: es un ajuste de la cuenta del usuario.
- La copia espejo de prueba: no cubre el PR #2 ni los runs reales.
