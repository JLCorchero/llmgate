# Fase 3 · Bloque B · Entregable: experimento, lectura, API, panel y publicación

- **Rama:** `fase-3b-panel`, local y sin subir. **Fecha:** 2026-12-21.
- **Estado:**
  - T7–T14 hechos (T13 y T14 son tickets visuales pedidos por el usuario);
  - `make check` y `make smoke` en verde tras el último commit;
  - panel publicado en https://llmgate-panel.vercel.app.
  - Pendientes: la auditoría, las notas privadas del proyecto y el PR a `main`, que se fusiona con visto bueno.
- **Gasto real en modelos:** T8c, 0,51 $; T8d, 0,0021 $. Ambos con autorización expresa y de una sola vez. El resto se hizo a 0 €.

## Qué se entrega
| Ticket | Pieza | Ficheros principales |
|---|---|---|
| T7 | Contrato de lectura congelado y tipos del panel | `readmodels/domain/views.py`, `contracts/`, `web/src/contract.ts` |
| T8a–T8b | Experimento de ahorro: casos y criterios registrados antes de medir, ejecución, veredicto y conciliación | `scripts/experiment.sh`, `evals/` |
| T8c | Ejecución real única: `FAIL`, 34/40 frente a 40/40, ahorro del 98,3 % | `resultado-experimento.md` |
| T8d | Sesión real de prueba: enmascarado y corte de presupuesto | `resultado-sesion-prueba.md` |
| T9 | Migración 0003, importación idempotente, export con lista blanca | `readmodels/application/`, `make import-runs`, `make export-panel` |
| T10 | API de solo lectura con errores cerrados | `src/llmgate/api/`, servicio `api` |
| T11 | Panel de una página (API local o export estático) y servicio `panel` | `web/`, `docker/panel/` |
| T12 | Auditoría de seguridad (2 pasadas, `APTO PARA PUBLICAR`), despliegue en Vercel y guía de conexión | `auditoria-seguridad-panel*.md`, `despliegue-panel.md`, `deploy/vercel.json`, `docs/guia-conexion-proyectos.md` |
| T13–T14 | Capa visual «Telemetry Glass», pestañas, filtro por proyecto y tablas sin recortes | `web/src/`, `t13-contrastes.md` |
| — | `mock-llm` sin root; lint `jsx-a11y-x` | `docker/mock-llm/Dockerfile`, `web/eslint.config.js` |

## Qué comprueba el smoke, además de lo del Bloque A
- **Export:** coincide con la base, solo con columnas de la lista blanca, y la importación es idempotente.
- **API:**
  - igual al export en las 5 secciones;
  - usa el rol lector;
  - con PostgreSQL parado, responde 503 en menos de 5 s por sección y se recupera sin reinicio;
  - sus logs no guardan IP ni valores.
- **Panel:**
  - CSP sin `unsafe-inline` y 404 en las rutas inexistentes;
  - con la API parada responde 502 o 504, y sus logs no guardan IP.

## Riesgos y límites conocidos
- **Datos de demostración:** el panel publicado es una foto estática del export del 2026-12-20; no se actualiza solo.
- **Lo simulado y lo real:** la caída de proveedor con fallback y el bloqueo de PII solo están simulados (`mock-llm`). FinRAG y CampaignPilot no se han conectado de verdad.
- **API con `docker pause`:** si se congela PostgreSQL con `docker pause`, la API tarda hasta el tiempo de espera del pool (`guia-caidas-base.md`).
- **P2 abiertos de la auditoría de seguridad:**
  - política de no retención de datos en OpenRouter antes de pasar tráfico real;
  - limpieza previa a hacer público el repositorio;
  - cabecera `Permissions-Policy`.
- **Herramientas:** no se ha ejecutado `gitleaks`; conviene hacerlo antes de abrir el repositorio.
