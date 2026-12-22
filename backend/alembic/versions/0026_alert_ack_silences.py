"""Reconocer y silenciar alertas: columnas acked_*/suppressed_silence_id en
alert_states y tabla alert_silences. Ver docs/specs/alertas-reconocer-silenciar.md.

Revision ID: 0026
Revises: 0025
Create Date: 2026-10-16

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0026"
down_revision: Union[str, None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("alert_states", sa.Column("acked_by", sa.String(64), nullable=True))
    op.add_column("alert_states", sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("alert_states", sa.Column("suppressed_silence_id", sa.Integer, nullable=True))
    op.create_table(
        "alert_silences",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("rule", sa.String(60), nullable=False, index=True),
        sa.Column("tenant_id", sa.String(64), nullable=True, index=True),
        sa.Column("target", sa.String(200), nullable=True),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_by", sa.String(64), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("alert_silences")
    op.drop_column("alert_states", "suppressed_silence_id")
    op.drop_column("alert_states", "acked_at")
    op.drop_column("alert_states", "acked_by")
