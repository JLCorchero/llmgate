"""Tests de importación de informes del Eval Gate y del experimento (Fase 3 · T9 · ROJO)."""

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from llmgate.readmodels.adapters.postgres_eval_runs import PostgresEvalRunWriter
from llmgate.readmodels.adapters.report_files import (
    load_eval_gate_runs,
    load_experiment_run,
    load_runs,
)
from llmgate.readmodels.application.import_runs import (
    ImportRunRow,
    ImportRunsError,
    ImportSummary,
    build_eval_gate_row,
    build_experiment_row,
    import_eval_runs,
)
from llmgate.readmodels.domain.views import ExperimentResult

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / "docs" / "phases" / "fase-2" / "informes" / "manifest.json"
EXPERIMENT_PATH = ROOT / "docs" / "phases" / "fase-3" / "informes" / "experimento-ahorro.json"
IDENTICAL_RUNS = {50258021748, 50264172003, 50264875113}


class RecordingWriter:
    def __init__(self, fail_on: str | None = None) -> None:
        self.batches: list[list[ImportRunRow]] = []
        self.existing: dict[tuple[str, int], str] = {}
        self.fail_on = fail_on

    def save_batch(self, rows: Sequence[ImportRunRow]) -> ImportSummary:
        if self.fail_on is not None:
            raise ImportRunsError(self.fail_on)
        self.batches.append(list(rows))
        inserted = 0
        already = 0
        for row in rows:
            key = (row.kind, row.run_number)
            if key in self.existing:
                if self.existing[key] != row.report_sha256:
                    raise ImportRunsError("sha_conflict")
                already += 1
            else:
                self.existing[key] = row.report_sha256
                inserted += 1
        return ImportSummary(inserted=inserted, already_imported=already)


def _sample_manifest_entry() -> dict[str, Any]:
    return {
        "run_id": 50258021748,
        "report_created_at": "2026-12-18T08:40:53Z",
        "commit_actual": "2b85038ff0e4c8bfa024de24d3f197fc432a4378",
        "model": ["openrouter/mistralai/ministral-14b-2512"],
        "origin": "real",
        "verdict": "PASS",
        "passed": 12,
        "charged_usd": Decimal("0.0024755"),
        "sha256": "a" * 64,
    }


def _sample_report() -> dict[str, Any]:
    return {
        "verdict": "PASS",
        "canary": {
            "results": [{"passed": True} for _ in range(12)],
            "charged_usd": Decimal("0.0024755"),
        },
    }


def test_load_real_eval_gate_and_experiment_reports_field_by_field() -> None:
    gate_rows = load_eval_gate_runs(MANIFEST_PATH)
    exp_row = load_experiment_run(EXPERIMENT_PATH)

    assert len(gate_rows) == 8
    assert exp_row is not None
    by_number = {row.run_number: row for row in gate_rows}

    # Caso INCONCLUSIVE real, con Decimal exacto sin pasar por float.
    inc = by_number[50246874047]
    assert inc.origin == "real"
    assert inc.provenance == "eval_gate"
    assert inc.kind == "eval_gate"
    assert inc.occurred_at == datetime(2026, 12, 18, 7, 38, 42, tzinfo=UTC)
    assert inc.verdict == "INCONCLUSIVE"
    assert inc.models == ("openrouter/openai/gpt-4.1-nano",)
    assert inc.commit_sha == "49c7c0be2999102d247f368d9d6a4fac4070a35e"
    assert (inc.cases_passed, inc.cases_total) == (5, 12)
    assert inc.cost_usd == Decimal("0.0012465000000000002")
    assert inc.report_sha256 == "469f51745576d166f876988e08ad58614265680eaf344e6fcee0c622823e96c6"
    assert inc.experiment is None

    # Caso PASS real.
    passed = by_number[50258021748]
    assert passed.origin == "real"
    assert passed.provenance == "eval_gate"
    assert passed.kind == "eval_gate"
    assert passed.occurred_at == datetime(2026, 12, 18, 8, 40, 53, tzinfo=UTC)
    assert passed.verdict == "PASS"
    assert passed.models == ("openrouter/mistralai/ministral-14b-2512",)
    assert passed.commit_sha == "2b85038ff0e4c8bfa024de24d3f197fc432a4378"
    assert (passed.cases_passed, passed.cases_total) == (12, 12)
    assert passed.cost_usd == Decimal("0.0024755")
    assert (
        passed.report_sha256 == "90f00e0a8dddfafefc29b9f9fdfd2aec658ccb83a751268bbe79b37fe7f5eca6"
    )
    assert passed.experiment is None

    # Los tres informes idénticos entran como tres ejecuciones distintas.
    assert set(by_number) >= IDENTICAL_RUNS
    assert len({by_number[n].report_sha256 for n in IDENTICAL_RUNS}) == 1

    # Experimento real: solo guarda `result` validado como ExperimentResult.
    raw_exp = json.loads(EXPERIMENT_PATH.read_text(encoding="utf-8"), parse_float=Decimal)
    expected_result = ExperimentResult.model_validate(raw_exp["result"])
    expected_sha = hashlib.sha256(EXPERIMENT_PATH.read_bytes()).hexdigest()
    assert exp_row.origin == expected_result.origin
    assert exp_row.provenance == "experiment"
    assert exp_row.kind == "experiment"
    assert exp_row.run_number == int(expected_result.occurred_at.timestamp())
    assert exp_row.occurred_at == expected_result.occurred_at
    assert exp_row.verdict == expected_result.verdict
    assert exp_row.models == (expected_result.small.model, expected_result.reference.model)
    assert exp_row.commit_sha == expected_result.commit_sha
    assert exp_row.cases_passed == expected_result.small.cases_passed
    assert exp_row.cases_total == expected_result.small.cases_total
    assert exp_row.cost_usd == (
        expected_result.small.known_cost_usd + expected_result.reference.known_cost_usd
    )
    assert exp_row.report_sha256 == expected_sha
    assert exp_row.experiment == expected_result


