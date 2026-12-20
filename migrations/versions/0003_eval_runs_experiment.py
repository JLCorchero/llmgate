"""Añade la columna `experiment JSONB` en `eval_runs` (Fase 3 · T9)."""

revision = "0003_eval_runs_experiment"
down_revision = "0002_call_type_other"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Stub de Entrega 1 (ROJO): añade `experiment JSONB` y su CHECK."""


def downgrade() -> None:
    """Stub de Entrega 1 (ROJO): elimina el CHECK y la columna `experiment`."""
