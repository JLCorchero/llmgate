"""Serialización JSON determinista del export del panel (Fase 3 · T9)."""

from llmgate.readmodels.domain.views import PanelExport


def serialize_export(export: PanelExport) -> str:
    """Stub de Entrega 1 (ROJO): claves ordenadas, UTF-8, dos espacios y salto final."""
    del export
    return "{}\n"
