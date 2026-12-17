"""Tests del script de evaluación PII (ADR-002, CA4.4).

Fase 1 · T4 · ETAPA 1 · ROJO: `scripts/pii_eval.py` tiene stubs neutros, así que los tests
fallan por aserción. El motor es falso e inyectado y el dataset diminuto vive en `tmp_path`.
El gate usado es el `policies/gate.yaml` real; el split de `main` es `calibration`, cuyo
resultado no depende del soporte mínimo (que solo se exige en `test`).
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

from llmgate.pii.engine import ENTITIES, DetectedSpan

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "pii_eval.py"
GATE_PATH = REPO_ROOT / "policies" / "gate.yaml"
GATE = yaml.safe_load(GATE_PATH.read_text(encoding="utf-8"))


def _load_pii_eval_module():
    """Carga `scripts/pii_eval.py` mediante `importlib.util`."""
    spec = importlib.util.spec_from_file_location("pii_eval", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


pii_eval = _load_pii_eval_module()


def _make_record(
    record_id: str,
    domain: str,
    text: str,
    values: list[tuple[str, str]],
    hard_negative: bool,
) -> dict:
    """Construye un registro del dataset; `values` son pares (texto del span, entidad)."""
    spans = []
    for value, entity in values:
        start = text.index(value)
        spans.append({"start": start, "end": start + len(value), "entity": entity})
    return {
        "domain": domain,
        "hard_negative": hard_negative,
        "id": record_id,
        "spans": spans,
        "text": text,
    }


# Orden del dataset distinto del orden de los ids, para comprobar que se respeta.
RECORDS = [
    _make_record(
        "pii-003",
        "banca",
        "Cliente con DNI 12345678Z para la cuenta.",
        [("12345678Z", "ES_DNI")],
        False,
    ),
    _make_record(
        "pii-001",
        "marketing",
        "Reglamento (UE) 2016/679 aplicable al pedido.",
        [],
        True,
    ),
    _make_record(
        "pii-004",
        "marketing",
        "Móvil +34 612 345 678 de contacto.",
        [("+34 612 345 678", "ES_PHONE")],
        False,
    ),
    _make_record(
        "pii-002",
        "banca",
        "Mail cliente.1234@example.com para avisos.",
        [("cliente.1234@example.com", "EMAIL_ADDRESS")],
        False,
    ),
]
SPLIT_INFO = {
    "seed": 7,
    "calibration": ["pii-001", "pii-003"],
    "test": ["pii-002", "pii-004"],
}


class FakeEngine:
    """Motor falso: para cada texto devuelve los spans fijados en el constructor."""

    def __init__(self, spans_by_text: dict[str, list[tuple[int, int, str]]]) -> None:
        self._spans_by_text = spans_by_text

    def analyze(self, text: str) -> list[DetectedSpan]:
        """Devuelve los spans configurados para `text` (vacío si no hay ninguno)."""
        return [
            DetectedSpan(start=start, end=end, entity=entity, score=0.99)
            for start, end, entity in self._spans_by_text.get(text, [])
        ]


def _gold_spans_by_text() -> dict[str, list[tuple[int, int, str]]]:
    """Spans de oro de cada texto: un motor que los devuelve todos es perfecto."""
    return {
        record["text"]: [(s["start"], s["end"], s["entity"]) for s in record["spans"]]
        for record in RECORDS
    }


PERFECT_ENGINE_SPANS = _gold_spans_by_text()


@pytest.fixture
def tiny_dataset(tmp_path: Path) -> tuple[Path, Path]:
    """Escribe el dataset diminuto y su `split.json` en `tmp_path`."""
    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text(
        "\n".join(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in RECORDS) + "\n",
        encoding="utf-8",
    )
    split_file = tmp_path / "split.json"
    split_file.write_text(json.dumps(SPLIT_INFO, sort_keys=True), encoding="utf-8")
    return dataset, split_file


def _cli_args(dataset: Path, split_file: Path, out: Path, *extra: str) -> list[str]:
    """Argumentos de la CLI con dataset, split y gate de test y el `--out` indicado."""
    return [
        "--dataset",
        str(dataset),
        "--split-file",
        str(split_file),
        "--gate",
        str(GATE_PATH),
        "--out",
        str(out),
        *extra,
    ]


def _read_report(path: Path) -> dict:
    """Lee el JSON del informe; falla por aserción si `main` no lo escribió."""
    assert path.is_file(), f"main no escribió el informe en {path}"
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# load_records
# ---------------------------------------------------------------------------


def test_load_records_filters_by_split_and_keeps_dataset_order(
    tiny_dataset: tuple[Path, Path],
) -> None:
    """Filtra por split y devuelve los registros en el orden del dataset, no en el de ids."""
    dataset, split_file = tiny_dataset

    calibration = pii_eval.load_records(dataset, split_file, "calibration")
    assert [r["id"] for r in calibration] == ["pii-003", "pii-001"]
    assert calibration == [RECORDS[0], RECORDS[1]]

    test_records = pii_eval.load_records(dataset, split_file, "test")
    assert [r["id"] for r in test_records] == ["pii-004", "pii-002"]
    assert test_records == [RECORDS[2], RECORDS[3]]


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def test_run_with_perfect_engine_gives_perfect_report(tiny_dataset: tuple[Path, Path]) -> None:
    """Con un motor que devuelve el oro, todas las métricas son 1 y n_records es 2."""
    dataset, split_file = tiny_dataset
    records = pii_eval.load_records(dataset, split_file, "test")

    report = pii_eval.run(records, FakeEngine(PERFECT_ENGINE_SPANS))

    assert report.n_records == 2
    assert report.precision == pytest.approx(1.0)
    assert report.recall == pytest.approx(1.0)
    assert report.f1 == pytest.approx(1.0)
    assert report.hard_negative_fp == 0
    assert report.per_entity["ES_PHONE"].tp == 1
    assert report.per_entity["EMAIL_ADDRESS"].tp == 1


def test_run_counts_missed_and_spurious_spans(tiny_dataset: tuple[Path, Path]) -> None:
    """El teléfono acierta; se añade un DNI espurio sobre "Móvil" y se pierde el email."""
    dataset, split_file = tiny_dataset
    records = pii_eval.load_records(dataset, split_file, "test")
    phone_text = "Móvil +34 612 345 678 de contacto."
    phone_start = phone_text.index("+34")
    engine = FakeEngine(
        {
            phone_text: [
                (phone_start, phone_start + len("+34 612 345 678"), "ES_PHONE"),
                (0, 5, "ES_DNI"),
            ],
        }
    )

    report = pii_eval.run(records, engine)

    assert report.n_records == 2
    assert report.per_entity["ES_PHONE"].tp == 1
    assert report.per_entity["ES_DNI"].fp == 1
    assert report.per_entity["EMAIL_ADDRESS"].fn == 1
    assert report.per_entity["EMAIL_ADDRESS"].recall == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def test_main_with_perfect_engine_returns_pass_and_writes_metrics(
    tiny_dataset: tuple[Path, Path], tmp_path: Path
) -> None:
    """Motor perfecto en calibration: código PASS, claves ordenadas y valores esperados."""
    dataset, split_file = tiny_dataset
    out = tmp_path / "pii_eval_calibration.json"
    argv = _cli_args(dataset, split_file, out, "--split", "calibration")

    code = pii_eval.main(argv, engine=FakeEngine(PERFECT_ENGINE_SPANS))

    assert code == GATE["exit_codes"]["PASS"]
    data = _read_report(out)
    assert set(data) == {
        "split",
        "verdict",
        "failures",
        "global",
        "hard_negative_fp",
        "n_records",
        "per_entity",
    }
    assert list(data) == sorted(data)
    assert data["split"] == "calibration"
    assert data["verdict"] == "PASS"
    assert data["failures"] == []
    assert data["global"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert data["hard_negative_fp"] == 0
    assert data["n_records"] == 2
    assert set(data["per_entity"]) == set(ENTITIES)
    assert data["per_entity"]["ES_DNI"] == {
        "tp": 1,
        "fp": 0,
        "fn": 0,
        "support": 1,
        "precision": 1.0,
        "recall": 1.0,
        "f1": 1.0,
    }
    assert data["per_entity"]["ES_NIE"]["support"] == 0


def test_main_with_missing_detections_returns_fail(
    tiny_dataset: tuple[Path, Path], tmp_path: Path
) -> None:
    """Motor que no detecta nada en calibration: código FAIL y veredicto FAIL."""
    dataset, split_file = tiny_dataset
    out = tmp_path / "pii_eval_calibration.json"
    argv = _cli_args(dataset, split_file, out, "--split", "calibration")

    code = pii_eval.main(argv, engine=FakeEngine({}))

    assert code == GATE["exit_codes"]["FAIL"]
    data = _read_report(out)
    assert data["verdict"] == "FAIL"
    assert data["failures"]
    assert all(isinstance(failure, str) for failure in data["failures"])
    assert any("ES_DNI" in failure for failure in data["failures"])
    assert data["per_entity"]["ES_DNI"]["fn"] == 1
    assert data["per_entity"]["ES_DNI"]["recall"] == pytest.approx(0.0)


@pytest.mark.parametrize("split", ["calibration", "test"])
def test_report_never_contains_dataset_texts_or_span_values(
    split: str, tiny_dataset: tuple[Path, Path], tmp_path: Path
) -> None:
    """El JSON no contiene ningún texto del dataset ni ningún valor de span."""
    dataset, split_file = tiny_dataset
    out = tmp_path / f"pii_eval_{split}.json"
    argv = _cli_args(dataset, split_file, out, "--split", split)

    pii_eval.main(argv, engine=FakeEngine(PERFECT_ENGINE_SPANS))

    assert out.is_file(), f"main no escribió el informe en {out}"
    raw = out.read_text(encoding="utf-8")
    for record in RECORDS:
        assert record["text"] not in raw
        for span in record["spans"]:
            value = record["text"][span["start"] : span["end"]]
            assert value not in raw


def test_split_defaults_to_calibration(tiny_dataset: tuple[Path, Path], tmp_path: Path) -> None:
    """Sin `--split`, el informe es del split `calibration`."""
    dataset, split_file = tiny_dataset
    out = tmp_path / "pii_eval_default.json"
    argv = _cli_args(dataset, split_file, out)

    pii_eval.main(argv, engine=FakeEngine(PERFECT_ENGINE_SPANS))

    data = _read_report(out)
    assert data["split"] == "calibration"
    assert data["n_records"] == 2
