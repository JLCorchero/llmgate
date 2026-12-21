> Nota de publicación: se neutralizaron nombres internos de herramientas y rutas locales sin alterar hallazgos ni conclusiones.

Pre-revisión completada en solo lectura sobre `fase-2-eval-gate` con pruebas empíricas en `PiiEngine(load_policy("policies/pii.yaml"))` y simulación Monte Carlo (50.000 muestras/clase) sin medir `test` ni ejecutar el gate sobre `adversarial.jsonl`. Se recomienda la variante acotada **B1** (tratar únicamente `_` como separador con fronteras Unicode en `recognizers.py`) en un ticket propio de carril completo (`T1c`, tras T1b y antes de T5), rechazando relajar letras (B2/B3) y rechazando la opción C. Queda pendiente la decisión del usuario, el anexo a ADR-002 y la apertura del ticket T1c antes de ejecutar el gate sobre `adversarial.jsonl` en T5.

# Veredicto
**APROBADO CON CONDICIONES**

- **Opción recomendada:** **B1** (subconjunto estricto de **(B)**): tratar **solo `_`** como separador en `src/llmgate/pii/recognizers.py` usando fronteras Unicode `(?<![^\W_])` / `(?![^\W_])` para DNI, NIE, IBAN, CIF y teléfono (`(?<![^\W_+])`), y `(?![^\W_]|-)` en la frontera derecha de `EMAIL_REGEX`. **No** relajar letras ni dígitos contiguos (descartar B2/B3) y **descartar (C)**.
- **Condiciones para aprobar:** (1) prohibir explícitamente relajar letras (`ref12345678Z` y `REFX1234567L` quedan bloqueados por diseño y documentados en ADR-002); (2) usar clases Unicode `[^\W_]` (no ASCII `[A-Za-z0-9]`) y frontera derecha `(?![^\W_]|-)` en email; (3) ejecutarlo en **ticket propio de carril completo (`T1c`)** con anexo a ADR-002 antes de T5 y calibración previa solo en `calibration`.

---

# Hallazgos (`P0/P1/P2` × `aplicable-directo`/`escalar`)

### [P0 · escalar] Rechazar la relajación frente a letras (`(?<![0-9])` / solo dígitos) y rechazar la opción (C)
- **Por qué no relajar letras (B2/B3):**
  - Las 6 letras hexadecimales (`A–F`) son **todas** válidas como letra de control de DNI (`TRWAGMYFPDXBNJZSQVHLCKE`) y como letra de organización y control de CIF (`ABCDEFGHJNPQRSUVW` / `JABCDEFGHI`).
  - Rompe `ADR-002:35` y `tests/pii/test_engine.py:322`: `'REFX1234567L'` → en B3 detecta `ES_NIE:'X1234567L'`; `'PREFIXB12345674'` → `ES_CIF:'B12345674'`; `'NOTES9121000418450200051332'` → `ES_IBAN:'ES9121000418450200051332'`.
  - Introduce falsos positivos reales en UUID v4, MD5 y SHA-256 (Monte Carlo, `N=50.000`, `seed=20261217`):
    - B2 (`(?<![0-9])` en DNI): UUID `7/50.000` (`0,01 %`, ej. `'518e6638-4ce6-fcc7-de10-23a31224776e'` → `ES_DNI:'31224776e'`), MD5 `4/50.000` (`'7605ce84f26d5f61024073d93861399d'` → `ES_DNI:'93861399d'`), SHA-256 `7/50.000` (`'...07127803b'` → `ES_DNI:'07127803b'`).
    - B3 (sin límite de letras): UUID `21/50.000` (`0,04 %`, ej. `'942c3ae2-cbc5-3fce-4ed9-20bf3206620a'` → `ES_CIF:'f3206620a'`), MD5 `25/50.000` (`0,05 %`), SHA-256 `31/50.000` (`0,06 %`).
    - Sin límites (B4): UUID `0,60 %`, MD5 `3,50 %`, SHA-256 `7,97 %`.
