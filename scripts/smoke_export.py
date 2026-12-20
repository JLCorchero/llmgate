"""Smoke de importación de ejecuciones, restricciones, permisos y export (Fase 3 · T9)."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "contracts" / "panel-export.schema.json"
MANIFEST_PATH = ROOT / "docs" / "phases" / "fase-2" / "informes" / "manifest.json"
EXPERIMENT_PATH = ROOT / "docs" / "phases" / "fase-3" / "informes" / "experimento-ahorro.json"
FORBIDDEN_LITERALS = (
    "key_alias",
    "value_hashes",
    "report_sha256",
    "sk-",
    "12345678Z",
    "ES9121000418450200051332",
)

_DB_CHECKS_SCRIPT = r"""
import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
import psycopg
from llmgate.finops.adapters.postgres_store import build_engine
from llmgate.readmodels.adapters.postgres_eval_runs import PostgresEvalRunWriter
from llmgate.readmodels.application.import_runs import ImportRunRow, ImportRunsError

writer_pw = os.environ["LLMGATE_WRITER_PASSWORD"]
reader_pw = os.environ["LLMGATE_READER_PASSWORD"]

def count_runs() -> int:
    with psycopg.connect(
        host="postgres", dbname="llmgate", user="llmgate_reader", password=reader_pw
    ) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM eval_runs").fetchone()[0])

before = count_runs()

# Lote con una fila nueva seguida de un conflicto de SHA en la última fila.
engine = build_engine(host="postgres", password=writer_pw)
try:
    writer = PostgresEvalRunWriter(engine)
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    batch = [
        ImportRunRow(
            origin="simulated",
            provenance="smoke",
            occurred_at=now,
            kind="eval_gate",
            run_number=990000001,
            verdict="PASS",
            models=("mock-primary",),
            commit_sha="a" * 40,
            cases_passed=1,
            cases_total=1,
            cost_usd=Decimal("0.001"),
            report_sha256="1" * 64,
            experiment=None,
        ),
        ImportRunRow(
            origin="real",
            provenance="eval_gate",
            occurred_at=now,
            kind="eval_gate",
            run_number=50258021748,
            verdict="PASS",
            models=("openrouter/mistralai/ministral-14b-2512",),
            commit_sha="2b85038ff0e4c8bfa024de24d3f197fc432a4378",
            cases_passed=12,
            cases_total=12,
            cost_usd=Decimal("0.0024755"),
            report_sha256="f" * 64,
            experiment=None,
        ),
    ]
    try:
        writer.save_batch(batch)
    except ImportRunsError as exc:
        if exc.code != "sha_conflict":
            print(f"SMOKE FAIL: código inesperado en conflicto SHA: {exc.code}", file=sys.stderr)
            raise SystemExit(1)
    else:
        print("SMOKE FAIL: se esperaba sha_conflict y no se produjo", file=sys.stderr)
        raise SystemExit(1)
finally:
    engine.dispose()

after = count_runs()
if after != before:
    print(f"SMOKE FAIL: rollback incompleto ({before} -> {after})", file=sys.stderr)
    raise SystemExit(1)

# CHECK: kind='eval_gate' con experiment no nulo debe fallar.
with psycopg.connect(
    host="postgres", dbname="llmgate", user="llmgate_writer", password=writer_pw
) as conn:
    try:
        conn.execute(
            "INSERT INTO eval_runs "
            "(origin, provenance, occurred_at, kind, run_number, verdict, models, "
            "commit_sha, cases_passed, cases_total, cost_usd, report_sha256, experiment) "
            "VALUES ('simulated', 'smoke', %s, 'eval_gate', 990000002, 'PASS', "
            "ARRAY['mock-primary'], %s, 1, 1, 0, %s, '{}'::jsonb)",
            (datetime(2026, 12, 20, 12, 0, tzinfo=UTC), "a" * 40, "2" * 64),
        )
    except psycopg.errors.CheckViolation:
        conn.rollback()
    else:
        conn.rollback()
        print(
            "SMOKE FAIL: ck_eval_runs_experiment permitió experiment en eval_gate",
            file=sys.stderr,
        )
        raise SystemExit(1)

# Permisos: llmgate_reader lee la columna experiment y no puede insertar.
with psycopg.connect(
    host="postgres", dbname="llmgate", user="llmgate_reader", password=reader_pw
) as conn:
    conn.execute("SELECT experiment FROM eval_runs LIMIT 1").fetchall()
    try:
        conn.execute(
            "INSERT INTO eval_runs "
            "(origin, provenance, occurred_at, kind, run_number, verdict, models, "
            "commit_sha, cases_passed, cases_total, cost_usd, report_sha256) "
            "VALUES ('simulated', 'smoke', %s, 'eval_gate', 990000003, 'PASS', "
            "ARRAY['mock-primary'], %s, 1, 1, 0, %s)",
            (datetime(2026, 12, 20, 12, 0, tzinfo=UTC), "a" * 40, "3" * 64),
        )
    except psycopg.errors.InsufficientPrivilege:
        conn.rollback()
    else:
        conn.rollback()
        print("SMOKE FAIL: llmgate_reader pudo insertar en eval_runs", file=sys.stderr)
        raise SystemExit(1)

