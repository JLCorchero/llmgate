# Fase 3 · Coste, presupuesto, fallback y panel: plan (v4)

- **Estado:** **v4 aprobada por el usuario el 2026-12-20**, con la pre-revisión independiente `high` y la calibración de módulos incorporadas. El gasto real (T8c y T8d) y cada fusión necesitan confirmación aparte.
- **Fuentes:** SPEC §P3, ADR-001, ADR-003, encargo y revisiones del usuario, y `prerevision.md`.
- **Reparto:** dos bloques, cada uno con rama, auditoría, fusión y parada con visto bueno. El experimento de ahorro va en el Bloque B.

## Cambios de la v4 (por número de hallazgo)
- **1 (P0).** Se descarta la integración de LiteLLM con Phoenix: graba errores y metadatos. Emisor propio con lista blanca, y el smoke revisa también la base `litellm` (T3a, T6).
- **2 (P0).** Configuración separada para los modelos reales (T8a).
- **3 (P0).** Comparación de gasto tras el volcado de LiteLLM, sin duplicados y con el proxy cortando antes que el cliente (T0, T3a, T4, T8).
- **4.** Pruebas de caída con la caché ya caducada y corte controlado de `llmgate` (T3b).
- **5.** `pii_events` guarda el proyecto, con un añadido mínimo en el adaptador del guardrail (T3a).
- **6.** Nuevas condiciones del experimento (T8) y tope operativo de 1,80 $.
- **7.** Casos límite añadidos en T0b, T1, T5, T7 y T10, y pausa automática del router fijada en T0.
- **8.** T3 se divide en dos y T8 en tres, más la sesión real de D3 (T8d).
- **9 a 12.** Test de arquitectura por paquete (T2), roles y volúmenes (T1), identidad de los informes (T9) y peso de Phoenix (T0).
- **13.** T0b va primero, en un PR propio.
- **Añadido en la coordinación:** T0 comprueba si el cliente puede elegir el identificador de petición.

## Orden de arranque
1. Pre-revisión independiente `high`: **hecha**.
2. Contraste de la calibración con un revisor `medium`: **hecho**.
3. Visto bueno final del usuario a este plan: **dado**.
4. **T0b** en un PR propio desde `main`, sin gasto en modelos. Se fusiona con visto bueno y protege el resto de la fase.
5. **T0**, ya en la rama del Bloque A.
6. **ADR-004 (persistencia y telemetría)**, redactado con lo observado en T0 y aprobado por el usuario.
7. T1 y siguientes.

## Calibración de módulos (revisor independiente `medium`, aprobada por el usuario)
Informe en `calibracion-modulos.md`.
- **Activar desde T7 el contrato API ↔ Frontend.** El OpenAPI y el JSON Schema del export quedan congelados y pasan a ser rutas protegidas. `make check` falla si los tipos o el export divergen.
- **No activar el módulo UI/Frontend.** Es una sola página de lectura: bastan `web-check` (lint, tipos y build) y la revisión en navegador de T11. Sin tests de componentes, extremo a extremo, Storybook ni regresión visual.
- **Skills:** la sección de `AGENTS.md` se reduce a dos reglas de seguridad.
- Los módulos se actualizan en `AGENTS.md` al abrir el Bloque B.

## Reglas comunes
- No se refactoriza la Fase 1 ni se rompen los contratos y tests de la Fase 2.
- `finops/` y `readmodels/` siguen ADR-003: dominio puro, puertos `Protocol` pequeños y fakes en memoria. El test de arquitectura se amplía a ambos.
- `make check` sigue sin red, sin Docker y a 0 €. Lo que necesite PostgreSQL o el proxy se prueba en `make smoke`.
- Nunca se guardan ni se trazan mensajes, respuestas, texto de errores, cabeceras, IP ni claves. De un error solo queda una categoría cerrada.

## Bloque A · Coste, presupuesto, fallback y trazas (`fase-3a-finops`)

