"""Serialización JSON determinista del export del panel (Fase 3 · T9)."""

import json

from llmgate.readmodels.domain.views import PanelExport


def serialize_export(export: PanelExport) -> str:
    """Serializa el export con claves ordenadas, UTF-8, dos espacios y salto final."""
    payload = export.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
