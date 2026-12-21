"""Comprobador de higiene de publicación (cierre público, C3)."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_public_docs", ROOT / "scripts" / "check_public_docs.py"
)
assert _spec and _spec.loader
cpd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cpd)


def _write(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return name


@pytest.mark.parametrize(
    "line",
    [
        "revisado por el Orquestador",
        "pasada del Prompt D",
        "auditor Neon `medium`",
        "ruta /Users/x/repo",
        "ver MEMORY.md",
    ],
)
def test_internal_terms_are_reported(tmp_path, line) -> None:
    name = _write(tmp_path, "docs/a.md", f"texto\n{line}\n")
    assert cpd.check([name], tmp_path) == [f"{name}:2: término interno"]


@pytest.mark.parametrize(
    "line", ["modelo claude-opus-4.6 medido", "GEMINI_API_KEY=", "un hilo worker", "neonatal"]
)
def test_legitimate_text_passes(tmp_path, line) -> None:
    name = _write(tmp_path, "docs/a.md", line)
    assert cpd.check([name], tmp_path) == []


def test_broken_relative_link_is_reported_and_valid_one_passes(tmp_path) -> None:
    _write(tmp_path, "docs/b.md", "destino")
    name = _write(
        tmp_path, "docs/a.md", "[bien](b.md#sec) [mal](falta.md) [web](https://x.org/y.md)"
    )
    assert cpd.check([name], tmp_path) == [f"{name}: enlace roto a falta.md"]


def test_the_repo_itself_is_clean() -> None:
    assert cpd.check(cpd.tracked()) == []


@pytest.mark.parametrize("name", ["docker/litellm.Dockerfile", "evals/x.jsonl", "migrations/a.sql"])
def test_more_text_file_types_are_scanned(tmp_path, name) -> None:
    _write(tmp_path, name, "ruta /home/usuario/repo\n")
    assert cpd.check([name], tmp_path) == [f"{name}:1: término interno"]


def test_links_to_folders_and_non_md_files_are_checked(tmp_path) -> None:
    _write(tmp_path, "LICENSE", "MIT")
    _write(tmp_path, "docs/adr/a.md", "x")
    name = _write(
        tmp_path, "README.md", "[l](LICENSE) [d](docs/adr/) [m](mailto:a@b.es) [r](falta/)"
    )
    assert cpd.check([name], tmp_path) == [f"{name}: enlace roto a falta/"]
