"""approval_requests.requested_by_id pasa de ON DELETE CASCADE a SET NULL.

Con CASCADE, eliminar un operador (DELETE /operators/{id}) borraba también su
historial de aprobaciones. Ahora el id queda en NULL y el nombre sigue en
`requested_by`, así que el registro de quién pidió y quién aprobó se conserva.

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-18

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0029"
down_revision: Union[str, None] = "0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FK = "approval_requests_requested_by_id_fkey"


def upgrade() -> None:
    op.drop_constraint(_FK, "approval_requests", type_="foreignkey")
    op.alter_column("approval_requests", "requested_by_id", existing_type=sa.Integer, nullable=True)
    op.create_foreign_key(
        _FK,
        "approval_requests",
        "operators",
        ["requested_by_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # Las filas con requested_by_id NULL (operador eliminado) no caben en la
    # columna NOT NULL: se borran para poder volver atrás.
    op.execute("DELETE FROM approval_requests WHERE requested_by_id IS NULL")
    op.drop_constraint(_FK, "approval_requests", type_="foreignkey")
    op.alter_column(
        "approval_requests", "requested_by_id", existing_type=sa.Integer, nullable=False
    )
    op.create_foreign_key(
        _FK,
        "approval_requests",
        "operators",
        ["requested_by_id"],
        ["id"],
        ondelete="CASCADE",
    )