### T0b · `make check` en GitHub (primero, rama `fase-3-ci`)
- CA1: un workflow propio ejecuta `make check` en cada PR y en cada push a `main`, también si solo cambia documentación.
- CA2: no usa secretos ni llama a modelos, solo tiene `contents: read` y sus acciones van fijadas por SHA.
- CA3: un test del propio workflow falla, por separado, si aparece un secreto, un permiso de escritura, `pull_request_target` o una acción sin SHA de 40 caracteres.
- CA4: la red se usa solo para instalar las dependencias fijadas; un fallo de lint, formato o test deja el check en rojo.
- CA5: es independiente de `eval-gate` y no lanza el canary.
- CA6: en el Bloque B incorpora Node (`npm ci`) para las comprobaciones de `web/`.

### T0 · Verificaciones, dependencias y fallback mínimo (coordinación)
- CA1: SQLAlchemy 2, Alembic y el driver de PostgreSQL quedan fijados e instalan en macOS Intel con Python 3.12 y en la imagen del proxy con 3.13. Se anota qué paquetes de OpenTelemetry trae ya la imagen.
- CA2: con el proxy real y `mock-llm` queda documentado qué avisos llegan al callback, cuántos y con qué identificador, en siete casos: éxito, error del proveedor, fallback, rechazo por presupuesto (422), bloqueo de PII, streaming (completo y cortado por el cliente) y embeddings.
- CA3: se comprueba si el cliente puede elegir el identificador de petición. Si puede, no sirve como clave única y se usa uno generado por el servidor: repetirlo no debe ocultar gasto.
- CA4: se mide la memoria y el arranque de Phoenix con el resto de servicios en macOS Intel. Si penaliza el smoke, se limita o se deja en un perfil aparte.
- CA5: `litellm/config.yaml` declara un modelo primario y uno secundario, ambos en `mock-llm`, con precio y un único fallback. `allowed_fails` y `cooldown_time` quedan explícitos, en un solo bloque. `mock-llm` puede devolver 503 en el primario, y el smoke comprueba que responde el secundario.
- CA6: se observa qué hace LiteLLM con PostgreSQL parado, con la caché de claves caliente y caducada (5 s para el gasto, 60 s para las claves): código de respuesta y recuperación al volver.
- CA7: se comprueba si se puede apagar el registro de peticiones de LiteLLM (`disable_spend_logs`) sin perder el gasto por clave ni el corte de presupuesto. Si no se puede, esa tabla entra en la revisión de privacidad.

### T1 · Esquema y migraciones
- CA1: Alembic crea `budgets`, `eval_runs`, `llm_events` y `pii_events` solo en la base `llmgate`; se niega a ejecutarse contra `litellm`.
- CA2: `upgrade`, `downgrade` y `upgrade` funcionan en el PostgreSQL del smoke, y el esquema coincide con los modelos.
- CA3: importes en `Numeric`, fechas en UTC, estados con restricción y valores negativos rechazados.
- CA4: un test falla si aparece una columna fuera de la lista aprobada. `budgets` guarda `key_alias`, nunca la clave.
- CA5: las cuatro tablas tienen `origin` obligatorio (`real` o `simulated`), sin valor por defecto; nulo u otro valor se rechaza. También guardan la procedencia en una lista cerrada: Eval Gate, experimento, sesión de prueba o smoke.
- CA6: `eval_runs` distingue el Eval Gate del experimento. Su clave única es el tipo más el número de ejecución, no el contenido: tres informes guardados son idénticos y corresponden a ejecuciones distintas.
- CA7: hay dos roles: uno de escritura y otro que solo puede leer. En el smoke, el segundo falla al intentar `INSERT`, `UPDATE`, `DELETE` o cambiar el esquema en cualquier tabla. Las credenciales llegan por variables de entorno, nunca en Git.
- CA8: en local los datos sobreviven a recrear los contenedores; el smoke usa una base efímera y nunca comparte volumen con local.
- CA9: los roles de `llmgate` tienen límite de conexiones y de tiempo por consulta, para no agotar los recursos de LiteLLM. Un test en el smoke alcanza el límite y comprueba que el proxy sigue respondiendo.

