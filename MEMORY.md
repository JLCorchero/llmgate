# MEMORY — LLMGate (estado vivo; se sobrescribe, no se acumula · ≤ 150 líneas)

## Foto actual (2026-12-20)
- Fases 0, 1 y 2 cerradas y fusionadas en `main` (Fase 2: merge `fd61f61`). Repo privado `github.com/JLCorchero/llmgate`.
- **Fase 2 (Eval Gate):** auditoría `APROBADO CON CONDICIONES`, condiciones resueltas. Detalle en `docs/phases/fase-2/`. Demo en el PR #2 (`FAIL` 7/12): **no fusionar**.
- Canary: `openrouter/mistralai/ministral-14b-2512`. Primera línea base publicada desde `main` (12/12); el artefacto caduca a los 90 días (2027-03-18). El PR #6 ya se comparó contra ella (`PASS` 12/12); línea base vigente hasta 2027-03-20.
- Cada push a un PR que toque el gate, y cada fusión que lo toque, lanza un canary de pago (~0,0025 $).
- Copias locales previas a la limpieza del historial: ramas `backup/fase-2-pre-limpieza` y `backup/demo-pre-limpieza`.
- **Fase 3: plan v4 aprobado**, en `docs/phases/fase-3/plan.md`, ya en `main`. Dos bloques con parada entre ambos; el experimento de ahorro va en el B.
- T0b (`make check` en GitHub) fusionado en `main`. T0 hecho en la rama `fase-3a-finops`: observaciones en `docs/phases/fase-3/observaciones-t0.md`.
- ADR-004 aprobado (2026-12-20). T1 (esquema, migraciones y roles), T2 (dominio `finops`), T3a (registro por petición), T3b (caídas de la base, `docs/guia-caidas-base.md`), T4 (presupuesto por proyecto, `make project-key`), T5 (fallback completo) y T6 (trazas en Phoenix, opcional, `docs/guia-phoenix.md`) hechos. **Bloque A auditado** (`APROBADO CON CONDICIONES`, condición resuelta; `entregable-bloque-a.md`, `auditoria-bloque-a.md`) y fusionado en `main` (PR #6, `8707f91`). **Bloque B abierto** en `fase-3b-panel` (local, sin subir): T7 (contrato de lectura), T8a (casos y criterios registrados) y T8b (`scripts/experiment.sh`) hechos a 0 €. **T8c ejecutado una vez** (2026-12-20, 0,51 $): `FAIL`, pequeño 34/40 frente a 40/40 y ahorro del 98,3 % (`resultado-experimento.md`); no se repite ni se cambian casos o criterios. **T8d ejecutado** (2026-12-20, 0,002 $): todo superado (`resultado-sesion-prueba.md`). **T9 hecho**: migración 0003 (`eval_runs.experiment`), `make import-runs` (idempotente) y `make export-panel` (`dist/panel-export.json`); base local migrada e importada, con copia previa en `dist/backups/` (ignorada por Git). **T10 hecho**: API de solo lectura (servicio `api`, `127.0.0.1:8000`, rol lector, pool de 4; mismas comprobaciones HTTP en pytest y en el smoke). **T11 hecho**: panel (`web/`, servicio `panel` en `127.0.0.1:8088`, `make panel-static` para la demo). **T12, Prompt D: `APTO PARA PUBLICAR`** (0 P0, 0 P1; `prompt-d-panel.md`), sobre el artefacto `dist/release/` del commit `8035011`. **T13 hecho**: capa visual «Telemetry Glass» (tema oscuro por defecto y claro sin persistencia, franja de cifras que cuenta filas pero nunca suma importes, lint `jsx-a11y-x`; contrastes en `t13-contrastes.md`). **T14 hecho**: pestañas APG con hash en la URL, filtro por proyecto (solo filas; agregados sin filtrar y avisados), spotlight CSS y tablas sin recortes a 1024–1440 px. **UI congelada** a petición del usuario. **Prompt D, 2.ª pasada: `APTO PARA PUBLICAR`** (0 P0, 0 P1; `prompt-d-panel-2.md`) sobre `dist/release/` del commit `0aa0571`. **Desplegado** (2026-12-21) en https://llmgate-panel.vercel.app, idéntico a ese artefacto (`despliegue-panel.md`). **Bloque B auditado**: `APROBADO CON CONDICIONES` (1 P1 y 3 P2, corregidos; `auditoria-bloque-b.md`). Vercel sirve aún el artefacto anterior (P1 invisible con datos solo reales); republicar exige Prompt D sobre el cambio y confirmación. Notas de Obsidian actualizadas. **Fase 3 cerrada y fusionada en `main`** (PR #7, `5459898`, 2026-12-21). Siguiente: Fase 4 (servidor MCP de solo lectura), solo con visto bueno del usuario. Pendiente opcional: republicar la demo con la corrección de la franja, repitiendo antes la auditoría de seguridad sobre el cambio. Vercel, push y merge solo con OK del usuario. Para usar modelos reales: `COMPOSE_FILE=docker-compose.yml:docker-compose.experiment.yml`; al acabar, recrear `litellm` con la configuración normal. El panel debe avisar de que las pérdidas solo constan en logs y tolerar presupuestos sin actividad. Cada fusión necesita visto bueno; el gasto real de T8c y T8d, confirmación expresa.
- Informes `eval-report` de la Fase 2 (8) y primera línea base guardados en `docs/phases/fase-2/informes/`, con manifiesto.
- OpenRouter: saldo de 13 $ antes de T8c (2026-12-20, dato del usuario), que gastó ~0,51 $. Clave local con límite de 6 $. Cualquier gasto real nuevo necesita su propia autorización.
- Bloqueado sin visto bueno: merges a `main`, reescribir historial, recarga de OpenRouter.

## Reglas clave (resumen; la fuente es AGENTS.md)
- SDD + TDD v2.3.7: rojo por aserción → revisión → verde; 2 commits por ticket; commits sin nombres de agentes ni modelos.
- Rutas protegidas (solo Orquestador): SPEC/AGENTS/MEMORY, `prompts/`, `policies/`, `evals/`, `src/llmgate/api/schemas.py`, `docs/adr/`, dependencias.
- Rutas de infraestructura (worker solo si el ticket lo declara): `litellm/`, `docker/`, `docker-compose*.yml`, `migrations/`, `.github/workflows/`.
- Solo el Orquestador escribe en Obsidian (2 notas de LLMGate). `Pagos infraestructuras.md` es de solo lectura.

## Invariantes
- 0 € en local · coste mensual marginal 0 € · tope global del portfolio ≤ 40 €/mes.
- Sin Streamlit, Langfuse, Grafana, K8s, Azure, Locust ni caché semántica.
- Nunca texto con PII hacia el proveedor ni en logs, trazas o BD.
- Canary: máximo 12 casos en total, ≤ 0,10 $/ejecución (LiteLLM + cortacircuitos propio); dataset completo solo en manual/pre-release.
- Guardrail con `default_on: true`; `turn_off_message_logging: true`; `num_retries: 0`.

## Decisiones tomadas (usuario, 2026-12-17)
- Nombre: **LLMGate** (repo `llmgate`, paquete `llmgate`). El directorio local sigue siendo `LLMOps liger`.
- Panel: React + API de solo lectura en local; versión estática con datos reales exportados en Vercel Hobby para la demo pública.
- Canary en CI: modelo pequeño estable de pago vía bolsa OpenRouter con tope duro por ejecución (≤ 0,10 $); `:free`/Groq solo en local y en tests de fallback. Fallo de red/cuota = `INCONCLUSIVE`, separado de regresión.
- Repo privado hasta el cierre (cierre público híbrido v2.3.7 + Prompt D).
- Rutas protegidas en modo mixto (ver Reglas clave).
- Bolsa OpenRouter (~3,32 $): experimento de ahorro ≤ 2 $; **recarga de 4–5 $ antes de la Fase 3** con confirmación previa.
- `ES_PHONE`: se exige `+34` o contexto (prioridad 0 FP).
- Canary: tope total de 12 casos por PR.

## Decisiones de diseño (ADR-001/002 aceptados)
- **Fases 2–4 (usuario, 2026-12-17):** Arquitectura Hexagonal ligera + DDD ligero + SOLID sin sobreingeniería y **sin refactorizar Fase 1**: dominio puro sin red ni BD (cortacircuitos de coste, veredicto PASS/FAIL/INCONCLUSIVE, agregaciones, reglas de presupuesto); puertos pequeños con `typing.Protocol` (cliente LLM del Eval Gate, repositorio de lectura de PostgreSQL) con adaptador real + fake en memoria; casos de uso de lectura compartidos por API FastAPI, export estático (Vercel) y servidor MCP. Se incorpora al plan de Fase 2 (con pre-revisión de Neon `high`).
- Guardrail propio en proceso con `spacy.blank("es")` e imagen derivada `docker/litellm.Dockerfile`.
- Dos bases en una instancia PostgreSQL: `litellm` (Prisma) y `llmgate` (Alembic); `budgets` guarda `key_alias`, nunca la clave.
- Presupuesto aplicado por LiteLLM (`max_budget` + `fail_closed_budget_enforcement`); en CI, además, cortacircuitos propio.
- Umbrales: recall DNI/NIE/IBAN ≥ 0,95; CIF/PHONE/EMAIL ≥ 0,90; precision ≥ 0,95; F1 ≥ 0,93; 0 FP en hard negatives.
- Gate: códigos 0/1/2 (PASS/FAIL/INCONCLUSIVE). NER de nombres fuera de v1.

## Fases
- Fase 0 · diseño y esqueleto — cerrada
- Fase 1 · PII España — cerrada y fusionada
- Fase 2 · Eval Gate en CI — cerrada y fusionada
- Fase 3 · FinOps, fallback, Postgres, Phoenix y panel (re-evaluar módulo UI con Prompt A)
- Fase 4 · Mini servidor MCP + cierre público

## Pendientes
- Carril rápido: aviso de soporte 0 en `pii_eval`; NIE `X0000000`; `hard_negative_fp` mostrado como pp en el informe.
- Decidir: `pyproject.toml`/`uv.lock` como disparadores del gate.
- Auditoría del Bloque A: el workflow de T0b y T0 los escribió el Orquestador; revisarlos con especial atención.
- Vigilar la tasa de falsos rojos del canary (varía entre ejecuciones con `temperature: 0`).
- Al hacer público el repo: activar `eval-gate` como check obligatorio (D6) y revisar el supuesto del secreto.
- Pre-release: `eval-full.yml` y su dataset (D2-b).

## Datos técnicos no evidentes
- Alias de clave: `<proyecto>` o `<proyecto>--<procedencia>`; otro formato es `unassigned`. Aviso de presupuesto al 80 % (usuario, 2026-12-20).
- Los roles de `llmgate` se crean solo en el primer arranque del volumen de PostgreSQL. El smoke usa puertos propios y convive con el entorno local.
- LiteLLM: el cliente elige `litellm_call_id` y `trace_id`; cada petición tiene un solo aviso final (`success` o `post_call_failure`); con PostgreSQL parado da 503 a los pocos segundos, también sin presupuesto.
- `mako` y `greenlet` van alineados con la imagen solo en `uv.lock`; al regenerarlo, usar `uv lock -P mako==1.4.2 -P greenlet==3.5.0`.
- LiteLLM 1.114.0 no limpia las claves `litellm_*` del cliente en `metadata`; sin `model_info` con precios se salta la reserva de presupuesto; `BudgetExceededError` es HTTP 422.
- `gpt-4.1-nano` en OpenRouter solo lo sirve Azure, cuyo filtro bloquea los casos de inyección.
- Deps de la imagen en `docker/requirements-pii.txt` (regenerar desde `uv.lock`); política en la imagen vía `LLMGATE_PII_POLICY`.
- macOS Intel: sin `presidio-anonymizer` ni `litellm[proxy]` en local; el proxy completo solo corre en la imagen Linux.
- Presidio: el contexto requiere el componente spaCy `lower_lemma` (anexo de ADR-002).

## Comandos
- `make check` · `make smoke` · `make help`
