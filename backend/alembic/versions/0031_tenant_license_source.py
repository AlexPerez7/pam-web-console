"""tenants.license_source: de dónde salió la fecha de expiración de la licencia
("vault" = helper de Windows, "manual" = cargada por un operador). Ver
docs/specs/license-capacity-login-activity.md.

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-19

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0031"
down_revision: Union[str, None] = "0030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("license_source", sa.String(10), nullable=True))
    # lo leído hasta hoy salió del Vault
    op.execute("UPDATE tenants SET license_source = 'vault' WHERE license_captured_at IS NOT NULL")


def downgrade() -> None:
    op.drop_column("tenants", "license_source")