### T2 · Dominio `finops`
- CA1: el evento se construye desde una lista blanca; una clave desconocida o un texto libre no pasa.
- CA2: el proyecto sale del alias de la clave virtual, nunca de metadatos enviados por el cliente. Alias desconocido: `unassigned`.
- CA3: coste desconocido se guarda como nulo y se cuenta aparte; nunca como 0.
- CA4: el estado del presupuesto (`ok`, `warning`, `exceeded`) tiene tests justo antes, en y justo después de cada límite.
- CA5: `origin` se deduce del modelo configurado, no de la petición: `mock-llm` es `simulated` y un proveedor externo es `real`. La procedencia sale del alias de la clave.
- CA6: el test de arquitectura resuelve los imports relativos según el paquete de cada fichero, no siempre contra el del gate. El dominio recibe la fecha como dato y no consulta el reloj.

### T3a · Registro por petición
- CA1: cada petición deja un evento con proyecto, modelo pedido y servido, tokens, coste, latencia, estado y fallback usado. Incluye streaming y embeddings.
- CA2: una petición con fallback cuenta una sola vez y conserva el fallo del primario como categoría. Un rechazo por presupuesto, que LiteLLM notifica por dos vías, deja una sola fila. La clave única es la decidida en T0-CA3.
- CA3: los bloqueos de PII también quedan registrados, aunque LiteLLM no los envíe por la vía normal de errores.
- CA4: `pii_events` guarda proyecto e identificador de petición. El adaptador del guardrail los pasa como datos opcionales; la detección, el enmascarado y los tests de la Fase 1 no cambian. Sin alias: `unassigned`.
- CA5: la cola es acotada. Los eventos perdidos se cuentan y se avisan sin contenido, y al parar el proxy se intenta vaciar.
- CA6: con PII en el mensaje, en los metadatos y en el error del proveedor, el original no aparece en los logs, en `llmgate` ni en la base `litellm`. Tampoco IP ni cabeceras en `llmgate`.

### T3b · Caídas de la base
- CA1: **falla solo `llmgate`:** la petición se sirve igual. El smoke lo provoca impidiendo las conexiones a esa base y cerrando las abiertas, con `litellm` activa.
- CA2: **cae PostgreSQL entero:** LiteLLM puede rechazar la petición por `fail_closed_budget_enforcement`, porque no puede verificar el gasto. No se relaja ese ajuste ni se promete disponibilidad.
- CA3: la prueba de CA2 usa una clave con presupuesto y espera a que caduque la caché de gasto. El resultado esperado se fija con T0-CA6, y la ventana de 5 s en la que aún puede responder queda documentada.
- CA4: en ambos casos el registro vuelve a funcionar al recuperarse la base. Una guía corta explica la diferencia.

### T4 · Presupuesto por proyecto
- CA1: un script crea la clave virtual con su tope y periodo, y registra el presupuesto; si falla un paso, no deja una clave activa sin registrar.
- CA2: en el smoke, un proyecto agota su tope y recibe 422 sin que la petición llegue a `mock-llm`; otro proyecto sigue funcionando.
- CA3: el rechazo queda registrado como `budget_exceeded` y no activa el fallback configurado en T0.
- CA4: un test falla si un modelo de la configuración no tiene precio, porque sin precio LiteLLM omite la reserva previa.
- CA5: en el smoke, el gasto de `llm_events` coincide con el que registra LiteLLM para la misma clave. LiteLLM lo vuelca por lotes (10 s por defecto), así que la prueba sondea con un límite de tiempo y una tolerancia de redondeo declarada.

### T5 · Fallback completo y contratos
- CA1: sobre la configuración de T0, con el primario caído (503, timeout y conexión rechazada), el 100 % de los casos los sirve el secundario.
- CA2: `mock-llm` recibe exactamente una llamada al primario y una al secundario: `num_retries: 0` es efectivo. El estado se reinicia entre escenarios para que la pausa automática no oculte al primario.
- CA3: `response_format`, `tools` y `tool_choice` llegan idénticos al secundario, y la respuesta estructurada y la llamada a herramienta se validan.
- CA4: el secundario recibe el texto ya enmascarado; un bloqueo de PII no activa el fallback.
- CA5: si caen los dos, el cliente recibe un error claro y queda un solo evento fallido.
- CA6: al superar los fallos permitidos, el primario entra en pausa y vuelve a recibir peticiones al terminar; se prueba justo antes y justo después del límite.