- **Por qué no (C) (tokenizar por `[_\W]` o solo en identificadores):**
  - Tokenizar por `[_\W]` destruye las entidades con separadores y el contexto (probado en motor real):
    - `'ana_b@example.com'` → `split [_\W]` devuelve `[]` (fuga total); `split '_'` devuelve solo `('b@example.com', EMAIL_ADDRESS)`, truncando a `'ana_<EMAIL_ADDRESS>'`.
    - `'cliente_ES91 2100 0418 4502 0005 1332'` → `split [_\W]` devuelve `[]`.
    - `'tel +34 612 345 678'`, `'mi movil es 612345678'`, `'DNI 12345678-Z'` → `split [_\W]` devuelve `[]` en los tres.
  - Limitarlo solo a campos de identificadores en `guardrail.py` duplica la lógica de escaneo/offsets/hashes/conteos en un fichero crítico y deja sin cubrir el `content` de los mensajes (nombres de fichero, `doc_id` de FinRAG, URLs, Markdown `_..._`).

### [P1 · escalar] Cerrar las fugas con `_` adoptando B1 en `recognizers.py` (ticket propio `T1c` en carril completo)
- **Riesgo real (Invariante 5) medido en `PiiEngine` actual:**
  - FinRAG (`doc_id`, nombres de fichero, citas, `metadata`):
    - `'doc_contrato_12345678Z_v2'` → `allow` (fuga)
    - `'factura_12345678Z.pdf'` → `allow` (fuga)
    - `'contrato_ES9121000418450200051332.pdf'` → `allow` (fuga)
    - `'empresa_B12345674_2026'` → `allow` (fuga)
  - CampaignPilot (`metadata`, `tool_calls`, `arguments`, `user`, URLs):
    - `'{"dni_12345678Z": true}'` → `allow` (fuga)
    - `'{"cliente_id": "cli_12345678Z"}'` → `allow` (fuga)
    - `'call_12345678Z'` / `'buscar_cliente_12345678Z'` → `allow` (fuga)
    - `'lead_ES9121000418450200051332_2026'` / `'nie_X1234567L'` → `allow` (fuga)
    - `'https://app.es/clientes/cli_12345678Z/perfil'` → `allow` (fuga)
    - `'tel_+34612345678'` / `'tel_0034612345678'` / `'tel_(+34)612345678'` / `'+34612345678_ext'` → `allow` (fuga incluso con prefijo internacional explícito)
    - `'ana@example.com_2026'` / `'ana@example.com_extra'` / `'_ana@example.com_'` → `allow` (fuga de email con `_` a la derecha)
  - Texto natural con Markdown:
    - `'_12345678Z_'`, `'__12345678Z__'`, `'_ES9121000418450200051332_'` → `allow` (mientras `'*12345678Z*'` → `mask | '*<ES_DNI>*'`).
- **Balance FP de B1 (Monte Carlo `N=50.000`):**
  - **0 / 50.000 (`0,00 %`)** en UUID v4, MD5, SHA-256, Base64, Base64URL (con `_`), OpenAI `call_<24 alnum>` y ULID.
  - Nota sobre «IBAN dentro de hash hexadecimal»: en hex puro (`[0-9a-f]`) no existe la letra `s` (ni `x/y/z`), por lo que la tasa de FP de `ES_IBAN` y `ES_NIE` es **exactamente 0 %** en MD5/SHA-256/UUID. Sobre `ES` + 22 dígitos aleatorios la tasa teórica es `1/97 = 1,03 %`.
  - Donde B1 sí produce FPs es en identificadores con `_` que siguen exactamente el patrón de DNI/CIF:
    - `order_<8dig><A-Z>` (`'order_36897449K'`): `1.910/50.000` (`3,82 %`; teórico `1/26 = 3,85 %`, o `1/23 = 4,35 %` sobre letras válidas de DNI).
    - `prod_<A-Z><8dig>` (`'prod_E08654980'`): `2.178/50.000` (`4,36 %`; teórico `(11/26)·0,99·(1/10) = 4,19 %`; con letra final `[A-Z][0-9]{7}[A-Z]`, teórico `1,93 %`).
    - `export_<YYYYMMDD><a-z>.csv` (`'export_20200519x.csv'`): `1.944/50.000` (`3,89 %`).
    - `build_<9 hex>` (`'build_c9729565c'`): `88/50.000` (`0,18 %`).
  - **Punto clave:** con guion (`-`) el motor **ACTUAL ya enmascara exactamente esos mismos casos** (`'order-36897449K'` → `mask | 'order-<ES_DNI>'`, `'prod-E08654980'` → `mask | 'prod-<ES_CIF>'`, `'export-20200519x.csv'` → `mask`, `'build-c9729565c'` → `mask`). La diferencia actual entre `-` y `_` no responde a una frontera de negocio sino al accidente de que `\w` en regex incluye `_`.