def test_build_eval_gate_row_rejects_sha_mismatch() -> None:
    with pytest.raises(ImportRunsError) as exc:
        build_eval_gate_row(_sample_manifest_entry(), _sample_report(), computed_sha256="b" * 64)
    assert exc.value.code == "sha_mismatch"


def test_build_eval_gate_row_rejects_verdict_mismatch() -> None:
    report = _sample_report()
    report["verdict"] = "FAIL"
    with pytest.raises(ImportRunsError) as exc:
        build_eval_gate_row(_sample_manifest_entry(), report, computed_sha256="a" * 64)
    assert exc.value.code == "manifest_mismatch"


def test_build_eval_gate_row_rejects_cost_mismatch() -> None:
    report = _sample_report()
    report["canary"]["charged_usd"] = Decimal("0.0099")
    with pytest.raises(ImportRunsError) as exc:
        build_eval_gate_row(_sample_manifest_entry(), report, computed_sha256="a" * 64)
    assert exc.value.code == "manifest_mismatch"


def test_build_eval_gate_row_rejects_passed_mismatch() -> None:
    report = _sample_report()
    report["canary"]["results"][0]["passed"] = False
    with pytest.raises(ImportRunsError) as exc:
        build_eval_gate_row(_sample_manifest_entry(), report, computed_sha256="a" * 64)
    assert exc.value.code == "manifest_mismatch"


def test_build_eval_gate_row_rejects_invalid_commit_sha() -> None:
    entry = _sample_manifest_entry()
    entry["commit_actual"] = "no-es-un-sha"
    with pytest.raises(ImportRunsError) as exc:
        build_eval_gate_row(entry, _sample_report(), computed_sha256="a" * 64)
    assert exc.value.code == "invalid_report"


def test_build_experiment_row_rejects_extra_field_in_result() -> None:
    raw_exp = json.loads(EXPERIMENT_PATH.read_text(encoding="utf-8"), parse_float=Decimal)
    raw_exp["result"]["unexpected_field"] = "forbidden"
    with pytest.raises(ImportRunsError) as exc:
        build_experiment_row(raw_exp, computed_sha256="c" * 64)
    assert exc.value.code == "invalid_experiment"


def test_build_experiment_row_sets_cost_null_if_either_model_cost_missing() -> None:
    raw_exp = json.loads(EXPERIMENT_PATH.read_text(encoding="utf-8"), parse_float=Decimal)
    raw_exp["result"]["reference"]["known_cost_usd"] = None
    row = build_experiment_row(raw_exp, computed_sha256="c" * 64)
    assert row.cost_usd is None


