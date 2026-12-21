# Fase 3 · Encargo de pre-revisión del plan — revisor independiente (`high`)

> Worker nuevo, sesión limpia y **solo lectura** sobre la rama `fase-3-plan`. Se lanza cuando haya cuota.

Actúa como Auditor estricto del protocolo SDD + TDD de este repositorio, en modo ESTRICTAMENTE SOLO LECTURA. No modifiques ficheros, no hagas commits, no leas `.env` y no ejecutes nada que llame a un modelo o gaste.

Lee `AGENTS.md`, `SPEC.md`, las notas de estado, `docs/adr/ADR-001-stack-coste-litellm.md` (incluida la enmienda), `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md` y `docs/phases/fase-3/plan.md`. Contrasta el plan con `litellm/config.yaml`, `docker-compose.yml`, `src/llmgate/pii/`, `src/llmgate/gate/` y el código de LiteLLM 1.114.0 instalado en `.venv`.

Pre-revisa el plan antes de abrir ningún ticket:
1. Responde una por una a las preguntas de la sección «Preguntas para la pre-revisión independiente».
2. Cuestiona D2, D3 y D4: no son decisiones cerradas. Para cada una, di si la mantendrías, el mejor argumento en contra y una alternativa concreta.
3. Comprueba que cada criterio de aceptación se puede verificar, tiene casos negativos y de frontera, y no necesita red ni gasto dentro de `make check`.
4. Busca dependencias mal ordenadas, tickets demasiado grandes, trabajo que sobra y contradicciones con las invariantes, la SPEC o los ADR.
5. Distingue lo que has comprobado en el código de lo que supones.

Formato obligatorio:
- **Veredicto:** `APROBADO` | `APROBADO CON CONDICIONES` | `BLOQUEADO`.
- Hallazgos `P0/P1/P2` × `aplicable-directo` / `escalar`, cada uno con fichero, sección, evidencia, impacto y arreglo mínimo.
- Respuestas a las preguntas y a D2, D3 y D4.
- 2–3 preguntas de desafío.
- Nunca un «todo bien» sin mejoras.

Entrega solo el informe, en español, con `worker_done`.