### [P1 · aplicable-directo] Detalles técnicos obligatorios en los regex de B1 (Unicode y frontera derecha de email)
- **Usar `(?<![^\W_])` / `(?![^\W_])`, nunca ASCII `(?<![A-Za-z0-9])`:**
  - Evidencia: en `'12345678Zñ'`, el patrón ASCII devuelve `['12345678Z']` (FP en letra española), mientras `(?![^\W_])` devuelve `[]`.
- **Frontera derecha de `EMAIL_REGEX` como `(?![^\W_]|-)` (sin tocar su frontera izquierda):**
  - La frontera izquierda actual ya captura `'nota_ana@example.com'` → `'<EMAIL_ADDRESS>'` y `'ana_b@example.com'` → `'<EMAIL_ADDRESS>'` porque `_` forma parte del local-part.
  - En la frontera derecha, `(?![\w-])` deja escapar `'ana@example.com_extra'` y `'_ana@example.com_'`. Con `(?![^\W_]|-)`:
    - `'ana@example.com_extra'` → `['ana@example.com']`
    - `'ana@example.com-extra'` → `[]` (no trunca mal)
    - `'ana@example.com-extra.org'` → `['ana@example.com-extra.org']`
    - `'ana@example.comñ'` → `[]`
  - **Ojo al bug sutil probado:** escribir `(?![^\W_-])` sería erróneo porque `-` dentro de la clase negada permite `-` y trunca `'ana@example.com-extra'` a `'ana@example.com'`.
- **Teléfono en B1 (`(?<![^\W_+])` y `(?![^\W_])`):**
  - `sku_612345678` sigue dando `0 %` FP (score base `0,30 < 0,50`).
  - Pasan a detectarse `'tel_+34612345678'`, `'tel_0034612345678'`, `'tel_(+34)612345678'`, `'+34612345678_ext'`, `'mi movil es id_612345678'` y `'tel. 612345678_ext'`.

### [P2 · escalar] Documentar dos limitaciones remanentes en el anexo de ADR-002
1. **PII pegada a letras sin separador** (`'ref12345678Z'`, `'IBANES9121000418450200051332'`, `'REFX1234567L'`): exclusión consciente por coste de FP en hashes/UUIDs y `ADR-002:35`.
2. **Teléfono sin prefijo pegado a su palabra de contexto** (`'movil_612345678'`, `'movil-612345678'`, `'movil:612345678'`, `'movil=612345678'`): verificado en `_LightSpacyNlpEngine` que `spacy.blank("es")` devuelve un único token `('movil_612345678', 'movil_612345678')`, por lo que `LemmaContextAwareEnhancer(whole_word)` no aplica *boost* y el score queda en `0,30 < 0,50`. No conviene tocar el tokenizador de spaCy dentro de B1.
3. **Referencia cruzada a Fase 1:** `docs/phases/fase-1/contrato-guardrail-r3.md:41` listaba explícitamente `límites de palabra con _ (call_12345678Z)` como fuera de alcance de Fase 1; el anexo a ADR-002 debe declarar que B1 levanta esa exclusión.

### [P2 · aplicable-directo] Pre-registro, alcance, ubicación y tests de mutación
- **Pre-registro (`policies/gate.yaml` y `evals/pii/adversarial.jsonl`):**
  - Inspeccionadas las 26 filas de `evals/pii/adversarial.jsonl` (16 `false_friend` + 10 `out_of_spec_variant`) y las 96 de `evals/pii/dataset.jsonl`: **ninguna contiene `_`**.
  - B1 tiene **impacto estrictamente nulo** sobre los 16 falsos amigos y las métricas de `dataset.jsonl` (`pii_metrics_pp: 0` intacto), y no requiere tocar `policies/gate.yaml` ni `adversarial.jsonl`.
  - **Orden que respeta la regla de no ajustar contra `test` ni contra el adversarial:** (1) decisión del usuario + anexo ADR-002; (2) medición base solo en `calibration`; (3) tests en rojo + implementación en `recognizers.py` + verificación en `calibration`; (4) solo cuando T5 esté implementado se ejecutan `test` y `adversarial.jsonl` una sola vez, sin reajustar fronteras a posteriori.
