# Fase 3 · Coste, presupuesto, fallback y panel: plan (borrador v3.2, congelado)

- **Estado:** borrador del 2026-12-18, v3 revisada por el usuario y con sus ajustes. **Congelado hasta el informe de Neon `high`**; después necesita el visto bueno. Hasta entonces no se abren tickets, no se implementa y no se gasta.
- **Fuentes:** SPEC §P3, ADR-001, ADR-003, encargo del usuario y revisión de la v2 (2026-12-18).
- **Reparto:** dos bloques, cada uno con rama, auditoría, fusión y parada con visto bueno. El experimento de ahorro va en el Bloque B.

## Cambios de la v3
1. La configuración mínima de fallback pasa a T0: ya la necesita su CA2, además de T3 y T4.
2. El fallo de la base `llmgate` y la caída de PostgreSQL entero se tratan y se prueban por separado (T3).
3. El Prompt D es una puerta obligatoria antes del despliegue (T12).
4. El experimento exige un 50 % de ahorro, puntúa 2 de 3 repeticiones y queda en `llm_events` como real (T8).
5. Nuevo ticket T0b: `make check` en GitHub, sin secretos ni modelos.
6. Los informes `eval-report` disponibles ya están guardados en `docs/phases/fase-2/informes/`.

### Ajustes de la v3.1
- T8 permite relanzar una repetición que falle por el proveedor, con límites y dejando constancia.
- D2, D3 y D4 quedan abiertas a lo que encuentre la pre-revisión.
- ADR-004 se sitúa entre T0 y T1.

### Aclaración de la v3.2
- T8 separa el coste contabilizado para el tope (peor caso) del coste registrado en `llm_events` (nulo si no se conoce).

## Antes del primer ticket
1. Pre-revisión de este plan con Neon `high`.
2. Contraste del Prompt A con Neon `medium`, en otro worker.
3. Visto bueno del usuario al plan, con las correcciones que salgan de la pre-revisión.

**ADR-004 (persistencia y telemetría) no va aquí:** se redacta después de T0, con lo que se observe, y se aprueba antes de T1.

## Prompt A · Módulo UI/Frontend (evaluación provisional)
- **Añadir, solo en el Bloque B: módulo UI/Frontend.** El TDD de Python no detecta un panel roto o ilegible. Cambio mínimo: lint, tipos y build en `make check`, más una revisión visual en navegador al cerrar.
- **Añadir, solo en el Bloque B: contrato API ↔ Frontend.** Se podó cuando no había panel. Ahora la API, el export y los tipos TypeScript pueden divergir; basta un test de deriva.
- **Podar:** regresión visual automática, Storybook y tests de extremo a extremo. Es una sola página de lectura.
- `AGENTS.md` se actualiza con esto al abrir el Bloque B, si Neon no lo rebate.

## Reglas comunes
- No se refactoriza la Fase 1 ni se rompen los contratos y tests de la Fase 2.
- `finops/` y `readmodels/` siguen ADR-003: dominio puro, puertos `Protocol` pequeños y fakes en memoria. El test de arquitectura se amplía a ambos.
- `make check` sigue sin red, sin Docker y a 0 €. Lo que necesite PostgreSQL o el proxy se prueba en `make smoke`.
- Nunca se guardan ni se trazan mensajes, respuestas, texto de errores, cabeceras, IP ni claves. De un error solo queda una categoría cerrada.

## Bloque A · Coste, presupuesto, fallback y trazas (`fase-3a-finops`)

