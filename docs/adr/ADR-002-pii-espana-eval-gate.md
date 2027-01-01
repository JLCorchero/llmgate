# ADR-002 · Filtrado PII para España y Eval Gate *canary* en CI

- **Estado:** **Aceptado** (2026-12-17) tras la pre-revisión del Auditor (`APROBADO CON CONDICIONES`, condiciones incorporadas)
- **Fecha:** 2026-12-17
- **Relacionado:** ADR-001 (stack, coste y límites de LiteLLM)

## Contexto
FinRAG (banca/normativa) y CampaignPilot (marketing/e-commerce) envían texto a proveedores externos. Los reconocedores genéricos de Presidio no validan identificadores españoles y confunden referencias legales, IDs de campaña o importes con PII. Además, un cambio de prompt puede degradar la calidad sin que nadie lo note antes del merge.

## Decisión A · Filtrado PII

### Arquitectura
- **Guardrail propio de LiteLLM** (`CustomGuardrail`, `mode: pre_call`, `default_on: true`) que ejecuta Presidio **en proceso** dentro de la imagen derivada de ADR-001. Descartada la integración nativa por HTTP: 2 contenedores más, red y reconocedores con checksum difíciles de cargar y de testear.
- Núcleo puro y testeable sin LiteLLM: `validators.py` (funciones puras) → `recognizers.py` (Presidio) → `engine.py` (analizar + aplicar política) → `guardrail.py` (adaptador fino).
- **Motor NLP:** `NlpEngine` ligero sobre `spacy.blank("es")` (tokenización y lemas mínimos, sin descargar modelos). No se usa `NoOpNlpEngine`: sin tokens, el realce por contexto no funciona. Compatibilidad a verificar en T0.
- **Cobertura del guardrail:** `messages[].content` (str y partes `text`), `messages[].tool_calls[].function.arguments`, mensajes `role: "tool"` y `input` de embeddings. Partes no textuales (`image_url`…) intactas. `response_format`, `tools` y `tool_choice` intactos. Tipos de llamada no soportados → rechazo (fail-closed). *(Sustituido por el contrato r3 de la Fase 1: `response_format`, `tools` y `tool_choice` se analizan y enmascaran, y las partes no textuales se rechazan. ADR-006 completa esta cobertura.)*
- Políticas separadas (creadas en T0 en la coordinación):
  - `policies/pii.yaml` (runtime): por entidad, acción `mask` (defecto) o `block`, umbral de score y placeholder. **`block` prevalece sobre `mask`** si un texto tiene ambas.
  - `policies/gate.yaml` (evaluación): umbrales de métricas PII y del canary, tolerancias de regresión y topes de coste.
- **Placeholders unificados:** el nombre de la entidad, `<ES_DNI>`, `<ES_NIE>`, `<ES_IBAN>`, `<ES_CIF>`, `<ES_PHONE>`, `<EMAIL_ADDRESS>`.
- Auditoría: tipo, recuento, acción y hash con sal obligatoria (`PII_HASH_SALT`; sin sal, el guardrail no arranca). En Fase 1 va a un *sink* inyectable (logger JSON estructurado); en Fase 3, a `pii_events`.

### Reconocedores
| Entidad | Detección | Validación (`validate_result`) |
|---|---|---|
| `ES_DNI` | 8 dígitos + letra; mayúsculas o minúsculas; separador opcional `-` o espacio | letra = `TRWAGMYFPDXBNJZSQVHLCKE[n mod 23]` |
| `ES_NIE` | `X/Y/Z` + 7 dígitos + letra; misma normalización | prefijo → `0/1/2`, luego módulo 23 |
| `ES_IBAN` | `ES` + 22 dígitos; espacios en grupos de 4 o sin ellos; mayúsculas o minúsculas | ISO 13616: reordenar, letras → números, `mod 97 == 1` |
| `ES_CIF` | letra de `ABCDEFGHJNPQRSUVW` + 7 dígitos + control | algoritmo AEAT: suma de pares + suma de dígitos de impares ×2 → `d = (10 − s mod 10) mod 10`. Control **solo letra** (`JABCDEFGHI[d]`) para `N, P, Q, R, S, W` y cuando los 2 primeros dígitos son `00` (esta regla prevalece sobre el tipo de organización); **solo dígito** para `A, B, E, H`; **cualquiera de los dos** para el resto |
| `ES_PHONE` | 9 dígitos que empiezan por 6/7 (móvil) u 8/9 (fijo); separadores aceptados: espacio, `-`, `.` en grupos `3-3-3` o `3-2-2-2`; prefijo `+34`, `0034` o `(+34)` | sin checksum → `None`. Se excluyen los números corporativos `800/900/901/902/905` |
| `EMAIL_ADDRESS` | reconocedor de Presidio | — |