### T6 · Trazas en Phoenix local
- CA1: Phoenix entra en Compose con la imagen fijada por digest y accesible solo desde `127.0.0.1`.
- CA2: un emisor propio envía a Phoenix el mismo evento normalizado de T2, con lista blanca: modelo, tokens, coste, latencia, estado y fallback. La integración `arize_phoenix` de LiteLLM no se usa, y un test falla si alguien la activa.
- CA3: el smoke consulta Phoenix y falla si encuentra el texto de prueba, el DNI sintético, un error en bruto, metadatos del cliente o el campo `user`.
- CA4: con Phoenix apagado, el proxy sigue sirviendo.

**Cierre A:** `make check`, `make smoke`, auditoría independiente `medium`, documentación, notas privadas y **parada**.

## Bloque B · Experimento, lectura, API, panel y export (`fase-3b-panel`)

### T7 · Contrato congelado (coordinación)
- CA1: `readmodels/` define los DTO y casos de uso que compartirán API, export y, en la Fase 4, MCP. El MCP no se adelanta.
- CA2: `schemas.py`, el OpenAPI y el JSON Schema del export se aprueban y se confirman en Git antes de implementar.
- CA3: los tipos TypeScript se generan del contrato. `make check` los genera en un directorio temporal, sin red ni cambios en el repo, y falla si difieren de los versionados.
- CA4: las dependencias de `web/` quedan fijadas con su lockfile. `make check` ejecuta lint, comprobación de tipos y build con lo ya instalado; nunca descarga.
- CA5: la regla de coste vive en `readmodels/`: el experimento se suma solo desde `llm_events`, aunque también figure en `eval_runs`. Así vale para API, export y MCP, y un test comprueba que no se cuenta dos veces.
- CA6: la lista blanca pública también vive en `readmodels/` y excluye hashes de PII, `key_alias`, IP y errores.

### T8a · Preparación del experimento (coordinación)
- CA1: antes de medir se confirman en Git los casos (40 sintéticos, distintos del canary y de `test`), los dos modelos, sus precios y los criterios.
- CA2: los modelos reales viven en `litellm/config.experiment.yaml`, con su propio override de Compose. Se usa solo en T8c y T8d. Los ficheros locales y de CI no cambian.
- CA3: un test exige en esa configuración `default_on: true`, `turn_off_message_logging: true`, `num_retries: 0`, precio en cada modelo, ningún fallback y ninguna clave escrita.

### T8b · Código del experimento, a 0 €
- CA1: cada caso se repite 3 veces por modelo, con puntuación determinista, y se supera si acierta al menos 2.
- CA2: **calidad del pequeño:** al menos 36 de 40 casos, como mucho 2 menos que el grande y al menos 102 de sus 120 respuestas correctas (85 %).
- CA3: **referencia válida:** si el grande no llega a 36 de 40, el resultado es `INCONCLUSIVE`.
- CA4: **ahorro:** el coste por caso resuelto del pequeño es al menos un 50 % menor. Es el coste conocido de todos los intentos, también los fallidos, dividido entre los casos superados. Se publica además el coste medio por caso.
- CA5: el resultado es favorable solo si se cumplen calidad y ahorro. Cada límite tiene tests justo por encima y por debajo: 36/35 casos, 2/3 de diferencia, 102/101 respuestas y 50 % de ahorro.
- CA6: cada intento, también los fallidos y los relanzados, deja su propio evento en `llm_events`. El número de eventos debe cuadrar con el de intentos, y la suma de costes **conocidos** con la de LiteLLM para esos mismos intentos, tras esperar al volcado; si no, `INCONCLUSIVE`. Los intentos sin coste conocido quedan fuera de esa comparación y se publican aparte.
- CA7: si una petición falla por el proveedor (429, 5xx, timeout o red), se puede relanzar **solo esa repetición, hasta 2 veces**. `num_retries` sigue en 0. Nunca se relanza una respuesta ya puntuada. Un bloqueo del filtro de contenido cuenta como repetición fallida. Un rechazo por presupuesto o por PII no se relanza.
- CA8: un fallo del proveedor no cuenta como fallo de calidad. Si tras los relanzamientos falta alguna repetición, `INCONCLUSIVE`. Un timeout resuelto al relanzar no lo deja así por sí solo, aunque su coste no se conozca.
- CA9: el límite de tiempo del proxy con el proveedor es menor que el del cliente, para que una respuesta tardía no se cobre después de darla por perdida.
- CA10: tope operativo de **1,80 $** en la clave virtual y en el cortacircuitos, relanzamientos incluidos, para no pasar de los 2 $ reales. Se reserva el peor caso antes de cada intento. Un intento sin coste conocido cuenta por su peor caso solo para el tope; en `llm_events` queda nulo (T2-CA3).
- CA11: todo lo anterior se prueba con `mock-llm`.

