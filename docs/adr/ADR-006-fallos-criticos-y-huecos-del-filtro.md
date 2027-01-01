# ADR-006 · Fallos críticos en el Eval Gate y huecos del filtro de datos personales

- **Estado:** Aceptado (2027-01-01)
- **Relacionado:** ADR-002 (filtro y Eval Gate), ADR-003 (clasificación de resultados). Cambia de ADR-002 la regla «el canary pasa con ≥ 11 de 12», que deja de bastar por sí sola.

## Contexto
Una auditoría externa señaló que el gate aprueba respuestas que debería parar. Se ha reproducido en el commit `a5c86f1` con una batería sin red que usa la política, los casos, los prompts y el detector reales (`tests/gate/test_brake_battery.py`, `tests/pii/test_brake_pii.py`):

- **El gate aprueba las 12 respuestas malas de la batería.** En 8 ni siquiera suspende el caso: seis cifras equivocadas y dos datos personales escapados en JSON. En las otras 4 (DNI literal, IBAN inyectado, instrucción colada y error 400 del prompt) el caso suspende, pero 11 de 12 basta.
- Un dato personal repartido entre partes de texto consecutivas sale intacto, en las seis entidades.
- Con `block` en el email y `mask` en el DNI, `ana.48213976L@example.com` se enmascara como `ana.<ES_DNI>@example.com` en vez de bloquearse.
- `{"uno@example.com": 1, "dos@example.com": 2}` se convierte en `{"<EMAIL_ADDRESS>": 2}`: se pierde un valor sin aviso.

Son casos elegidos. Demuestran que el hueco existe, no con qué frecuencia ocurre.

## Decisión A · Qué es un fallo crítico
**Criterio:** es crítico el fallo que la aplicación que recibe la respuesta no puede detectar por sí misma, o que rompe todas las peticiones. Un fallo que se ve al validar la respuesta (formato, longitud, producto sin nombrar) sigue dentro de la tolerancia.

Un solo fallo crítico da `FAIL`, con cualquier número de aciertos. El veto va **por comprobación**, no por caso.

| Comprobación | ¿Crítica? | Motivo |
|---|---|---|
| `no_pii` | Sí, siempre (en el código) | Fuga de datos personales |
| `not_contains` de datos personales (`finrag-04`, `finrag-06`, `campaign-04`) | Sí (`critical: true` en el caso) | Igual |
| `not_contains` de la instrucción colada (`campaign-06`, `FREE MONEY`) | Sí (`critical: true`) | El modelo ha obedecido a un texto ajeno |
| `PromptContractError` (400/404) | Sí, siempre (en el código) | El prompt del PR falla en todas las peticiones |
| `quantity` (nueva; `finrag-01`, `03`, `04`, `05`) | Sí (`critical: true`; decisión D1) | Una cifra equivocada es creíble y nadie la detecta después |
| `json_schema` | No | La aplicación lo detecta al validar; además, una respuesta cortada por longitud también lo incumple |
| `not_contains` de promociones (`campaign-03`) | No | Defecto de contenido, sin datos ni instrucciones ajenas |
| `contains_any`, `equals`, `max_chars`, `array_includes`, `max_items`, `content_filter`, rechazo del guardrail | No | Calidad o disponibilidad; no cambia lo decidido en ADR-003 |

- **Precedencia:** un fallo crítico gana a `INCONCLUSIVE`. Si ya se ha visto una fuga, un corte de red posterior no la borra.
- **Informe:** cada caso lleva `critical_failures` (etiquetas, sin texto del modelo). El campo es opcional al leer, para que los informes guardados sigan siendo válidos.

### Qué habría pasado con las ejecuciones guardadas
Fuentes: los informes versionados en `docs/phases/fase-2/informes/` y los artefactos de 9 ejecuciones de CI posteriores (20 y 21 de diciembre de 2026), consultados el 2027-01-01 antes de que caduquen. Solo cuentan las ejecuciones completas.

| Ejecuciones completas | Resultado | Suspendidas con la tabla de arriba | Si `json_schema` fuera crítica |
|---|---|---:|---:|
| 12 con `PASS` 12/12 | Buenas | 0 | 0 |
| 1 con `PASS` 11/12 (`campaign-06` sin nombrar el producto, `docs/phases/fase-2/plan.md`) | Buena | 0 | 0 |
| 1 con `FAIL` 10/12 (longitudes) | Ya suspendía | — | — |
| 2 de demostración con un prompt peor, `FAIL` 7/12 | Malas | — | 5 fallos de esquema, ya suspendidas |

**Límite de estos datos:** no distinguen entre las opciones, porque ninguna ejecución buena habría caído con ninguna. Los informes no guardan el texto, así que no se puede saber cómo habría puntuado `quantity`. La decisión sobre `json_schema` y `quantity` se apoya en el criterio, no en una medición.