- **Contrato de `validate_result`:** `False` descarta el candidato; `True` (entidades con checksum) fija el score a 1,0; `None` (`ES_PHONE`) conserva el score base para que el contexto pueda subirlo.
- **Teléfonos (decisión del usuario, 2026-12-17): se exige `+34` o contexto.** Score base sin prefijo `0,3` < umbral `0,5`; con prefijo `0,6`. Las palabras de contexto (`móvil`, `teléfono`, `tel.`, `llamar`, `WhatsApp`…) suben el score por encima del umbral. Así, el contexto solo sube puntuación y nunca crea una detección desde cero. Un móvil suelto sin contexto se acepta como limitación medida.
- Se rechaza `00000000T` y cualquier DNI con número `0` (no expedible). Límites de palabra obligatorios: `REFX1234567L` no es un NIE.
- **Fuera de v1:** nombres propios y direcciones (NER). Si da tiempo, solo como métrica informativa.

### Dataset y métricas
- `evals/pii/`: **80–100 textos sintéticos multi-entidad** (≈ 50 % banca/normativa, 50 % marketing/e-commerce), producidos por un **generador determinista con semilla** (`scripts/gen_pii_dataset.py`) que usa los validadores de T1 y calcula los offsets. Cero PII real.
- **Soporte mínimo en `test`:** ≥ 20 ocurrencias de `ES_DNI`, `ES_NIE` y `ES_IBAN`, y ≥ 10 de `ES_CIF`, `ES_PHONE` y `EMAIL_ADDRESS`.
- ≥ 25 % ***hard negatives***: `UE 2024/1689`, `Reglamento (UE) 2016/679`, `BOE-A-2024-…`, `CMP-2024-000123`, SKUs de 9 dígitos, importes (`1.234,56 €`), fechas, DNI con letra errónea **junto a palabra de contexto**, IBAN con control inválido y números `900`.
- Split fijo `calibration` 40 % / `test` 60 %, **estratificado por dominio y tipo de entidad**; los umbrales se ajustan **solo** en `calibration`, y `--split calibration` es el valor por defecto en desarrollo.
- Métricas por *span* exacto y por entidad (un solape parcial o un tipo equivocado cuentan como FP + FN): Precision, Recall, F1 y FP en *hard negatives*. Resolución de solapes: `(-score, -(end-start), start, end, entity)`; orden de salida `(start, end, entity)`.

### Umbrales pre-registrados (en `policies/gate.yaml`, antes de ver números)
- Recall `ES_DNI`, `ES_NIE`, `ES_IBAN` ≥ **0,95**; recall `ES_CIF`, `ES_PHONE`, `EMAIL_ADDRESS` ≥ **0,90** (todo en `test`).
- Precision global ≥ **0,95**; F1 global ≥ **0,93**.
- **0 FP** en *hard negatives*.
- Si un umbral falla en `test`, no se retoca contra `test`: se documenta, se corrige en `calibration` y se re-ejecuta `test` una sola vez.

## Decisión B · Eval Gate en CI

### Contrato de prompts
- `prompts/<id>.yaml`: `id`, `version` (semver), `owner` (`finrag`/`campaignpilot`), `model` (modelo lógico de LiteLLM), `template`, `output_schema` (JSON Schema opcional), `canary_cases` (ref.). Validado con Pydantic.
- Cambiar `template`, `model` u `output_schema` exige subir `version` (lo comprueba el gate determinista).

