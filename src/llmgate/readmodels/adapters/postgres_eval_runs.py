"""Escritor PostgreSQL transaccional e idempotente para `eval_runs` (Fase 3 · T9)."""

from collections.abc import Sequence

from sqlalchemy import Connection, Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from llmgate.finops.adapters.tables import eval_runs
from llmgate.readmodels.application.import_runs import (
    ImportRunRow,
    ImportRunsError,
    ImportSummary,
)


def _insert_row(connection: Connection, row: ImportRunRow) -> bool:
    """Inserta una fila si no existe `(kind, run_number)`; devuelve si fue nueva."""
    payload = None if row.experiment is None else row.experiment.model_dump(mode="json")
    stmt = (
        insert(eval_runs)
        .values(
            origin=row.origin,
            provenance=row.provenance,
            occurred_at=row.occurred_at,
            kind=row.kind,
            run_number=row.run_number,
            verdict=row.verdict,
            models=list(row.models),
            commit_sha=row.commit_sha,
            cases_passed=row.cases_passed,
            cases_total=row.cases_total,
            cost_usd=row.cost_usd,
            report_sha256=row.report_sha256,
            experiment=payload,
        )
        .on_conflict_do_nothing(index_elements=["kind", "run_number"])
        # Sin esta opción, SQLAlchemy devuelve -1 en un INSERT y todo parecería nuevo.
        .execution_options(preserve_rowcount=True)
    )
    return connection.execute(stmt).rowcount == 1


def _stored_sha256(connection: Connection, kind: str, run_number: int) -> str | None:
    """Consulta la huella guardada para una clave existente."""
    stmt = select(eval_runs.c.report_sha256).where(
        eval_runs.c.kind == kind,
        eval_runs.c.run_number == run_number,
    )
    return connection.execute(stmt).scalar_one_or_none()


class PostgresEvalRunWriter:
    """Inserta un lote en `eval_runs` en una sola transacción idempotente."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save_batch(self, rows: Sequence[ImportRunRow]) -> ImportSummary:
        """Inserta filas nuevas y comprueba `report_sha256` en conflictos."""
        inserted = 0
        already_imported = 0
        try:
            with self._engine.begin() as connection:
                for row in rows:
                    if _insert_row(connection, row):
                        inserted += 1
                    elif _stored_sha256(connection, row.kind, row.run_number) == row.report_sha256:
                        already_imported += 1
                    else:
                        raise ImportRunsError("sha_conflict")
        except SQLAlchemyError:
            raise ImportRunsError("database_unavailable") from None
        return ImportSummary(inserted=inserted, already_imported=already_imported)
