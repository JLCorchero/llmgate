# LLMGate

Capa fina de LLMOps sobre **LiteLLM Proxy** para operar en producción proyectos con LLM (FinRAG y CampaignPilot):

1. **Filtrado de PII para España** (Microsoft Presidio) con validación matemática real (DNI/NIE, IBAN ES, CIF, teléfonos `+34`, emails) antes de enviar texto a un proveedor externo.
2. **Eval Gate en CI:** prompts versionados en YAML, gate determinista + *canary* acotado con tope de gasto, diff de métricas en el PR y check en rojo si la calidad cae. [Demo: un prompt peor deja el gate en rojo](https://github.com/JLCorchero/llmgate/pull/2).
3. **Coste, presupuesto duro, fallback y observabilidad:** tokens, coste y latencia por proyecto, presupuestos con corte, fallback verificado, PostgreSQL + Alembic, OpenTelemetry + Phoenix y un mini-panel en React.
4. **Mini servidor MCP** de solo lectura sobre gasto, evaluaciones y bloqueos PII.

> **Estado:** Fases 0, 1 y 2 cerradas. Fase 3 en curso: coste, presupuesto, fallback y trazas hechos; falta el panel. Ver `SPEC.md` y `docs/adr/`.

## Comandos
```bash
make check   # lint + formato + tests + estructura (sin red, 0 €)
make smoke   # smoke real determinista
```

## Reproducibilidad
Todo corre en local con `docker compose` a 0 €. Copia `.env.example` a `.env` y rellena solo lo que necesites; los tests no hacen red.