### Fases del gate (workflow `eval-gate.yml`)
1. **Disparo:** PR que cambia `prompts/**`, `policies/**` o `src/llmgate/pii/**`.
2. **Gate determinista sin LLM (siempre, 0 €):** esquema de prompts y versionado, métricas PII en `test` contra `policies/gate.yaml` y tests de contrato.
3. **Canary (solo si 2 pasa): máximo 12 casos en total por PR** (decisión del usuario, 2026-12-17), priorizando los proyectos afectados.
   - **Runtime en CI:** Postgres y LiteLLM (imagen derivada) como servicios del job; se emite una clave virtual efímera con `max_budget ≤ 0,10 $`.
   - **Cortacircuitos propio fail-closed** en el *harness*: llamadas **secuenciales**, `max_tokens` fijo por caso y acumulador de coste peor caso (precio × tokens máximos) que **aborta antes** de una llamada que pudiera rebasar 0,10 $. Tercera barrera: clave OpenRouter de CI con límite de crédito propio.
   - Modelo pequeño y estable de pago vía OpenRouter (ADR-001), temperatura 0.
   - Puntuación **determinista** (sin LLM-juez): validez contra `output_schema`, campos obligatorios, aserciones por caso y ausencia de PII en la salida.
4. **Veredicto y código de salida:** `PASS` = `0`; `FAIL` = `1` (bajo umbral o regresión mayor que la tolerancia); `INCONCLUSIVE` = `2` (red, 429, 5xx, `503` de *fail-closed*, `BudgetExceededError` o corte del cortacircuitos). Un rechazo del guardrail (`block`) se identifica por su código de error propio en el cuerpo y se evalúa como resultado del caso, no como fallo de infraestructura. `INCONCLUSIVE` no aprueba el check.
5. **Publicación:** comentario único y actualizado en el PR con el diff frente a la línea base + **informe HTML como artefacto** (0 €) + check obligatorio en la protección de `main` (lo configura el usuario).
- **Línea base:** métricas del último run verde de `main` (artefacto). Si no existe o ha caducado, se evalúa solo contra umbrales absolutos y el comentario lo indica. Tolerancia en `policies/gate.yaml` (borrador: −0 pp en PII, −1 caso en canary).
- **Dataset completo:** `eval-full.yml` (`workflow_dispatch` / pre-release); nunca en cada PR.
- **Demo:** un PR real que empeora un prompt y queda bloqueado, enlazado en el README.

## Alternativas descartadas
- **Dataset completo en cada PR:** coste y latencia sin valor marginal.
- **LLM-juez en el canary:** caro, no determinista y *flaky* para un check bloqueante.
- **Presidio por HTTP / `NoOpNlpEngine`:** ver arriba.
- **Solo regex:** recall alto pero FP altos en referencias legales e importes.
- **Detectar cualquier secuencia de 9 dígitos como teléfono:** FP en SKUs e IDs de pedido.

## Consecuencias
- (+) Gate barato, determinista y explicable; tope de coste con tres barreras; métrica PII defendible.
- (−) CI más pesado (servicios Postgres + LiteLLM) y una imagen derivada que mantener.
- (−) Casos del canary y aserciones mantenidos a mano (ruta protegida).
- (−) El bloqueo efectivo depende de que el usuario active el check obligatorio en GitHub.

## Anexo T0 · Motor NLP (2026-12-17)
- Sonda real: con `spacy.blank("es")` a secas, **el contexto tampoco sube el score**, porque el tokenizador en blanco deja los lemas vacíos y el `LemmaContextAwareEnhancer` de Presidio compara lemas.
- **Solución verificada:** componente spaCy mínimo `lower_lemma` que fija `token.lemma_ = token.lower_`. Con él, un móvil sin prefijo pasa de 0,30 a 0,65 con `móvil` o `llamar` y se queda en 0,30 sin contexto (`Pedido 612345678 enviado`). Sigue sin descargar modelos. Se implementa en T3 con su test.

## Anexo Fase 1 · Desvío del split (auditoría de cierre, 2026-12-17)
- **Desvío:** `scripts/gen_pii_dataset.py` estratifica el split por `(dominio, hard_negative)`, no por tipo de entidad como pedía la Decisión A. Resultado: `ES_CIF` queda con 4 spans en `calibration` y 10 en `test` (justo el mínimo).
- **Decisión del usuario:** no regenerar `evals/pii/` (ya se midió `test` una vez); se documenta el desvío. El soporte mínimo en `test` se cumple para las 6 entidades.
- **Compensación en Fase 2:** antes de usar estas métricas como línea base del Eval Gate se añade un **conjunto adversarial manual pequeño** (CIF en minúsculas, DNI con puntos, IBAN con guiones, variantes que el generador no produce), con la misma regla de no ajustar contra `test`.

