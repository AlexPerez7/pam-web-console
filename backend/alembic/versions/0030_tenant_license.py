"""tenants: última lectura de la licencia del Vault (capacidad por tipo y fecha de
expiración). Ver docs/specs/license-capacity-login-activity.md (fase 2).

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-19

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0030"
down_revision: Union[str, None] = "0029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("license_expiration", sa.DateTime, nullable=True))
    op.add_column("tenants", sa.Column("license_expiration_raw", sa.String(100), nullable=True))
    op.add_column("tenants", sa.Column("license_vault_types", sa.JSON, nullable=True))
    op.add_column(
        "tenants", sa.Column("license_captured_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("tenants", sa.Column("license_captured_by", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("tenants", "license_captured_by")
    op.drop_column("tenants", "license_captured_at")
    op.drop_column("tenants", "license_vault_types")
    op.drop_column("tenants", "license_expiration_raw")
    op.drop_column("tenants", "license_expiration")