### T8c · Ejecución real (coordinación)
- CA1: necesita el saldo confirmado y la autorización expresa del usuario. Antes se presentan la estimación, con y sin relanzamientos, y los precios comprobados ese mismo día.
- CA2: todas las peticiones pasan por el proxy, con el guardrail activo, y quedan como `real`.
- CA3: se publica el resultado sea cual sea, con el intervalo de confianza, los intentos totales, los relanzados y los que no tienen coste conocido, por modelo y motivo.
- CA4: el experimento no se repite para buscar un resultado mejor; relanzar según T8b-CA7 no es repetirlo.

### T8d · Sesión real de prueba (D3)
- CA1: un script envía casos sintéticos con los prompts versionados de FinRAG y CampaignPilot a un modelo real por el proxy. No toca los repos de esos proyectos.
- CA2: incluye un dato personal sintético que sale ya enmascarado y un corte real de presupuesto con una clave de 0,002 $.
- CA3: tope total de 0,05 $, separado del experimento. Se prueba antes con `mock-llm` y se ejecuta solo con confirmación.
- CA4: queda como `real` y con procedencia «sesión de prueba»; el panel nunca la presenta como tráfico de usuarios.

### T9 · Importar ejecuciones y exportar
- CA1: un script importa a `eval_runs` los informes del Eval Gate y del experimento, con modelo, commit, fecha y origen. Importarlos dos veces no duplica, y los tres informes idénticos de la Fase 2 entran como tres ejecuciones. Se leen de `docs/phases/fase-2/informes/`.
- CA2: el export se construye con lista blanca. Un test siembra hashes, `key_alias`, claves, mensajes y errores, y falla si alguno aparece.
- CA3: un campo nuevo en la base no llega al export sin cambiar el contrato.
- CA4: el JSON es determinista e incluye origen y fecha de cada bloque.
- CA5: el export usa las reglas de coste y la lista blanca de T7; no las repite.

### T10 · API de solo lectura
- CA1: solo hay rutas `GET`, y la conexión usa el rol que solo puede leer. `POST`, `PUT` y `DELETE` devuelven 405.
- CA2: los mismos tests pasan con el fake en memoria y, en el smoke, con PostgreSQL.
- CA3: una lista sin datos es `[]` y un valor desconocido es `null`; nunca 0. La página tiene 50 elementos por defecto y 100 como máximo: `limit` de 0, -1 o 101 se rechaza. Los errores no filtran detalles internos.
- CA4: una métrica nunca suma datos reales y simulados.

### T11 · Panel mínimo
- CA1: una sola página con cinco secciones: coste (con el resultado del experimento), presupuesto, fallback, Eval Gate y PII. Sin login, filtros avanzados ni edición.
- CA2: cada sección muestra origen, procedencia y fecha; lo simulado y la sesión de prueba llevan una etiqueta visible.
- CA3: hay estados de carga, vacío y error; se usa con teclado y se lee en móvil.
- CA4: el mismo panel funciona con la API local y con el JSON estático, sin llamadas externas.
- CA5: se verifica con el contrato congelado, `web-check` y una lista de comprobación en navegador. No hay paso rojo con tests de componentes ni se instalan herramientas para ello.

### T12 · Seguridad, publicación y guía
- CA1: **puerta previa:** la auditoría de seguridad se ejecuta en una sesión nueva y de solo lectura sobre la versión exacta que se va a publicar, incluidos el export real y el build del panel.
- CA2: no se despliega con `BLOQUEADO` ni con un `P0` o `P1` abierto. Si los arreglos cambian lo publicado, se revisa de nuevo lo afectado.
- CA3: superada la puerta, el despliegue estático en Vercel Hobby se hace solo con confirmación del usuario; no expone la API ni el proxy.
- CA4: una guía corta explica cómo conectar FinRAG y CampaignPilot con `LLM_BASE_URL` y cómo volver atrás.
- Esta puerta cubre el panel. Hacer público el repositorio exigirá otra pasada de la auditoría de seguridad.

