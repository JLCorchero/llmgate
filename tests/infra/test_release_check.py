"""`make release-check`: el artefacto del panel coincide con sus huellas y con el código."""

import hashlib
import importlib.util
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from llmgate.readmodels.adapters.export_json import serialize_export
from llmgate.readmodels.application.export import build_export
from llmgate.readmodels.fakes import InMemoryReadStore

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "release_check", ROOT / "scripts" / "release_check.py"
)
assert _spec and _spec.loader
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

SCHEMA = ROOT / "contracts" / "panel-export.schema.json"
VERCEL = ROOT / "deploy" / "vercel.json"
COMMIT = "a" * 40


def _valid_export() -> str:
    """Export vacío pero válido, construido como en producción (sin depender de `dist/`)."""
    now = datetime(2026, 12, 21, tzinfo=UTC)
    return serialize_export(build_export(InMemoryReadStore(), now=now))


def _sums(release: Path, commit: str | None = COMMIT) -> str:
    lines = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(release).as_posix()}"
        for p in sorted(release.rglob("*"))
        if p.is_file()
    ]
    if commit is not None:
        lines.append(f"# commit {commit}")
    return "\n".join(lines) + "\n"


@pytest.fixture
def artifact(tmp_path):
    release = tmp_path / "release"
    (release / "assets").mkdir(parents=True)
    (release / "index.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    (release / "assets" / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
    (release / "panel-export.json").write_text(_valid_export(), encoding="utf-8")
    shutil.copy(VERCEL, release / "vercel.json")
    sums = tmp_path / "release.sha256"
    sums.write_text(_sums(release), encoding="utf-8")
    return release, sums


def _run(release, sums, built=None):
    return rc.check(release, sums, VERCEL, SCHEMA, built)


def test_valid_artifact_passes(artifact) -> None:
    assert _run(*artifact) == []


def test_tampered_file_fails(artifact) -> None:
    release, sums = artifact
    (release / "index.html").write_text(
        "<!doctype html><script src=//x.test></script>", encoding="utf-8"
    )
    assert any("huella distinta" in p and "index.html" in p for p in _run(release, sums))


def test_unlisted_and_missing_files_fail(artifact) -> None:
    release, sums = artifact
    (release / "extra.js").write_text("x", encoding="utf-8")
    (release / "assets" / "index-abc.js").unlink()
    problems = _run(release, sums)
    assert any("no está en las huellas" in p and "extra.js" in p for p in problems)
    assert any("falta" in p and "index-abc.js" in p for p in problems)


@pytest.mark.parametrize("commit", [None, "1234567", "z" * 40])
def test_missing_or_malformed_commit_line_fails(artifact, commit) -> None:
    release, sums = artifact
    sums.write_text(_sums(release, commit), encoding="utf-8")
    assert any("commit" in p for p in _run(release, sums))


def test_malformed_sums_line_fails(artifact) -> None:
    release, sums = artifact
    sums.write_text(sums.read_text(encoding="utf-8") + "commit sin almohadilla\n", encoding="utf-8")
    assert any("línea" in p for p in _run(release, sums))


def test_vercel_config_must_match_deploy(artifact) -> None:
    release, _ = artifact
    data = json.loads((release / "vercel.json").read_text(encoding="utf-8"))
    data["headers"][0]["headers"].pop()
    (release / "vercel.json").write_text(json.dumps(data), encoding="utf-8")
    sums = release.parent / "release.sha256"
    sums.write_text(_sums(release), encoding="utf-8")
    assert any("vercel.json" in p for p in _run(release, sums))


def test_export_must_match_the_contract(artifact) -> None:
    release, _ = artifact
    (release / "panel-export.json").write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    sums = release.parent / "release.sha256"
    sums.write_text(_sums(release), encoding="utf-8")
    assert any("panel-export.json" in p and "contrato" in p for p in _run(release, sums))


def test_fresh_build_must_reproduce_the_artifact(artifact, tmp_path) -> None:
    release, sums = artifact
    built = tmp_path / "built"
    shutil.copytree(release, built)
    assert _run(release, sums, built) == []
    (built / "assets" / "index-abc.js").write_text("console.log(2)", encoding="utf-8")
    assert any("compilación" in p and "index-abc.js" in p for p in _run(release, sums, built))