## Anexo Fase 1 · Contrato del guardrail tras la auditoría (2026-12-17)
- La cobertura de la Decisión A se sustituye por `docs/phases/fase-1/contrato-guardrail-r3.md` (opción C de la revisión de diseño, aprobada por el usuario): lista blanca tipada también del nivel superior, claves internas del proxy intactas y sin copia profunda, escaneo de todo campo de texto del cliente.
- **`image_url` deja de pasar intacto: se rechaza en v1** (FinRAG y CampaignPilot solo envían texto). Reabrirlo exige un ADR.
- La PII en identificadores (nombres de función, ids, `model`) se enmascara como en el resto de campos.

## Anexo Fase 2 · Contratos pre-registrados del Eval Gate (T0, 2026-12-17)
Aprobados por el usuario con el plan v3 (`docs/phases/fase-2/plan.md`) y ADR-003. Candados en `tests/test_gate_contracts.py` y `tests/test_policies.py`.
- **Modelo del canary:** modelo lógico `canary-chat` → `openrouter/openai/gpt-4.1-nano` (no razonador, *structured outputs*, proveedor estable). Tarifa pre-registrada en `policies/gate.yaml` (`1e-7`/`4e-7` USD por token de entrada/salida, OpenRouter a 2026-12-17). Peor caso de los 12 casos ≈ 0,005 $ con factor 1,25 (tope 0,10 $). Si OpenRouter sube el precio más de 1,5× la estimación, el canary aborta en `INCONCLUSIVE`.
- **Contrato de prompts (concreción de la Decisión B):** `template` es la lista de mensajes `system` + `user` con campos `{variable}`. `output_schema` es JSON Schema estricto: objeto cerrado y todos los campos obligatorios. Prompts: `finrag.answer` y `campaignpilot.copy` (1.0.0).
- **Canary:** 12 casos (6 + 6) en `evals/canary/cases.yaml`.
  - Aserciones de un conjunto cerrado: `json_schema`, `equals`, `contains_any`, `not_contains`, `max_chars`, `array_includes`, `max_items`, `no_pii`.
  - Un caso pasa si cumple todas sus aserciones. El canary pasa con **≥ 11 de 12** casos, además de la tolerancia frente a `main`.
  - Un caso por proyecto lleva PII sintética en la entrada y se le exige `no_pii` en la salida.
  - Dos casos son de inyección de instrucciones.
- **Conjunto adversarial** (`evals/pii/adversarial.jsonl`, 26 textos manuales y sintéticos; decisión D1):
  - **16 falsos amigos** con **0 FP bloqueante**: checksum inválido, numeración 900, SKU, referencias legales, importes, `@localhost`…
  - **10 variantes fuera de la spec v1**, con recall **informativo**: DNI con puntos o guion, NIE con guiones, IBAN con espacios o guiones, minúsculas, teléfono con espacios o guiones, email en mayúsculas.
  - Ampliar formatos exige ADR y calibración previa en `calibration`.
- **Línea base (D2-a):** el canary corre también en `push` a `main` cuando cambian `prompts/**`, `policies/**` o `src/llmgate/pii/**`. La línea base solo se toma de esos runs en verde.
- **Dataset completo (D2-b):** `eval-full.yml` y su dataset se posponen a pre-release.
- **Campos declarativos de `policies/pii.yaml`:** `default_action: mask` y `unsupported_call_type: block` no los lee el código. Se mantienen como declaración de lo que el guardrail ya hace, con un candado que impide que diverjan.

## Anexo Fase 2 · Fronteras de los reconocedores: `_` como separador (decisión del usuario, 2026-12-17)
Origen: hallazgo de coordinación al revisar T1a, con pre-revisión independiente `high` (`docs/phases/fase-2/prerevision-fronteras-pii.md`, APROBADO CON CONDICIONES, opción **B1**).
- **Problema:** con `(?<!\w)`/`(?!\w)`, la PII pegada a `_` no se detecta en ningún campo. Ejemplos: `nota_12345678Z`, `factura_12345678Z.pdf`, `cli_ES9121000418450200051332`, `tel_+34612345678`, `ana@example.com_extra`, `_12345678Z_` en Markdown. Con guion sí se detecta. La diferencia no responde a una regla de negocio: `\w` incluye `_`. Levanta la exclusión de `docs/phases/fase-1/contrato-guardrail-r3.md` («límites de palabra con `_`»).
- **Decisión (B1), en el ticket T1c del carril completo, entre T1b y T5; solo cambia `recognizers.py`:**
  - DNI, NIE, IBAN y CIF usan las fronteras Unicode `(?<![^\W_])` / `(?![^\W_])`;
  - el teléfono usa `(?<![^\W_+])` / `(?![^\W_])`;
  - el email solo cambia su frontera derecha, a `(?![^\W_]|-)`;
  - nunca se usan clases ASCII (`12345678Zñ` debe seguir sin detectarse) ni `(?![^\W_-])`.