### T0 · Verificaciones, dependencias y fallback mínimo (Orquestador)
- CA1: SQLAlchemy 2, Alembic y el driver de PostgreSQL quedan fijados e instalan en macOS Intel con Python 3.12 y en la imagen del proxy con 3.13.
- CA2: con el proxy real y `mock-llm` queda documentado qué recibe un callback propio en cinco casos: éxito, error del proveedor, fallback, rechazo por presupuesto (422) y bloqueo de PII.
- CA3: se decide cómo llega el evento de PII a la base sin tocar la lógica del guardrail. Hoy `AuditEvent` no lleva proyecto ni identificador de petición; si no se pueden obtener sin refactor, `pii_events` se guarda sin proyecto y el panel lo indica.
- CA4: se comprueba qué atributos envía a Phoenix la integración de LiteLLM con `turn_off_message_logging`. Si incluye contenido o errores en bruto, se usa un exportador propio con lista blanca.
- CA5: `litellm/config.yaml` declara un modelo primario y uno secundario, ambos en `mock-llm`, con precio y un único fallback. `mock-llm` puede devolver 503 en el primario, y el smoke comprueba que responde el secundario.
- CA6: se observa qué hace LiteLLM cuando PostgreSQL está parado: código de respuesta, efecto de la caché de claves y recuperación al volver.

**Después de T0 y antes de T1:** ADR-004 redactado y aprobado por el usuario.

### T0b · `make check` en GitHub
- CA1: un workflow propio ejecuta `make check` en cada PR y en cada push a `main`, también si solo cambia documentación.
- CA2: no usa secretos ni llama a modelos, solo tiene `contents: read` y sus acciones van fijadas por SHA. Un test lo comprueba.
- CA3: la red se usa solo para instalar las dependencias fijadas; un fallo de lint, formato o test deja el check en rojo.
- CA4: es independiente de `eval-gate` y no lanza el canary.
- CA5: en el Bloque B incorpora Node para las comprobaciones de `web/`.

### T1 · Esquema y migraciones
- CA1: Alembic crea `budgets`, `eval_runs`, `llm_events` y `pii_events` solo en la base `llmgate`; se niega a ejecutarse contra `litellm`.
- CA2: `upgrade`, `downgrade` y `upgrade` funcionan en el PostgreSQL del smoke, y el esquema coincide con los modelos.
- CA3: importes en `Numeric`, fechas en UTC, estados con restricción y valores negativos rechazados.
- CA4: un test falla si aparece una columna fuera de la lista aprobada. `budgets` guarda `key_alias`, nunca la clave.
- CA5: las cuatro tablas distinguen `real` y `simulated` con un campo `origin` obligatorio, sin valor por defecto.
- CA6: `eval_runs` distingue el Eval Gate del experimento de ahorro.
- CA7: hay dos roles: uno de escritura para el registro y otro que solo puede leer. Un intento de escritura con el segundo falla en el smoke.
- CA8: en local los datos sobreviven a recrear los contenedores; el smoke sigue usando una base efímera.

### T2 · Dominio `finops`
- CA1: el evento se construye desde una lista blanca; una clave desconocida o un texto libre no pasa.
- CA2: el proyecto sale del alias de la clave virtual, nunca de metadatos enviados por el cliente. Alias desconocido: `unassigned`.
- CA3: coste desconocido se guarda como nulo y se cuenta aparte; nunca como 0.
- CA4: el estado del presupuesto (`ok`, `warning`, `exceeded`) tiene tests justo antes, en y justo después de cada límite.
- CA5: `origin` se deduce del modelo configurado, no de la petición: `mock-llm` es `simulated` y un proveedor externo es `real`.

### T3 · Registro por petición
- CA1: cada petición deja un evento con proyecto, modelo pedido y servido, tokens, coste, latencia, estado y fallback usado.
- CA2: una petición con fallback cuenta una sola vez y conserva el fallo del primario como categoría. Repetir el callback no duplica filas.
- CA3a: **falla solo la base `llmgate`** (PostgreSQL y `litellm` siguen activos): la petición se sirve igual. La cola es acotada, y los eventos perdidos se cuentan y se avisan sin contenido.
- CA3b: **cae PostgreSQL entero:** LiteLLM puede rechazar la petición por `fail_closed_budget_enforcement`, porque no puede verificar el gasto. No se relaja ese ajuste ni se promete disponibilidad. El resultado esperado se fija con lo observado en T0-CA6.
- CA3c: el smoke provoca los dos casos por separado y comprueba que el registro vuelve a funcionar al recuperarse la base. Una guía corta documenta la diferencia.
- CA4: con PII en el mensaje y en el error del proveedor, ni la base ni los logs contienen el original.
- CA5: streaming y embeddings también se registran.

