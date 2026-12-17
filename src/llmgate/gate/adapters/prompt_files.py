"""Adaptador de prompts: lee `prompts/*.yaml` del árbol de trabajo o de una referencia git (T3).

Solo lectura. Para `load_base` usa `git ls-tree` y `git show` sin `shell=True`; la referencia
se valida antes de llegar a git.
"""

import re
import subprocess
from pathlib import Path

import yaml

from llmgate.gate.domain.prompts import PromptSpec

REF_PATTERN = re.compile(r"[0-9A-Za-z._/-]{1,200}")


class FilePromptSource:
    """Implementa `PromptSource` sobre el sistema de ficheros y el repositorio git local."""

    def __init__(self, repo_root: Path, prompts_dir: str = "prompts") -> None:
        self._repo_root = repo_root
        self._prompts_dir = prompts_dir.rstrip("/")

    def load_head(self) -> dict[str, PromptSpec]:
        directory = self._repo_root / self._prompts_dir
        if not directory.is_dir():
            return {}
        result: dict[str, PromptSpec] = {}
        for path in sorted(directory.glob("*.yaml")):
            spec = _parse(path.read_text(encoding="utf-8"), path.stem, str(path))
            result[spec.id] = spec
        return result

    def load_base(self, ref: str) -> dict[str, PromptSpec]:
        _validate_ref(ref)
        listing = self._git("ls-tree", "--name-only", ref, "--", f"{self._prompts_dir}/")
        result: dict[str, PromptSpec] = {}
        for path in sorted(line for line in listing.splitlines() if line.endswith(".yaml")):
            text = self._git("show", f"{ref}:{path}")
            stem = Path(path).stem
            spec = _parse(text, stem, f"{ref}:{path}")
            result[spec.id] = spec
        return result

    def _git(self, *args: str) -> str:
        try:
            completed = subprocess.run(  # noqa: S603 - sin shell, argumentos validados
                ["git", *args],  # noqa: S607 - binario git fijo
                cwd=self._repo_root,
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"ref no existe o git falló: {' '.join(args)}") from exc
        return completed.stdout


def _validate_ref(ref: str) -> None:
    if not REF_PATTERN.fullmatch(ref) or ref.startswith("-"):
        raise ValueError(f"ref no válida: {ref!r}")


def _parse(text: str, expected_id: str, origin: str) -> PromptSpec:
    spec = PromptSpec.model_validate(yaml.safe_load(text))
    if spec.id != expected_id:
        raise ValueError(f"el id {spec.id!r} no coincide con el fichero {origin}")
    return spec
