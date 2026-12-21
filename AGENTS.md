# AGENTS.md — LLMGate

Guía breve para cualquier persona o agente que contribuya a este repositorio.

## Proyecto
Capa fina de LLMOps sobre LiteLLM Proxy: filtrado de PII española, Eval Gate en CI y control de coste, presupuesto y fallback. Índice en `SPEC.md`; decisiones en `docs/adr/`.

## Reglas
1. **0 € en local:** `make check` (lint, formato, tests, estructura y panel) no hace red ni gasta. `make smoke` levanta el entorno real con un proveedor falso local.
2. **Privacidad:** ningún texto con PII sin filtrar sale hacia un proveedor; el texto original nunca se registra. Datasets solo sintéticos.
3. **Cero secretos** en Git: `.env` no se versiona y no se imprime; `.env.example` solo lleva nombres.
4. **TDD:** cada cambio de comportamiento llega con un test que falla sin él; los límites y topes llevan un caso negativo de frontera.
5. **Contratos congelados:** `contracts/`, `src/llmgate/api/schemas.py`, `src/llmgate/readmodels/domain/views.py` y `web/src/contract.ts` solo cambian con su test de contrato y una decisión registrada.
6. **Evaluación pre-registrada:** `policies/` y `evals/` no se ajustan contra el split `test` ni tras medir.
7. **Infraestructura:** en `litellm/`, `docker/` y `docker-compose*.yml` se mantienen `default_on: true`, `turn_off_message_logging: true`, `num_retries: 0` y versiones fijadas.
8. **Coste en CI:** tocar prompts, políticas, evaluación o el gate lanza un canary de pago con tope de 0,10 $; no lo provoques sin necesidad.
9. **Alcance:** sin caché semántica, Locust, Grafana, Kubernetes, Langfuse ni Streamlit; no se reimplementa el enrutado de LiteLLM.

## Flujo
- Español en documentación, comentarios y commits; inglés en identificadores.
- Commits pequeños con mensaje técnico; cada PR pasa `check` y `eval-gate`.