### T4 · Presupuesto por proyecto
- CA1: un script crea la clave virtual con su tope y periodo, y registra el presupuesto; si falla un paso, no deja una clave activa sin registrar.
- CA2: en el smoke, un proyecto agota su tope y recibe 422 sin que la petición llegue a `mock-llm`; otro proyecto sigue funcionando.
- CA3: el rechazo queda registrado como `budget_exceeded` y no activa el fallback configurado en T0.
- CA4: un test falla si un modelo de la configuración no tiene precio, porque sin precio LiteLLM omite la reserva previa.
- CA5: en el smoke, el gasto de `llm_events` coincide con el que registra LiteLLM para la misma clave.

### T5 · Fallback completo y contratos
- CA1: sobre la configuración de T0, con el primario caído (503, timeout y conexión rechazada), el 100 % de los casos los sirve el secundario.
- CA2: `mock-llm` recibe exactamente una llamada al primario y una al secundario: `num_retries: 0` es efectivo.
- CA3: `response_format`, `tools` y `tool_choice` llegan idénticos al secundario, y la respuesta estructurada y la llamada a herramienta se validan.
- CA4: el secundario recibe el texto ya enmascarado; un bloqueo de PII no activa el fallback.
- CA5: si caen los dos, el cliente recibe un error claro y queda un solo evento fallido.

### T6 · Trazas en Phoenix local
- CA1: Phoenix entra en Compose con la imagen fijada por digest y accesible solo desde `127.0.0.1`.
- CA2: cada petición produce una traza con modelo, tokens, coste, latencia, estado y fallback.
- CA3: el smoke consulta Phoenix y falla si encuentra el texto de prueba, el DNI sintético o un error en bruto.
- CA4: con Phoenix apagado, el proxy sigue sirviendo.

**Cierre A:** `make check`, `make smoke`, auditoría con Neon `medium`, documentación, Obsidian y **parada**.

## Bloque B · Experimento, lectura, API, panel y export (`fase-3b-panel`)

### T7 · Contrato congelado (Orquestador)
- CA1: `readmodels/` define los DTO y casos de uso que compartirán API, export y, en la Fase 4, MCP. El MCP no se adelanta.
- CA2: `schemas.py`, el OpenAPI y el JSON Schema del export se aprueban y se confirman en Git antes de implementar.
- CA3: los tipos TypeScript se generan del contrato, y `make check` falla si divergen.
- CA4: las dependencias de `web/` quedan fijadas con su lockfile. `make check` las usa ya instaladas y no las descarga.

### T8 · Experimento de ahorro (gasto real)
- CA1: antes de medir se confirman en Git los casos (40 sintéticos, distintos del canary y de `test`), los dos modelos, sus precios y los criterios.
- CA2: cada caso se repite 3 veces por modelo, con puntuación determinista, y se supera si acierta al menos 2.
- CA3: **calidad:** el modelo pequeño supera al menos 36 de 40 casos (90 %) y como mucho 2 menos que el grande (5 puntos).
- CA4: **ahorro:** el coste medio por caso del modelo pequeño es al menos un 50 % menor, medido con el coste real de las repeticiones puntuadas. El gasto de los intentos fallidos se publica aparte. También se indica cuántos casos sueltos no llegan a ese 50 %.
- CA5: el resultado es favorable solo si se cumplen calidad y ahorro. Los límites tienen tests justo por encima y por debajo.
- CA6: todas las peticiones pasan por el proxy, con el guardrail activo. **Cada intento**, también los fallidos y los relanzados, deja su propio evento `real` en `llm_events`. Al terminar, el número de eventos debe cuadrar con el de intentos, y la suma de costes **conocidos** con la de LiteLLM para esos mismos intentos; si no, el resultado es `INCONCLUSIVE`. Los intentos sin coste conocido quedan fuera de esa comparación y se publican aparte.
- CA7: los modelos del experimento no tienen fallback, para no mezclar respuestas. Si una petición falla por el proveedor (429, 5xx, timeout o red), el script puede relanzar **solo esa repetición, hasta 2 veces**. `num_retries` sigue en 0: el relanzamiento es explícito y visible.
- CA7b: nunca se relanza una respuesta ya puntuada, aunque falle la prueba. Un bloqueo del filtro de contenido cuenta como repetición fallida, igual que en el canary. Un rechazo por presupuesto o por PII no se relanza.
- CA7c: un fallo del proveedor no cuenta como fallo de calidad. Si tras los relanzamientos falta alguna repetición, el resultado es `INCONCLUSIVE`. Un timeout resuelto al relanzar no lo deja así por sí solo, aunque su coste no se conozca.
- CA8: tope total de 2 $ con clave virtual y cortacircuitos propio, **relanzamientos incluidos**. Un intento sin coste conocido, como un timeout, cuenta por su peor caso **solo para el cortacircuitos y el tope**; en `llm_events` su coste queda nulo, como exige T2-CA3. Antes de lanzar se presenta la estimación, con y sin relanzamientos.
- CA9: todo se prueba antes con `mock-llm` a 0 €. La ejecución real necesita el saldo confirmado y la autorización expresa del usuario.
- CA10: se publica el resultado sea cual sea, junto con los intentos totales, los relanzados y los que no tienen coste conocido, por modelo y motivo. El experimento completo no se repite para buscar un resultado mejor; relanzar según CA7 no es repetirlo.

