# Cierre público de LLMGate · Plan v1.1

- **Estado:** v1.1 (2026-12-21) con las decisiones D1–D4 del usuario; pendiente de pre-revisión y aprobación.
- **Objetivo:** publicar el repo en GitHub con una portada limpia y verificable, sin secretos ni datos personales, sin romper nada de lo fusionado y a 0 € (salvo el canary de ~0,0025 $ que lanzan los PR que tocan el gate).
- **Base:** la plantilla «Prompt de cierre público y limpieza» (cierre público híbrido) y los pendientes de `MEMORY.md`.

## Inventario de partida (comprobado)
- Repo privado, 212 commits en `main`. Correos de autor del historial: solo `noreply`.
- Versionados e internos: `AGENTS.md` (operativo, largo) y `MEMORY.md`. No existen `.agents/`, `opencode.json` ni `skills-lock.json`; `.claude/` existe en local, sin versionar ni ignorar.
- `scripts/check_skeleton.sh` exige `AGENTS.md` y `MEMORY.md`: hay que actualizarlo al retirar `MEMORY.md`.
- Nombres de modelos o agentes del flujo de trabajo y la palabra «Orquestador»:
  - 26 documentos de `docs/phases/`;
  - 3 ADR;
  - unos 10 comentarios o docstrings en `tests/`, `Makefile`, `policies/` y `docker/smoke/`.
- `claude-opus-4.6` en el experimento es el modelo de referencia medido: es contenido técnico y se queda.
- 3 encargos de `docs/phases/` llevan la ruta local del repo.
- 5 mensajes de commit en `main` con jerga interna (`ab82d04`, `1486461`, `8db5b29`, `6e4a6d2` y `7f46a31`).
- `gitleaks` no está instalado. Nunca se ha hecho un escaneo de secretos del historial completo.
- README desactualizado («Fase 3 en curso»). `SPEC.md` §7 no lista ADR-005 ni las fases 3 y 4.
- Panel publicado sin `Permissions-Policy` y sin la corrección de la franja de cifras.
- Smoke con un fallo intermitente previo en el paso 11 (logs de `litellm`).

## Tickets
### C0 · Escaneo de secretos y datos personales (Orquestador)
- `gitleaks` del historial completo y del árbol, con la imagen oficial fijada por digest, en Docker y a 0 €. Cualquier hallazgo real bloquea el cierre y se consulta.
- `.env` ignorado y `.env.example` sin valores reales.
- Datos de prueba sintéticos.
- Sin rutas locales ni correos en lo versionado.
- CA: informe en `docs/phases/cierre/escaneo.md` con la orden exacta, la versión y el resultado.

### C1 · Smoke determinista en el paso 11 (carril rápido)
- Capturar los logs de `litellm` y `litellm-block` justo después de los pasos que los generan, en lugar de al final.
- CA: test de regresión y 3 ejecuciones seguidas de `make smoke` en verde.

### C2 · Panel: `Permissions-Policy` y republicación (requiere confirmación para desplegar)
- Cabecera `Permissions-Policy` restrictiva en `deploy/vercel.json` y en nginx, con su test de paridad. Se republica la demo con la corrección de la franja de cifras.
- CA:
  - revisión de seguridad del artefacto con Neon `medium` (worker nuevo), con veredicto `APTO PARA PUBLICAR`;
  - el despliegue en Vercel solo con confirmación expresa;
  - lo servido idéntico a `dist/release.sha256`.

### C3 · Documentación pública (Orquestador)
- README final:
  - problema, solución y resultados con cifras reales (gate en rojo 7/12, experimento de ahorro, sesión real, smoke);
  - arquitectura y cómo ejecutarlo a 0 €;
  - enlaces a la demo, al PR #2, a las guías y a los ADR;
  - limitaciones.
- `SPEC.md` §7 al día.
- Comentarios y docstrings sin «Orquestador» (se cambia por un término neutro, sin tocar lógica).
- `docs/phases/` según la decisión D1, y sin rutas locales.
- CA: `make check` en verde; `git grep` sin rutas locales y, en código, tests y configuración, sin nombres internos.

### C4 · Contexto operativo fuera del repo (Orquestador)
- Archivo en Obsidian `LLMGate — Archivo operativo (AGENTS y MEMORY).md`, con el formato de los otros proyectos: Prompt 1, Prompt 2 y copias íntegras.
- `AGENTS.md` público de 20 a 25 líneas, agnóstico.
- `git rm MEMORY.md`, con `MEMORY.md`, `.claude/`, `.agents/`, `opencode.json` y `skills-lock.json` en `.gitignore`.
- `check_skeleton.sh` deja de exigir `MEMORY.md`.
- CA: `make check` y `make smoke` en verde; nada del repo depende de `MEMORY.md`.

### C5 · Auditoría de seguridad de publicación (Neon `medium`, worker nuevo)
- Repaso del repo completo como lo verá un tercero:
  - secretos;
  - datos personales;
  - superficie de los workflows ante PR de forks (ya usa `pull_request`, no `pull_request_target`);
  - instrucciones seguras en las guías;
  - nada interno en la portada.
- CA: veredicto `APTO PARA PUBLICAR` o hallazgos resueltos.

### C6 · Publicación (cada paso con visto bueno expreso)
1. PR de la rama `cierre-publico` y fusión.
2. Cambio de visibilidad a público. **Irreversible en la práctica: forks, clones e índices.**
3. Protección de `main` con `eval-gate` como check obligatorio (D6), que el plan de GitHub solo permite en repos públicos.
4. Comprobar que el PR #2 enlazado en el README se ve en rojo.
5. Diario y stack de Obsidian cerrados, con la frase final y los siguientes pasos.

## Decisiones del usuario (2026-12-21)
- **D1 · `docs/phases/` se queda, con nombres neutros:**
  - «revisor» en lugar de los nombres de modelos;
  - «coordinación» en lugar de «Orquestador»;
  - «auditoría de seguridad» en lugar de «Prompt D»;
  - sin rutas locales.
  - Los nombres de fichero que llevan jerga (`prerevision-neon-high.md`, `prompt-d-panel*.md`) se renombran y se actualizan sus referencias.
- **D2 · El historial no se reescribe:** se aceptan los 5 mensajes con jerga suave.
- **D3 · La demo se republica** con `Permissions-Policy` y la corrección de la franja (C2), tras la revisión de seguridad y con confirmación del despliegue.
- **D4 · Solo el escaneo único** y bloqueante de C0; sin job nuevo en CI.

## Fuera de alcance
- Los pendientes de carril rápido de PII: aviso de soporte 0, NIE `X0000000` y `hard_negative_fp`. Van al README como limitaciones o siguientes pasos.
- `eval-full.yml` (pre-release).
- La no retención de datos en OpenRouter: es un ajuste de la cuenta del usuario, no del repo.
