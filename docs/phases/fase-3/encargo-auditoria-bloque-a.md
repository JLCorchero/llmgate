# LLMGate · Fase 3 · Auditoría de cierre del Bloque A

Repo: directorio actual, rama `fase-3a-finops`. Alcance: `git diff main...HEAD` (T0 a T6). Sesión limpia: no has participado en este código.

## Reglas
- SOLO LECTURA del repo. No edites, no hagas commit, push, merge ni cambies de rama (tampoco `git stash` ni `git checkout`). Para ver un commit anterior usa `git show`.
- NO leas `.env` ni imprimas secretos. No escribas fuera del repo, salvo copias temporales que necesites para probar mutaciones, en un directorio nuevo creado con `mktemp -d` que borras al terminar.
- Puedes ejecutar `make check` y `pytest`, sin cambiar nada del repo. NO ejecutes `make smoke`, Docker ni llamadas de red: los contenedores en marcha son del usuario. El smoke ya se ejecutó en verde sobre `db505f5`.
- Coste: 0 €. Responde en español.

## Lee
`AGENTS.md`, `SPEC.md`, `docs/phases/fase-3/plan.md` (reglas comunes y Bloque A), `docs/adr/ADR-003-arquitectura-hexagonal-fases-2-4.md`, `docs/adr/ADR-004-persistencia-telemetria.md`, `docs/phases/fase-3/observaciones-t0.md`, las guías `docs/guia-caidas-base.md` y `docs/guia-phoenix.md`, y el diff completo.

## Qué comprobar
1. **Criterios:** para cada CA de T0 a T6, dónde está la prueba (fichero y test o paso del smoke) y si caería al romper lo que protege. Señala los CA sin prueba real o con una prueba que no puede fallar.
2. **TDD:** cada ticket tiene un commit `test(...)` anterior a su `feat(...)`, y los tests no se relajaron después. Compara con `git diff` los tests entre el rojo y el verde.
3. **Privacidad:** ningún mensaje, respuesta, error en bruto, cabecera, IP, `user`, metadato o clave llega a las bases, los logs o Phoenix. Busca caminos que el smoke no recorre: excepciones poco comunes, streaming, embeddings, identificadores elegidos por el cliente, nombres de modelo o alias maliciosos.
4. **Dinero:** el tope lo corta LiteLLM, sin camino que lo evite; `num_retries: 0`; ninguna clave activa sin presupuesto registrado; un coste desconocido nunca cuenta como 0.
5. **Concurrencia y cierre:** `tracker.py`, `recorder.py`, `litellm_logger.py` y `phoenix_tracer.py`: pérdidas sin contar, dobles conteos, bloqueos del bucle de eventos, interbloqueos, orden y tiempo del cierre (LiteLLM da 5 s).
6. **Infraestructura:** Compose, migraciones, roles y permisos, puertos, secretos por defecto, imágenes por digest, `default_on` y `turn_off_message_logging` intactos en las dos configuraciones.
7. **Arquitectura y YAGNI:** capas de ADR-003, código o configuración sin uso, y lo que convenga podar antes del Bloque B.
8. **Documentación:** si las guías y las órdenes que proponen son correctas y seguras.

## Revisión independiente prioritaria
Lo siguiente lo escribió o corrigió quien coordina, sin otra revisión. Míralo con más detalle:
- T0 y T0b completos, y todos los tests en rojo de T3b.
- T3a.2: la detección del stream cortado por el proveedor (`_is_mid_stream_cut`, `_interrupted_notice`) y la pérdida de un lote por una excepción inesperada.
- T3b: la espera del intento de escritura fallido en `scripts/smoke_outage.py`.
- T4: `proxy_catalog.py` y el tope de la prueba de presupuesto, que se subió a 10 llamadas con `max_tokens: 1` porque la reserva previa rechazaba la primera petición.
- T5: el margen de la pausa y el filtro de errores de conexión de `mock-llm`.
- T6: los tests de pérdidas, de cola llena y de variables `OTEL_*` hostiles.

Limitaciones ya conocidas: «fallback y corte del secundario» solo tiene tests unitarios; los descartes por cola llena de Phoenix se cuentan al cerrar; `protobuf` es 7.37 en local y 5.29 en la imagen; el proxy usa el secreto de administración de Phoenix. Di si alguna te parece inaceptable.

## Formato de la respuesta (en `worker_done`)
1. **Veredicto:** `APROBADO`, `APROBADO CON CONDICIONES` o `BLOQUEADO`.
2. **Hallazgos** `P0`/`P1`/`P2`, cada uno con `aplicable-directo` (código no protegido, sin relajar tests) o `escalar`, fichero y línea, el fallo concreto que provoca, cómo lo has comprobado y el arreglo mínimo. Separa lo comprobado de lo que supones.
3. **Tabla de CA** con la prueba de cada uno y los huecos.
4. **Comprobaciones ejecutadas** con su resultado, y lo que no has podido comprobar.
5. **De 2 a 3 preguntas de desafío** sobre el diseño.

Un «todo bien» sin mejoras no es una respuesta válida, y tampoco inventar hallazgos para rellenar.
