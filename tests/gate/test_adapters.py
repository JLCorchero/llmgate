"""Adaptadores del Eval Gate (T3) y fakes: git temporal, JSON de línea base y motor PII real."""

import subprocess
from pathlib import Path

import pytest

from llmgate.gate.adapters.baseline_file import JsonBaselineStore
from llmgate.gate.adapters.pii_scanner import EnginePiiScanner
from llmgate.gate.adapters.prompt_files import FilePromptSource
from llmgate.gate.domain.prompts import PromptSpec
from llmgate.gate.domain.report import Baseline
from llmgate.gate.fakes import FakeBaselineStore, FakePiiScanner, FakePromptSource
from llmgate.gate.ports import BaselineStore, PiiScanner, PromptSource
from llmgate.pii.engine import PiiEngine, load_policy

ROOT = Path(__file__).resolve().parents[2]


def _git(repo: Path, *args: str) -> str:
    """Ejecuta git local y fijo en un repositorio temporal (sin red ni firma de commits)."""
    result = subprocess.run(  # noqa: S603 - argumentos literales de test
        [  # noqa: S607 - binario git fijo de test
            "git",
            "-c",
            "user.email=t@example.com",
            "-c",
            "user.name=t",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _prompt_yaml(prompt_id: str, version: str) -> str:
    return (
        f"id: {prompt_id}\n"
        f"version: {version}\n"
        f"owner: {prompt_id.split('.')[0]}\n"
        "model: canary-chat\n"
        "canary_cases: evals/canary/cases.yaml\n"
        "template:\n"
        "  - role: system\n"
        "    content: Eres un asistente.\n"
        "  - role: user\n"
        "    content: Pregunta de prueba.\n"
        "output_schema:\n"
        "  type: object\n"
    )


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "finrag.answer.yaml").write_text(
        _prompt_yaml("finrag.answer", "1.0.0"), encoding="utf-8"
    )
    _commit(tmp_path, "v1")
    return tmp_path


# --- FilePromptSource ----------------------------------------------------------------------------


def test_load_head_reads_working_tree(repo: Path) -> None:
    head = FilePromptSource(repo).load_head()
    assert set(head) == {"finrag.answer"}
    assert head["finrag.answer"].version == "1.0.0"


def test_load_base_reads_an_older_commit(repo: Path) -> None:
    first = _git(repo, "rev-parse", "HEAD")
    (repo / "prompts" / "finrag.answer.yaml").write_text(
        _prompt_yaml("finrag.answer", "1.1.0"), encoding="utf-8"
    )
    _commit(repo, "v1.1")
    source = FilePromptSource(repo)
    assert source.load_base(first)["finrag.answer"].version == "1.0.0"
    assert source.load_base("HEAD")["finrag.answer"].version == "1.1.0"


def test_load_base_of_commit_without_prompts_dir_is_empty(repo: Path) -> None:
    _git(repo, "rm", "-q", "-r", "prompts")
    empty = _commit(repo, "sin prompts")
    assert FilePromptSource(repo).load_base(empty) == {}


def test_unknown_ref_raises_value_error(repo: Path) -> None:
    with pytest.raises(ValueError, match="ref no existe"):
        FilePromptSource(repo).load_base("no-existe-esta-ref")


@pytest.mark.parametrize("ref", ["-p", "HEAD;ls", "a b", "", "x" * 201])
def test_invalid_ref_is_rejected_before_git(repo: Path, ref: str) -> None:
    with pytest.raises(ValueError, match="ref no válida"):
        FilePromptSource(repo).load_base(ref)


def test_prompt_id_must_match_file_name(repo: Path) -> None:
    """Spec válida (owner correcto) cuyo id no coincide con el fichero: falla por el id, no por
    validación del modelo."""
    (repo / "prompts" / "finrag.answer.yaml").write_text(
        _prompt_yaml("finrag.otro", "1.0.0"), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="no coincide"):
        FilePromptSource(repo).load_head()


# --- JsonBaselineStore ---------------------------------------------------------------------------


def test_missing_baseline_file_gives_none(tmp_path: Path) -> None:
    assert JsonBaselineStore(tmp_path / "baseline.json").load() is None


def test_valid_baseline_file_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    path.write_text(
        '{"pii_metrics": {"ES_DNI": 1.0, "ES_IBAN": 0.0}, "case_status": {"c1": true}}',
        encoding="utf-8",
    )
    assert JsonBaselineStore(path).load() == Baseline(
        pii_metrics={"ES_DNI": 1.0, "ES_IBAN": 0.0}, case_status={"c1": True}
    )


def test_corrupt_json_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    path.write_text("{no es json", encoding="utf-8")
    with pytest.raises(ValueError):
        JsonBaselineStore(path).load()


def test_schema_invalid_baseline_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    path.write_text('{"pii_metrics": {"ES_DNI": 1.5}, "case_status": {}}', encoding="utf-8")
    with pytest.raises(ValueError):
        JsonBaselineStore(path).load()


# --- EnginePiiScanner (motor real) ---------------------------------------------------------------


@pytest.fixture(scope="module")
def scanner() -> EnginePiiScanner:
    return EnginePiiScanner(PiiEngine(load_policy(ROOT / "policies" / "pii.yaml")))


def test_scanner_detects_synthetic_dni(scanner: EnginePiiScanner) -> None:
    assert scanner.find_pii("Mi DNI de prueba es 12345678Z.") == ["ES_DNI"]


def test_scanner_returns_sorted_unique_types(scanner: EnginePiiScanner) -> None:
    assert scanner.find_pii("12345678Z y otra vez 12345678Z") == ["ES_DNI"]


def test_scanner_clean_text_has_no_pii(scanner: EnginePiiScanner) -> None:
    assert scanner.find_pii("Buenos días, ¿qué tal la campaña?") == []


# --- Fakes y puertos -----------------------------------------------------------------------------


def test_fakes_satisfy_the_protocols() -> None:
    head = {"finrag.answer": PromptSpec.model_validate(_spec_dict())}
    source: PromptSource = FakePromptSource(head=head, bases={"abc": {}})
    store: BaselineStore = FakeBaselineStore(None)
    scanner_fake: PiiScanner = FakePiiScanner({"hola": ["ES_DNI"]})

    assert source.load_head() == head
    assert source.load_base("abc") == {}
    with pytest.raises(ValueError):
        source.load_base("desconocida")
    assert store.load() is None
    assert scanner_fake.find_pii("hola") == ["ES_DNI"]
    assert scanner_fake.find_pii("otro texto") == []


def test_default_fake_pii_scanner_is_empty() -> None:
    assert FakePiiScanner().find_pii("12345678Z") == []


def _spec_dict() -> dict[str, object]:
    return {
        "id": "finrag.answer",
        "version": "1.0.0",
        "owner": "finrag",
        "model": "canary-chat",
        "canary_cases": "evals/canary/cases.yaml",
        "template": [{"role": "user", "content": "hola"}],
        "output_schema": {"type": "object"},
    }
