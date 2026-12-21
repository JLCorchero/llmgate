# Fase 3 · T12 · Despliegue del panel en Vercel

- **Fecha:** 2026-12-21, con confirmación expresa del usuario.
- **URL de producción:** https://llmgate-panel.vercel.app (proyecto `llmgate-panel`, Vercel Hobby, 0 €).
- **Qué se publicó:** exactamente `dist/release/`, del commit `0aa0571`, auditado en la segunda pasada del Prompt D (`prompt-d-panel-2.md`). Se usó `vercel` 69.6.1 fijado con `npx`, desde una copia que tenía las mismas huellas.
- **Comprobado tras publicar:**
  - `index.html`, `panel-export.json` y los dos ficheros de `assets/` son idénticos a `dist/release.sha256`;
  - CSP, `nosniff`, `no-referrer` y `X-Frame-Options: DENY` activos;
  - `/no-existe.json`, `/api/v1/costs` y `/vercel.json` devuelven 404;
  - el panel carga los datos bajo la CSP real.
- **Fuera de la publicación:** la API, el proxy, PostgreSQL y Phoenix siguen solo en local.
- **Actualizar:** se regenera `dist/release/`, se repite el Prompt D sobre lo que cambie y se publica con la confirmación del usuario.
- **Retirar:** desde el panel de Vercel, borrando el proyecto `llmgate-panel`, o con `vercel remove llmgate-panel`.
