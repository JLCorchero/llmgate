# Fase 3 · Bloque A · Entregable — Coste, presupuesto, fallback y trazas

- **Rama:** `fase-3a-finops` · **Fecha:** 2026-12-20
- **Estado:** T0–T6 hechos (T0b ya estaba en `main`). `make check` y `make smoke` en verde. Auditoría: **APROBADO CON CONDICIONES** (0 P0), con el P1 corregido (`auditoria-bloque-a.md`). Pendiente del visto bueno para fusionar.
- **Gasto en modelos durante el desarrollo:** 0 €.

## Qué se entrega
| Ticket | Pieza | Ficheros principales |
|---|---|---|
| T0 | Observaciones del proxy real, fallback mínimo, ADR-004 | `observaciones-t0.md`, `docs/adr/ADR-004-persistencia-telemetria.md` |
| T1 | Base `llmgate`, migraciones y roles de lectura y escritura | `migrations/`, `docker/postgres-init/` |
| T2 | Dominio: atribución, evento y presupuesto | `src/llmgate/finops/domain/` |
| T3a | Una fila por petición, sin textos; logs de error redactados | `finops/application/`, `finops/adapters/litellm_logger.py` |
| T3b | Caídas de la base y recuperación | `scripts/smoke_outage.py`, `docs/guia-caidas-base.md` |
| T4 | Clave y presupuesto por proyecto | `make project-key`, `scripts/smoke_budget.py` |
| T5 | Fallback completo | `docker/mock-llm/`, `scripts/smoke_fallback.py` |
| T6 | Trazas en Phoenix local, opcional | `finops/adapters/phoenix_tracer.py`, `docs/guia-phoenix.md` |

## Qué comprueba el smoke (proveedor simulado)
- **Presupuesto:** al agotarse, 422 sin llamar al proveedor; el otro proyecto sigue funcionando. El gasto registrado coincide con el de LiteLLM.
- **Fallback:** responde el secundario ante un 503, una respuesta colgada y un puerto cerrado. La PII sigue enmascarada o bloqueada.
- **Trazas:** 67 trazas para 67 filas, solo con los campos previstos. Con Phoenix parado, las peticiones responden igual.
- **Base caída:** el proxy rechaza con 503 en vez de gastar sin control y se recupera sin reiniciar.

## Riesgos y límites conocidos
- Todo está medido con el proveedor simulado: no hay todavía gasto ni fallos reales (T8c y T8d, Bloque B).
- Los eventos perdidos solo se ven en los logs. Los que estén a medio guardar al vencer el cierre se cuentan como perdidos aunque lleguen después.
- «Fallback y corte del secundario» solo tiene tests unitarios.
- El proxy usa el secreto de administración de Phoenix: aceptable solo porque Phoenix escucha en `127.0.0.1`.
- `protobuf` difiere entre local (7.37) y la imagen (5.29).
