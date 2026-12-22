"""itr_report_runs + itr_schedule: historial de ITR generados (programados o
manuales) y configuración del ITR mensual (docs/specs/done/itr-programado.md).

Revision ID: 0023
Revises: 0022
Create Date: 2026-10-16

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "itr_report_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("trigger", sa.String(10), nullable=False),
        sa.Column("html_gz", sa.LargeBinary, nullable=True),
        sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("duration_s", sa.Float, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_itr_report_runs_created_at", "itr_report_runs", ["created_at"])
    op.create_index(
        "ix_itr_report_runs_tenant_created", "itr_report_runs", ["tenant_id", "created_at"]
    )
    op.create_index(
        "uq_itr_report_runs_scheduled_ok",
        "itr_report_runs",
        ["tenant_id", "period"],
        unique=True,
        postgresql_where=sa.text("status = 'ok' AND trigger = 'scheduled'"),
    )
    op.create_table(
        "itr_schedule",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("day_of_month", sa.Integer, nullable=False, server_default="2"),
        sa.Column("updated_by", sa.String(120), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("itr_schedule")
    op.drop_table("itr_report_runs")