- **Ubicación y carril:**
  - **Ticket propio en carril completo (`T1c`)**, tras T1b y **antes de T5** (antes de la primera medición del adversarial y antes de la línea base en T7).
  - **No** carril rápido (`src/llmgate/pii/recognizers.py` es ruta crítica y requiere anexo ADR-002 en `docs/adr/`). **No** mezclar en T1a (seguridad de `guardrail.py`/`audit.py` en curso) ni en T1b (infraestructura `mock-llm` SSE + `smoke.py`).
  - Asignable a **Implementador A** en carril completo: toca **1 solo fichero de producción** (`src/llmgate/pii/recognizers.py`; no toca `guardrail.py`, `engine.py`, `validators.py` ni `policies/*.yaml`), más `tests/pii/test_recognizers.py`, `tests/pii/test_engine.py`, `tests/pii/test_guardrail.py`, y el anexo en `docs/adr/ADR-002-pii-espana-eval-gate.md` en la coordinación.
- **Tests de mutación que deben cubrir `T1c`:**
  1. Revertir izquierda `(?<![^\W_])` → `(?<!\w)`: fallan `nota_12345678Z`, `nie_X1234567L`, `cliente_ES9121000418450200051332`, `cif_B12345674`, `tel_+34612345678`, `tel_0034612345678`, `tel_(+34)612345678`, `mi movil es id_612345678`, `_12345678Z_`.
  2. Revertir derecha `(?![^\W_])` → `(?!\w)` y email `(?![^\W_]|-)` → `(?![\w-])`: fallan `12345678Z_cliente`, `ES9121000418450200051332_ok`, `B12345674_2026`, `+34612345678_ext`, `ana@example.com_extra`, `_ana@example.com_`.
  3. Cambiar `[^\W_]` por ASCII `[A-Za-z0-9]`: falla negativo `12345678Zñ` / `á12345678Z`.
  4. Relajar frontera de letras (`(?<![0-9])`) o meter el bug `(?![^\W_-])`: fallan `REFX1234567L`, `PREFIXB12345674`, `NOTES9121000418450200051332`, `ref12345678Z`, `518e6638-4ce6-fcc7-de10-23a31224776e`, `761280ffb589676b7e9cd9fb38a793d43d5952de53f3bc5a078b05f07127803b`, `ana@example.com-extra` y `ana@example.com-extra.org`.
  5. Regresión de email y teléfono sin contexto: `ana_b@example.com` sigue enmascarándose entero; `sku_612345678` y `movil_612345678` siguen en `[]`.
  6. Integración end-to-end en `guardrail.py` (sin tocar `guardrail.py`): `metadata={"nota_12345678Z": "cli_ES9121000418450200051332"}`, `tool_calls[].id="call_12345678Z"`, `function.name="buscar_12345678Z"`, `arguments='{"dni_12345678Z": "ok"}'`.

---

# Preguntas de desafío
1. **Colisión real en IDs de FinRAG y CampaignPilot:** B1 enmascarará ~3,8 % de cualquier ID tipo `order_<8dig><A-Z>` o `export_<YYYYMMDD><a-z>.csv` y ~4,2 % de `prod_<A-Z><8dig>` (exactamente igual que el motor actual ya hace con guion `-`). ¿Existen identificadores reales con esa estructura exacta en FinRAG o CampaignPilot, o sus esquemas (`doc-hipoteca-01`, `CMP-2024-000123`, UUIDs) quedan fuera de esa forma?
2. **Impacto en proveedores de `function.name` enmascarado (`buscar_12345678Z` → `buscar_<ES_DNI>`):** OpenAI/OpenRouter exigen `^[a-zA-Z0-9_-]+$` en `function.name` y devolverán `400` si el guardrail sustituye por `<ES_DNI>` (comportamiento ya aprobado en ADR-002). En la tabla cerrada de `LlmOutcome` de T4, ¿queda garantizado que ese `400` se clasifica como error de contrato/petición y nunca como `INCONCLUSIVE`?
3. **Teléfonos sin `+34` pegados a su etiqueta (`movil_612345678`, `tel:612345678`, `tel=612345678`):** Dado que `spacy.blank("es")` no separa por `_`, `-`, `:` ni `=`, estos casos siguen sin detectarse incluso con B1. ¿Se acepta como limitación coherente con la decisión del usuario de ADR-002 sobre teléfonos sin prefijo, o se prevé evaluar infijos en `_LightSpacyNlpEngine` en una fase futura?