print("DB_CHECKS_OK")
"""


# Lista los alias de clave guardados en budgets para comprobar que no salen en el export.
_KEY_ALIASES_SCRIPT = r"""
import json, os, psycopg
with psycopg.connect(
    host="postgres", dbname="llmgate", user="llmgate_reader",
    password=os.environ["LLMGATE_READER_PASSWORD"],
) as conn:
    rows = conn.execute("SELECT key_alias FROM budgets").fetchall()
print(json.dumps([row[0] for row in rows if row[0]]))
"""


def _run_tools(
    project: str,
    env_file: str,
    args: list[str],
    *,
    build: bool = False,
) -> subprocess.CompletedProcess[str]:
    build_flags = ["--build", "--quiet-build"] if build else []
    cmd = [
        "docker",
        "compose",
        "-p",
        project,
        "--profile",
        "tools",
        "--env-file",
        env_file,
        "run",
        *build_flags,
        "--rm",
        "--no-deps",
        "-T",
        "tools",
        *args,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603


def _assert_ok(proc: subprocess.CompletedProcess[str], label: str) -> str:
    if proc.returncode != 0:
        raise AssertionError(f"SMOKE FAIL ({label}): rc={proc.returncode} stderr={proc.stderr!r}")
    return proc.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke de T9 contra llmgate-smoke.")
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", required=True)
    args = parser.parse_args()

    first = _assert_ok(
        _run_tools(args.project, args.env_file, ["/app/scripts/import_runs.py"], build=True),
        "import_runs 1",
    ).strip()
    if first != "inserted=9 already_imported=0":
        raise AssertionError(f"SMOKE FAIL: import 1 inesperado: {first!r}")

    second = _assert_ok(
        _run_tools(args.project, args.env_file, ["/app/scripts/import_runs.py"]),
        "import_runs 2",
    ).strip()
    if second != "inserted=0 already_imported=9":
        raise AssertionError(f"SMOKE FAIL: import 2 inesperado: {second!r}")

    checks = _assert_ok(
        _run_tools(args.project, args.env_file, ["-c", _DB_CHECKS_SCRIPT]),
        "db_checks",
    )
    if "DB_CHECKS_OK" not in checks:
        raise AssertionError(f"SMOKE FAIL: db_checks inesperado: {checks!r}")

    export_a = _assert_ok(
        _run_tools(args.project, args.env_file, ["/app/scripts/export_panel.py"]),
        "export_panel 1",
    )
    export_b = _assert_ok(
        _run_tools(args.project, args.env_file, ["/app/scripts/export_panel.py"]),
        "export_panel 2",
    )

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    data_a = json.loads(export_a)
    data_b = json.loads(export_b)
    jsonschema.validate(instance=data_a, schema=schema)
    jsonschema.validate(instance=data_b, schema=schema)

    exp = data_a["costs"]["experiment"]
    if exp is None:
        raise AssertionError("SMOKE FAIL: falta costs.experiment en el export")

    raw_exp_bytes = EXPERIMENT_PATH.read_bytes()
    exp_sha = hashlib.sha256(raw_exp_bytes).hexdigest()
    exp_result = json.loads(raw_exp_bytes.decode("utf-8"))["result"]
    if (
        exp["verdict"] != exp_result["verdict"]
        or exp["small"]["cases_passed"] != exp_result["small"]["cases_passed"]
        or exp["small"]["cases_total"] != exp_result["small"]["cases_total"]
        or exp["reference"]["cases_passed"] != exp_result["reference"]["cases_passed"]
        or exp["reference"]["cases_total"] != exp_result["reference"]["cases_total"]
    ):
        raise AssertionError("SMOKE FAIL: costs.experiment no coincide con experimento-ahorro.json")

    for row in data_a["costs"]["items"]:
        if row["provenance"] == "experiment" and row["source"] == "eval_runs":
            raise AssertionError("SMOKE FAIL: el coste del experimento se sumó desde eval_runs")

    # Las huellas de los informes importados y los key_alias de budgets no deben salir.
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    forbidden_shas = [str(run["sha256"]) for run in manifest["runs"]] + [exp_sha]
    aliases_out = _assert_ok(
        _run_tools(args.project, args.env_file, ["-c", _KEY_ALIASES_SCRIPT]),
        "key_aliases",
    )
    key_aliases = json.loads(aliases_out)
    for marker in (*FORBIDDEN_LITERALS, *forbidden_shas):
        if marker in export_a:
            raise AssertionError(f"SMOKE FAIL: literal prohibido en el export: {marker}")
    leaked_aliases = sum(1 for alias in key_aliases if alias in export_a)
    if leaked_aliases:
        raise AssertionError(f"SMOKE FAIL: {leaked_aliases} key_alias encontrados en el export")

    # Con los mismos datos, dos exports solo difieren en generated_at.
    if {k: v for k, v in data_a.items() if k != "generated_at"} != {
        k: v for k, v in data_b.items() if k != "generated_at"
    }:
        raise AssertionError("SMOKE FAIL: dos exports consecutivos difieren fuera de generated_at")

    print(
        f"SMOKE EXPORT OK ({datetime.now(UTC).isoformat()}, "
        f"eval_runs={data_a['eval_runs']['total']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
