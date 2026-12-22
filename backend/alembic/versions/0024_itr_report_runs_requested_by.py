"""itr_report_runs.requested_by: operador que pidió un ITR manual (los manuales
también se guardan en el historial, docs/specs/done/itr-programado.md).

Revision ID: 0024
Revises: 0023
Create Date: 2026-10-16

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("itr_report_runs", sa.Column("requested_by", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("itr_report_runs", "requested_by")