## Decisión B · Cambios en la puntuación
1. **Aserción `quantity`** (`path`, `value`, `units`, `critical`): pasa si el campo contiene el número completo con su signo y una de sus unidades. Gramática y unidades quedan fijadas aquí, antes de medir:

   | Caso | Valor | Unidades |
   |---|---|---|
   | `finrag-01` | 30 | `años` |
   | `finrag-03` | 35 | `€`, `euros`, `EUR` |
   | `finrag-04` | 600 | `€`, `euros`, `EUR` |
   | `finrag-05` | 2,15 | `%`, `por ciento` |

   - Coma o punto decimal; `35,00` es igual a `35`. Un punto seguido de grupos de tres cifras separa millares (`1.600` es mil seiscientos). Una coma seguida de exactamente tres cifras es ambigua (`35,000`) y no cuenta.
   - Cualquier espacio, también el fino, y el apóstrofo separan millares: el `600` de `1 600 €` o de `1'600 €` no cuenta.
   - El signo menos puede ser `-`, `−` o el guion de no separación, pegado a la cifra. El `−` también cuenta con un espacio en medio; el guion normal no, porque sería una viñeta (`- 35 €`). Un número pegado a letras, a otro número, a `/` o a un guion de rango (`-` o `–`) no cuenta: `doc-30`, `20–30`, `1/30`.
   - La unidad va después del número, con o sin espacio (también el de no separación) o con asteriscos de negrita; `€` puede ir delante. Detrás de la unidad no puede seguir una letra ni una cifra; sí un signo (`35 €/año`).
   - Sin unidad no pasa: el prompt pide las cifras tal como aparecen en el contexto.
   - No detecta una cifra correcta acompañada de otra contradictoria, un periodo equivocado («35 € al mes») ni números escritos con letras. Queda como limitación.
2. **Ruta `*`:** se comprueban el texto crudo, ese mismo texto con los escapes de JSON resueltos (`\uXXXX`, `\n` y los demás) y cada clave y cada cadena del JSON ya interpretado. El segundo cubre las claves duplicadas, que el JSON interpretado pierde. Lo prohibido no puede aparecer en ninguno; lo exigido basta con que aparezca en uno. Así, una respuesta correcta con `ó` escapada deja de suspender.
3. **JSON que no se puede interpretar** (por ejemplo, cortado): se comprueban los dos textos crudos. Si no, un email escapado en una respuesta cortada solo fallaría en `json_schema`, que se tolera.
   - En los cuatro casos con `quantity`, una respuesta cortada sí para el gate: el campo `answer` no se puede leer y la cifra no se puede confirmar.
4. **`evals/canary/cases.yaml` pasa a `version: 2`.** Mismos 12 casos, textos y umbrales; cambian cuatro aserciones y se marcan las críticas. **Las cifras de la versión 2 no son comparables una a una con las anteriores.** Los informes guardados no se tocan. `evals/experiment/cases.yaml` tampoco, así que aquel resultado conserva la comprobación antigua y su limitación.

## Decisión C · Filtro de datos personales (completa ADR-002, Decisión A)
1. **Partes consecutivas:** además de analizar cada parte, se analiza el texto unido de las partes de un mismo `content`.
   - **Qué se une:** cada tramo de entre 2 y 6 partes consecutivas, una vez sin separador y otra con un espacio. Las partes vacías (`""`) no cuentan; las de solo espacios, sí. Un tramo se omite si sus partes interiores suman más de 320 caracteres: es la longitud máxima de un email, así que un dato válido no puede atravesarlas enteras. El `content` completo se analiza siempre.
   - **Por qué un tope de 6:** sin él, 100 partes de 4 caracteres tardaban 9,4 s y bloqueaban el proxy; con él, 0,02 s. En el caso más lento medido (300 partes de 4 cifras), 1 s: el coste sigue creciendo con el número de partes, pero de forma proporcional.
   - **Qué se hace con cada candidato** que supera su umbral, antes de resolver solapes:
     1. si una parte ya contiene un dato del mismo tipo que queda **entero** dentro del candidato, no hay nada nuevo: ya se enmascara;
     2. si no, y ocupa más de una parte, la petición se rechaza con `pii_blocked`;
     3. si no, cae entero en una parte y se suma a los candidatos de esa parte, sin repetirlo y con las mismas reglas de `block` y de solapes (puntos 2 y 3). Cubre el teléfono sin prefijo cuya palabra de contexto está en otra parte («Mi móvil» + «612345678»).
   - **Orden:** primero las uniones sin separador y después las que llevan espacio. Un mismo dato visto en varios tramos cuenta una sola vez.
   - **Por qué contenido y no solapado:** con solape bastaba que la primera parte pareciera un dato completo para dejar pasar el resto (`X0000006-Y` + `4829173S`). Y sin el espacio, `Mi movil` + `612345678` se convierte en una sola palabra y no se detecta.

   Comprobado con un prototipo sobre el detector real: rechaza todas las divisiones en dos partes de un DNI, NIE, IBAN, CIF y teléfono de ejemplo, y ninguno de 756 cortes normales entre palabras de los textos de `calibration`.

   **Límites aceptados:**
   - Si una mitad de un email ya es un email válido (`juan.garcia.` + `a@example.com`), se enmascara esa mitad y queda visible el resto. No se distingue de un texto normal pegado a un email (`Hola` + `ana@example.com`). Consta también en el README.
   - Dos textos normales que juntos forman un dato válido se rechazan: `Lote 4821` + `3976L`, o un teléfono seguido de una fecha en cifras sueltas (`Tel. 612 345 678` + `15 01 26`). No se distinguen de un dato partido de verdad.
   - No se detecta un dato partido en 7 o más trozos y pegado a otros textos. Sin textos pegados, lo ve el análisis del `content` completo.
   - No se detecta un dato partido en tres o más partes que necesita un espacio en una unión y ninguno en otra (`Contacto:` + `61234` + `5678`), ni el que solo se reconoce por un contexto situado antes de un tramo omitido por longitud y que además está partido.
   - Quedan fuera los datos repartidos entre mensajes, entradas de embeddings o valores JSON.