def test_load_experiment_run_rejects_invalid_json(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{no json", encoding="utf-8")
    with pytest.raises(ImportRunsError) as exc:
        load_experiment_run(bad)
    assert exc.value.code == "invalid_json"


def test_import_eval_runs_is_idempotent_and_delegates_single_batch() -> None:
    writer = RecordingWriter()
    row = build_eval_gate_row(_sample_manifest_entry(), _sample_report(), computed_sha256="a" * 64)
    first = import_eval_runs([row], writer)
    second = import_eval_runs([row], writer)

    assert first == ImportSummary(inserted=1, already_imported=0)
    assert second == ImportSummary(inserted=0, already_imported=1)
    assert len(writer.batches) == 2


def test_load_eval_gate_runs_error_on_last_entry_returns_nothing(tmp_path: Path) -> None:
    good_dir = tmp_path / "1"
    bad_dir = tmp_path / "2"
    good_dir.mkdir()
    bad_dir.mkdir()
    good_bytes = json.dumps(
        {
            "verdict": "PASS",
            "canary": {"results": [{"passed": True}], "charged_usd": 0.001},
        }
    ).encode("utf-8")
    (good_dir / "eval_gate.json").write_bytes(good_bytes)
    (bad_dir / "eval_gate.json").write_text("{broken", encoding="utf-8")

    manifest = {
        "runs": [
            {
                "run_id": 1,
                "report_created_at": "2026-12-18T08:00:00Z",
                "commit_actual": "a" * 40,
                "model": ["m"],
                "origin": "real",
                "verdict": "PASS",
                "passed": 1,
                "charged_usd": 0.001,
                "sha256": hashlib.sha256(good_bytes).hexdigest(),
            },
            {
                "run_id": 2,
                "report_created_at": "2026-12-18T08:01:00Z",
                "commit_actual": "a" * 40,
                "model": ["m"],
                "origin": "real",
                "verdict": "PASS",
                "passed": 1,
                "charged_usd": 0.001,
                "sha256": "b" * 64,
            },
        ]
    }
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ImportRunsError) as exc:
        load_eval_gate_runs(manifest_file)
    assert exc.value.code == "invalid_json"


def test_load_runs_returns_one_batch_with_gate_and_experiment() -> None:
    rows = load_runs(MANIFEST_PATH, EXPERIMENT_PATH)
    assert [row.kind for row in rows].count("eval_gate") == 8
    assert [row.kind for row in rows].count("experiment") == 1


def test_load_runs_with_a_bad_experiment_returns_nothing(tmp_path: Path) -> None:
    bad = tmp_path / "experimento.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(ImportRunsError) as exc:
        load_runs(MANIFEST_PATH, bad)
    assert exc.value.code == "invalid_experiment"


def test_missing_report_fails_with_a_fixed_code_and_no_path(tmp_path: Path) -> None:
    missing = tmp_path / "ruta-reconocible.json"
    with pytest.raises(ImportRunsError) as exc:
        load_experiment_run(missing)
    assert exc.value.code == "unreadable_report"
    assert "ruta-reconocible" not in str(exc.value)


def test_repeated_run_in_the_same_batch_is_rejected() -> None:
    writer = RecordingWriter()
    row = build_eval_gate_row(_sample_manifest_entry(), _sample_report(), computed_sha256="a" * 64)
    with pytest.raises(ImportRunsError) as exc:
        import_eval_runs([row, row], writer)
    assert exc.value.code == "duplicate_run"
    assert writer.batches == []


class _FakeResult:
    def __init__(self, scalar: object = None, rowcount: int = 0) -> None:
        self._scalar = scalar
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> object:
        return self._scalar


class _FakeEngine:
    """`INSERT … ON CONFLICT DO NOTHING` sobre las huellas ya guardadas, en orden de llegada."""

    def __init__(self, stored: Sequence[str | None]) -> None:
        self._stored = list(stored)
        self._current: str | None = None
        self.exits: list[object] = []

    def begin(self) -> "_FakeEngine":
        return self

    def __enter__(self) -> "_FakeEngine":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.exits.append(exc_type)

    def execute(self, statement: object) -> _FakeResult:
        if "INSERT" in str(statement):
            self._current = self._stored.pop(0)
            return _FakeResult(rowcount=int(self._current is None))
        return _FakeResult(scalar=self._current)


def _row(number: int) -> ImportRunRow:
    entry = {**_sample_manifest_entry(), "run_id": number}
    return build_eval_gate_row(entry, _sample_report(), computed_sha256="a" * 64)


def test_writer_counts_new_and_already_imported_rows_in_one_transaction() -> None:
    engine = _FakeEngine([None, "a" * 64, None])
    summary = PostgresEvalRunWriter(engine).save_batch([_row(1), _row(2), _row(3)])  # type: ignore[arg-type]
    assert summary == ImportSummary(inserted=2, already_imported=1)
    assert engine.exits == [None]


def test_writer_sha_conflict_leaves_the_transaction_with_the_error() -> None:
    engine = _FakeEngine([None, "b" * 64])
    with pytest.raises(ImportRunsError) as exc:
        PostgresEvalRunWriter(engine).save_batch([_row(1), _row(2)])  # type: ignore[arg-type]
    assert exc.value.code == "sha_conflict"
    # La excepción sale de la única transacción: es lo que la deshace.
    assert engine.exits == [ImportRunsError]
