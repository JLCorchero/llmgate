# Fase 3 · T12 · Despliegue del panel en Vercel

- **Fecha:** 2026-12-21, con confirmación expresa del usuario.
- **URL de producción:** https://llmgate-panel.vercel.app (proyecto `llmgate-panel`, Vercel Hobby, 0 €).
- **Primera publicación:** exactamente `dist/release/`, del commit `0aa0571`, auditado en la segunda pasada de la auditoría de seguridad (`auditoria-seguridad-panel-2.md`). Se usó `vercel` 69.6.1 fijado con `npx`, desde una copia que tenía las mismas huellas.
- **Comprobado tras publicar:**
  - `index.html`, `panel-export.json` y los dos ficheros de `assets/` son idénticos a `dist/release.sha256`;
  - CSP, `nosniff`, `no-referrer` y `X-Frame-Options: DENY` activos;
  - `/no-existe.json`, `/api/v1/costs` y `/vercel.json` devuelven 404;
  - el panel carga los datos bajo la CSP real.
- **Fuera de la publicación:** la API, el proxy, PostgreSQL y Phoenix siguen solo en local.
- **Actualizar:** se regenera `dist/release/` y `dist/release.sha256` (con la línea `# commit <sha>`), `make release-check` comprueba sin red las huellas, `vercel.json`, el contrato del export y que una compilación limpia reproduce el artefacto; se repite la auditoría de seguridad sobre lo que cambie y se publica con la confirmación del usuario.
- **Retirar:** desde el panel de Vercel, borrando el proyecto `llmgate-panel`, o con `vercel remove llmgate-panel`.
- **Republicación del cierre público:** el artefacto nuevo de `dist/release/` (huellas en `dist/release.sha256`, commit `1af2585`) añade la cabecera `Permissions-Policy` y la corrección de la franja de cifras. Se publica tras la auditoría de seguridad del cierre (`docs/phases/cierre/`).