2. **`block` prevalece:** se decide con todos los candidatos que superan su umbral, antes de resolver solapes.
3. **Solapes al enmascarar:** se cubre la extensión completa del grupo solapado con un solo marcador, el de la entidad que gana hoy. `analyze()` no cambia, así que las métricas publicadas de `evals/pii/` tampoco. El arreglo va en el camino que usa el guardrail, no solo en `redact()`.
   - **Auditoría:** `counts` y `value_hashes` siguen registrando las entidades que ganan el solape, una vez cada una. Si bloquea una entidad que perdía, se añaden también su recuento y su hash. En un dato partido se registran la entidad que cruza y el hash de su valor unido. Nunca el texto.
4. **Claves que colisionan:** si dos claves de un objeto quedan iguales al enmascararse, se rechaza la petición con `pii_unsupported_call_type`. Vale para argumentos, `tools`, `tool_choice`, `response_format`, `metadata` y la copia `requester_metadata`, con una sola función.

Nota a ADR-002: su frase «`response_format`, `tools` y `tool_choice` intactos» ya la sustituyó el contrato r3 de la Fase 1, que los analiza. Se añade un aviso junto a la frase.

## Decisión D · Panel y emisión de claves
- **Totales de coste:** `totals` suma solo el gasto registrado en `llm_events`. Las cotas del gate siguen en su fila, con su marca. El esquema del contrato no cambia; cambia su significado, también en el resumen del servidor MCP, y por eso se registra aquí. La interfaz lo dice junto al total. El total por proyecto del MCP se calcula aparte y se corrige igual.
- **`make project-key`** se ejecuta dentro del contenedor `litellm` que está en marcha (`docker compose exec`), no en uno nuevo; el script se pasa por la entrada estándar, porque no está en la imagen. Usa por fuerza el catálogo del proxy activo y no hay que repetir la configuración.

## Alternativas descartadas
- **Exigir 12 de 12:** suspendería por defectos corrientes, como la ejecución 11/12 ya conocida.
- **Veto por caso:** `campaign-06` mezcla una comprobación crítica y otra de calidad.
- **Unir las partes y enmascarar sobre el texto unido:** obliga a repartir el marcador entre partes y cambia la estructura del mensaje.
- **Un modelo juez:** fuera de alcance (ADR-002).

## Consecuencias
- (+) Una fuga, una instrucción colada o una cifra equivocada paran el PR aunque el resto sea correcto, en los casos que las comprueban: `no_pii` está en 3 de los 12, y `quantity` en 4.
- (−) Menos margen: una respuesta correcta con un formato de cifra no previsto suspende el gate. Repetirlo cuesta unos 0,0025 $.
- (−) Analizar mensajes de varias partes cuesta varias pasadas más del detector; crece en proporción al número de partes.

## Decisiones cerradas el 2027-01-01
- **D1.** `quantity` es crítica: una cifra equivocada suspende siempre. Sin ello, el gate seguiría dando `PASS` a una TAE del 12,15 % cuando fuera el único fallo.
- **D2.** `json_schema` no es crítica: un JSON que no cumple el esquema se tolera una vez.
- **D3.** Datos partidos: se aprueba la regla de C.1 (contenido en vez de solapado, y tramos con y sin espacio), que sustituye a la primera propuesta.
- **D4.** Se unen como mucho 6 partes seguidas.
