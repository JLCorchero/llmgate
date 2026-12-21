"""Constantes y utilidades puras compartidas por experimento y sesión (Fase 3 · T8d)."""

from __future__ import annotations

import re
from decimal import Decimal

from llmgate.gate.domain.prompts import PromptSpec

COST_TOLERANCE_USD = Decimal("1e-9")
# LiteLLM v1.114.0 escribe el gasto de la clave cada PROXY_BATCH_WRITE_AT (10 s) + jitter (0..5 s).
# 45 s da un margen de 3x el ciclo máximo normal.
DEFAULT_WAIT_TIMEOUT_S = 45.0
_SCHEMA_NAME_RE = re.compile(r"[^A-Za-z0-9_-]")


def sanitize_schema_name(prompt_id: str) -> str:
    """Normaliza el identificador de prompt para usarlo como nombre de esquema."""
    return _SCHEMA_NAME_RE.sub("_", prompt_id) or "response"


def render_messages(prompt: PromptSpec, variables: dict[str, str]) -> list[dict[str, str]]:
    """Interpola las variables del caso en la plantilla del prompt."""
    return [
        {"role": msg.role, "content": msg.content.format(**variables)} for msg in prompt.template
    ]
