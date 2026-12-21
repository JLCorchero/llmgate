"""Ningún contenedor propio se ejecuta como root (auditoría de seguridad de T12, P2)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OWN_DOCKERFILES = ("docker/mock-llm/Dockerfile", "docker/litellm.Dockerfile")


def _final_stage(path: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    return re.split(r"^FROM\s", text, flags=re.MULTILINE)[-1]


@pytest.mark.parametrize("path", OWN_DOCKERFILES)
def test_final_stage_drops_root(path: str) -> None:
    users = re.findall(r"^USER\s+(\S+)", _final_stage(path), flags=re.MULTILINE)
    assert users, f"{path}: la etapa final no fija USER"
    assert users[-1].split(":")[0] not in {"root", "0"}, f"{path}: termina como root"


def test_panel_serves_from_an_unprivileged_image_without_switching_to_root() -> None:
    stage = _final_stage("docker/panel/Dockerfile")
    assert stage.startswith("nginxinc/nginx-unprivileged:")
    assert not re.search(r"^USER\s+(root|0)\b", stage, flags=re.MULTILINE)
