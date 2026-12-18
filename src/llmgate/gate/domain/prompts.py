"""Registro de prompts: modelo de `prompts/<id>.yaml` y reglas de versionado (dominio puro, T3)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
CONTENT_FIELDS = ("template", "model", "output_schema")


class PromptMessage(BaseModel):
    """Mensaje de la plantilla: rol y contenido."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user"]
    content: str


class PromptSpec(BaseModel):
    """Contrato versionado de un prompt (`prompts/<id>.yaml`)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str
    owner: Literal["finrag", "campaignpilot"]
    model: str
    canary_cases: str
    template: list[PromptMessage]
    output_schema: dict[str, Any]

    @field_validator("version")
    @classmethod
    def _semver(cls, value: str) -> str:
        if not SEMVER.match(value):
            raise ValueError(f"versión no semver X.Y.Z: {value}")
        return value

    @property
    def version_tuple(self) -> tuple[int, int, int]:
        major, minor, patch = self.version.split(".")
        return int(major), int(minor), int(patch)


class VersioningReport(BaseModel):
    """`errors` bloquean el PR; `notes` solo se informan."""

    model_config = ConfigDict(extra="forbid")

    errors: list[str]
    notes: list[str]


def check_versioning(
    base: Mapping[str, PromptSpec], head: Mapping[str, PromptSpec]
) -> VersioningReport:
    """Aplica las ramas cerradas de ADR-003 por prompt, en orden determinista.

    - Bajar la versión es error siempre (aunque cambien solo otros campos).
    - Cambiar `template`, `model` u `output_schema` sin subir versión es error.
    - Prompt nuevo: nota `added`; error si su versión inicial es menor que 1.0.0.
    - Prompt eliminado: solo nota `removed`.
    - `canary_cases` y `owner` no exigen subir versión.
    """
    errors: list[str] = []
    notes: list[str] = []
    for prompt_id in sorted(head):
        new = head[prompt_id]
        old = base.get(prompt_id)
        if old is None:
            notes.append(f"added:{prompt_id}")
            if new.version_tuple < (1, 0, 0):
                errors.append(f"invalid_initial_version:{prompt_id}")
        elif new.version_tuple < old.version_tuple:
            errors.append(f"version_decreased:{prompt_id}")
        elif new.version_tuple == old.version_tuple and _changed(old, new):
            errors.append(f"version_not_bumped:{prompt_id}")
    notes.extend(f"removed:{prompt_id}" for prompt_id in sorted(base) if prompt_id not in head)
    return VersioningReport(errors=errors, notes=notes)


def _changed(old: PromptSpec, new: PromptSpec) -> bool:
    return any(getattr(old, field) != getattr(new, field) for field in CONTENT_FIELDS)


def check_pricing(head: Mapping[str, PromptSpec], pricing: Mapping[str, object]) -> list[str]:
    """Devuelve un error por prompt cuyo modelo lógico no tiene tarifa en `pricing`."""
    return [
        f"model_without_pricing:{prompt_id}"
        for prompt_id in sorted(head)
        if head[prompt_id].model not in pricing
    ]
