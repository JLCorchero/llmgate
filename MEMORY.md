# MEMORY — LLMGate (estado vivo; se sobrescribe, no se acumula · ≤ 150 líneas)

## Foto actual (2026-12-21)
- Fases 0–3 cerradas y fusionadas en `main` (Fase 3: PR #6 `8707f91` y PR #7 `5459898`; regla de commits: PR #8 `b33272e`). Repo privado `github.com/JLCorchero/llmgate`. Detalle de cada fase en `docs/phases/`.
- **Fase 4 (servidor MCP de solo lectura): hecha en `fase-4-mcp`, local y sin subir.** ADR-005 aceptado. T0 (SDK `mcp==2.3.0`), T1 (contrato `contracts/mcp-tools.json`), T2 (servidor `stdio`, fuentes PostgreSQL y `--export`) y T3 (servicio `mcp` en Compose, `scripts/smoke_mcp.py`, `docs/guia-mcp.md`). Auditoría: `APROBADO CON CONDICIONES` (0 P0, 4 P1, 4 P2), resuelta en `9e9b202` (`docs/phases/fase-4/auditoria.md`). `make check` y `make smoke` en verde. **Siguiente: push y PR a `main`, solo con visto bueno.** Después, el cierre público, que es otra fase y necesita visto bueno para abrirse.
- **Panel publicado** en https://llmgate-panel.vercel.app (artefacto auditado de `0aa0571`). No incluye la corrección de la franja de cifras (invisible con datos solo reales); republicar exige auditoría de seguridad sobre el cambio y confirmación.
- Demo del Eval Gate en el PR #2 (`FAIL` 7/12): **no fusionar**. Línea base del canary vigente hasta 2027-03-20; cada push o fusión que toque el gate lanza un canary de pago (~0,0025 $).
- Experimento de ahorro ejecutado una vez (T8c, 0,51 $, `FAIL` 34/40 frente a 40/40, ahorro del 98,3 %): no se repite ni se cambian casos o criterios.
- OpenRouter: clave local con límite de 6 $ (quedan ~5,49 $). Cualquier gasto real necesita su propia autorización; recargas, confirmación.
- Bloqueado sin visto bueno: push, merges a `main`, despliegues en Vercel, reescribir historial y abrir una fase nueva.
- Para usar modelos reales: `COMPOSE_FILE=docker-compose.yml:docker-compose.experiment.yml`; al acabar, recrear `litellm` con la configuración normal.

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
- Fase 3 · FinOps, fallback, Postgres, Phoenix y panel — cerrada y fusionada
- Fase 4 · Mini servidor MCP — hecha, pendiente de PR
- Cierre público — pendiente (fase aparte)

## Pendientes
- Carril rápido: aviso de soporte 0 en `pii_eval`; NIE `X0000000`; `hard_negative_fp` mostrado como pp en el informe.
- Decidir: `pyproject.toml`/`uv.lock` como disparadores del gate.
- Smoke intermitente en el paso 11 (logs de `litellm` sin el evento de auditoría; el driver `local` de Docker rota logs): investigar o capturar de forma determinista antes del cierre público.
- Antes del cierre público: `gitleaks` bloqueante, jerga en 5 mensajes de commit de `main`, `Permissions-Policy`, `make release-check` y no retención de datos en OpenRouter.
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
- MCP: servidor de bajo nivel (`mcp.server.lowlevel.Server`), no `MCPServer`: este acepta argumentos extra y escribe trazas en `stderr`. Entradas con `strict=True`. `cryptography<49` en `[tool.uv]` porque desde la 49 no hay wheels para macOS Intel.
- MCP en un cliente: indicar siempre la carpeta del repo (`--project-directory` en Docker, `--directory` en `uv run`).

## Comandos
- `make check` · `make smoke` · `make help`
