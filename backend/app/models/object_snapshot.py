from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class ObjectSnapshot(Base, TimestampMixin):
    """
    Copia del estado de un objeto de CyberArk guardada ANTES de una operación
    destructiva (`safe.delete`, `safe.member.remove`, `safe.member.update`),
    para poder restaurarlo. No guarda secretos: sólo configuración y
    permisos. Las cuentas borradas y las plataformas tienen sus propios
    backups (`account_backups`, `platform_backups`). Ver
    docs/specs/done/snapshot-antes-de-destructivas.md.
    """

    __tablename__ = "object_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(60), index=True)  # feature: "safe.delete"
    target: Mapped[str] = mapped_column(String(500))  # "Safe" o "Safe/Miembro"
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    operator: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text)
    approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    restored_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