### T9 · Importar ejecuciones y exportar
- CA1: un script importa a `eval_runs` los informes del Eval Gate y del experimento, con modelo, commit, fecha y origen; importarlos dos veces no duplica. Los de la Fase 2 se leen de `docs/phases/fase-2/informes/`.
- CA2: el export se construye con lista blanca. Un test siembra hashes, `key_alias`, claves, mensajes y errores, y falla si alguno aparece.
- CA3: un campo nuevo en la base no llega al export sin cambiar el contrato.
- CA4: el JSON es determinista e incluye origen y fecha de cada bloque.
- CA5: el coste del experimento se suma solo desde `llm_events`, aunque también figure en `eval_runs`. Un test comprueba que no se cuenta dos veces.

### T10 · API de solo lectura
- CA1: solo hay rutas `GET`, y la conexión usa el rol que solo puede leer.
- CA2: los mismos tests pasan con el fake en memoria y, en el smoke, con PostgreSQL.
- CA3: sin datos se responde vacío, no cero; las páginas tienen tamaño máximo y los errores no filtran detalles internos.
- CA4: una métrica nunca suma datos reales y simulados.

### T11 · Panel mínimo
- CA1: una sola página con cinco secciones: coste (con el resultado del experimento), presupuesto, fallback, Eval Gate y PII. Sin login, filtros avanzados ni edición.
- CA2: cada sección muestra origen y fecha; lo simulado lleva una etiqueta visible.
- CA3: hay estados de carga, vacío y error; se usa con teclado y se lee en móvil.
- CA4: el mismo panel funciona con la API local y con el JSON estático, sin llamadas externas.

### T12 · Seguridad, publicación y guía
- CA1: **puerta previa:** el Prompt D se ejecuta en un worker nuevo y de solo lectura sobre la versión exacta que se va a publicar, incluidos el export real y el build del panel.
- CA2: no se despliega con `BLOQUEADO` ni con un `P0` o `P1` abierto. Si los arreglos cambian lo publicado, se revisa de nuevo lo afectado.
- CA3: superada la puerta, el despliegue estático en Vercel Hobby se hace solo con confirmación del usuario; no expone la API ni el proxy.
- CA4: una guía corta explica cómo conectar FinRAG y CampaignPilot con `LLM_BASE_URL` y cómo volver atrás.
- Esta puerta cubre el panel. Hacer público el repositorio exigirá otra pasada del Prompt D.

**Cierre B:** `make check`, `make smoke`, revisión visual, auditoría, documentación, Obsidian y parada antes de la Fase 4.

