"""Comprobaciones de `web/` en `make check`, sin red (Fase 3 · T7)."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _recipe(target: str) -> str:
    text = (ROOT / "Makefile").read_text(encoding="utf-8")
    match = re.search(rf"^{target}:.*\n((?:(?:\t.*|if.*|else|endif)\n)+)", text, re.MULTILINE)
    assert match is not None, f"falta el objetivo {target}"
    return match.group(1)


def test_web_dependencies_are_exact_and_locked() -> None:
    package = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))
    versions = {**package["dependencies"], **package["devDependencies"]}
    assert versions
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in versions.values())
    lock = json.loads((ROOT / "web/package-lock.json").read_text(encoding="utf-8"))
    root = lock["packages"][""]
    assert {**root["dependencies"], **root["devDependencies"]} == versions


def test_web_check_runs_everything_and_never_downloads() -> None:
    recipe = _recipe("web-check")
    for step in ("npm run lint", "npm run typecheck", "npm run build", "scripts/check_types.sh"):
        assert step in recipe, step
    path = ROOT / "scripts/check_types.sh"
    assert path.is_file(), "falta scripts/check_types.sh"
    script = path.read_text(encoding="utf-8")
    for forbidden in ("npm install", "npm ci", "npx", "curl"):
        assert forbidden not in recipe + script, forbidden


def test_generated_types_are_versioned() -> None:
    path = ROOT / "web/src/contract.ts"
    assert path.is_file(), "falta web/src/contract.ts"
    text = path.read_text(encoding="utf-8")
    for name in ("PanelExport", "CostsSection", "BudgetRow", "FallbackRow", "PiiRow"):
        assert f"export interface {name} " in text
