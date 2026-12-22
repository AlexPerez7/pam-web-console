"""Rol super_admin en el enum operatorrole.

Revision ID: 0027
Revises: 0026
Create Date: 2026-10-21

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0027"
down_revision: Union[str, None] = "0026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ADD VALUE no corre dentro de una transacción en PG < 12
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE operatorrole ADD VALUE IF NOT EXISTS 'super_admin'")


def downgrade() -> None:
    # PG no permite quitar un valor de un enum; se deja (inocuo sin filas que lo usen).
    pass
