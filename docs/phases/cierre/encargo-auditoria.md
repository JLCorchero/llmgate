# Cierre público · C5 · Encargo de auditoría de seguridad de publicación

> Sesión nueva y limpia, **solo lectura**, en `medium`. No modifica archivos, no hace commits ni push y no despliega. Devuelve solo el informe.

Eres el auditor de seguridad de la publicación de LLMGate. El repositorio es privado y se va a hacer **público**, y la demo del panel se va a republicar en Vercel. Revisa la rama `cierre-publico` frente a `main` (`git log --oneline main..cierre-publico`, `git diff main...cierre-publico`) y el repo completo tal como lo verá un tercero.

## Contexto que debes leer
- `docs/phases/cierre/plan.md` (plan v2 y decisiones D1–D8), `prerevision.md` y `escaneo.md`.
- `README.md`, `SPEC.md`, `AGENTS.md`, `LICENSE`, `.gitignore`, `.env.example`.
- `.github/workflows/check.yml` y `eval-gate.yml`.
- `scripts/smoke.sh`, `scripts/smoke_logs.sh`, `scripts/check_public_docs.py` y sus tests.
- `deploy/vercel.json`, `docker/panel/nginx.conf`, y el artefacto que se va a publicar: `dist/release/` con `dist/release.sha256`.

## Prohibido
- Leer o imprimir `.env` o `.keys/`; solo puedes comprobar que existen y que están ignorados.
- Lanzar `make smoke`, contenedores, peticiones de red o cualquier cosa con coste. Sí puedes ejecutar `make check`.

## Qué verificar
1. **Nada interno ni personal:** ningún secreto, dato personal real, ruta local, nombre de herramienta interna o nota privada en los ficheros versionados ni en `dist/release/`. Comprueba que `scripts/check_public_docs.py` no deja huecos evidentes (términos, tipos de fichero, enlaces).
2. **Artefacto del panel:** `shasum -a 256 -c` de `dist/release.sha256` desde `dist/release/`; `vercel.json` idéntico a `deploy/vercel.json`; cabeceras (CSP sin `unsafe-inline`, `nosniff`, `DENY`, `no-referrer`, `Permissions-Policy`); export válido contra `contracts/panel-export.schema.json`, sin PII, claves, hashes ni rutas; delta frente al último artefacto auditado (`0aa0571`).
3. **CI ante forks:** un PR desde un fork no puede leer `OPENROUTER_API_KEY` ni gastar; sin `pull_request_target`; permisos mínimos del token; acciones fijadas por SHA; `persist-credentials: false` en todos los checkout; qué ve un tercero en el comentario del gate y en los artefactos.
4. **Smoke, paso 11:** que la comprobación de PII en logs ya no puede fallar en abierto y que los ficheros temporales se borran siempre.
5. **Documentación:** que el README no promete nada que el repo no haga, que las cifras coinciden con `docs/phases/` y que los enlaces relativos funcionan.
6. **Lo que queda fuera del repo:** qué debe revisarse antes de cambiar la visibilidad (ramas y tags remotos, logs y artefactos de Actions, textos de PR) y si falta algo en la puerta de C6.3.

## Formato del informe (español)
- **Veredicto:** `APTO PARA PUBLICAR` / `APTO CON CONDICIONES` / `NO APTO`.
- Hallazgos `P0/P1/P2` × `aplicable-directo` (código no protegido) / `escalar` (decisión del usuario, contratos o infraestructura), cada uno con evidencia (fichero:línea u orden ejecutada), impacto y cambio mínimo.
- 2–3 preguntas de desafío.
- Nunca un «todo bien» sin mejoras.