## De dónde salen los datos del panel
- **Reales:** las ejecuciones del Eval Gate y el experimento. El coste del Eval Gate es una cota contabilizada, no la factura; el panel lo dirá.
- **Simulados y etiquetados:** presupuesto agotado, caída de proveedor y eventos de PII, generados con tráfico sintético por el proxy y `mock-llm`.
- FinRAG y CampaignPilot no se tocan en esta fase. Conectarlos de verdad sería un encargo aparte.
- **Informes ya guardados:** 8 ejecuciones y la primera línea base, con un manifiesto de modelo, commit, fecha y enlace. No contienen mensajes ni respuestas. La tabla de la Fase 2 recoge 11 ejecuciones; de las otras 3 no hay informe en GitHub, así que el panel no las mostrará como importadas.

## Riesgos
- **El callback pierde o duplica eventos en un fallback.** T0 observa el comportamiento real antes de diseñar; T3 fija la idempotencia.
- **PostgreSQL es un punto común de LiteLLM y LLMGate.** Si cae, puede dejar de servir. Se acepta porque la integración con las aplicaciones es opcional y se puede volver al proveedor directo.
- **LiteLLM o Phoenix filtran texto por un campo inesperado.** Lista blanca en todas las salidas y búsqueda del texto sembrado en el smoke.
- **Las dependencias nuevas chocan con la imagen del proxy.** Es lo primero que se comprueba; si ocurre, se consulta la alternativa.
- **El gasto registrado difiere del de LiteLLM.** LiteLLM es quien corta; nuestras tablas informan. T4 y T8 comparan ambos importes.
- **El panel crece.** Cinco secciones cerradas; cualquier añadido necesita visto bueno.
- **Un experimento de 40 casos no detecta diferencias pequeñas.** Se publica como indicio, con el número de casos a la vista.

## Gasto previsto
- **Mensual:** 0 €.
- **Canary:** cambios en `litellm/`, `docker/`, `policies/`, `evals/` o Compose lo lanzan en cada push a un PR abierto, a unos 0,0025 $. Con 40 ejecuciones serían 0,10 $. Los PR se abren al final de cada bloque para reducirlas.
- **`make check` en GitHub:** sin gasto en modelos; consume minutos del plan gratuito.
- **Experimento:** como máximo 2 $, una sola vez, en el Bloque B.
- **Total estimado:** hasta unos 2,10 $.
- **OpenRouter:** la recarga ya está hecha según el usuario. No se prevé otra si el saldo supera esos 2,10 $.

## Decisiones del usuario
D2, D3 y D4 recogen la posición actual del usuario, pero **no están cerradas**: Neon debe cuestionarlas y el usuario decide después.

- **D1 · Sí.** El experimento va en el Bloque B.
- **D2 · Abierta; posición actual: sí, acotada.** La petición se sirve si falla la base `llmgate`; no se garantiza si cae PostgreSQL entero.
- **D3 · Abierta; posición actual: sí.** Datos de demo simulados y etiquetados, sin tocar FinRAG ni CampaignPilot.
- **D4 · Abierta; posición actual: sí.** Calidad de 90 % y 5 puntos, con 50 % de ahorro mínimo en coste medio por caso y 2 aciertos de 3.
- **D5 · Pendiente.** El usuario confirma el saldo de OpenRouter antes de T8.
- **Por aprobar:** el plan completo, después de la pre-revisión.

## Preguntas para la pre-revisión de Neon
1. ¿Hay un camino por el que una petición gaste sin quedar registrada o se cuente dos veces?
2. ¿Puede salir contenido o PII por los callbacks, las trazas, los errores o el export?
3. ¿Qué tickets sobran, son demasiado grandes o dependen de algo posterior?
4. ¿Es correcto guardar `pii_events` sin proyecto si el guardrail no lo ofrece?
5. ¿Son fiables las dos pruebas de caída de base de T3, con la caché de claves de LiteLLM de por medio?
6. ¿El criterio del experimento es defendible con 40 casos y 2 aciertos de 3?
7. ¿Es correcto el nuevo orden del fallback: configuración mínima en T0, registro en T3, presupuesto en T4 y pruebas completas en T5?
8. ¿Deben mantenerse D2, D3 y D4? Da el mejor argumento en contra de cada una y una alternativa concreta.
9. ¿Las reglas de relanzamiento de T8 pueden sesgar el resultado o superar los 2 $?