**Cierre B:** `make check`, `make smoke`, revisión visual, auditoría, documentación, notas privadas y parada antes de la Fase 4.

## De dónde salen los datos del panel
- **Reales:** las ejecuciones del Eval Gate, el experimento y la sesión de prueba (un corte de presupuesto y un dato personal enmascarado). El coste del Eval Gate es una cota contabilizada, no la factura; el panel lo dirá.
- **Simulados y etiquetados:** la caída de proveedor con fallback y el bloqueo de PII, con `mock-llm`.
- FinRAG y CampaignPilot no se tocan en esta fase. Conectarlos de verdad sería un encargo aparte.
- **Informes ya guardados:** 8 ejecuciones y la primera línea base, con un manifiesto de modelo, commit, fecha y enlace. No contienen mensajes ni respuestas. La tabla de la Fase 2 recoge 11 ejecuciones; de las otras 3 no hay informe en GitHub, así que el panel no las mostrará como importadas.

## Riesgos
- **El callback pierde o duplica eventos en un fallback.** T0 observa el comportamiento real antes de diseñar; T3 fija la idempotencia.
- **PostgreSQL es un punto común de LiteLLM y LLMGate.** Si cae, puede dejar de servir. Se acepta porque la integración con las aplicaciones es opcional; T1 limita lo que `llmgate` puede consumir.
- **LiteLLM o Phoenix filtran texto por un campo inesperado.** Lista blanca en todas las salidas y búsqueda del texto sembrado en el smoke.
- **Las dependencias nuevas chocan con la imagen del proxy.** Es lo primero que se comprueba; si ocurre, se consulta la alternativa.
- **El gasto registrado difiere del de LiteLLM.** LiteLLM es quien corta; nuestras tablas informan. T4 y T8b comparan ambos importes tras el volcado.
- **El panel crece.** Cinco secciones cerradas; cualquier añadido necesita visto bueno.
- **Un experimento de 40 casos no detecta diferencias pequeñas.** Con 36 aciertos de 40, el intervalo del 95 % va del 77 % al 96 %. Se publica como indicio, con ese intervalo a la vista.

## Gasto previsto
- **Mensual:** 0 €.
- **Canary:** cambios en `litellm/`, `docker/`, `policies/`, `evals/`, `src/llmgate/pii/` o Compose lo lanzan en cada push a un PR abierto, a unos 0,0025 $. Con 40 ejecuciones serían 0,10 $. Los PR de cada bloque se abren al final para reducirlas.
- **`make check` en GitHub:** sin gasto en modelos; consume minutos del plan gratuito.
- **Experimento:** como máximo 2 $, con corte operativo en 1,80 $, una sola vez, en el Bloque B.
- **Sesión de prueba:** como máximo 0,05 $.
- **Total estimado:** hasta unos 2,15 $.
- **OpenRouter:** la recarga ya está hecha según el usuario. No se prevé otra si el saldo supera esos 2,15 $.

## Decisiones del usuario
Tomadas el 2026-12-20, tras la pre-revisión:
- **D1.** El experimento va en el Bloque B.
- **D2.** La petición se sirve si falla la base `llmgate`; no se garantiza si cae PostgreSQL entero. Se añaden límites de conexiones y de tiempo por consulta.
- **D3.** Sin tocar FinRAG ni CampaignPilot, con una sesión real de prueba de 0,05 $ como máximo; el resto, simulado y etiquetado.
- **D4.** 40 casos por 3 repeticiones, con las condiciones de T8b: referencia válida, 85 % de respuestas correctas y ahorro por caso resuelto.
- **D6.** Se acepta el añadido mínimo en el adaptador del guardrail para guardar el proyecto.
- **D7.** T0b se fusiona antes que el Bloque A, en su propio PR.

Pendientes:
- **D5.** Saldo de OpenRouter, antes de T8c.
