"""Catálogo de modelos a partir de la configuración del proxy (Fase 3 · T4)."""

import contextlib
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

import yaml

from llmgate.finops.domain.attribution import ModelCatalog, Origin, origin_for_host


def catalog_from_config(config: Mapping[str, object]) -> ModelCatalog:
    """Construye un `ModelCatalog` desde el YAML del proxy."""
    model_list = config.get("model_list")
    if not isinstance(model_list, list):
        return ModelCatalog({})
    origins: dict[str, Origin] = {}
    for entry in model_list:
        if not isinstance(entry, Mapping):
            continue
        model_name = entry.get("model_name")
        if not isinstance(model_name, str) or not model_name:
            continue
        params = entry.get("litellm_params")
        api_base = params.get("api_base") if isinstance(params, Mapping) else None
        host: str | None = None
        if isinstance(api_base, str) and api_base:
            with contextlib.suppress(ValueError):
                host = urlparse(api_base).hostname
        # Con varios despliegues, basta uno real para que el modelo cuente como real.
        if origins.get(model_name) != "real":
            origins[model_name] = origin_for_host(host)
    return ModelCatalog(origins)


def load_catalog(config_path: str) -> ModelCatalog:
    """Lee el catálogo del fichero; si no es legible, devuelve uno vacío."""
    try:
        raw_text = Path(config_path).read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError):
        return ModelCatalog({})
    if not isinstance(parsed, Mapping):
        return ModelCatalog({})
    return catalog_from_config(parsed)