- **Se mantiene fuera, por diseño:**
  - **PII pegada a letras o dígitos** (`ref12345678Z`, `REFX1234567L`, `NOTES9121…`). Relajarlo introduce falsos positivos en UUID, MD5 y SHA-256 (0,01–0,06 % en Monte Carlo, y hasta el 8 % sin fronteras).
  - **Teléfono sin prefijo pegado a su palabra de contexto** (`movil_612345678`). `spacy.blank("es")` no lo separa en tokens.
- **Coste aceptado:** alrededor del 4 % de los identificadores con la forma exacta `order_<8 dígitos><letra>` o `prod_<letra><8 dígitos>` se enmascaran, igual que ya ocurre con guion. Los hashes, UUID, base64 e identificadores `call_…` dan 0 FP en 50 000 muestras.
- **Pre-registro:** ninguna fila de `evals/pii/dataset.jsonl` ni de `adversarial.jsonl` contiene `_`. Los umbrales y el adversarial no cambian.
- **Orden de medición:**
  1. **Medición base en `calibration`, antes del cambio (2026-12-17):** PASS, P = R = F1 = 1,00 en las 6 entidades y 0 FP en *hard negatives* (38 textos).
  2. Implementación y nueva medición, de nuevo solo en `calibration`.
  3. `test` y el adversarial se miden una única vez en T5, sin reajustar las fronteras después.

## Anexo Fase 2 · Medición única de `test` y del adversarial (T5, 2026-12-17)
Medición hecha una sola vez en la coordinación con el gate real (`scripts/eval_gate.py`). No hubo canary, porque no había clave, y el coste fue 0 €. Se midió tras T1c y **sin ningún ajuste posterior**.
- **Gate determinista: PASS.** Sin errores de versionado ni de tarifas.
- **`test`** (58 textos): P = R = F1 = 1,00 en las 6 entidades y 0 FP en *hard negatives*. Sigue siendo una cifra optimista, porque el dataset es sintético.
- **Adversarial: 0 FP** en los 16 falsos amigos, que es la condición que bloquea.
- **Recall informativo de las variantes fuera de la spec v1** (no bloquea, D1):

| Entidad | Recall | Detectado | No detectado |
|---|---|---|---|
| DNI | 0,67 | guion, minúsculas | puntos (`48.213.976-L`) |
| NIE | 0,00 | — | guiones (`Y-4829173-S`) |
| IBAN | 0,50 | espacios | guiones |
| CIF | 1,00 | minúsculas | — |
| Teléfono | 0,50 | espacios con `+34` | `0034` con guiones |
| Email | 1,00 | mayúsculas | — |

- Las variantes no detectadas (DNI con puntos, NIE e IBAN con guiones, teléfono con guiones) quedan como candidatas a una ampliación de la spec. Esa ampliación exige ADR y calibración previa en `calibration`, y no se ajusta contra este conjunto.

## Anexo Fase 2 · Cambio de modelo del canary (2026-12-18)
Sustituye a la línea «Modelo del canary» del anexo de T0. Aprobado por el usuario **antes** de ejecutar ningún caso con el modelo nuevo.
- **Modelo:** `canary-chat` → `openrouter/mistralai/ministral-14b-2512`. Tarifa `2e-7`/`2e-7` USD por token de entrada/salida (catálogo de OpenRouter a 2026-12-18).
- **Motivo:** las 3 ejecuciones con clave válida sobre `gpt-4.1-nano` se cortaron en `finrag-06`; la tercera confirmó `content_filter`. El usuario comprobó que las sirvió Azure, y en el catálogo público es el único proveedor de ese modelo, así que no se puede enrutar a otro.
- **Criterios de elección:** no razonador, `temperature` y *structured outputs* declarados, proveedor distinto de Azure y precio parecido. `mistral-5-flash` se descartó porque razona siempre y no declara `temperature`.
- **No cambian:** los 12 casos, `min_cases_pass: 11`, la tolerancia ni el tope de 0,10 $.
- **Regla:** si no llega a 11/12, se informa al usuario antes de probar otro modelo. No se rota de modelo hasta que uno apruebe.
